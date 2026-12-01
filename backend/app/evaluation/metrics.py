"""Evaluation metrics. Every value is computed from stored data with a documented method; nothing is estimated by
an LLM here, and metrics that cannot be computed are simply omitted (never defaulted to a flattering number)."""
from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, datetime

from app.agents.guards import check_article, citations_in, norm

_SENT = re.compile(r"[.!?]+(?:\s|$)")
_WORD = re.compile(r"[A-Za-z']+")


def _syllables(w: str) -> int:
    w = w.lower()
    groups = re.findall(r"[aeiouy]+", w)
    n = len(groups) - (1 if w.endswith("e") and len(groups) > 1 else 0)
    return max(1, n)


def flesch_reading_ease(text: str) -> float | None:
    """206.835 - 1.015*(words/sentences) - 84.6*(syllables/words). English only."""
    clean = re.sub(r"[#>*`|\[\]]|\(\S+\)", " ", text)
    words = _WORD.findall(clean)
    sents = max(1, len(_SENT.findall(clean)))
    if len(words) < 30:
        return None
    syl = sum(_syllables(w) for w in words)
    return round(206.835 - 1.015 * (len(words) / sents) - 84.6 * (syl / len(words)), 1)


def repetition_ratio(text: str, n: int = 4) -> float | None:
    """Share of word 4-grams that occur more than once (0 = no repetition)."""
    w = norm(text).split()
    if len(w) < 60:
        return None
    grams = Counter(tuple(w[i:i + n]) for i in range(len(w) - n + 1))
    repeated = sum(c for c in grams.values() if c > 1)
    return round(repeated / sum(grams.values()), 4)


def structure_metrics(md: str) -> dict:
    heads = [(len(m.group(1)), m.group(2)) for m in re.finditer(r"^(#{1,6})\s+(.+)$", md, re.M)]
    levels = [h[0] for h in heads]
    return {"h2_count": levels.count(2), "h3_count": levels.count(3),
            "heading_levels_skip": any(b - a > 1 for a, b in zip(levels, levels[1:], strict=False)),
            "duplicate_headings": len(heads) - len({h[1].lower() for h in heads})}


def research_metrics(sources: list[dict], queries: list[dict]) -> dict:
    """sources: dicts with domain, published_at(datetime|None), date_status, usable(bool), confidence, extraction_status."""
    out: dict = {}
    if queries:
        done = [q for q in queries if q["status"] == "done"]
        out["search_success_rate"] = round(len(done) / len(queries), 3)
        out["search_relevance_yield"] = round(sum(1 for q in done if q["results"] > 0) / len(done), 3) if done else None
    if sources:
        doms = Counter(s["domain"] for s in sources)
        out["source_count"] = len(sources)
        out["unique_domains"] = len(doms)
        out["source_diversity"] = round(len(doms) / len(sources), 3)
        out["top_domain_share"] = round(max(doms.values()) / len(sources), 3)
        usable = [s for s in sources if s["usable"]]
        out["usable_source_rate"] = round(len(usable) / len(sources), 3)
        ext = Counter(s["extraction_status"] for s in sources)
        out["extraction_success_rate"] = round(ext.get("ok", 0) / len(sources), 3)
        now = datetime.now(UTC)
        ages = sorted((now - (s["published_at"] if s["published_at"].tzinfo else s["published_at"].replace(tzinfo=UTC))).days
                      for s in sources if s["published_at"])
        out["dated_source_rate"] = round(len(ages) / len(sources), 3)
        if ages:
            out["median_source_age_days"] = ages[len(ages) // 2]
        out["verified_date_rate"] = round(sum(1 for s in sources if s["date_status"] == "verified") / len(sources), 3)
        conf = Counter(s["confidence"] for s in sources if s["confidence"])
        out["high_confidence_share"] = round(conf.get("high", 0) / max(1, sum(conf.values())), 3) if conf else None
    return out


def factual_metrics(claims: list[dict], body: str, source_texts: dict[str, str]) -> dict:
    out: dict = {}
    if claims:
        c = Counter(x["status"] for x in claims)
        n = len(claims)
        out["claims_total"] = n
        out["claim_support_rate"] = round((c["verified"] + c["partially_supported"]) / n, 3)
        out["conflicting_claims"] = c["conflicting"]
        out["unverified_or_rejected"] = c["unverified"] + c["rejected"]
    if body:
        rep = check_article(body, source_texts)
        cited = citations_in(body)
        out["citations_total"] = len(cited)
        out["citation_validity_rate"] = round(sum(1 for k in cited if k in source_texts) / len(cited), 3) if cited else None
        out["unsupported_figures"] = len(rep.unsupported_numbers)
        out["unverifiable_quotes"] = len(rep.unverifiable_quotes)
        out["max_source_overlap"] = round(rep.max_overlap, 3)
        out["uncited_substantive_paragraphs"] = rep.uncited_paragraphs
    return out


def writing_metrics(body: str, word_target: int | None = None) -> dict:
    words = len(_WORD.findall(body))
    out = {"word_count": words, **structure_metrics(body)}
    fre = flesch_reading_ease(body)
    if fre is not None:
        out["flesch_reading_ease"] = fre
    rr = repetition_ratio(body)
    if rr is not None:
        out["repetition_ratio"] = rr
    if word_target:
        out["length_vs_target"] = round(words / word_target, 2)
    return out


def agent_metrics(executions: list[dict], usage: dict) -> dict:
    if not executions:
        return {}
    n = len(executions)
    ok = sum(1 for e in executions if e["status"] == "succeeded")
    per_agent = Counter(e["agent"] for e in executions)
    return {"executions": n, "task_completion_rate": round(ok / n, 3), "agent_failure_rate": round(sum(1 for e in executions if e["status"] == "failed") / n, 3),
            "retries": sum(c - 1 for c in per_agent.values()),
            **{k: v for k, v in usage.items() if v is not None}}


