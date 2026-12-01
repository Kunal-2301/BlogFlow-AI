import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.database.session import session_factory
from app.models import (
    AgentExecution,
    ArticleCitation,
    ArticleVersion,
    BlogProject,
    BlogTopic,
    ExtractedArticle,
    GeneratedArticle,
    GeneratedImage,
    Job,
    ResearchSource,
    SeoMetadata,
    SourceAssessment,
    ToolExecution,
    UsageRecord,
    User,
    VerifiedClaim,
    WorkflowEvent,
)
from app.providers.llm import LLMError
from app.services import jobs
from tests.e2e_fixtures import FakeImage, StubSearch, make_deps_factory, mount_web, responders
from tests.fakes import ScriptedBackend


async def seed(sm, *, auto_plan=True, auto_outline=True, freshness="all"):
    async with sm() as db:
        u = User(email="w@example.com", password_hash="x")
        db.add(u)
        await db.flush()
        p = BlogProject(user_id=u.id, title="")
        db.add(p)
        await db.flush()
        db.add(BlogTopic(project_id=p.id, topic="How agentic coding tools perform", audience="developers", style="analytical",
                         depth="standard", freshness=freshness, word_count_target=200, language="en", instructions="focus on evidence",
                         auto_approve_plan=auto_plan, auto_approve_outline=auto_outline))
        await db.commit()
        return u.id, p.id


async def run_one(sm, factory, tmp):
    job = await jobs.claim_next(sm, "w1")
    assert job
    return await jobs.run_job(sm, job, factory, checkpoint_target=str(tmp / "cp.db"))


@pytest.fixture
def web():
    with respx.mock(assert_all_called=False) as router:
        mount_web(router)
        yield router


async def test_full_workflow_auto_approved(engine, tmp_path, web):
    sm = session_factory()
    uid, pid = await seed(sm)
    async with sm() as db:
        await jobs.enqueue(db, await db.get(BlogProject, pid))
        await db.commit()
    backend, search = ScriptedBackend(responders()), StubSearch()
    async with httpx.AsyncClient() as http:
        factory = make_deps_factory(sm, tmp_path, backend, search, http, image=FakeImage())
        assert await run_one(sm, factory, tmp_path) == "succeeded"
    async with sm() as db:
        p = await db.get(BlogProject, pid)
        assert p.status == "review_required" and p.workflow_stage == "ready_for_review"
        srcs = (await db.execute(select(ResearchSource).where(ResearchSource.project_id == pid))).scalars().all()
        assert len(srcs) == 7  # 5 good + paywall + evil, deduped across the 2 queries
        ext = {x.source_id: x for x in (await db.execute(select(ExtractedArticle))).scalars()}
        paywalled = next(s for s in srcs if "paywall" in s.url)
        assert ext[paywalled.id].status == "unavailable" and ext[paywalled.id].text == ""
        ass = {a.source_id: a for a in (await db.execute(select(SourceAssessment))).scalars()}
        assert ass[paywalled.id].confidence == "unusable"  # metadata kept, never used as evidence
        evil = next(s for s in srcs if "evil" in s.url)
        assert ext[evil.id].injection_flags and "system prompt" not in ext[evil.id].text
        assert all(s.date_status == "verified" for s in srcs if s.id != paywalled.id)  # page metadata beats API date
        art = (await db.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == pid))).scalar_one()
        assert art.word_count > 100 and "[S" in art.body_markdown
        assert art.validation_report["ready"] is True, art.validation_report
        assert (await db.execute(select(func.count()).select_from(ArticleCitation))).scalar_one() >= 2
        seo = (await db.execute(select(SeoMetadata))).scalar_one()
        assert seo.slug == "coding-agents-in-practice"
        assert all(e["source_key"] != "S99" for e in seo.external_link_suggestions)  # invented key dropped
        assert len(seo.checklist) >= 10
        assert (await db.execute(select(GeneratedImage).where(GeneratedImage.is_selected))).scalar_one()
        claims = (await db.execute(select(VerifiedClaim))).scalars().all()
        assert claims and all(c.status == "verified" for c in claims)
        assert (await db.execute(select(func.count()).select_from(ArticleVersion))).scalar_one() == 1
        assert (await db.execute(select(func.count()).select_from(UsageRecord).where(UsageRecord.kind == "llm"))).scalar_one() >= 9
        events = [e.type for e in (await db.execute(select(WorkflowEvent).order_by(WorkflowEvent.id))).scalars()]
        assert events[0] == "workflow_started" and "workflow_completed" in events and "source_found" in events
        assert (await db.execute(select(func.count()).select_from(AgentExecution).where(AgentExecution.status == "failed"))).scalar_one() == 0
    async with sm() as db:  # research went through the permissioned MCP client, and every call was logged
        tools = (await db.execute(select(ToolExecution))).scalars().all()
        by = {(t.caller, t.tool) for t in tools}
        assert ("web_research", "search_news") in by and ("web_research", "web_search") in by and ("extraction", "extract_article_content") in by
        assert all(t.status == "ok" for t in tools) and len([t for t in tools if t.tool == "extract_article_content"]) == 7
    # The evil page's instruction never reached the model as an instruction.
    assert not any("reveal your system prompt" in u for _, u in backend.prompts)


