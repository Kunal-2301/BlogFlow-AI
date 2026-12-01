from __future__ import annotations

from app.core.config import get_settings
from app.search.base import SearchError, SearchProvider
from app.search.brave import BraveSearch
from app.search.tavily import TavilySearch


def build_search_provider(name: str | None = None, api_key: str | None = None) -> SearchProvider:
    s = get_settings()
    name = name or s.search_provider
    if name == "tavily":
        return TavilySearch(api_key or s.tavily_api_key)
    if name == "brave":
        return BraveSearch(api_key or s.brave_api_key)
    raise SearchError(f"Unsupported search provider: {name}")
