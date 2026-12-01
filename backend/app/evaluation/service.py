from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.evaluation import metrics as m
from app.graph.store import is_usable, key_maps, load_sources
from app.models import (
    AgentExecution,
    BlogTopic,
    GeneratedArticle,
    Job,
    SearchQuery,
    SeoMetadata,
    UsageRecord,
    VerifiedClaim,
)


async def evaluate_project(db: AsyncSession, project_id: str) -> dict:
    srcs = await load_sources(db, project_id)
    _, id_to_key = key_maps(srcs)
    queries = (await db.execute(select(SearchQuery).where(SearchQuery.project_id == project_id))).scalars().all()
    claims = (await db.execute(select(VerifiedClaim).where(VerifiedClaim.project_id == project_id))).scalars().all()
    ga = (await db.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == project_id))).scalar_one_or_none()
    topic = (await db.execute(select(BlogTopic).where(BlogTopic.project_id == project_id))).scalar_one_or_none()
    seo = (await db.execute(select(SeoMetadata).where(SeoMetadata.project_id == project_id))).scalar_one_or_none()
    execs = (await db.execute(select(AgentExecution).where(AgentExecution.project_id == project_id))).scalars().all()
    u = (await db.execute(select(func.coalesce(func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens), 0),
                                 func.coalesce(func.sum(UsageRecord.estimated_cost_usd), 0.0)).where(
        UsageRecord.project_id == project_id, UsageRecord.kind == "llm"))).one()
    job = (await db.execute(select(Job).where(Job.project_id == project_id, Job.status == "succeeded").order_by(Job.finished_at.desc()))).scalars().first()
    dur = (job.finished_at - job.started_at).total_seconds() if job and job.finished_at and job.started_at else None
    texts = {id_to_key[s.id]: s.extraction.text for s in srcs if is_usable(s)}
    report = {
        "research": m.research_metrics([{"domain": s.domain, "published_at": s.published_at, "date_status": s.date_status, "usable": is_usable(s),
                                         "confidence": s.assessment.confidence if s.assessment else None,
                                         "extraction_status": s.extraction.status if s.extraction else "pending"} for s in srcs],
                                       [{"status": q.status, "results": q.result_count} for q in queries]),
        "factual": m.factual_metrics([{"status": c.status} for c in claims], ga.body_markdown if ga else "", texts),
        "writing": m.writing_metrics(ga.body_markdown, topic.word_count_target if topic else None) if ga else {},
        "seo": {"checks_passed": sum(1 for c in seo.checklist if c["passed"]), "checks_total": len(seo.checklist)} if seo and seo.checklist else {},
        "agents": m.agent_metrics([{"agent": e.agent, "status": e.status} for e in execs],
                                  {"total_tokens": int(u[0]), "estimated_cost_usd": round(float(u[1]), 4), "workflow_seconds": round(dur, 1) if dur else None}),
        "method": "Deterministic metrics computed from stored data. No LLM-judged scores are shown; run scripts/run_evaluation.py "
                  "--judge to compute optional Ragas/DeepEval metrics when those packages and an LLM key are available.",
    }
    return {k: v for k, v in report.items() if v}
