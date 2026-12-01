"""SSRF-safe URL validation and fetching.

Every URL — including every redirect hop — is validated: scheme, port, and *all* resolved IPs must be
public. Responses are streamed with a hard byte cap and content-type allow-list. We connect to the
validated IP-resolved host via the normal stack after validation; DNS-rebinding is mitigated by
re-validating each hop and pinning is documented as a residual risk in docs/security.md.
"""
from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import httpx

from app.core.config import get_settings

ALLOWED_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "application/pdf", "application/rss+xml",
                         "application/atom+xml", "application/xml", "text/xml", "text/plain")
ALLOWED_PORTS = {80, 443, None}
BLOCKED_HOSTS = {"localhost", "metadata.google.internal", "metadata"}


class UnsafeURL(Exception):
    pass


class FetchError(Exception):
    pass


Resolver = Callable[[str], Awaitable[list[str]]]


async def _default_resolver(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return list({i[4][0] for i in infos})


def ip_is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip.split("%")[0])
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return not (addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast
                or addr.is_reserved or addr.is_unspecified or str(addr) == "169.254.169.254")


async def validate_url(url: str, resolver: Resolver | None = None) -> str:
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        raise UnsafeURL(f"Scheme not allowed: {p.scheme!r}")
    if not p.hostname or p.username or p.password:
        raise UnsafeURL("Missing host or embedded credentials")
    if p.port not in ALLOWED_PORTS:
        raise UnsafeURL(f"Port not allowed: {p.port}")
    host = p.hostname.lower().rstrip(".")
    if get_settings().allow_private_fetch:
        return url
    if host in BLOCKED_HOSTS or host.endswith((".local", ".internal", ".localhost")):
        raise UnsafeURL(f"Host not allowed: {host}")
    try:
        ips = [str(ipaddress.ip_address(host))]
    except ValueError:
        # Legacy numeric IPv4 spellings (decimal 2130706433, hex 0x7f000001, octal 0177.0.0.1, short 127.1)
        # are accepted by inet_aton/resolvers but not by ipaddress. Normalise them, then apply the same policy.
        legacy = None
        if re.fullmatch(r"[0-9a-fx.]+", host):
            try:
                legacy = socket.inet_ntoa(socket.inet_aton(host))
            except OSError:
                legacy = None  # not a numeric IP (e.g. "decade.be"): treat as a normal hostname
        if legacy is not None:
            if not ip_is_public(legacy):
                raise UnsafeURL(f"Address not public: {legacy}") from None
            return url
        try:
            ips = await (resolver or _default_resolver)(host)
        except OSError as e:
            raise UnsafeURL(f"DNS resolution failed for {host}") from e
    if not ips:
        raise UnsafeURL("No addresses resolved")
    for ip in ips:
        if not ip_is_public(ip):
            raise UnsafeURL(f"Address not public: {ip}")
    return url


@dataclass
class FetchResult:
    url: str  # final URL after redirects
    status: int
    content_type: str
    body: bytes
    headers: dict[str, str]
    redirects: list[str]


async def safe_get(url: str, *, client: httpx.AsyncClient | None = None, resolver: Resolver | None = None,
                   max_bytes: int | None = None, timeout: float | None = None,
                   accept_types: tuple[str, ...] = ALLOWED_CONTENT_TYPES,
                   extra_headers: dict[str, str] | None = None) -> FetchResult:
    s = get_settings()
    max_bytes = max_bytes or s.fetch_max_bytes
    own = client is None
    client = client or httpx.AsyncClient(follow_redirects=False, timeout=timeout or s.fetch_timeout_s)
    headers = {"User-Agent": s.user_agent, "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.5"}
    headers.update(extra_headers or {})
    redirects: list[str] = []
    try:
        current = url
        for _ in range(s.fetch_max_redirects + 1):
            await validate_url(current, resolver)
            async with client.stream("GET", current, headers=headers, follow_redirects=False) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    loc = resp.headers.get("location")
                    if not loc:
                        raise FetchError("Redirect without Location")
                    current = urljoin(current, loc)
                    redirects.append(current)
                    continue
                ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                if resp.status_code >= 400:
                    raise FetchError(f"HTTP {resp.status_code}")
                if ctype and not any(ctype.startswith(t) for t in accept_types):
                    raise FetchError(f"Unsupported content type: {ctype}")
                declared = resp.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > max_bytes:
                    raise FetchError("Response too large")
                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise FetchError("Response too large")
                    chunks.append(chunk)
                return FetchResult(current, resp.status_code, ctype, b"".join(chunks),
                                   dict(resp.headers), redirects)
        raise FetchError("Too many redirects")
    except httpx.HTTPError as e:
        raise FetchError(f"Network error: {type(e).__name__}") from e
    finally:
        if own:
            await client.aclose()
