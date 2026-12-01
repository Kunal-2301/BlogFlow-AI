"""arXiv API: keyless, real research-paper search. Dates are the paper's actual published date."""
from __future__ import annotations

import feedparser
import httpx

from app.search.base import Freshness, SearchError, SearchKind, SearchResult, freshness_cutoff, parse_date


class ArxivSearch:
    name = "arxiv"
    URL = "https://export.arxiv.org/api/query"

    def __init__(self, client: httpx.AsyncClient | None = None):
        self._client = client

    async def search(self, query, *, kind: SearchKind = "papers", freshness: Freshness = "all", max_results=8,
                     include_domains=None, exclude_domains=None) -> list[SearchResult]:
        params = {"search_query": f"all:{query[:200]}", "start": 0, "max_results": min(max_results, 25),
                  "sortBy": "submittedDate", "sortOrder": "descending"}
        client = self._client or httpx.AsyncClient(timeout=30)
        try:
            r = await client.get(self.URL, params=params)
        except httpx.HTTPError as e:
            raise SearchError(f"arXiv network error: {type(e).__name__}") from e
        finally:
            if not self._client:
                await client.aclose()
        if r.status_code >= 400:
            raise SearchError(f"arXiv HTTP {r.status_code}")
        feed = feedparser.parse(r.text)
        cutoff = freshness_cutoff(freshness)
        out = []
        for i, e in enumerate(feed.entries):
            published = parse_date(e.get("published"))
            if cutoff and published and published < cutoff:
                continue
            out.append(SearchResult(url=e.link, title=" ".join(e.title.split()), snippet=" ".join(e.summary.split())[:600],
                                    provider=self.name, published_at=published, publisher="arXiv", rank=i + 1))
        return out
