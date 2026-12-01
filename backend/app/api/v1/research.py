from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, CurrentUser, OwnedProject, bearer
from app.core.errors import AppError, Conflict, Unauthorized
from app.database.session import session_factory
from app.graph.store import is_usable, key_maps, load_sources
from app.models import (
    HumanApproval,
    Job,
    ResearchFinding,
    ResearchPlan,
    SearchQuery,
    UserPreferences,
    VerifiedClaim,
    WorkflowEvent,
)
from app.security.tokens import decode_access_token
from app.services import blogs as blog_svc
from app.services import cost, jobs

router = APIRouter(prefix="/blogs/{blog_id}", tags=["research"])


class StartIn(BaseModel):
    confirm_cost: bool = False


class DecisionIn(BaseModel):
    decision: str = Field(pattern="^(approve|revise)$")
    feedback: str | None = Field(default=None, max_length=2000)


@router.post("/research/start", status_code=202)
async def start(body: StartIn, project: OwnedProject, db: DB, user: CurrentUser, request: Request):
    t = (await blog_svc.get_with_topic(db, project.id)).topic
    prefs = (await db.execute(select(UserPreferences).where(UserPreferences.user_id == user.id))).scalar_one_or_none()
    from app.core.config import get_settings
    s = get_settings()
    from app.models import ProviderConfiguration
    cfg = (await db.execute(select(ProviderConfiguration).where(ProviderConfiguration.user_id == user.id, ProviderConfiguration.kind == "llm")
                            .order_by(ProviderConfiguration.is_default.desc()))).scalars().first()
    est = cost.estimate_run_cost(cfg.name if cfg else s.llm_provider, (cfg.model if cfg and cfg.model else s.llm_model), t.depth, t.word_count_target)
    if prefs and prefs.budget_limit_usd is not None:
        spent = await cost.month_spend(db, user.id)
        if spent + est["estimated_cost_usd"] > prefs.budget_limit_usd:
            raise AppError(f"This run (est. ${est['estimated_cost_usd']}) would exceed your monthly budget limit of "
                           f"${prefs.budget_limit_usd} (spent so far: ${spent:.2f}).", code="budget_exceeded", status_code=402)
    if prefs and est["estimated_cost_usd"] > prefs.warn_cost_usd and not body.confirm_cost:
        raise Conflict(f"Estimated cost ${est['estimated_cost_usd']} exceeds your warning threshold of ${prefs.warn_cost_usd}. "
                       "Resend with confirm_cost=true to proceed.", code="cost_confirmation_required")
    job = await jobs.enqueue(db, project)
    return {"job_id": job.id, "status": job.status, "estimate": est}


@router.post("/research/retry", status_code=202)
async def retry(project: OwnedProject, db: DB):
    """Continues from the last checkpoint after a failure or cancellation."""
    job = await jobs.enqueue(db, project)
    return {"job_id": job.id, "status": job.status}


@router.post("/research/cancel")
async def cancel(project: OwnedProject, db: DB):
    job = await jobs.request_cancel(db, project)
    if not job:
        raise Conflict("No active workflow to cancel", code="nothing_to_cancel")
    return {"job_id": job.id, "status": job.status, "cancel_requested": True}


@router.post("/research/reanalyze", status_code=202)
async def reanalyze(project: OwnedProject, db: DB):
    """Re-run synthesis → verification → outline → writing with the CURRENT source selection (after excluding or
    re-including sources). Search and extraction are not repeated."""
    job = await jobs.enqueue_rerun(db, project, "reanalyze")
    return {"job_id": job.id, "status": job.status}


@router.post("/research/plan/decision", status_code=202)
async def plan_decision(body: DecisionIn, project: OwnedProject, db: DB, user: CurrentUser):
    db.add(HumanApproval(project_id=project.id, user_id=user.id, kind="plan",
                         decision="approved" if body.decision == "approve" else "changes_requested", feedback=body.feedback))
    job = await jobs.enqueue(db, project, kind="resume", resume={"decision": body.decision, "feedback": body.feedback})
    return {"job_id": job.id, "status": job.status}


