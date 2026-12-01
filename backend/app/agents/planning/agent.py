from __future__ import annotations

from dataclasses import dataclass

from app.agents.common import BASE_RULES, today_iso
from app.agents.schemas import PlannedQuery, ResearchPlanOut
from app.providers.llm import LLMClient

QUERY_LIMITS = {"quick": 5, "standard": 10, "deep": 20}
FRESHNESS_TEXT = {"24h": "the last 24 hours", "7d": "the last 7 days", "30d": "the last 30 days",
                  "3m": "the last 3 months", "12m": "the last 12 months", "all": "any period (evergreen/historical OK)"}


@dataclass
class TopicRequest:
    topic: str
    audience: str
    style: str
    depth: str
    freshness: str
    word_count_target: int
    language: str
    instructions: str
    preferred_domains: list[str]
    blocked_domains: list[str]


async def plan_research(llm: LLMClient, req: TopicRequest, feedback: str | None = None) -> ResearchPlanOut:
    limit = QUERY_LIMITS.get(req.depth, 10)
    system = BASE_RULES + f"""
ROLE: Topic Understanding & Research Planning agent. Do NOT write the article.
Produce a research plan: category, objective, research questions, subtopics, targeted search queries,
authoritative source types to prefer (official blogs/announcements, documentation, research papers,
government/institutional sites, reputable publications, industry reports), freshness notes, and an expected
article structure. Use at most {limit} search queries. Mix kinds: "web" for general/official pages, "news" for
recent developments, "papers" for academic research (only when relevant). Queries must be specific and
diverse (different angles, not paraphrases). Today's date is {today_iso()}; the user wants sources from
{FRESHNESS_TEXT[req.freshness]}."""
    user = (f"Topic: {req.topic}\nAudience: {req.audience}\nStyle: {req.style}\nDepth: {req.depth}\n"
            f"Target length: ~{req.word_count_target} words\nLanguage of the final article: {req.language}\n"
            f"Additional instructions: {req.instructions or 'none'}\n"
            f"Preferred domains: {', '.join(req.preferred_domains) or 'none'}")
    if feedback:
        user += f"\n\nThe user reviewed the previous plan and requested changes:\n{feedback}"
    plan = await llm.structured(ResearchPlanOut, system=system, user=user, agent="planner")
    seen: set[str] = set()
    uniq: list[PlannedQuery] = []
    for q in plan.search_queries:
        k = " ".join(q.query.lower().split())
        if k not in seen:
            seen.add(k)
            uniq.append(q)
    plan.search_queries = uniq[:limit]
    return plan
