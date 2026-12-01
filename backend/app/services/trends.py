"""Trend Discovery. Evidence = real news-search results with retrieval dates. We never label something "trending"
because an LLM said so: we report coverage counts (items, distinct publishers) inside the window. Angle ideas are
LLM suggestions grounded in the retrieved headlines and are labelled as such."""
from __future__ import annotations

import re
from datetime import UTC, datetime

from pydantic import BaseModel

from app.agents.common import BASE_RULES
from app.providers.llm import LLMClient, LLMError
from app.search.base import SearchError, SearchProvider
from app.security.injection import wrap_untrusted

_STOP = set("the a an of in on for to and or with how what why is are new its it's at by from as this that into over about".split())


class Angle(BaseModel):
    topic: str
    angle: str
    why_relevant: str
    based_on_urls: list[str]


class AngleOut(BaseModel):
    ideas: list[Angle]


def _tokens(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", title.lower()) if w not in _STOP and len(w) > 2}


def cluster(items: list[dict], threshold: float = 0.45) -> list[list[dict]]:
    """Greedy Jaccard clustering of headlines (cheap, deterministic, explainable)."""
    clusters: list[tuple[set[str], list[dict]]] = []
    for it in items:
        t = _tokens(it["title"])
        for ct, members in clusters:
            if t and ct and len(t & ct) / len(t | ct) >= threshold:
                members.append(it)
                ct |= t
                break
        else:
            clusters.append((set(t), [it]))
    return [m for _, m in clusters]


async def discover(topics: list[str], search: SearchProvider, *, freshness: str = "7d", per_topic: int = 8, llm: LLMClient | None = None) -> dict:
    retrieved = datetime.now(UTC)
    out_topics, errors = [], []
    for topic in topics:
        try:
            res = await search.search(topic, kind="news", freshness=freshness, max_results=per_topic)  # type: ignore[arg-type]
        except SearchError as e:
            errors.append({"topic": topic, "error": str(e)})
            continue
        seen, items = set(), []
        for r in res:
            if r.url in seen:
                continue
            seen.add(r.url)
            items.append({"title": r.title, "url": r.url, "domain": r.domain, "published_at": r.published_at.isoformat() if r.published_at else None,
                          "date_status": "reported" if r.published_at else "unknown", "snippet": r.snippet[:240]})
        clusters = cluster(items)
        out_topics.append({
            "topic": topic, "retrieved_at": retrieved.isoformat(), "window": freshness, "items": items,
            "coverage": {"items": len(items), "distinct_publishers": len({i["domain"] for i in items}), "clusters": len(clusters)},
            "clusters": [{"headline": c[0]["title"], "size": len(c), "publishers": sorted({i["domain"] for i in c}), "urls": [i["url"] for i in c]} for c in
                         sorted(clusters, key=len, reverse=True)[:5]],
            "note": "Coverage counts come from the search provider's news results; they indicate recent coverage, not a popularity ranking."})
    ideas: list[dict] = []
    if llm and out_topics:
        digest = "\n".join(f"- [{t['topic']}] {i['title']} ({i['domain']}, {i['published_at'] or 'date unknown'}) {i['url']}" for t in out_topics for i in t["items"][:6])
        system = BASE_RULES + "\nROLE: Content strategist. Propose up to 5 blog angles grounded ONLY in the headlines below. Cite the urls each idea is based on. Do not claim anything is 'trending'."
        try:
            res = await llm.structured(AngleOut, system=system, user=wrap_untrusted("headlines", digest, 8000), agent="trend_angles")
            valid = {i["url"] for t in out_topics for i in t["items"]}
            ideas = [{**a.model_dump(), "based_on_urls": [u for u in a.based_on_urls if u in valid], "source": "ai_suggestion"} for a in res.ideas]
            ideas = [a for a in ideas if a["based_on_urls"]]  # drop ideas not tied to retrieved articles
        except LLMError:
            ideas = []
    return {"topics": out_topics, "suggested_angles": ideas, "errors": errors}