@router.get("/research")
async def research_status(project: OwnedProject, db: DB):
    job = (await db.execute(select(Job).where(Job.project_id == project.id).order_by(Job.created_at.desc()))).scalars().first()
    plan = (await db.execute(select(ResearchPlan).where(ResearchPlan.project_id == project.id)
                             .order_by(ResearchPlan.version.desc()))).scalars().first()
    queries = (await db.execute(select(SearchQuery).where(SearchQuery.project_id == project.id).order_by(SearchQuery.created_at))).scalars().all()
    from sqlalchemy import func

    from app.graph.deps import Deps  # noqa: F401
    from app.models import UsageRecord
    row = (await db.execute(select(func.coalesce(func.sum(UsageRecord.input_tokens), 0), func.coalesce(func.sum(UsageRecord.output_tokens), 0),
                                   func.coalesce(func.sum(UsageRecord.estimated_cost_usd), 0.0)).where(
        UsageRecord.project_id == project.id, UsageRecord.kind == "llm"))).one()
    return {
        "status": project.status, "stage": project.workflow_stage,
        "job": {"id": job.id, "status": job.status, "attempts": job.attempts, "error": job.last_error,
                "started_at": job.started_at, "finished_at": job.finished_at} if job else None,
        "plan": {k: getattr(plan, k) for k in ("version", "category", "objective", "subtopics", "research_questions",
                                               "source_preferences", "freshness_notes", "expected_structure", "approved_at")} if plan else None,
        "queries": [{"query": q.query, "kind": q.kind, "round": q.round, "status": q.status, "results": q.result_count, "error": q.error} for q in queries],
        "usage": {"input_tokens": int(row[0]), "output_tokens": int(row[1]), "estimated_cost_usd": round(float(row[2]), 6), "cost_is_estimate": True},
    }


@router.get("/sources")
async def sources(project: OwnedProject, db: DB):
    srcs = await load_sources(db, project.id)
    _, id_to_key = key_maps(srcs)
    from app.models import ArticleCitation, BlogOutline, BlogSection, GeneratedArticle
    ga = (await db.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == project.id))).scalar_one_or_none()
    cited = {c.source_id: c.number for c in (await db.execute(select(ArticleCitation).where(
        ArticleCitation.article_id == ga.id))).scalars()} if ga else {}
    outline = (await db.execute(select(BlogOutline).where(BlogOutline.project_id == project.id, BlogOutline.is_current))).scalars().first()
    used_in: dict[str, list[str]] = {}
    if outline:
        for sec in (await db.execute(select(BlogSection).where(BlogSection.outline_id == outline.id))).scalars():
            for sid in sec.source_ids:
                used_in.setdefault(sid, []).append(sec.heading)
    claims = (await db.execute(select(VerifiedClaim).where(VerifiedClaim.project_id == project.id))).scalars().all()
    out = []
    for s in srcs:
        statuses = [c.status for c in claims if s.id in c.source_ids]
        out.append({
            "id": s.id, "key": id_to_key[s.id], "title": s.title, "url": s.url, "domain": s.domain, "publisher": s.publisher,
            "published_at": s.published_at, "date_status": s.date_status, "updated_at": s.updated_at_source,
            "retrieved_at": s.retrieved_at, "snippet": s.snippet, "excluded": s.excluded, "duplicate_of": s.duplicate_of_id,
            "extraction_status": s.extraction.status if s.extraction else "pending", "extraction_detail": s.extraction.status_detail if s.extraction else None,
            "prompt_injection_flags": len(s.extraction.injection_flags) if s.extraction else 0,
            "confidence": s.assessment.confidence if s.assessment else None, "relevance": s.assessment.relevance if s.assessment else None,
            "source_type": s.assessment.source_type if s.assessment else None, "rationale": s.assessment.rationale if s.assessment else None,
            "usable": is_usable(s), "verification": {k: statuses.count(k) for k in set(statuses)},
            "cited_as": cited.get(s.id), "used_in_sections": used_in.get(s.id, []),
            "key_statistics": (s.extraction.statistics[:5] if s.extraction else [])})
    return {"items": out, "total": len(out)}


