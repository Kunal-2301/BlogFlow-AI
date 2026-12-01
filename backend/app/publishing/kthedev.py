"""kthedev.com adapter: writes posts into the portfolio's Supabase `blog_posts` table as DRAFTS ONLY.

The site's own admin dashboard (/admin → Blog) is where a draft is reviewed and published; this adapter never sets a
post live. It signs in as a dedicated admin user with the site's *publishable* key (never a secret/service-role key),
so every write goes through the site's RLS (`public.is_admin()`) and shows up in its version history and activity log.

Safety rules:
* Never overwrites a post that is no longer a draft on the site (published/scheduled/archived there): the update is
  filtered on `status=eq.draft`, so it is atomic, and an empty result means "refused".
* Never adopts a post BlogFlow did not create: new posts are plain INSERTs, so a taken slug fails instead of overwriting.
* Covers go to the public `media` bucket under `blog/blogflow-<uuid>.<ext>`; only covers with that prefix are ever
  deleted (when replaced), so images uploaded by hand in the admin are never touched.
"""
from __future__ import annotations

import base64
import json
import logging
import re
import uuid

import httpx

from app.publishing.base import PostPayload, PublishError, PublishResult
from app.security.ssrf import UnsafeURL, validate_url

log = logging.getLogger(__name__)

# Limits mirror database/schema.sql (blog_posts) and database/storage.sql (media bucket) on the site.
MAX_TITLE, MAX_EXCERPT, MAX_BODY, MAX_TAGS = 160, 400, 100_000, 10
MAX_SEO_TITLE, MAX_SEO_DESC, MAX_ALT, MAX_SLUG = 120, 320, 200, 120
MEDIA_MAX_BYTES = 5 * 1024 * 1024
MEDIA_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/avif": "avif", "image/gif": "gif"}
COVER_PREFIX = "blog/blogflow-"


def normalize_slug(value: str) -> str:
    """Match the site's `slug_text` domain: ^[a-z0-9]+(-[a-z0-9]+)*$, at most 120 chars."""
    s = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:MAX_SLUG].strip("-")
    return s or "post"


def _clip(value: str | None, n: int) -> str:
    v = (value or "").strip()
    return v if len(v) <= n else v[: n - 1].rstrip() + "…"


def _tags(tags: list[str]) -> list[str]:
    seen: list[str] = []
    for t in tags:
        t = " ".join((t or "").split())[:40]
        if t and t.lower() not in (x.lower() for x in seen):
            seen.append(t)
    return seen[:MAX_TAGS]


def check_publishable_key(key: str) -> None:
    """Refuse anything that is not a client-safe key. A secret/service-role key would bypass the site's RLS."""
    k = key.strip()
    if k.startswith("sb_secret_"):
        raise ValueError("That is a Supabase SECRET key. Use the publishable key (sb_publishable_…) instead.")
    if k.startswith("sb_publishable_"):
        return
    parts = k.split(".")
    if len(parts) == 3:  # legacy JWT-style anon key
        try:
            claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        except ValueError as e:
            raise ValueError("Unrecognised Supabase key") from e
        if claims.get("role") != "anon":
            raise ValueError("Only the anon/publishable key is allowed, never the service_role key.")
        return
    raise ValueError("Unrecognised Supabase key: expected sb_publishable_… (or the legacy anon key)")


