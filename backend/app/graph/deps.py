from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.base import utcnow
from app.extraction.fetcher import PoliteFetcher
from app.extraction.pipeline import ExtractionOutcome
from app.models import BlogProject, Job, UsageRecord, WorkflowEvent
from app.providers.image import ImageProvider
from app.providers.llm import LLMClient, Usage
from app.search.base import SearchProvider


class WorkflowCancelled(Exception):
    pass


class WorkflowError(Exception):
    """A fatal, user-presentable workflow failure (bad credentials, no usable evidence, ...)."""


@dataclass
class Deps:
    sm: async_sessionmaker[AsyncSession]
    llm: LLMClient
    search: SearchProvider
    papers: SearchProvider | None
    fetcher: PoliteFetcher
    image: ImageProvider | None
    media_dir: Path
    user_id: str
    max_research_rounds: int = 2
    max_revision_cycles: int = 2
    max_sources: dict | None = None
    extractor: Callable[[str], Awaitable[ExtractionOutcome]] | None = None  # MCP-backed in production; direct fetch if None

    async def emit(self, project_id: str, type_: str, message: str = "", *, agent: str | None = None,
                   data: dict | None = None) -> None:
        async with self.sm() as s:
            s.add(WorkflowEvent(project_id=project_id, type=type_, agent=agent, message=message,
                                data=data or {}, created_at=utcnow()))
            await s.commit()

    async def check_cancel(self, project_id: str) -> None:
        async with self.sm() as s:
            flag = (await s.execute(select(Job.cancel_requested).where(
                Job.project_id == project_id, Job.status.in_(("running", "queued"))))).scalars().first()
        if flag:
            raise WorkflowCancelled()

    def usage_sink(self, project_id: str):
        async def sink(u: Usage) -> None:
            async with self.sm() as s:
                s.add(UsageRecord(user_id=self.user_id, project_id=project_id, kind="llm", provider=u.provider,
                                  model=u.model, agent=u.agent, input_tokens=u.input_tokens,
                                  output_tokens=u.output_tokens, estimated_cost_usd=u.cost_usd,
                                  cost_known=u.cost_known))
                await s.commit()
            totals = await self.usage_totals(project_id)
            await self.emit(project_id, "usage", f"{u.agent or 'llm'}: {u.input_tokens}+{u.output_tokens} tokens",
                            agent=u.agent, data=totals)
        return sink

    async def usage_totals(self, project_id: str) -> dict:
        async with self.sm() as s:
            row = (await s.execute(select(
                func.coalesce(func.sum(UsageRecord.input_tokens), 0), func.coalesce(func.sum(UsageRecord.output_tokens), 0),
                func.coalesce(func.sum(UsageRecord.estimated_cost_usd), 0.0),
                func.count(),
            ).where(UsageRecord.project_id == project_id, UsageRecord.kind == "llm"))).one()
            unknown = (await s.execute(select(func.count()).where(
                UsageRecord.project_id == project_id, UsageRecord.kind == "llm",
                UsageRecord.cost_known.is_(False)))).scalar_one()
        return {"input_tokens": int(row[0]), "output_tokens": int(row[1]), "estimated_cost_usd": round(float(row[2]), 6),
                "calls": int(row[3]), "calls_with_unknown_pricing": int(unknown), "cost_is_estimate": True}

    async def record_usage(self, project_id: str, kind: str, provider: str, units: int = 1, agent: str | None = None):
        async with self.sm() as s:
            s.add(UsageRecord(user_id=self.user_id, project_id=project_id, kind=kind, provider=provider,
                              units=units, agent=agent, cost_known=False))
            await s.commit()

    async def set_stage(self, project_id: str, stage: str, status: str | None = None) -> None:
        async with self.sm() as s:
            vals: dict = {"workflow_stage": stage, "updated_at": utcnow()}
            if status:
                vals["status"] = status
            await s.execute(update(BlogProject).where(BlogProject.id == project_id).values(**vals))
            await s.commit()