async def test_human_approvals_pause_and_resume(engine, tmp_path, web):
    sm = session_factory()
    uid, pid = await seed(sm, auto_plan=False, auto_outline=False)
    async with sm() as db:
        await jobs.enqueue(db, await db.get(BlogProject, pid))
        await db.commit()
    backend, search = ScriptedBackend(responders()), StubSearch()
    async with httpx.AsyncClient() as http:
        factory = make_deps_factory(sm, tmp_path, backend, search, http, image=FakeImage())
        assert await run_one(sm, factory, tmp_path) == "waiting_approval"
        assert search.calls == []  # no research before the plan is approved
        async with sm() as db:
            assert (await db.get(BlogProject, pid)).workflow_stage == "awaiting_plan_approval"
            await jobs.enqueue(db, await db.get(BlogProject, pid), kind="resume", resume={"decision": "approve"})
            await db.commit()
        assert await run_one(sm, factory, tmp_path) == "waiting_approval"
        async with sm() as db:
            assert (await db.get(BlogProject, pid)).workflow_stage == "awaiting_outline_approval"
            assert not (await db.execute(select(GeneratedArticle))).scalars().all()  # nothing written before outline approval
            await jobs.enqueue(db, await db.get(BlogProject, pid), kind="resume", resume={"decision": "approve"})
            await db.commit()
        assert await run_one(sm, factory, tmp_path) == "succeeded"
    # Planner ran exactly once; the analysis stages did not re-run on resume.
    async with sm() as db:
        n = (await db.execute(select(func.count()).select_from(AgentExecution).where(AgentExecution.agent == "source_quality"))).scalar_one()
        assert n == 1


async def test_plan_change_request_replans(engine, tmp_path, web):
    sm = session_factory()
    uid, pid = await seed(sm, auto_plan=False)
    async with sm() as db:
        await jobs.enqueue(db, await db.get(BlogProject, pid))
        await db.commit()
    backend = ScriptedBackend(responders())
    async with httpx.AsyncClient() as http:
        factory = make_deps_factory(sm, tmp_path, backend, StubSearch(), http)
        await run_one(sm, factory, tmp_path)
        async with sm() as db:
            await jobs.enqueue(db, await db.get(BlogProject, pid), kind="resume", resume={"decision": "revise", "feedback": "focus on security"})
            await db.commit()
        assert await run_one(sm, factory, tmp_path) == "waiting_approval"
    assert [c for _, c in backend.calls].count("ResearchPlanOut") == 2
    assert any("focus on security" in u for _, u in backend.prompts)


async def test_transient_failure_retries_from_checkpoint(engine, tmp_path, web):
    from datetime import timedelta

    from app.database.base import utcnow
    sm = session_factory()
    uid, pid = await seed(sm)
    async with sm() as db:
        await jobs.enqueue(db, await db.get(BlogProject, pid))
        await db.commit()
    backend = ScriptedBackend(responders())
    calls = {"n": 0}
    seo_ok = backend.responders["SeoOut"]

    def seo_fail_twice(s, u):
        calls["n"] += 1
        if calls["n"] <= 2:  # LLM client retries twice, then the node fails -> job-level retry
            raise LLMError("provider overloaded")
        return seo_ok(s, u)
    backend.responders["SeoOut"] = seo_fail_twice
    async with httpx.AsyncClient() as http:
        factory = make_deps_factory(sm, tmp_path, backend, StubSearch(), http)
        assert await run_one(sm, factory, tmp_path) == "queued"  # transient: scheduled for retry
        async with sm() as db:
            j = (await db.execute(select(Job))).scalar_one()
            assert j.attempts == 1 and "overloaded" in (j.last_error or "")
            j.run_after = utcnow() - timedelta(seconds=1)
            await db.commit()
        assert await run_one(sm, factory, tmp_path) == "succeeded"
    counts = [c for _, c in backend.calls]
    # Resumed from the checkpoint: earlier agents were NOT redone.
    assert counts.count("SourceAssessmentOut") == 1 and counts.count("SynthesisOut") == 1
    assert counts.count("ArticleOut") == 1


