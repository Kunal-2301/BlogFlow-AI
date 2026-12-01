"""Exercises the REAL dependency factory and provider adapters (no fakes), offline.

Without credentials the LangChain/Tavily adapters must fail fast and clearly — before any network call — and the
workflow must surface an actionable message instead of retrying forever or crashing."""
import pytest
from sqlalchemy import select

from app.database.session import session_factory
from app.models import BlogProject, BlogTopic, Job, User, UserPreferences
from app.services import jobs
from app.services.deps_factory import build_deps
from app.worker import worker_loop


async def _seed(sm):
    async with sm() as db:
        u = User(email="r@example.com", password_hash="x")
        db.add(u)
        await db.flush()
        db.add(UserPreferences(user_id=u.id))
        p = BlogProject(user_id=u.id)
        db.add(p)
        await db.flush()
        db.add(BlogTopic(project_id=p.id, topic="Latest developments in AI coding agents", auto_approve_plan=True))
        await db.commit()
        return u.id, p.id


async def test_build_deps_real_factory(engine, monkeypatch):
    for k in ("OPENAI_API_KEY", "TAVILY_API_KEY", "GOOGLE_API_KEY", "BRAVE_API_KEY"):
        monkeypatch.delenv(f"BLOGFLOW_{k}", raising=False)
    from app.core.config import get_settings
    get_settings.cache_clear()
    sm = session_factory()
    uid, pid = await _seed(sm)
    d = await build_deps(sm, uid, pid)
    assert d.llm.backend.name == "openai" and d.search.name == "tavily" and d.image is None and d.papers is not None
    assert d.llm.sink is not None and d.max_sources["deep"] >= d.max_sources["quick"]


async def test_missing_credentials_fail_cleanly_not_forever(engine, tmp_path, monkeypatch):
    for k in ("OPENAI_API_KEY", "TAVILY_API_KEY"):
        monkeypatch.delenv(f"BLOGFLOW_{k}", raising=False)
    from app.core.config import get_settings
    get_settings.cache_clear()
    sm = session_factory()
    uid, pid = await _seed(sm)
    async with sm() as db:
        await jobs.enqueue(db, await db.get(BlogProject, pid))
        await db.commit()
    job = await jobs.claim_next(sm, "w")
    final = await jobs.run_job(sm, job, build_deps, checkpoint_target=str(tmp_path / "cp.db"))
    assert final == "failed"  # credentials errors are not retried
    async with sm() as db:
        j = (await db.execute(select(Job))).scalar_one()
        assert j.attempts == 1 and "api key" in (j.last_error or "").lower() and "Settings" in j.last_error
        assert (await db.get(BlogProject, pid)).status == "failed"


async def test_worker_loop_picks_up_jobs_and_stops(engine, tmp_path, monkeypatch):
    import asyncio
    for k in ("OPENAI_API_KEY", "TAVILY_API_KEY"):
        monkeypatch.delenv(f"BLOGFLOW_{k}", raising=False)
    from app.core.config import get_settings
    get_settings.cache_clear()
    sm = session_factory()
    uid, pid = await _seed(sm)
    async with sm() as db:
        await jobs.enqueue(db, await db.get(BlogProject, pid))
        await db.commit()
    stop = asyncio.Event()
    task = asyncio.create_task(worker_loop(stop, poll_s=0.1, checkpoint_target=str(tmp_path / "cp.db")))
    for _ in range(100):
        await asyncio.sleep(0.1)
        async with sm() as db:
            if (await db.execute(select(Job.status))).scalar_one() == "failed":
                break
    stop.set()
    await asyncio.wait_for(task, 10)
    async with sm() as db:
        assert (await db.execute(select(Job.status))).scalar_one() == "failed"
        assert (await db.get(BlogProject, pid)).status == "failed"


@pytest.mark.live
async def test_live_tavily_search():
    """Opt-in: pytest -m live with BLOGFLOW_TAVILY_API_KEY set."""
    import os
    if not os.environ.get("BLOGFLOW_TAVILY_API_KEY"):
        pytest.skip("BLOGFLOW_TAVILY_API_KEY not set")
    from app.search.tavily import TavilySearch
    res = await TavilySearch(os.environ["BLOGFLOW_TAVILY_API_KEY"]).search("AI coding agents", kind="news", freshness="7d", max_results=3)
    assert res and all(r.url.startswith("http") for r in res)


def test_test_suite_never_sees_real_keys():
    from app.core.config import Settings
    s = Settings()
    assert not (s.openai_api_key or s.tavily_api_key or s.google_api_key or s.brave_api_key)
