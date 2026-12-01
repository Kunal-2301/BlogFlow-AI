"""Adapters that let the research agents use MCP tools through the permissioned client, behind the same
interfaces they already use (SearchProvider / extractor). The agents therefore *discover and call tools* under
explicit permissions, with timeouts, rate limits and logged executions."""
from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastmcp.exceptions import ToolError

from app.extraction.parsers import ParsedDocument
from app.extraction.pipeline import ExtractionOutcome
from app.mcp.client import SecureMcpClient
from app.search.base import SearchAuthError, SearchError, SearchResult, parse_date

_TOOL = {"web": "web_search", "news": "search_news", "papers": "search_research_papers"}


class McpSearchProvider:
    def __init__(self, client: SecureMcpClient, provider_name: str, agent: str = "web_research"):
        self._c, self.name, self._agent = client, provider_name, agent

    async def search(self, query, *, kind="web", freshness="all", max_results=8, include_domains=None, exclude_domains=None):
        args: dict = {"query": query, "freshness": freshness, "max_results": max_results}
        if exclude_domains and kind != "papers":
            args["exclude_domains"] = exclude_domains
        try:
            out = await self._c.call(self._agent, "research", _TOOL[kind], args)
        except ToolError as e:
            msg = str(e)
            if "AUTH:" in msg:
                raise SearchAuthError(msg.split("AUTH:", 1)[1].strip()) from e
            raise SearchError(msg.split("SEARCH:", 1)[-1].strip()[:200]) from e
        except TimeoutError as e:
            raise SearchError("search tool timed out") from e
        return [SearchResult(url=h.url, title=h.title, snippet=h.snippet, provider=h.provider, published_at=parse_date(h.published_at),
                             publisher=h.publisher, score=h.score, rank=h.rank) for h in out.results]


def mcp_extractor(client: SecureMcpClient, agent: str = "extraction") -> Callable[[str], Awaitable[ExtractionOutcome]]:
    async def extract(url: str) -> ExtractionOutcome:
        try:
            o = await client.call(agent, "research", "extract_article_content", {"url": url})
        except (ToolError, TimeoutError) as e:  # one bad page must not abort the stage
            return ExtractionOutcome("failed", f"Extraction tool error: {str(e)[:150]}")
        doc = None
        if o.status in ("ok", "unavailable"):
            doc = ParsedDocument(text=o.text, title=o.title, headings=list(o.headings), published_at=parse_date(o.published_at),
                                 updated_at=parse_date(o.updated_at), publisher=o.publisher, canonical_url=o.canonical_url,
                                 date_origin="structured_metadata" if o.published_at else "unknown", statistics=list(o.statistics))
        return ExtractionOutcome(o.status, o.detail, o.content_type, o.url, doc, o.text if o.status == "ok" else "", o.content_hash,
                                 list(o.injection_samples) or (["filtered"] * o.injection_flags))
    return extract