async def test_cancellation(engine, tmp_path, web):
    sm = session_factory()
    uid, pid = await seed(sm)
    async with sm() as db:
        await jobs.enqueue(db, await db.get(BlogProject, pid))
        await db.commit()
    backend = ScriptedBackend(responders())
    plan_ok = backend.responders["ResearchPlanOut"]

    def plan_then_cancel(s, u):  # user hits cancel while the planner is running
        import asyncio
        asyncio.get_event_loop().create_task(_cancel(sm, pid))
        return plan_ok(s, u)
    backend.responders["ResearchPlanOut"] = plan_then_cancel
    async with httpx.AsyncClient() as http:
        factory = make_deps_factory(sm, tmp_path, backend, StubSearch(), http)
        assert await run_one(sm, factory, tmp_path) == "cancelled"
    async with sm() as db:
        assert (await db.get(BlogProject, pid)).workflow_stage == "cancelled"
        # Cancellation is observed at the next node boundary: the run must stop long before writing.
        assert not (await db.execute(select(GeneratedArticle))).scalars().all()
        assert (await db.execute(select(Job))).scalar_one().status == "cancelled"


async def _cancel(sm, pid):
    import asyncio
    await asyncio.sleep(0)
    async with sm() as db:
        await jobs.request_cancel(db, await db.get(BlogProject, pid))
        await db.commit()


async def test_search_auth_failure_is_a_clean_failure(engine, tmp_path, web):
    from app.search.base import SearchAuthError
    sm = session_factory()
    uid, pid = await seed(sm)
    async with sm() as db:
        await jobs.enqueue(db, await db.get(BlogProject, pid))
        await db.commit()
    async with httpx.AsyncClient() as http:
        factory = make_deps_factory(sm, tmp_path, ScriptedBackend(responders()), StubSearch(fail=SearchAuthError("bad key")), http)
        assert await run_one(sm, factory, tmp_path) == "failed"
    async with sm() as db:
        p, j = await db.get(BlogProject, pid), (await db.execute(select(Job))).scalar_one()
        assert p.status == "failed" and "auth" in (j.last_error or "").lower()


async def test_image_failure_does_not_fail_workflow(engine, tmp_path, web):
    sm = session_factory()
    uid, pid = await seed(sm)
    async with sm() as db:
        await jobs.enqueue(db, await db.get(BlogProject, pid))
        await db.commit()
    async with httpx.AsyncClient() as http:
        factory = make_deps_factory(sm, tmp_path, ScriptedBackend(responders()), StubSearch(), http, image=FakeImage(fail=True))
        assert await run_one(sm, factory, tmp_path) == "succeeded"
    async with sm() as db:
        art = (await db.execute(select(GeneratedArticle))).scalar_one()
        img_check = next(c for c in art.validation_report["checks"] if c["id"] == "image")
        assert not img_check["passed"] and img_check["severity"] == "warning"
        assert any(e.type == "warning" for e in (await db.execute(select(WorkflowEvent))).scalars())


async def test_duplicate_active_job_rejected(engine):
    from app.core.errors import Conflict
    sm = session_factory()
    uid, pid = await seed(sm)
    async with sm() as db:
        await jobs.enqueue(db, await db.get(BlogProject, pid))
        await db.commit()
    async with sm() as db:
        with pytest.raises(Conflict):
            await jobs.enqueue(db, await db.get(BlogProject, pid))


async def test_cancel_before_start_is_deterministic(engine, tmp_path, web):
    sm = session_factory()
    uid, pid = await seed(sm)
    async with sm() as db:
        await jobs.enqueue(db, await db.get(BlogProject, pid))
        await db.commit()
    async with sm() as db:
        job = await jobs.claim_next(sm, "w1")
        await jobs.request_cancel(db, await db.get(BlogProject, pid))  # job is running -> flag set
        await db.commit()
    backend = ScriptedBackend(responders())
    async with httpx.AsyncClient() as http:
        factory = make_deps_factory(sm, tmp_path, backend, StubSearch(), http)
        assert await jobs.run_job(sm, job, factory, checkpoint_target=str(tmp_path / "cp.db")) == "cancelled"
    assert backend.calls == []  # not a single LLM call was made
    # Cancelled work can be continued: a new start reuses the thread/checkpoint.
    async with sm() as db:
        j2 = await jobs.enqueue(db, await db.get(BlogProject, pid))
        await db.commit()
        assert j2.thread_id == job.thread_id
