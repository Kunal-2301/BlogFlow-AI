from datetime import timedelta

import httpx
import pytest
import respx
from sqlalchemy import select, update

from app.database.base import utcnow
from app.database.session import session_factory
from app.models import PublishingJob
from app.services import jobs
from app.services.publishing import run_due_publishing_jobs
from tests.conftest import register_user
from tests.e2e_fixtures import FakeImage, StubSearch, make_deps_factory, mount_web, responders
from tests.fakes import ScriptedBackend

API = "/api/v1"


@pytest.fixture
async def world(client, tmp_path, monkeypatch):
    monkeypatch.setenv("BLOGFLOW_MEDIA_DIR", str(tmp_path / "media"))
    from app.core.config import get_settings
    get_settings.cache_clear()
    sm = session_factory()
    backend = ScriptedBackend(responders())
    with respx.mock(assert_all_called=False) as router:
        mount_web(router)
        router.route(host="test").pass_through()
        async with httpx.AsyncClient() as http:
            factory = make_deps_factory(sm, tmp_path, backend, StubSearch(), http, image=FakeImage())
            client._transport.app.state.deps_factory = factory

            async def work():
                job = await jobs.claim_next(sm, "w")
                assert job, "no job queued"
                return await jobs.run_job(sm, job, factory, checkpoint_target=str(tmp_path / "cp.db"))
            yield client, work, backend