class ExcludeIn(BaseModel):
    excluded: bool


@router.patch("/sources/{source_id}")
async def set_excluded(source_id: str, body: ExcludeIn, project: OwnedProject, db: DB):
    """Excluded sources are kept in history but ignored by later stages unless re-included."""
    from app.core.errors import NotFound
    from app.models import ResearchSource
    s = await db.get(ResearchSource, source_id)
    if not s or s.project_id != project.id:
        raise NotFound("Source not found")
    s.excluded = body.excluded
    await db.flush()
    return {"id": s.id, "excluded": s.excluded,
            "note": "Takes effect for stages that have not run yet; use retry/regenerate to apply it to existing findings."}


@router.get("/findings")
async def findings(project: OwnedProject, db: DB):
    srcs = await load_sources(db, project.id)
    _, id_to_key = key_maps(srcs)
    fs = (await db.execute(select(ResearchFinding).where(ResearchFinding.project_id == project.id).order_by(ResearchFinding.created_at))).scalars().all()
    cs = {c.finding_id: c for c in (await db.execute(select(VerifiedClaim).where(VerifiedClaim.project_id == project.id))).scalars()}
    return {"items": [{"id": f.id, "kind": f.kind, "statement": f.statement, "theme": f.theme,
                       "sources": [id_to_key[i] for i in f.source_ids if i in id_to_key],
                       "verification": {"status": cs[f.id].status, "resolution": cs[f.id].resolution, "notes": cs[f.id].notes,
                                        "evidence_quote": cs[f.id].evidence_quote} if f.id in cs else None} for f in fs]}


@router.get("/events")
async def events(blog_id: str, request: Request, db: DB, after: int = 0, creds=Depends(bearer)):
    """Server-Sent Events: replays persisted workflow events (resume with Last-Event-ID / ?after=) then tails live.
    Authenticated with the Authorization header (the web client uses fetch-streaming, so no token ever sits in a URL)."""
    if not creds:
        raise Unauthorized("Not authenticated")
    uid = decode_access_token(creds.credentials)["sub"]
    from app.models import BlogProject
    p = await db.get(BlogProject, blog_id)
    if not p or p.user_id != uid:
        from app.core.errors import NotFound
        raise NotFound("Blog not found")
    last = int(request.headers.get("last-event-id") or after or 0)

    async def disconnected() -> bool:
        return await request.is_disconnected()
    return StreamingResponse(stream_events(blog_id, last, disconnected), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


async def stream_events(project_id: str, last: int, is_disconnected, *, poll_s: float = 0.7, stop_when_idle: bool = False):
    """Yields SSE frames from the persisted event log. `stop_when_idle` exists for tests only."""
    import json
    sm = session_factory()
    idle = 0.0
    while True:
        if await is_disconnected():
            return
        async with sm() as s:
            rows = (await s.execute(select(WorkflowEvent).where(WorkflowEvent.project_id == project_id, WorkflowEvent.id > last)
                                    .order_by(WorkflowEvent.id).limit(100))).scalars().all()
        for e in rows:
            last = e.id
            payload = {"id": e.id, "type": e.type, "agent": e.agent, "message": e.message, "data": e.data, "at": e.created_at.isoformat()}
            yield f"id: {e.id}\nevent: {e.type}\ndata: {json.dumps(payload)}\n\n"
        if rows:
            idle = 0
        elif stop_when_idle:
            return
        else:
            idle += poll_s
            if idle >= 15:
                yield ": keep-alive\n\n"
                idle = 0
        await asyncio.sleep(poll_s)
