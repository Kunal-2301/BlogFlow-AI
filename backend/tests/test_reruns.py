import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.database.session import session_factory
from app.models import ArticleCitation, ArticleVersion, BlogProject, Job, ResearchSource
from app.services import jobs
from tests.e2e_fixtures import StubSearch, make_deps_factory, mount_web, responders
from tests.fakes import ScriptedBackend
from tests.test_workflow_e2e import run_one, seed


@pytest.fixture
def web():
    with respx.mock(assert_all_called=False) as router:
        mount_web(router)
        yield router


async def _done(sm, tmp_path, backend, http, **kw):
    uid, pid = await seed(sm, **kw)
    async with sm() as db:
        await jobs.enqueue(db, await db.get(BlogProject, pid))
        await db.commit()
    factory = make_deps_factory(sm, tmp_path, backend, StubSearch(), http)
    assert await run_one(sm, factory, tmp_path) == "succeeded"
    return pid, factory


async def test_reanalyze_after_excluding_a_source(engine, tmp_path, web):
    sm = session_factory()
    backend = ScriptedBackend(responders())
    async with httpx.AsyncClient() as http:
        pid, factory = await _done(sm, tmp_path, backend, http)
        async with sm() as db:
            cited = (await db.execute(select(ArticleCitation.source_id))).scalars().first()
            (await db.get(ResearchSource, cited)).excluded = True
            await jobs.enqueue_rerun(db, await db.get(BlogProject, pid), "reanalyze")
            await db.commit()
        searches_before = len([c for c in backend.calls if c[1] == "ResearchPlanOut"])
        assert await run_one(sm, factory, tmp_path) == "succeeded"
    calls = [c for _, c in backend.calls]
    assert calls.count("ResearchPlanOut") == searches_before == 1  # planning/search/extraction NOT repeated
    assert calls.count("SourceAssessmentOut") == 1                 # assessment not repeated either
    assert calls.count("SynthesisOut") == 2 and calls.count("ArticleOut") == 2
    async with sm() as db:
        assert cited not in (await db.execute(select(ArticleCitation.source_id))).scalars().all()  # excluded source no longer cited
        assert (await db.execute(select(func.count()).select_from(ArticleVersion))).scalar_one() == 2  # old draft kept in history
        assert (await db.get(BlogProject, pid)).workflow_stage == "ready_for_review"


async def test_regenerate_outline_after_article_pauses_for_approval(engine, tmp_path, web):
    sm = session_factory()
    backend = ScriptedBackend(responders())
    # auto-approved first run, then require approval for the regenerated outline
    async with httpx.AsyncClient() as http:
        pid, factory = await _done(sm, tmp_path, backend, http)
        async with sm() as db:
            from app.models import BlogTopic
            t = (await db.execute(select(BlogTopic).where(BlogTopic.project_id == pid))).scalar_one()
            t.auto_approve_outline = False
            await jobs.enqueue_rerun(db, await db.get(BlogProject, pid), "outline", feedback="add a section on security")
            await db.commit()
        assert await run_one(sm, factory, tmp_path) == "waiting_approval"
        assert any("add a section on security" in u for _, u in backend.prompts)
        async with sm() as db:
            assert (await db.get(BlogProject, pid)).workflow_stage == "awaiting_outline_approval"
            await jobs.enqueue(db, await db.get(BlogProject, pid), kind="resume", resume={"decision": "approve"})
            await db.commit()
        assert await run_one(sm, factory, tmp_path) == "succeeded"
    calls = [c for _, c in backend.calls]
    assert calls.count("SynthesisOut") == 1 and calls.count("VerificationOut") == 1 and calls.count("OutlineOut") == 2


async def test_rerun_requires_previous_run_and_no_active_job(engine):
    from app.core.errors import Conflict
    sm = session_factory()
    uid, pid = await seed(sm)
    async with sm() as db:
        with pytest.raises(Conflict, match="Run research first"):
            await jobs.enqueue_rerun(db, await db.get(BlogProject, pid), "reanalyze")
        await jobs.enqueue(db, await db.get(BlogProject, pid))
        await db.commit()
        with pytest.raises(Conflict):
            await jobs.enqueue_rerun(db, await db.get(BlogProject, pid), "reanalyze")
    async with sm() as db:
        assert (await db.execute(select(func.count()).select_from(Job))).scalar_one() == 1