def H(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def test_full_user_journey(world):
    c, work, backend = world
    t = await register_user(c)
    h = H(t)
    r = await c.post(f"{API}/blogs", headers=h, json={"topic": "How agentic coding tools perform", "audience": "developers", "style": "analytical",
                                                        "depth": "standard", "freshness": "all", "length": "custom", "word_count": 400,
                                                        "preferred_domains": ["site1.example.org"], "instructions": "focus on evidence"})
    assert r.status_code == 201, r.text
    bid = r.json()["id"]
    assert r.json()["topic"]["word_count_target"] == 400

    r = await c.post(f"{API}/blogs/{bid}/research/start", headers=h, json={})
    assert r.status_code == 202 and r.json()["estimate"]["estimated_cost_usd"] >= 0
    assert (await c.post(f"{API}/blogs/{bid}/research/start", headers=h, json={})).status_code == 409  # no duplicate runs

    assert await work() == "waiting_approval"  # plan approval (human-in-the-loop)
    st = (await c.get(f"{API}/blogs/{bid}/research", headers=h)).json()
    assert st["stage"] == "awaiting_plan_approval" and st["plan"]["research_questions"] and len(st["queries"]) == 2
    assert (await c.get(f"{API}/blogs/{bid}/sources", headers=h)).json()["total"] == 0  # nothing searched before approval

    assert (await c.post(f"{API}/blogs/{bid}/research/plan/decision", headers=h, json={"decision": "approve"})).status_code == 202
    assert await work() == "waiting_approval"  # outline approval

    src = (await c.get(f"{API}/blogs/{bid}/sources", headers=h)).json()["items"]
    assert len(src) == 7
    paywall = next(s for s in src if "paywall" in s["url"])
    assert paywall["extraction_status"] == "unavailable" and paywall["confidence"] == "unusable" and not paywall["usable"]
    good = next(s for s in src if s["usable"])
    assert good["date_status"] == "verified" and good["publisher"]
    fnd = (await c.get(f"{API}/blogs/{bid}/findings", headers=h)).json()["items"]
    assert any(f["verification"] and f["verification"]["status"] == "verified" for f in fnd)

    # user edits the outline (rename + reorder) and excludes nothing; then approves
    o = (await c.get(f"{API}/blogs/{bid}/outline", headers=h)).json()
    secs = list(reversed(o["sections"]))
    secs[0]["heading"] = "A user-edited heading"
    r = await c.put(f"{API}/blogs/{bid}/outline", headers=h, json={"title": o["title"], "sections": secs,
                                                                     "introduction_plan": o["introduction_plan"], "conclusion_plan": o["conclusion_plan"]})
    assert r.status_code == 200 and r.json()["sections"][0]["heading"] == "A user-edited heading" and r.json()["approved_at"] is None
    assert (await c.post(f"{API}/blogs/{bid}/outline/approve", headers=h)).status_code == 202
    assert await work() == "succeeded"
    # the writer was handed the USER'S approved outline
    assert any("A user-edited heading" in u for _, u in backend.prompts)

    ct = (await c.get(f"{API}/blogs/{bid}/content", headers=h)).json()
    assert ct["version"] == 1 and ct["references"] and ct["validation_report"]["ready"]
    seo = (await c.get(f"{API}/blogs/{bid}/seo", headers=h)).json()
    assert seo["slug"] == "coding-agents-in-practice" and any(ch["id"] == "image" and ch["passed"] for ch in seo["checklist"])
    imgs = (await c.get(f"{API}/blogs/{bid}/images", headers=h)).json()["items"]
    assert imgs and (await c.get(imgs[0]["url"])).content.startswith(b"\x89PNG")

    # edit + save with optimistic concurrency; stale saves are rejected, not merged
    new_body = ct["body_markdown"] + "\n\nA closing thought written by the user."
    r = await c.put(f"{API}/blogs/{bid}/content", headers=h, json={"body_markdown": new_body, "base_version": 1})
    assert r.status_code == 200 and r.json()["version"] == 2
    r = await c.put(f"{API}/blogs/{bid}/content", headers=h, json={"body_markdown": "stale", "base_version": 1})
    assert r.status_code == 409 and r.json()["error"]["code"] == "version_conflict"
    vs = (await c.get(f"{API}/blogs/{bid}/content/versions", headers=h)).json()
    assert [v["origin"] for v in vs["items"]] == ["user_edit", "ai_draft"]
    assert (await c.post(f"{API}/blogs/{bid}/content/versions/1/restore", headers=h)).json()["version"] == 3

    # preview + exports
    pv = (await c.get(f"{API}/blogs/{bid}/preview", headers=h)).json()
    assert '<a href="#ref-1"' in pv["html"] and "[1]</a>" in pv["html"] and 'id="ref-1"' in pv["html"] and pv["toc"] and "<script" not in pv["html"]
    md = await c.get(f"{API}/blogs/{bid}/export?format=md", headers=h)
    assert md.status_code == 200 and "## References" in md.text and "[S" not in md.text
    assert "<!doctype html>" in (await c.get(f"{API}/blogs/{bid}/export?format=html", headers=h)).text

    # publishing needs explicit confirmation
    assert (await c.post(f"{API}/blogs/{bid}/publish", headers=h, json={})).json()["error"]["code"] == "approval_required"
    r = await c.post(f"{API}/blogs/{bid}/publish", headers=h, json={"confirm": True})
    assert r.status_code == 200 and r.json()["state"] == "published", r.text
    assert (await c.get(f"{API}/blogs/{bid}", headers=h)).json()["status"] == "published"
    pub = await c.get("/p/coding-agents-in-practice")
    assert pub.status_code == 200 and "How Coding Agents Perform In Practice" in pub.text and "default-src 'none'" in pub.headers["content-security-policy"]
    dup = await c.post(f"{API}/blogs/{bid}/publish", headers=h, json={"confirm": True})
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "already_published"  # duplicate prevented
    assert (await c.post(f"{API}/blogs/{bid}/unpublish", headers=h, json={})).json()["state"] == "unpublished"
    assert (await c.get("/p/coding-agents-in-practice")).status_code == 404

    # analytics reflect real data
    ov = (await c.get(f"{API}/analytics/overview", headers=h)).json()
    assert ov["blogs"]["generated"] == 1 and ov["avg_generation_seconds"] is not None and ov["avg_sources_per_article"] > 0
    us = (await c.get(f"{API}/analytics/usage", headers=h)).json()
    assert any(r["kind"] == "llm" and r["input_tokens"] > 0 for r in us["by_provider"]) and any(r["kind"] == "search" for r in us["by_provider"])


async def _ready_blog(c, work, h):
    r = await c.post(f"{API}/blogs", headers=h, json={"topic": "How agentic coding tools perform", "length": "custom", "word_count": 400,
                                                        "freshness": "all", "auto_approve_plan": True, "auto_approve_outline": True})
    bid = r.json()["id"]
    await c.post(f"{API}/blogs/{bid}/research/start", headers=h, json={})
    assert await work() == "succeeded"
    return bid


async def test_scheduling_and_worker_execution(world):
    c, work, _ = world
    h = H(await register_user(c))
    bid = await _ready_blog(c, work, h)
    soon = (utcnow() + timedelta(minutes=10)).isoformat()
    assert (await c.post(f"{API}/blogs/{bid}/schedule", headers=h, json={"publish_at": soon})).json()["error"]["code"] == "approval_required"
    assert (await c.post(f"{API}/blogs/{bid}/schedule", headers=h, json={"publish_at": (utcnow() - timedelta(hours=1)).isoformat(), "confirm": True})).status_code == 422
    j = (await c.post(f"{API}/blogs/{bid}/schedule", headers=h, json={"publish_at": soon, "confirm": True})).json()
    later = (utcnow() + timedelta(hours=2)).isoformat()
    j2 = (await c.post(f"{API}/blogs/{bid}/schedule", headers=h, json={"publish_at": later, "confirm": True})).json()
    assert j2["job_id"] == j["job_id"]  # changing the time re-uses the job: no duplicates
    up = (await c.get(f"{API}/publishing/jobs?upcoming=true", headers=h)).json()["items"]
    assert len(up) == 1 and (await c.get(f"{API}/blogs/{bid}", headers=h)).json()["status"] == "scheduled"
    sm = session_factory()
    assert await run_due_publishing_jobs(sm) == 0  # not due yet: nothing happens
    # cancel works
    assert (await c.delete(f"{API}/blogs/{bid}/schedule", headers=h)).status_code == 204
    assert await run_due_publishing_jobs(sm) == 0
    # reschedule, make it due, and let the persistent worker publish it
    await c.post(f"{API}/blogs/{bid}/schedule", headers=h, json={"publish_at": soon, "confirm": True})
    async with sm() as db:
        await db.execute(update(PublishingJob).where(PublishingJob.status == "pending").values(scheduled_for=utcnow() - timedelta(seconds=1)))
        await db.commit()
    assert await run_due_publishing_jobs(sm) == 1
    assert (await c.get(f"{API}/blogs/{bid}", headers=h)).json()["status"] == "published"
    assert (await c.get("/p/coding-agents-in-practice")).status_code == 200
    async with sm() as db:
        assert (await db.execute(select(PublishingJob))).scalars().all()[-1].status == "succeeded"


async def test_authorization_isolation(world):
    c, work, _ = world
    ha = H(await register_user(c, "a@example.com"))
    hb = H(await register_user(c, "b@example.com"))
    bid = await _ready_blog(c, work, ha)
    for method, path, body in [("get", "", None), ("get", "/content", None), ("get", "/sources", None), ("get", "/seo", None),
                               ("put", "/content", {"body_markdown": "x", "base_version": 1}), ("post", "/publish", {"confirm": True}),
                               ("get", "/export", None), ("get", "/events", None), ("post", "/research/cancel", None), ("delete", "", None)]:
        r = await getattr(c, method)(f"{API}/blogs/{bid}{path}", headers=hb, **({"json": body} if body is not None else {}))
        assert r.status_code == 404, (method, path, r.status_code)  # 404, not 403: existence is not leaked
    assert (await c.get(f"{API}/blogs", headers=hb)).json()["total"] == 0
    assert (await c.get(f"{API}/blogs/{bid}")).status_code == 401
    assert (await c.get(f"{API}/blogs", headers=ha)).json()["total"] == 1
    assert (await c.delete(f"{API}/blogs/{bid}", headers=ha)).status_code == 204


async def test_exclude_source_and_settings_secret_masking(world):
    c, work, _ = world
    h = H(await register_user(c))
    bid = await _ready_blog(c, work, h)
    s0 = (await c.get(f"{API}/blogs/{bid}/sources", headers=h)).json()["items"][0]
    r = await c.patch(f"{API}/blogs/{bid}/sources/{s0['id']}", headers=h, json={"excluded": True})
    assert r.json()["excluded"] is True
    assert next(s for s in (await c.get(f"{API}/blogs/{bid}/sources", headers=h)).json()["items"] if s["id"] == s0["id"])["excluded"]  # preserved in history
    r = await c.put(f"{API}/settings", headers=h, json={"providers": [{"kind": "search", "name": "tavily", "api_key": "tvly-SECRET-1234"}]})
    assert "SECRET" not in r.text and r.json()["providers"][0]["api_key"].endswith("1234")
    assert "SECRET" not in (await c.get(f"{API}/settings", headers=h)).text
    assert (await c.put(f"{API}/settings", headers=h, json={"providers": [{"kind": "search", "name": "nope"}]})).status_code == 422


async def test_rewrite_is_suggestion_only_and_flags_fabrications(world):
    c, work, backend = world
    h = H(await register_user(c))
    bid = await _ready_blog(c, work, h)
    before = (await c.get(f"{API}/blogs/{bid}/content", headers=h)).json()
    backend.responders["text"] = lambda s, u: "It improved 99% overall [S42]."
    r = await c.post(f"{API}/blogs/{bid}/content/rewrite", headers=h, json={"action": "clarity", "selection": "Some sentence here."})
    assert r.status_code == 200 and r.json()["applied"] is False and len(r.json()["warnings"]) == 2
    after = (await c.get(f"{API}/blogs/{bid}/content", headers=h)).json()
    assert after["version"] == before["version"] and after["body_markdown"] == before["body_markdown"]  # nothing overwritten


async def test_sse_events_stream(world):
    c, work, _ = world
    t = await register_user(c)
    h = H(t)
    bid = await _ready_blog(c, work, h)
    from app.models import WorkflowEvent
    sm = session_factory()
    async with sm() as db:
        n = len((await db.execute(select(WorkflowEvent))).scalars().all())
    assert n > 10
    # Replay from the persisted log via the generator (the ASGI test transport cannot stream an endless response).
    from app.api.v1.research import stream_events

    async def never(): return False
    frames = [f async for f in stream_events(bid, 0, never, poll_s=0, stop_when_idle=True)]
    assert len(frames) == n and frames[0].startswith("id: ") and "event: workflow_started" in frames[0]
    last_id = int(frames[-2].split("\n")[0].removeprefix("id: "))
    tail = [f async for f in stream_events(bid, last_id, never, poll_s=0, stop_when_idle=True)]
    assert len(tail) == 1  # Last-Event-ID resume returns only newer events
    # Auth: header or query token accepted for the endpoint; anonymous and foreign users are rejected.
    assert (await c.get(f"{API}/blogs/{bid}/events")).status_code == 401
    other = H(await register_user(c, "z@example.com"))
    assert (await c.get(f"{API}/blogs/{bid}/events", headers=other)).status_code == 404
    assert (await c.get(f"{API}/blogs/{bid}/events?token=whatever")).status_code == 401  # query tokens are no longer accepted


async def test_pdf_export_works_or_explains_why_not(world):
    """WeasyPrint needs native libs. Either we get a real PDF, or a 501 that tells the operator what to install."""
    c, work, _ = world
    h = H(await register_user(c))
    bid = await _ready_blog(c, work, h)
    r = await c.get(f"{API}/blogs/{bid}/export?format=pdf", headers=h)
    if r.status_code == 200:
        assert r.content.startswith(b"%PDF")
    else:
        assert r.status_code == 501 and r.json()["error"]["code"] == "pdf_unavailable" and "pango" in r.json()["error"]["message"]


async def test_fix_issue_returns_suggestion_only(world):
    c, work, backend = world
    h = H(await register_user(c))
    bid = await _ready_blog(c, work, h)
    from app.database.session import session_factory
    from app.models import GeneratedArticle
    async with session_factory()() as db:
        ga = (await db.execute(select(GeneratedArticle))).scalar_one()
        ga.editorial_review = {**(ga.editorial_review or {}), "issues": [{"severity": "major", "category": "readability", "description": "Repetitive intro",
                                                                            "suggestion": "Tighten it", "location": "intro"}]}
        await db.commit()
    before = (await c.get(f"{API}/blogs/{bid}/content", headers=h)).json()
    r = await c.post(f"{API}/blogs/{bid}/content/fix-issue", headers=h, json={"index": 0})
    assert r.status_code == 200 and r.json()["applied"] is False and r.json()["issue"]["description"] == "Repetitive intro"
    assert any("Repetitive intro" in u for _, u in backend.prompts)  # the single issue was sent to the writer
    after = (await c.get(f"{API}/blogs/{bid}/content", headers=h)).json()
    assert after["version"] == before["version"]  # nothing saved
    assert (await c.post(f"{API}/blogs/{bid}/content/fix-issue", headers=h, json={"index": 5})).status_code == 404
