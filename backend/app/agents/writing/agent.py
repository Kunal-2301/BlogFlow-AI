from __future__ import annotations

from app.agents.common import BASE_RULES, STYLE_GUIDE, today_iso
from app.agents.schemas import ArticleOut, EditorialIssue
from app.providers.llm import LLMClient

WRITER_RULES = """Writing rules:
- Original synthesis in your own words. Never copy sentences or paragraphs from sources; never paraphrase a source
  sentence by sentence. Quote only when essential: max ~20 words, in quotation marks, exactly as in the source,
  immediately attributed and cited.
- Cite with [S1] markers right after the claim they support. Use ONLY keys from the evidence list.
- Claims marked QUALIFY must be hedged or attributed ("X says...", "reportedly"). Claims marked CONFLICT must be
  presented as a disagreement with both sides. Never state uncertain information as fact.
- Do NOT invent personal experiences, interviews, anecdotes, quotations, statistics, product features or dates.
- No generic AI openers ("In today's fast-paced world"), no filler, no repetition, minimal buzzwords. Use bullet
  lists sparingly. Use a Markdown table only where the outline asks for a comparison and the evidence supports it.
- Do not include an H1 (the title is separate). Use ## and ### matching the approved outline order and headings.
- Do not add a references list (it is generated from your citations). Length is a target, not a quota: no padding."""


async def write_article(llm: LLMClient, *, title: str, outline_text: str, evidence: str, audience: str, style: str,
                        word_target: int, language: str, instructions: str) -> ArticleOut:
    system = BASE_RULES + f"""
ROLE: Blog Writing agent. Today is {today_iso()}.
Audience: {audience}. Style: {style} — {STYLE_GUIDE.get(style, '')}
Write in language: {language}. Target ~{word_target} words (within +/-15%).
{WRITER_RULES}
Also produce: a 2-3 sentence summary, 3-5 FAQ items answerable from the evidence (cite with [S#] in answers),
and a social media description (<=240 chars, no hashtags spam)."""
    user = (f"Working title: {title}\nExtra instructions: {instructions or 'none'}\n\n"
            f"APPROVED OUTLINE (follow it):\n{outline_text}\n\nEVIDENCE (usable findings + source keys):\n{evidence}")
    return await llm.structured(ArticleOut, system=system, user=user, agent="writer")


async def revise_article(llm: LLMClient, *, article: ArticleOut, issues: list[EditorialIssue], evidence: str,
                         style: str, language: str, integrity_notes: list[str]) -> ArticleOut:
    system = BASE_RULES + f"""
ROLE: Blog Writing agent, revision pass. Fix ONLY the listed issues and keep everything else, including the
outline structure and all valid citations. Style: {style}. Language: {language}.
{WRITER_RULES}"""
    probs = "\n".join(f"- [{i.severity}/{i.category}] {i.description} -> {i.suggestion} (at: {i.location or 'n/a'})"
                      for i in issues) + "".join(f"\n- [integrity] {n}" for n in integrity_notes)
    user = (f"Current article (title: {article.title}):\n{article.body_markdown}\n\nIssues to fix:\n{probs}\n\n"
            f"EVIDENCE:\n{evidence}")
    revised = await llm.structured(ArticleOut, system=system, user=user, agent="writer_revision")
    revised.faq = revised.faq or article.faq
    revised.social_description = revised.social_description or article.social_description
    return revised
