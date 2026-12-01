"""Sliding-window rate limiter. In-process by default; shared across API replicas when BLOGFLOW_REDIS_URL is set.
Used on credential endpoints to slow brute force. Fails open if Redis is unavailable (availability over strictness)."""
from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import AppError

_local: dict[str, deque] = defaultdict(deque)
_redis = None


async def _hit_redis(key: str, limit: int, window: int) -> bool | None:
    global _redis
    url = get_settings().redis_url
    if not url:
        return None
    try:
        if _redis is None:
            import redis.asyncio as aioredis
            _redis = aioredis.from_url(url, socket_timeout=1)
        n = await _redis.incr(f"rl:{key}")
        if n == 1:
            await _redis.expire(f"rl:{key}", window)
        return n <= limit
    except Exception:  # noqa: BLE001
        return None


async def check_rate(key: str, limit: int, window_s: int = 60) -> None:
    ok = await _hit_redis(key, limit, window_s)
    if ok is None:
        q, now = _local[key], time.monotonic()
        while q and now - q[0] > window_s:
            q.popleft()
        q.append(now)
        ok = len(q) <= limit
    if not ok:
        raise AppError("Too many attempts. Please wait a minute and try again.", code="rate_limited", status_code=429)


def limiter(name: str, limit: int, window_s: int = 60):
    async def dep(request: Request) -> None:
        if get_settings().env == "test":
            return
        ip = request.client.host if request.client else "unknown"
        await check_rate(f"{name}:{ip}", limit, window_s)
    return dep
