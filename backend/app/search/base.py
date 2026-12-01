from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol
from urllib.parse import urlparse

Freshness = Literal["24h", "7d", "30d", "3m", "12m", "all"]
SearchKind = Literal["web", "news", "papers"]
FRESHNESS_DELTA = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30),
                   "3m": timedelta(days=92), "12m": timedelta(days=366)}


def freshness_cutoff(f: str) -> datetime | None:
    d = FRESHNESS_DELTA.get(f)
    return datetime.now(UTC) - d if d else None


class SearchError(Exception):
    pass


class SearchAuthError(SearchError):
    pass


@dataclass
class SearchResult:
    url: str
    title: str
    snippet: str
    provider: str
    published_at: datetime | None = None  # as reported by the provider; None => unknown
    publisher: str | None = None
    score: float | None = None
    rank: int = 0

    @property
    def domain(self) -> str:
        return (urlparse(self.url).hostname or "").lower().removeprefix("www.")


class SearchProvider(Protocol):
    name: str

    async def search(self, query: str, *, kind: SearchKind = "web", freshness: Freshness = "all",
                     max_results: int = 8, include_domains: list[str] | None = None,
                     exclude_domains: list[str] | None = None) -> list[SearchResult]: ...


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    from dateutil import parser  # transitive dep of other libs; tolerant of provider formats
    try:
        dt = parser.parse(value)
    except (ValueError, OverflowError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
