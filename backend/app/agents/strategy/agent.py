from __future__ import annotations

from app.agents.common import BASE_RULES, today_iso
from app.agents.schemas import OutlineOut
from app.providers.llm import LLMClient


async def build_outline(llm: LLMClient, *, topic: str, audience: str, style: str, word_target: int, language: str,
                        instructions: str, claims_listing: str, feedback: str | None = None) -> OutlineOut:
    system = BASE_RULES + f"""
ROLE: Blog Strategy & Outline agent. Today is {today_iso()}.
Determine the reader's search intent and the most useful, engaging angle. Produce: a title, 3-5 alternative
titles, a detailed outline of H2/H3 sections whose headings are SPECIFIC (no generic headings like
"Introduction", "Overview", "Conclusion" as H2 — put those in the introduction/conclusion plans). Base every
section on the numbered findings provided (finding_indexes) and the source keys behind them. Mark sections
where a comparison table helps. Plan the introduction and conclusion. Size the outline for ~{word_target}
words (about one H2 per {max(150, word_target // 7)} words). Only use findings marked usable; never plan a section
around unsupported claims. Write headings in language: {language}."""
    user = (f"Topic: {topic}\nAudience: {audience}\nStyle: {style}\nInstructions: {instructions or 'none'}\n\n"
            f"Usable findings:\n{claims_listing}")
    if feedback:
        user += f"\n\nUser feedback on the previous outline:\n{feedback}"
    return await llm.structured(OutlineOut, system=system, user=user, agent="outline")
