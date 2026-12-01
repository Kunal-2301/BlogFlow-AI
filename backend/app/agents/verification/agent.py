from __future__ import annotations

from dataclasses import dataclass

from app.agents.common import BASE_RULES, SourceView, render_sources, today_iso
from app.agents.guards import quote_in_text
from app.agents.schemas import ClaimCheck, FindingItem, VerificationOut
from app.providers.llm import LLMClient


@dataclass
class VerificationResult:
    claims: list[ClaimCheck]
    followups: list
    downgraded: int
    insufficient: bool


async def verify_findings(llm: LLMClient, findings: list[FindingItem], sources: list[SourceView], *,
                          min_supported_ratio: float = 0.5, min_supported: int = 4) -> VerificationResult:
    system = BASE_RULES + f"""
ROLE: Fact Verification agent. Today is {today_iso()}.
For EACH finding (by index) decide a status:
- verified: the cited source(s) state exactly this, and it is current
- partially_supported: supported only in part, or only with extra context/qualification
- conflicting: another source in the list contradicts it
- unverified: no provided source supports it
- rejected: a source contradicts it or the claim misrepresents the source
Check: does the source support the EXACT claim; is the date right; is any statistic represented accurately;
is it misleading without context; does another source disagree. For verified/partially_supported you MUST copy a
`evidence_quote`: verbatim text from a cited source. Choose resolution: use | qualify (hedge/attribute) | remove.
Never mark something verified from your own background knowledge. If evidence is thin for important topics,
propose `followup_queries` (specific web searches) to close the gap."""
    listing = "\n".join(f"{i}. [{f.kind}] {f.statement} (cites: {', '.join(f.source_keys) or 'none'})"
                        for i, f in enumerate(findings))
    # Each source is shown through the passages most relevant to the findings that cite it.
    focus: dict[str, list[str]] = {}
    for f in findings:
        for k in f.source_keys:
            focus.setdefault(k, []).append(f.statement)
    user = f"Findings to verify:\n{listing}\n\nSources:\n{render_sources(sources, 4000, focus=focus)}"
    out = await llm.structured(VerificationOut, system=system, user=user, agent="verification")

    texts = {s.key: s.text for s in sources}
    downgraded = 0
    for c in out.claims:
        if c.status in ("verified", "partially_supported"):
            # Deterministic guard: the quote must literally exist in a cited source's extracted text.
            ok = bool(c.evidence_quote) and any(quote_in_text(c.evidence_quote, texts.get(k, "")) for k in c.source_keys)
            if not ok:
                c.status, c.resolution, downgraded = "unverified", "remove", downgraded + 1
                c.notes = (c.notes + " | Downgraded: evidence quote not found in cited source text.").strip(" |")
        if c.status in ("unverified", "rejected") and c.resolution == "use":
            c.resolution = "remove"  # never convert an unverified statement into a confident assertion
    supported = sum(1 for c in out.claims if c.status in ("verified", "partially_supported"))
    total = max(1, len(out.claims))
    insufficient = supported < min_supported or supported / total < min_supported_ratio
    return VerificationResult(out.claims, out.followup_queries, downgraded, insufficient)
