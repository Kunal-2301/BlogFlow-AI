"""Database access shared by graph nodes. Source keys (S1..Sn) are derived from creation order across ALL
project sources so they stay stable when sources are excluded/added."""
from __future__ import annotations

from datetime import UTC

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agents.common import SourceView
from app.models import ResearchSource

USABLE = ("high", "medium", "low")


def _iso(dt) -> str:
    if dt is None:
        return "unknown"
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).date().isoformat()


async def load_sources(db: AsyncSession, project_id: str) -> list[ResearchSource]:
    q = (select(ResearchSource).where(ResearchSource.project_id == project_id)
         .options(selectinload(ResearchSource.extraction), selectinload(ResearchSource.assessment))
         .order_by(ResearchSource.created_at, ResearchSource.id))
    return list((await db.execute(q)).scalars().all())


def key_maps(sources: list[ResearchSource]) -> tuple[dict[str, str], dict[str, str]]:
    key_to_id = {f"S{i + 1}": s.id for i, s in enumerate(sources)}
    return key_to_id, {v: k for k, v in key_to_id.items()}


def is_usable(s: ResearchSource) -> bool:
    return (not s.excluded and s.duplicate_of_id is None and s.extraction is not None and s.extraction.status == "ok"
            and s.assessment is not None and s.assessment.confidence in USABLE)


def to_view(key: str, s: ResearchSource, with_text: bool = True) -> SourceView:
    return SourceView(key=key, title=s.title or s.url, publisher=s.publisher or s.domain, url=s.url,
                      published=_iso(s.published_at), date_status=s.date_status,
                      text=(s.extraction.text if with_text and s.extraction else ""),
                      confidence=s.assessment.confidence if s.assessment else None,
                      source_type=s.assessment.source_type if s.assessment else None)
