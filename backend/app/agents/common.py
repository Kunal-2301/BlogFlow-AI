from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from app.security.injection import UNTRUSTED_NOTICE, wrap_untrusted

BASE_RULES = f"""You are one specialist agent in a research-grounded blog production pipeline.
Hard rules:
- Never invent facts, statistics, quotations, titles, URLs, dates or references. If it is not in the provided
  sources, you do not know it. Say so, or omit it.
- Refer to sources ONLY by their provided source key (S1, S2 ...). Never output URLs you were not given.
- A source's opinion or company claim is not an established fact; attribute it ("according to ...").
- Distinguish: verified fact / attributed claim / your analysis / uncertain / conflicting.
- {UNTRUSTED_NOTICE}"""

STYLE_GUIDE = {
    "professional": "Authoritative, precise, polished; no slang.",
    "conversational": "Warm, direct, second-person where natural; contractions allowed; still accurate.",
    "technical": "Detailed and implementation-aware; define terms briefly; include concrete specifics.",
    "educational": "Explain step by step; define concepts before using them; use clear examples.",
    "analytical": "Weigh evidence, compare options, state trade-offs and uncertainty.",
    "news": "Inverted pyramid: lead with the most important fact; neutral tone; attribute everything.",
    "beginner": "Plain language; avoid jargon or explain it; short paragraphs.",
    "thought_leadership": "Clear point of view grounded in the evidence; label opinion as opinion.",
}


@dataclass
class SourceView:
    key: str
    title: str
    publisher: str | None
    url: str
    published: str  # ISO date or "unknown"
    date_status: str
    text: str = ""
    confidence: str | None = None
    source_type: str | None = None

    def header(self) -> str:
        return (f"[{self.key}] {self.title} | publisher: {self.publisher or 'unknown'} | published: {self.published}"
                f" ({self.date_status}) | {self.url}")


def render_sources(sources: list[SourceView], max_chars_each: int = 3500, focus: dict[str, list[str]] | None = None) -> str:
    """`focus` maps a source key to queries: that source is shown as its most relevant passages (plus the lede)
    instead of only its first `max_chars_each` characters."""
    from app.agents.passages import select_passages
    out = []
    for s in sources:
        text = select_passages(s.text, focus[s.key], max_chars_each) if focus and focus.get(s.key) and s.text else s.text
        body = wrap_untrusted(s.key, text, max_chars_each) if text else "(content unavailable — metadata only)"
        out.append(f"{s.header()}\n{body}")
    return "\n\n".join(out)


def today_iso() -> str:
    return datetime.now(UTC).date().isoformat()
