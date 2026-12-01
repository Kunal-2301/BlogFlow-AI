"""WordPress REST API adapter (Application Passwords / Basic auth). Maps categories & tags by name, uploads the
cover image, and sends the meta description as the excerpt (core WP has no SEO-meta field)."""
from __future__ import annotations

import httpx

from app.publishing.base import PostPayload, PublishError, PublishResult
from app.security.ssrf import UnsafeURL, validate_url


class WordPressPublisher:
    platform = "wordpress"

    def __init__(self, base_url: str, username: str, app_password: str, client: httpx.AsyncClient | None = None):
        self.base = base_url.rstrip("/")
        self._auth = (username, app_password)
        self._client = client

    async def _req(self, c: httpx.AsyncClient, method: str, path: str, **kw) -> httpx.Response:
        try:
            r = await c.request(method, f"{self.base}/wp-json/wp/v2{path}", auth=self._auth, **kw)
        except httpx.HTTPError as e:
            raise PublishError(f"Network error talking to WordPress: {type(e).__name__}", retryable=True) from e
        if r.status_code in (401, 403):
            raise PublishError("WordPress rejected the credentials (check username / application password)")
        if r.status_code >= 500 or r.status_code == 429:
            raise PublishError(f"WordPress server error {r.status_code}", retryable=True)
        if r.status_code >= 400:
            raise PublishError(f"WordPress error {r.status_code}: {r.text[:200]}")
        return r

    async def _term(self, c, kind: str, name: str) -> int:
        r = await self._req(c, "GET", f"/{kind}", params={"search": name, "per_page": 20})
        for t in r.json():
            if t["name"].lower() == name.lower():
                return t["id"]
        return (await self._req(c, "POST", f"/{kind}", json={"name": name})).json()["id"]

    async def publish(self, post: PostPayload, *, as_draft: bool, existing_external_id: str | None) -> PublishResult:
        try:
            await validate_url(self.base)
        except UnsafeURL as e:
            raise PublishError(f"WordPress URL not allowed: {e}") from e
        c = self._client or httpx.AsyncClient(timeout=30)
        try:
            body: dict = {"title": post.title, "content": post.html, "slug": post.slug, "excerpt": post.meta_description,
                          "status": "draft" if as_draft else "publish"}
            if post.category:
                body["categories"] = [await self._term(c, "categories", post.category)]
            if post.tags:
                body["tags"] = [await self._term(c, "tags", t) for t in post.tags[:10]]
            if post.cover_image:
                m = await self._req(c, "POST", "/media", content=post.cover_image, headers={
                    "Content-Disposition": f'attachment; filename="{post.slug}.png"', "Content-Type": post.cover_mime})
                mid = m.json()["id"]
                body["featured_media"] = mid
                await self._req(c, "POST", f"/media/{mid}", json={"alt_text": post.cover_alt})
            path = f"/posts/{existing_external_id}" if existing_external_id else "/posts"
            r = await self._req(c, "POST", path, json=body)
            d = r.json()
            return PublishResult(str(d["id"]), d.get("link"), "draft" if d.get("status") == "draft" else "published")
        finally:
            if not self._client:
                await c.aclose()

    async def test(self) -> None:
        """Checks the URL, the credentials and that the account can write posts."""
        try:
            await validate_url(self.base)
        except UnsafeURL as e:
            raise PublishError(f"WordPress URL not allowed: {e}") from e
        c = self._client or httpx.AsyncClient(timeout=30)
        try:
            me = (await self._req(c, "GET", "/users/me", params={"context": "edit"})).json()
            if not (me.get("capabilities") or {}).get("publish_posts", True):
                raise PublishError("This WordPress user cannot publish posts (needs the Author role or higher)")
        finally:
            if not self._client:
                await c.aclose()

    async def unpublish(self, external_id: str | None) -> None:
        if not external_id:
            return
        c = self._client or httpx.AsyncClient(timeout=30)
        try:
            await self._req(c, "POST", f"/posts/{external_id}", json={"status": "draft"})
        finally:
            if not self._client:
                await c.aclose()
