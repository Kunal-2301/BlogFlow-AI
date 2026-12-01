from __future__ import annotations

from app.agents.common import BASE_RULES, today_iso
from app.agents.schemas import EditorialOut
from app.providers.llm import LLMClient


async def review_article(llm: LLMClient, *, title: str, body: str, evidence: str, audience: str, style: str,
                         word_target: int, word_count: int, integrity_notes: list[str]) -> EditorialOut:
    system = BASE_RULES + f"""
ROLE: Editorial & Quality Review agent. Today is {today_iso()}. You are a strict editor, not a cheerleader.
Evaluate: factual accuracy vs the evidence, citation accuracy (does each [S#] actually support its sentence),
unsupported claims, readability, grammar/spelling, structure, repetition, clarity, tone consistency with the
requested style, outdated information, generic content and filler, and missing context.
Return verdict 'needs_revision' if there is any blocker or major issue, else 'pass'. For each issue give
severity, category, a concrete suggestion and where it occurs. Do not praise to fill space. Do not invent
numeric scores. Deterministic integrity findings (already computed) are listed below; incorporate them."""
    user = (f"Audience: {audience}\nStyle: {style}\nTarget words: ~{word_target} (actual {word_count})\n"
            f"Deterministic integrity findings: {integrity_notes or 'none'}\n\nTITLE: {title}\n\nARTICLE:\n{body}\n\n"
            f"EVIDENCE:\n{evidence}")
    return await llm.structured(EditorialOut, system=system, user=user, agent="editorial")
