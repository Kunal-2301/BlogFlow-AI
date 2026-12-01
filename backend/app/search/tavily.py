from __future__ import annotations

import httpx

from app.search.base import (
    Freshness,
    SearchAuthError,
    SearchError,
    SearchKind,
    SearchProvider,
    SearchResult,
    parse_date,
)

_TIME_RANGE = {"24h": "day", "7d": "week", "30d": "month", "3m": "year", "12m": "year"}
_DAYS = {"24h": 1, "7d": 7, "30d": 30, "3m": 92, "12m": 366}


class TavilySearch:
    name = "tavily"
    URL = "https://api.tavily.com/search"

    def __init__(self, api_key: str | None, client: httpx.AsyncClient | None = None):
        self._key, self._client = api_key, client

    async def search(self, query, *, kind: SearchKind = "web", freshness: Freshness = "all", max_results=8,
                     include_domains=None, exclude_domains=None) -> list[SearchResult]:
        if not self._key:
            raise SearchAuthError("Tavily API key not configured")
        body: dict = {"query": query[:400], "max_results": min(max_results, 20), "search_depth": "advanced",
                      "include_answer": False, "include_raw_content": False}
        if kind == "news":
            body["topic"] = "news"
            if freshness in _DAYS:
                body["days"] = _DAYS[freshness]
        elif freshness in _TIME_RANGE:
            body["time_range"] = _TIME_RANGE[freshness]
        if include_domains:
            body["include_domains"] = include_domains
        if exclude_domains:
            body["exclude_domains"] = exclude_domains
        client = self._client or httpx.AsyncClient(timeout=30)
        try:
            r = await client.post(self.URL, json=body, headers={"Authorization": f"Bearer {self._key}"})
        except httpx.HTTPError as e:
            raise SearchError(f"Tavily network error: {type(e).__name__}") from e
        finally:
            if not self._client:
                await client.aclose()
        if r.status_code in (401, 403):
            raise SearchAuthError("Tavily rejected the API key")
        if r.status_code >= 400:
            raise SearchError(f"Tavily HTTP {r.status_code}")
        out = []
        for i, item in enumerate(r.json().get("results", [])):
            if not item.get("url"):
                continue
            out.append(SearchResult(url=item["url"], title=item.get("title") or "", snippet=item.get("content") or "",
                                    provider=self.name, published_at=parse_date(item.get("published_date")),
                                    score=item.get("score"), rank=i + 1))
        return out


_: SearchProvider = TavilySearch(None)
