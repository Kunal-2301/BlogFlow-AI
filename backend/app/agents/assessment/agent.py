from __future__ import annotations

from datetime import UTC, datetime

from app.agents.common import BASE_RULES, SourceView, render_sources, today_iso
from app.agents.schemas import SourceAssessmentOut
from app.providers.llm import LLMClient

_PRIMARY_HINT = (".gov", ".edu", "arxiv.org")


def deterministic_freshness(published: datetime | None, window: str) -> str:
    if published is None:
        return "unknown"
    age_days = (datetime.now(UTC) - published).days
    return "fresh" if age_days <= 90 else "recent" if age_days <= 365 else "dated"


async def assess_sources(llm: LLMClient, topic: str, sources: list[SourceView]) -> SourceAssessmentOut:
    system = BASE_RULES + f"""
ROLE: Source Quality & Relevance agent. Today is {today_iso()}.
For each source assign: confidence (high|medium|low|unusable), relevance to the topic, source_type
(primary = the originator: official announcement/docs/paper/dataset/company statement; secondary = reporting or
commentary; unknown), potential conflicts of interest (e.g. a vendor describing its own product's
performance, sponsored content, affiliate listicles) and a one-sentence rationale grounded in what you can
see. Prefer primary sources for product releases, specs and company statements. Mark 'unusable' when the
content is irrelevant, spam, machine-generated filler, or a near-duplicate of another listed source.
Sources with 'content unavailable' can only be judged on metadata: be conservative (not 'high').
A source score is not verification of its claims."""
    user = f"Topic: {topic}\n\nSources:\n{render_sources(sources, 1800)}"
    return await llm.structured(SourceAssessmentOut, system=system, user=user, agent="source_quality")
