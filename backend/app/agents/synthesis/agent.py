from __future__ import annotations

from app.agents.common import BASE_RULES, SourceView, render_sources, today_iso
from app.agents.schemas import FindingItem, SynthesisOut
from app.providers.llm import LLMClient


async def synthesize(llm: LLMClient, topic: str, questions: list[str], sources: list[SourceView],
                     audience: str) -> tuple[SynthesisOut, int]:
    system = BASE_RULES + f"""
ROLE: Research Synthesis agent. Today is {today_iso()}.
Combine the sources into structured findings. Each finding has a kind:
- fact: directly stated by a source in unambiguous terms (cite it)
- attributed_claim: a source's claim/opinion/marketing statement (state WHO says it)
- trend / analysis: your synthesis across sources (cite the sources it rests on)
- uncertain: weak or single-source-low-confidence information
- conflict: sources disagree (cite BOTH sides, describe the disagreement)
- gap: something the research questions need that the sources do not cover (no sources)
Rules: every fact/attributed_claim/trend/conflict MUST cite >=1 source_key that appears in the input.
Include `excerpt`: a SHORT VERBATIM snippet (<=200 chars) copied from the cited source so it can be checked.
Cover: major developments, common themes, important statistics, differing viewpoints, historical context,
actionable insights for: {audience}. Never merge two different statistics into one. Do not use outside knowledge."""
    user = (f"Topic: {topic}\nResearch questions:\n- " + "\n- ".join(questions) +
            f"\n\nSources:\n{render_sources(sources, 3500, focus={v.key: [topic, *questions] for v in sources})}")
    out = await llm.structured(SynthesisOut, system=system, user=user, agent="synthesis")
    valid = {s.key for s in sources}
    kept: list[FindingItem] = []
    dropped = 0
    for f in out.findings:
        f.source_keys = [k for k in f.source_keys if k in valid]
        if f.kind != "gap" and f.kind != "analysis" and not f.source_keys:
            dropped += 1  # unsupported conclusion: never stored
            continue
        kept.append(f)
    out.findings = kept
    return out, dropped
