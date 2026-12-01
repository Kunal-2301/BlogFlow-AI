"""Ghost Admin API adapter (Ghost 5.x, self-hosted or Ghost(Pro)).

Auth: an Admin API key from Ghost Admin → Settings → Integrations → Add custom integration, formatted `<id>:<secret>`.
Each request carries a short-lived (5 min) HS256 JWT signed with the hex-decoded secret, audience `/admin/`.
Posts are sent as HTML (`?source=html`, Ghost converts it to its editor format). Updates send the current `updated_at`,
as Ghost requires for collision detection. The cover is uploaded through `/images/upload/` and set as `feature_image`.
Unpublish moves the post back to draft, so nothing is deleted on the site.
"""
from __future__ import annotations

import re
import time

import httpx
import jwt

from app.publishing.base import PostPayload, PublishError, PublishResult
from app.security.ssrf import UnsafeURL, validate_url

KEY_RE = re.compile(r"^[0-9a-f]{24}:[0-9a-f]{64}$")
MAX_TITLE, MAX_EXCERPT, MAX_META_TITLE, MAX_META_DESC, MAX_TAGS = 255, 300, 300, 500, 10
IMAGE_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif", "image/svg+xml": "svg"}


def check_admin_key(key: str) -> None:
    if not KEY_RE.match(key.strip()):
        raise ValueError("Ghost Admin API key must look like <24 hex chars>:<64 hex chars> "
                         "(Ghost Admin → Settings → Integrations → custom integration → Admin API key)")


def _clip(v: str | None, n: int) -> str:
    v = (v or "").strip()
    return v if len(v) <= n else v[: n - 1].rstrip() + "…"


class GhostPublisher:
    platform = "ghost"

    def __init__(self, site_url: str, admin_key: str, client: httpx.AsyncClient | None = None):
        self.base = site_url.rstrip("/")
        self._kid, self._secret = admin_key.strip().split(":", 1)
        self._client = client

    def _token(self) -> str:
        now = int(time.time())
        return jwt.encode({"iat": now, "exp": now + 300, "aud": "/admin/"}, bytes.fromhex(self._secret),
                          algorithm="HS256", headers={"kid": self._kid})

    async def _req(self, c: httpx.AsyncClient, method: str, path: str, **kw) -> httpx.Response:
        headers = {"Authorization": f"Ghost {self._token()}", "Accept-Version": "v5.0", **kw.pop("headers", {})}
        try:
            r = await c.request(method, f"{self.base}/ghost/api/admin{path}", headers=headers, follow_redirects=False, **kw)
        except httpx.HTTPError as e:
            raise PublishError(f"Network error talking to Ghost: {type(e).__name__}", retryable=True) from e
        if 300 <= r.status_code < 400:
            raise PublishError(f"Ghost redirected ({r.status_code}): use the site's final URL, e.g. https://www.example.com")
        if r.status_code in (401, 403):
            raise PublishError("Ghost rejected the Admin API key")
        if r.status_code >= 500 or r.status_code == 429:
            raise PublishError(f"Ghost server error {r.status_code}", retryable=True)
        if r.status_code >= 400 and r.status_code != 404:
            raise PublishError(f"Ghost error {r.status_code}: {self._detail(r)}")
        return r

    @staticmethod
    def _detail(r: httpx.Response) -> str:
        try:
            e = r.json()["errors"][0]
            return str(e.get("context") or e.get("message"))[:300]
        except (ValueError, KeyError, IndexError, TypeError):
            return r.text[:200]

    async def _check(self) -> None:
        try:
            await validate_url(self.base)
        except UnsafeURL as e:
            raise PublishError(f"Ghost URL not allowed: {e}") from e

    async def _upload_cover(self, c: httpx.AsyncClient, post: PostPayload) -> str | None:
        ext = IMAGE_EXT.get(post.cover_mime)
        if not post.cover_image or not ext:
            return None
        r = await self._req(c, "POST", "/images/upload/", data={"purpose": "image", "ref": f"blogflow-{post.slug}"},
                            files={"file": (f"{post.slug}.{ext}", post.cover_image, post.cover_mime)})
        if r.status_code == 404:
            raise PublishError("Ghost Admin API not found at this URL. Is it the Ghost site address?")
        return r.json()["images"][0]["url"]

    async def publish(self, post: PostPayload, *, as_draft: bool, existing_external_id: str | None) -> PublishResult:
        await self._check()
        c = self._client or httpx.AsyncClient(timeout=60)
        try:
            body: dict = {"title": _clip(post.title, MAX_TITLE), "html": post.html, "slug": post.slug,
                          "status": "draft" if as_draft else "published",
                          "custom_excerpt": _clip(post.excerpt or post.meta_description, MAX_EXCERPT) or None,
                          "meta_title": _clip(post.seo_title, MAX_META_TITLE) or None,
                          "meta_description": _clip(post.meta_description, MAX_META_DESC) or None,
                          "tags": [{"name": t} for t in ([post.category] if post.category else []) + post.tags][:MAX_TAGS]}
            cover = await self._upload_cover(c, post)
            if cover:
                body["feature_image"], body["feature_image_alt"] = cover, _clip(post.cover_alt, 191) or None
            current = None
            if existing_external_id:
                g = await self._req(c, "GET", f"/posts/{existing_external_id}/")
                current = g.json()["posts"][0] if g.status_code == 200 else None  # deleted in Ghost → create again
            if current:
                body["updated_at"] = current["updated_at"]
                r = await self._req(c, "PUT", f"/posts/{current['id']}/", params={"source": "html"}, json={"posts": [body]})
            else:
                r = await self._req(c, "POST", "/posts/", params={"source": "html"}, json={"posts": [body]})
            if r.status_code == 404:
                raise PublishError("Ghost Admin API not found at this URL. Is it the Ghost site address?")
            p = r.json()["posts"][0]
            return PublishResult(p["id"], p.get("url"), "draft" if p.get("status") == "draft" else "published")
        finally:
            if not self._client:
                await c.aclose()

    async def unpublish(self, external_id: str | None) -> None:
        if not external_id:
            return
        await self._check()
        c = self._client or httpx.AsyncClient(timeout=30)
        try:
            g = await self._req(c, "GET", f"/posts/{external_id}/")
            if g.status_code == 404:
                return  # already gone in Ghost
            cur = g.json()["posts"][0]
            await self._req(c, "PUT", f"/posts/{external_id}/", json={"posts": [{"status": "draft", "updated_at": cur["updated_at"]}]})
        finally:
            if not self._client:
                await c.aclose()

    async def test(self) -> None:
        await self._check()
        c = self._client or httpx.AsyncClient(timeout=30)
        try:
            r = await self._req(c, "GET", "/posts/", params={"limit": 1, "fields": "id"})
            if r.status_code == 404:
                raise PublishError("Ghost Admin API not found at this URL. Is it the Ghost site address?")
        finally:
            if not self._client:
                await c.aclose()
