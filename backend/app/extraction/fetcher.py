"""Polite fetcher: robots.txt, per-host rate limiting, SSRF-safe transport. Never bypasses paywalls."""
from __future__ import annotations

import asyncio
import time
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.core.config import get_settings
from app.security.ssrf import FetchError, FetchResult, Resolver, UnsafeURL, safe_get


class RobotsDisallowed(Exception):
    pass


class PoliteFetcher:
    def __init__(self, client: httpx.AsyncClient | None = None, resolver: Resolver | None = None):
        self._client, self._resolver = client, resolver
        self._robots: dict[str, RobotFileParser | None] = {}
        self._last: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._ua = get_settings().user_agent

    async def _allowed(self, url: str) -> bool:
        p = urlparse(url)
        origin = f"{p.scheme}://{p.netloc}"
        if origin not in self._robots:
            rp: RobotFileParser | None = RobotFileParser()
            try:
                res = await safe_get(f"{origin}/robots.txt", client=self._client, resolver=self._resolver,
                                     max_bytes=500_000, accept_types=("text/",))
                rp.parse(res.body.decode("utf-8", "replace").splitlines())  # type: ignore[union-attr]
            except (FetchError, UnsafeURL):
                rp = None  # robots.txt absent/unreachable: allowed by convention
            self._robots[origin] = rp
        rp = self._robots[origin]
        return True if rp is None else rp.can_fetch(self._ua, url)

    async def fetch(self, url: str) -> FetchResult:
        if not await self._allowed(url):
            raise RobotsDisallowed(url)
        host = urlparse(url).hostname or ""
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:  # serialise per host + enforce delay
            wait = get_settings().fetch_per_host_delay_s - (time.monotonic() - self._last.get(host, 0))
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                return await safe_get(url, client=self._client, resolver=self._resolver)
            finally:
                self._last[host] = time.monotonic()