class KthedevPublisher:
    platform = "kthedev"

    def __init__(self, supabase_url: str, email: str, password: str, publishable_key: str, site_url: str | None = None,
                 client: httpx.AsyncClient | None = None):
        self.base = supabase_url.rstrip("/")
        self.email, self._password, self._key = email, password, publishable_key
        self.site = (site_url or "").rstrip("/") or None
        self._client = client

    # ───────── HTTP helpers ─────────
    async def _req(self, c: httpx.AsyncClient, method: str, path: str, *, token: str | None = None, **kw) -> httpx.Response:
        headers = {"apikey": self._key, **kw.pop("headers", {})}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            r = await c.request(method, f"{self.base}{path}", headers=headers, **kw)
        except httpx.HTTPError as e:
            raise PublishError(f"Network error talking to kthedev.com (Supabase): {type(e).__name__}", retryable=True) from e
        if r.status_code >= 500 or r.status_code == 429:
            raise PublishError(f"Supabase server error {r.status_code}", retryable=True)
        return r

    @staticmethod
    def _detail(r: httpx.Response) -> str:
        try:
            d = r.json()
        except ValueError:
            return r.text[:200]
        if isinstance(d, dict):
            return str(d.get("message") or d.get("msg") or d.get("error_description") or d.get("error") or d)[:300]
        return str(d)[:300]

    async def _sign_in(self, c: httpx.AsyncClient) -> str:
        r = await self._req(c, "POST", "/auth/v1/token?grant_type=password", json={"email": self.email, "password": self._password})
        if r.status_code in (400, 401, 403):
            raise PublishError("kthedev.com rejected the login (check the BlogFlow publisher email and password)")
        if r.status_code >= 400:
            raise PublishError(f"kthedev.com sign-in failed ({r.status_code}): {self._detail(r)}")
        token = r.json().get("access_token")
        if not token:
            raise PublishError("kthedev.com sign-in returned no access token")
        return token

    async def _sign_out(self, c: httpx.AsyncClient, token: str) -> None:
        try:  # revoke the refresh token; best effort
            await self._req(c, "POST", "/auth/v1/logout", token=token)
        except PublishError:
            pass

    def _write_error(self, r: httpx.Response, slug: str) -> PublishError:
        d = self._detail(r)
        try:
            j = r.json()
        except ValueError:
            j = None
        code = j.get("code", "") if isinstance(j, dict) else ""
        if r.status_code == 409 or code == "23505":
            return PublishError(f'A post with the slug "{slug}" already exists on kthedev.com. Change the slug in SEO, '
                                "or edit the existing post in the site admin.")
        if r.status_code in (401, 403) or code == "42501":
            return PublishError("kthedev.com refused the write: the publisher account is not an admin "
                                "(add its user id to public.admin_users).")
        return PublishError(f"kthedev.com rejected the post ({r.status_code}): {d}")

    # ───────── cover ─────────
    async def _upload_cover(self, c: httpx.AsyncClient, token: str, post: PostPayload) -> str | None:
        if not post.cover_image:
            return None
        ext = MEDIA_EXT.get(post.cover_mime)
        if not ext or len(post.cover_image) > MEDIA_MAX_BYTES:
            log.warning("kthedev: cover skipped (type %s, %d bytes); the site will draw a generated cover",
                        post.cover_mime, len(post.cover_image))
            return None
        path = f"{COVER_PREFIX}{uuid.uuid4()}.{ext}"
        r = await self._req(c, "POST", f"/storage/v1/object/media/{path}", token=token, content=post.cover_image,
                            headers={"Content-Type": post.cover_mime, "cache-control": "31536000", "x-upsert": "false"})
        if r.status_code >= 400:
            raise PublishError(f"Cover upload to kthedev.com failed ({r.status_code}): {self._detail(r)}")
        return path

    async def _delete_cover(self, c: httpx.AsyncClient, token: str, path: str | None) -> None:
        if not path or not path.startswith(COVER_PREFIX):
            return  # only ever remove covers this adapter uploaded
        try:
            await self._req(c, "DELETE", f"/storage/v1/object/media/{path}", token=token)
        except PublishError:
            pass

    # ───────── adapter API ─────────
    def _row(self, post: PostPayload) -> dict:
        body = post.markdown.strip()
        if len(body) > MAX_BODY:
            raise PublishError(f"Article is too long for kthedev.com ({len(body)} > {MAX_BODY} characters)")
        if not body:
            raise PublishError("Article body is empty")
        return {
            "slug": normalize_slug(post.slug),
            "title": _clip(post.title, MAX_TITLE),
            "excerpt": _clip(post.excerpt or post.meta_description, MAX_EXCERPT),
            "body_md": body,
            "tags": _tags(post.tags),
            "seo_title": _clip(post.seo_title, MAX_SEO_TITLE) or None,
            "seo_description": _clip(post.meta_description, MAX_SEO_DESC) or None,
            "status": "draft",
        }

    def _admin_url(self) -> str | None:
        return f"{self.site}/admin/#/blog" if self.site else None

    async def publish(self, post: PostPayload, *, as_draft: bool, existing_external_id: str | None) -> PublishResult:
        if not as_draft:
            raise PublishError("kthedev.com accepts drafts only. Send it as a draft, then publish it from the site admin.")
        try:
            await validate_url(self.base)
        except UnsafeURL as e:
            raise PublishError(f"Supabase URL not allowed: {e}") from e
        row = self._row(post)
        c = self._client or httpx.AsyncClient(timeout=30)
        token = None
        try:
            token = await self._sign_in(c)
            current = None
            if existing_external_id:
                r = await self._req(c, "GET", "/rest/v1/blog_posts", token=token,
                                    params={"id": f"eq.{existing_external_id}", "select": "id,status,cover_image_path"})
                if r.status_code >= 400:
                    raise self._write_error(r, row["slug"])
                rows = r.json()
                current = rows[0] if rows else None  # deleted on the site → create it again
                if current and current["status"] != "draft":
                    raise PublishError(f'This post is "{current["status"]}" on kthedev.com, so BlogFlow will not overwrite it. '
                                       "Edit it in the site admin (or move it back to draft there first).")
            new_cover = await self._upload_cover(c, token, post)
            if new_cover:
                row["cover_image_path"], row["cover_alt"] = new_cover, _clip(post.cover_alt, MAX_ALT) or None
            try:
                if current:
                    r = await self._req(c, "PATCH", "/rest/v1/blog_posts", token=token,
                                        params={"id": f"eq.{current['id']}", "status": "eq.draft"},
                                        json=row, headers={"Prefer": "return=representation"})
                    if r.status_code < 400 and not r.json():
                        raise PublishError("The post stopped being a draft on kthedev.com while sending; nothing was changed.")
                else:
                    r = await self._req(c, "POST", "/rest/v1/blog_posts", token=token, json=row,
                                        headers={"Prefer": "return=representation"})
                if r.status_code >= 400:
                    raise self._write_error(r, row["slug"])
            except PublishError:
                await self._delete_cover(c, token, new_cover)  # don't leave an orphaned upload behind
                raise
            saved = r.json()[0]
            if new_cover and current:
                await self._delete_cover(c, token, current.get("cover_image_path"))
            return PublishResult(str(saved["id"]), self._admin_url(), "draft")
        finally:
            if token:
                await self._sign_out(c, token)
            if not self._client:
                await c.aclose()

    async def unpublish(self, external_id: str | None) -> None:
        # Drafts are never live, so there is nothing to take down; deleting a post is done in the site admin.
        return None
