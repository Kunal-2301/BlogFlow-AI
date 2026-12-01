"""Permissioned MCP client. Agents may only discover and call tools they are explicitly granted; every call is
validated by the server schema, time-limited, rate-limited and logged."""
from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from fastmcp import Client, FastMCP

LogSink = Callable[[dict], Awaitable[None]]

DEFAULT_PERMISSIONS: dict[str, dict[str, set[str]]] = {
    "web_research": {"research": {"web_search", "search_news", "search_research_papers"}},
    "extraction": {"research": {"fetch_article", "extract_article_content", "retrieve_source_metadata"}},
    "source_quality": {"research": {"validate_source", "retrieve_source_metadata"}},
    "strategy": {"content": {"generate_blog_outline"}},
    "writer": {"content": {"generate_blog_section", "generate_blog_summary"}},
    "editorial": {"content": {"generate_content_report", "rewrite_blog_section"}},
    "seo": {"content": {"generate_seo_metadata"}},
    "publishing": {"content": {"export_blog"}},
}


class McpPermissionError(Exception):
    pass


class McpRateLimited(Exception):
    pass


@dataclass
class SecureMcpClient:
    servers: dict[str, FastMCP | str]  # in-process server object, or an http(s) URL / stdio script path
    permissions: dict[str, dict[str, set[str]]] = field(default_factory=lambda: {k: {s: set(t) for s, t in v.items()} for k, v in DEFAULT_PERMISSIONS.items()})
    timeout_s: float = 60.0
    rate_limit: int = 30  # calls per agent+tool per window
    window_s: float = 60.0
    sink: LogSink | None = None
    _calls: dict[tuple[str, str], deque] = field(default_factory=lambda: defaultdict(deque))

    def _allowed(self, agent: str, server: str, tool: str) -> bool:
        return tool in self.permissions.get(agent, {}).get(server, set())

    async def discover(self, agent: str) -> list[dict]:
        """List only the tools this agent may use (names + descriptions + input schemas)."""
        out = []
        for server, target in self.servers.items():
            allowed = self.permissions.get(agent, {}).get(server, set())
            if not allowed:
                continue
            async with Client(target) as c:
                for t in await c.list_tools():
                    if t.name in allowed:
                        out.append({"server": server, "name": t.name, "description": t.description, "input_schema": t.inputSchema})
        return out

    async def call(self, agent: str, server: str, tool: str, args: dict[str, Any]) -> Any:
        if server not in self.servers or not self._allowed(agent, server, tool):
            await self._log(agent, server, tool, "denied", 0, args, "permission denied")
            raise McpPermissionError(f"Agent '{agent}' is not permitted to call {server}.{tool}")
        q, now = self._calls[(agent, tool)], time.monotonic()
        while q and now - q[0] > self.window_s:
            q.popleft()
        if len(q) >= self.rate_limit:
            await self._log(agent, server, tool, "rate_limited", 0, args, "rate limit")
            raise McpRateLimited(f"Rate limit exceeded for {agent}.{tool}")
        q.append(now)
        t0 = time.monotonic()
        try:
            async with Client(self.servers[server]) as c:
                res = await asyncio.wait_for(c.call_tool(tool, args), timeout=self.timeout_s)
        except TimeoutError:
            await self._log(agent, server, tool, "timeout", int((time.monotonic() - t0) * 1000), args, "timeout")
            raise
        except Exception as e:
            await self._log(agent, server, tool, "error", int((time.monotonic() - t0) * 1000), args, f"{type(e).__name__}: {str(e)[:200]}")
            raise
        await self._log(agent, server, tool, "ok", int((time.monotonic() - t0) * 1000), args, None)
        return res.data if res.data is not None else res.structured_content

    async def _log(self, agent, server, tool, status, ms, args, err) -> None:
        if self.sink:
            summary = ", ".join(f"{k}={str(v)[:60]!r}" for k, v in args.items())
            await self.sink({"server": server, "tool": tool, "caller": agent, "status": status, "duration_ms": ms, "args_summary": summary[:500], "error": err})
