"""Web Research agent: executes planned queries in parallel, applies freshness + domain policy, dedupes."""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from app.search.base import (
    Freshness,
    SearchAuthError,
    SearchError,
    SearchProvider,
    SearchResult,
    freshness_cutoff,
)

log = logging.getLogger(__name__)
# Pages that rarely contain citable article text (video, social, Q&A). Dropped before extraction.
LOW_VALUE_HOSTS = ("youtube.com", "youtu.be", "tiktok.com", "instagram.com", "facebook.com", "x.com", "twitter.com", "pinterest.com",
                   "quora.com", "vimeo.com", "threads.net")


def is_low_value(url: str) -> bool:
    p = urlparse(url)
    host = (p.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    if any(host == h or host.endswith("." + h) for h in LOW_VALUE_HOSTS):
        return True
    return bool(re.search(r"/(shorts|reel|reels|watch|status)/?", p.path)) or p.path.lower().endswith((".mp4", ".mp3", ".zip"))


_TRACKING = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "gclid", "fbclid", "ref"}


def canonicalise(url: str) -> str:
    p = urlparse(url)
    q = urlencode([(k, v) for k, v in parse_qsl(p.query) if k not in _TRACKING])
    host = (p.hostname or "").lower().removeprefix("www.")
    return urlunparse((p.scheme, host + (f":{p.port}" if p.port else ""), p.path.rstrip("/") or "/", "", q, ""))


@dataclass
class QueryOutcome:
    query: str
    kind: str
    status: str
    count: int = 0
    error: str | None = None


@dataclass
class ResearchOutcome:
    results: list[tuple[SearchResult, str]] = field(default_factory=list)  # (result, query text)
    queries: list[QueryOutcome] = field(default_factory=list)
    dropped_stale: int = 0
    dropped_low_value: int = 0

    @property
    def all_failed(self) -> bool:
        return bool(self.queries) and all(q.status == "failed" for q in self.queries)


async def run_web_research(
    queries: list[tuple[str, str]], *, web: SearchProvider, papers: SearchProvider | None, freshness: Freshness,
    preferred: list[str], blocked: list[str], max_sources: int, per_query: int = 8,
    exclude_urls: set[str] | None = None, on_query: Callable[[QueryOutcome], Awaitable[None]] | None = None,
    concurrency: int = 4,
) -> ResearchOutcome:
    sem = asyncio.Semaphore(concurrency)
    out = ResearchOutcome()
    cutoff = freshness_cutoff(freshness)
    blocked_set = {b.lower().removeprefix("www.") for b in blocked}

    async def one(q: str, kind: str):
        provider = papers if kind == "papers" and papers else web
        async with sem:
            try:
                res = await provider.search(q, kind=kind if provider is web else "papers", freshness=freshness,
                                            max_results=per_query, exclude_domains=blocked or None)
                oc = QueryOutcome(q, kind, "done", len(res))
            except SearchAuthError as e:
                res, oc = [], QueryOutcome(q, kind, "failed", 0, f"auth: {e}")
            except SearchError as e:
                res, oc = [], QueryOutcome(q, kind, "failed", 0, str(e))
        if on_query:
            await on_query(oc)
        return q, oc, res

    gathered = await asyncio.gather(*(one(q, k) for q, k in queries))
    seen = set(exclude_urls or ())
    pool: list[tuple[float, SearchResult, str]] = []
    for q, oc, res in gathered:
        out.queries.append(oc)
        for r in res:
            if r.domain in blocked_set or any(r.domain.endswith("." + b) for b in blocked_set):
                continue
            key = canonicalise(r.url)
            if key in seen:
                continue
            if is_low_value(r.url) and not any(r.domain == d or r.domain.endswith("." + d) for d in preferred):
                out.dropped_low_value += 1
                seen.add(key)
                continue
            # Freshness: drop only sources with a KNOWN date outside the window. Unknown dates are kept and labelled.
            if cutoff and r.published_at and r.published_at < cutoff:
                out.dropped_stale += 1
                continue
            seen.add(key)
            boost = 0.3 if any(r.domain == d or r.domain.endswith("." + d) for d in preferred) else 0.0
            base = r.score if r.score is not None else max(0.0, 1.0 - r.rank * 0.05)
            pool.append((base + boost, r, q))
    pool.sort(key=lambda t: t[0], reverse=True)
    # Cap results per domain so one publisher cannot dominate the evidence base.
    per_domain: dict[str, int] = {}
    cap = max(2, max_sources // 4)
    for _, r, q in pool:
        if len(out.results) >= max_sources:
            break
        if per_domain.get(r.domain, 0) >= cap:
            continue
        per_domain[r.domain] = per_domain.get(r.domain, 0) + 1
        out.results.append((r, q))
    return out
