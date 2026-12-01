"""Generic "your own website" adapter: BlogFlow POSTs the post as signed JSON to an endpoint the user controls.

Works with any stack (Next.js/Express/Django/PHP route, a serverless function, Zapier/Make/n8n): the site only has to
accept one POST, verify the signature and save the post. See docs/publishing.md for the request contract and a receiver.

Request: JSON body `{"event", "sent_at", "external_id", "post": {...}}` with headers
  X-BlogFlow-Event      post.publish | post.draft | post.unpublish | ping
  X-BlogFlow-Timestamp  unix seconds
  X-BlogFlow-Signature  sha256=<hex HMAC-SHA256(secret, f"{timestamp}.{raw body}")>
Response: any 2xx. Optional JSON `{"id": "...", "url": "https://..."}` lets BlogFlow show the live link and send
updates/unpublish for the same post (the id comes back as `external_id`).

Safety: the endpoint is SSRF-checked before every call, redirects are not followed (a 3xx could point at an internal
host), and only https endpoints are accepted when the account is added.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

import httpx

from app.publishing.base import PostPayload, PublishError, PublishResult
from app.security.ssrf import UnsafeURL, validate_url

COVER_MAX_BYTES = 5 * 1024 * 1024
SIGNATURE_HEADER = "X-BlogFlow-Signature"


def new_signing_secret() -> str:
    return "bfwh_" + secrets.token_urlsafe(32)


def sign(secret: str, timestamp: str, body: bytes) -> str:
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"sha256={mac}"


class WebhookPublisher:
    platform = "webhook"

    def __init__(self, endpoint_url: str, signing_secret: str, client: httpx.AsyncClient | None = None):
        self.endpoint = endpoint_url
        self._secret = signing_secret
        self._client = client

    async def _send(self, event: str, payload: dict) -> dict:
        try:
            await validate_url(self.endpoint)
        except UnsafeURL as e:
            raise PublishError(f"Website endpoint not allowed: {e}") from e
        body = json.dumps({"event": event, "sent_at": int(time.time()), **payload}, separators=(",", ":")).encode()
        ts = str(int(time.time()))
        headers = {"Content-Type": "application/json", "User-Agent": "BlogFlowAI-Webhook/1.0",
                   "X-BlogFlow-Event": event, "X-BlogFlow-Timestamp": ts, SIGNATURE_HEADER: sign(self._secret, ts, body)}
        c = self._client or httpx.AsyncClient(timeout=30)
        try:
            r = await c.post(self.endpoint, content=body, headers=headers, follow_redirects=False)
        except httpx.HTTPError as e:
            raise PublishError(f"Network error talking to your website: {type(e).__name__}", retryable=True) from e
        finally:
            if not self._client:
                await c.aclose()
        if 300 <= r.status_code < 400:
            raise PublishError(f"Your website answered with a redirect ({r.status_code}). Use the final endpoint URL.")
        if r.status_code in (401, 403):
            raise PublishError("Your website rejected the request. Check that it uses the signing secret from BlogFlow.")
        if r.status_code >= 500 or r.status_code in (408, 429):
            raise PublishError(f"Your website returned {r.status_code}", retryable=True)
        if r.status_code >= 400:
            raise PublishError(f"Your website returned {r.status_code}: {r.text[:200]}")
        try:
            data = r.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _post(post: PostPayload) -> dict:
        cover = None
        if post.cover_image and len(post.cover_image) <= COVER_MAX_BYTES:
            cover = {"mime": post.cover_mime, "alt": post.cover_alt, "base64": base64.b64encode(post.cover_image).decode()}
        return {"title": post.title, "slug": post.slug, "html": post.html, "markdown": post.markdown, "excerpt": post.excerpt,
                "category": post.category, "tags": post.tags, "seo_title": post.seo_title,
                "meta_description": post.meta_description, "cover_image": cover}

    async def publish(self, post: PostPayload, *, as_draft: bool, existing_external_id: str | None) -> PublishResult:
        d = await self._send("post.draft" if as_draft else "post.publish",
                             {"external_id": existing_external_id, "post": self._post(post)})
        ext = d.get("id")
        url = d.get("url") if isinstance(d.get("url"), str) and d["url"].startswith(("https://", "http://")) else None
        return PublishResult(str(ext)[:100] if ext is not None else existing_external_id, url,
                             "draft" if as_draft else "published")

    async def unpublish(self, external_id: str | None) -> None:
        await self._send("post.unpublish", {"external_id": external_id, "post": None})

    async def test(self) -> None:
        await self._send("ping", {"external_id": None, "post": None})
