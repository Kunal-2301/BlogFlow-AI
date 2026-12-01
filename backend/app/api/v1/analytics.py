from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter
from sqlalchemy import case, func, select

from app.api.deps import DB, CurrentUser
from app.database.base import utcnow
from app.models import (
    AgentExecution,
    BlogProject,
    ExtractedArticle,
    GeneratedArticle,
    Job,
    PublishingJob,
    ResearchSource,
    UsageRecord,
)

router = APIRouter(prefix="/analytics", tags=["analytics"])


def _window(start: datetime | None, end: datetime | None):
    return start or (utcnow() - timedelta(days=30)), end or utcnow()


@router.get("/overview")
async def overview(db: DB, user: CurrentUser, project_id: str | None = None):
    pids = select(BlogProject.id).where(BlogProject.user_id == user.id)
    if project_id:
        pids = pids.where(BlogProject.id == project_id)
    status = dict((await db.execute(select(BlogProject.status, func.count()).where(BlogProject.user_id == user.id)
                                    .group_by(BlogProject.status))).all())
    dur = (await db.execute(select(Job.started_at, Job.finished_at).where(
        Job.user_id == user.id, Job.status == "succeeded", Job.finished_at.is_not(None), Job.started_at.is_not(None)))).all()
    secs = [(f - s).total_seconds() for s, f in dur if f and s]
    n_art = (await db.execute(select(func.count()).select_from(GeneratedArticle).where(GeneratedArticle.project_id.in_(pids)))).scalar_one()
    n_src = (await db.execute(select(func.count()).select_from(ResearchSource).where(
        ResearchSource.project_id.in_(pids), ResearchSource.excluded.is_(False)))).scalar_one()
    ext = dict((await db.execute(select(ExtractedArticle.status, func.count()).join(ResearchSource, ResearchSource.id == ExtractedArticle.source_id)
                                 .where(ResearchSource.project_id.in_(pids)).group_by(ExtractedArticle.status))).all())
    dates = (await db.execute(select(ResearchSource.published_at).where(ResearchSource.project_id.in_(pids)))).scalars().all()
    ages = [(utcnow() - (d if d.tzinfo else d.replace(tzinfo=utcnow().tzinfo))).days for d in dates if d]
    pj = dict((await db.execute(select(PublishingJob.status, func.count()).where(PublishingJob.user_id == user.id).group_by(PublishingJob.status))).all())
    done = pj.get("succeeded", 0) + pj.get("failed", 0)
    ag = dict((await db.execute(select(AgentExecution.status, func.count()).where(AgentExecution.project_id.in_(pids)).group_by(AgentExecution.status))).all())
    ag_total = sum(ag.values())
    tokens = (await db.execute(select(func.coalesce(func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens), 0),
                                      func.coalesce(func.sum(UsageRecord.estimated_cost_usd), 0.0)).where(
        UsageRecord.user_id == user.id, UsageRecord.kind == "llm", UsageRecord.project_id.in_(pids)))).one()
    return {
        "blogs": {"total": sum(status.values()), "by_status": status, "generated": n_art,
                  "published": status.get("published", 0), "drafts": status.get("draft", 0), "scheduled": status.get("scheduled", 0)},
        "avg_generation_seconds": round(sum(secs) / len(secs), 1) if secs else None, "runs_measured": len(secs),
        "avg_sources_per_article": round(n_src / n_art, 1) if n_art else None,
        "source_freshness": {"measured_sources": len(ages), "median_age_days": sorted(ages)[len(ages) // 2] if ages else None,
                             "unknown_date_sources": len(dates) - len(ages)},
        "extraction": ext,
        "publishing": {"jobs": pj, "success_rate": round(pj.get("succeeded", 0) / done, 3) if done else None},
        "agents": {"executions": ag_total, "failure_rate": round(ag.get("failed", 0) / ag_total, 3) if ag_total else None},
        "avg_tokens_per_article": round(int(tokens[0]) / n_art) if n_art else None,
        "avg_estimated_cost_per_article_usd": round(float(tokens[1]) / n_art, 4) if n_art else None,
        "cost_is_estimate": True,
    }


@router.get("/usage")
async def usage(db: DB, user: CurrentUser, start: datetime | None = None, end: datetime | None = None,
                project_id: str | None = None, provider: str | None = None, kind: str | None = None):
    s, e = _window(start, end)
    cond = [UsageRecord.user_id == user.id, UsageRecord.created_at >= s, UsageRecord.created_at <= e]
    for col, v in ((UsageRecord.project_id, project_id), (UsageRecord.provider, provider), (UsageRecord.kind, kind)):
        if v:
            cond.append(col == v)
    by = (await db.execute(select(UsageRecord.kind, UsageRecord.provider, UsageRecord.model, func.count(),
                                  func.coalesce(func.sum(UsageRecord.input_tokens), 0), func.coalesce(func.sum(UsageRecord.output_tokens), 0),
                                  func.coalesce(func.sum(UsageRecord.units), 0), func.coalesce(func.sum(UsageRecord.estimated_cost_usd), 0.0))
                            .where(*cond).group_by(UsageRecord.kind, UsageRecord.provider, UsageRecord.model))).all()
    day = func.date(UsageRecord.created_at)
    trend = (await db.execute(select(day, func.coalesce(func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens), 0),
                                     func.coalesce(func.sum(UsageRecord.estimated_cost_usd), 0.0)).where(*cond).group_by(day).order_by(day))).all()
    return {"range": {"start": s, "end": e},
            "by_provider": [{"kind": k, "provider": p, "model": m, "calls": c, "input_tokens": int(i), "output_tokens": int(o), "units": int(u), "estimated_cost_usd": round(float(cost), 6)}
                            for k, p, m, c, i, o, u, cost in by],
            "trend": [{"date": str(d), "tokens": int(t), "estimated_cost_usd": round(float(c), 6)} for d, t, c in trend]}


@router.get("/costs")
async def costs(db: DB, user: CurrentUser, start: datetime | None = None, end: datetime | None = None):
    s, e = _window(start, end)
    rows = (await db.execute(select(UsageRecord.project_id, BlogProject.title, func.coalesce(func.sum(UsageRecord.estimated_cost_usd), 0.0),
                                    func.coalesce(func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens), 0),
                                    func.sum(case((UsageRecord.cost_known.is_(False), 1), else_=0)))
                            .join(BlogProject, BlogProject.id == UsageRecord.project_id, isouter=True)
                            .where(UsageRecord.user_id == user.id, UsageRecord.created_at >= s, UsageRecord.created_at <= e)
                            .group_by(UsageRecord.project_id, BlogProject.title))).all()
    total = sum(float(r[2]) for r in rows)
    return {"range": {"start": s, "end": e}, "total_estimated_cost_usd": round(total, 4),
            "per_blog": [{"blog_id": p, "title": t, "estimated_cost_usd": round(float(c), 4), "tokens": int(tok), "records_with_unknown_pricing": int(u or 0)}
                         for p, t, c, tok, u in rows],
            "disclaimer": "Costs are estimates from token counts × a built-in price table; they are not billing values. "
                          "Records whose model has no known price are counted as $0 and flagged."}


@router.get("/evaluation/{blog_id}")
async def evaluation(blog_id: str, db: DB, user: CurrentUser):
    """Quality metrics for one blog: only metrics that were actually computed are returned."""
    from app.api.deps import owned_project
    from app.evaluation.service import evaluate_project
    await owned_project(blog_id, db, user)
    return await evaluate_project(db, blog_id)
