"""DEV Community (dev.to) adapter, Forem API v1. Also works for other Forem instances via the base URL.

Auth: an API key from dev.to → Settings → Extensions → "DEV Community API Keys", sent as the `api-key` header.
Body is cited Markdown (`body_markdown`); the title travels as its own field. Forem rules: at most 4 tags, lowercase
alphanumeric only. The public API cannot upload images and `main_image` must be a public URL, so the generated cover is
not sent (DEV shows the post without a cover image). Unpublish sets `published: false`, so the article becomes a draft
again and nothing is deleted.
"""
from __future__ import annotations

import re

import httpx

from app.publishing.base import PostPayload, PublishError, PublishResult
from app.security.ssrf import UnsafeURL, validate_url

DEFAULT_BASE = "https://dev.to"
MAX_TAGS, MAX_TITLE, MAX_DESC = 4, 128, 300


def forem_tags(tags: list[str], category: str | None) -> list[str]:
    out: list[str] = []
    for t in ([category] if category else []) + tags:
        s = re.sub(r"[^a-z0-9]", "", (t or "").lower())[:30]
        if s and s not in out:
            out.append(s)
    return out[:MAX_TAGS]


def _clip(v: str | None, n: int) -> str:
    v = (v or "").strip()
    return v if len(v) <= n else v[: n - 1].rstrip() + "…"


class DevtoPublisher:
    platform = "devto"

    def __init__(self, api_key: str, base_url: str = DEFAULT_BASE, client: httpx.AsyncClient | None = None):
        self.base = (base_url or DEFAULT_BASE).rstrip("/")
        self._key = api_key.strip()
        self._client = client

    async def _req(self, c: httpx.AsyncClient, method: str, path: str, **kw) -> httpx.Response:
        try:
            await validate_url(self.base)
        except UnsafeURL as e:
            raise PublishError(f"Forem URL not allowed: {e}") from e
        headers = {"api-key": self._key, "Accept": "application/vnd.forem.api-v1+json", "User-Agent": "BlogFlowAI/1.0"}
        try:
            r = await c.request(method, f"{self.base}/api{path}", headers=headers, follow_redirects=False, **kw)
        except httpx.HTTPError as e:
            raise PublishError(f"Network error talking to DEV: {type(e).__name__}", retryable=True) from e
        if r.status_code in (401, 403):
            raise PublishError("DEV rejected the API key")
        if r.status_code >= 500 or r.status_code == 429:
            raise PublishError(f"DEV server error {r.status_code} (DEV rate-limits article creation; try again shortly)", retryable=True)
        if r.status_code >= 400 and r.status_code != 404:
            try:
                msg = r.json().get("error") or r.text[:200]
            except ValueError:
                msg = r.text[:200]
            raise PublishError(f"DEV error {r.status_code}: {str(msg)[:300]}")
        return r

    async def publish(self, post: PostPayload, *, as_draft: bool, existing_external_id: str | None) -> PublishResult:
        body = post.markdown.strip()
        if not body:
            raise PublishError("Article body is empty")
        article = {"title": _clip(post.title, MAX_TITLE), "body_markdown": body, "published": not as_draft,
                   "tags": forem_tags(post.tags, post.category),
                   "description": _clip(post.meta_description or post.excerpt, MAX_DESC) or None}
        c = self._client or httpx.AsyncClient(timeout=30)
        try:
            r = None
            if existing_external_id:
                r = await self._req(c, "PUT", f"/articles/{existing_external_id}", json={"article": article})
                if r.status_code == 404:
                    r = None  # deleted on DEV → create again
            if r is None:
                r = await self._req(c, "POST", "/articles", json={"article": article})
                if r.status_code == 404:
                    raise PublishError("Forem API not found at this URL")
            d = r.json()
            return PublishResult(str(d["id"]), d.get("url"), "draft" if as_draft else "published")
        finally:
            if not self._client:
                await c.aclose()

    async def unpublish(self, external_id: str | None) -> None:
        if not external_id:
            return
        c = self._client or httpx.AsyncClient(timeout=30)
        try:
            await self._req(c, "PUT", f"/articles/{external_id}", json={"article": {"published": False}})
        finally:
            if not self._client:
                await c.aclose()

    async def test(self) -> None:
        c = self._client or httpx.AsyncClient(timeout=30)
        try:
            r = await self._req(c, "GET", "/users/me")
            if r.status_code == 404:
                raise PublishError("Forem API not found at this URL")
        finally:
            if not self._client:
                await c.aclose()
