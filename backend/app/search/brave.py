from __future__ import annotations

import re

import httpx

from app.search.base import Freshness, SearchAuthError, SearchError, SearchKind, SearchResult, parse_date

_FRESH = {"24h": "pd", "7d": "pw", "30d": "pm", "3m": "py", "12m": "py"}


def _strip(s: str) -> str:
    return re.sub(r"<[^>]+>", "", s or "")


class BraveSearch:
    name = "brave"
    BASE = "https://api.search.brave.com/res/v1"

    def __init__(self, api_key: str | None, client: httpx.AsyncClient | None = None):
        self._key, self._client = api_key, client

    async def search(self, query, *, kind: SearchKind = "web", freshness: Freshness = "all", max_results=8,
                     include_domains=None, exclude_domains=None) -> list[SearchResult]:
        if not self._key:
            raise SearchAuthError("Brave API key not configured")
        q = query
        for d in include_domains or []:
            q += f" site:{d}"
        for d in exclude_domains or []:
            q += f" -site:{d}"
        params: dict = {"q": q[:400], "count": min(max_results, 20)}
        if freshness in _FRESH:
            params["freshness"] = _FRESH[freshness]
        endpoint = "news/search" if kind == "news" else "web/search"
        client = self._client or httpx.AsyncClient(timeout=30)
        try:
            r = await client.get(f"{self.BASE}/{endpoint}", params=params,
                                 headers={"X-Subscription-Token": self._key, "Accept": "application/json"})
        except httpx.HTTPError as e:
            raise SearchError(f"Brave network error: {type(e).__name__}") from e
        finally:
            if not self._client:
                await client.aclose()
        if r.status_code in (401, 403):
            raise SearchAuthError("Brave rejected the API key")
        if r.status_code >= 400:
            raise SearchError(f"Brave HTTP {r.status_code}")
        data = r.json()
        items = data.get("results", []) if kind == "news" else data.get("web", {}).get("results", [])
        out = []
        for i, it in enumerate(items):
            if not it.get("url"):
                continue
            out.append(SearchResult(
                url=it["url"], title=_strip(it.get("title", "")), snippet=_strip(it.get("description", "")),
                provider=self.name, published_at=parse_date(it.get("page_age") or it.get("age")),
                publisher=(it.get("meta_url") or {}).get("hostname") or (it.get("profile") or {}).get("name"),
                rank=i + 1))
        return out
