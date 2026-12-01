"""Hashnode adapter, GraphQL API at https://gql.hashnode.com.

Auth: a Personal Access Token from hashnode.com/settings/developer, sent as the raw `Authorization` header.
The account stores the blog URL (e.g. https://kunal.hashnode.dev or a custom domain); its publication id is looked up
by host. Body is cited Markdown (`contentMarkdown`). Hashnode's public API has no image upload and wants a cover URL,
so the generated cover is not sent.

Public API limits that shape the behaviour:
* A live post cannot be moved back to draft. So "unpublish" uses `removePost`, which DELETES the post on Hashnode
  (`unpublish_deletes = True`: the service forgets the id and the next publish creates a fresh post).
* Drafts can be created but not updated via the API. Re-sending a draft is refused with an explanation instead of
  piling up duplicate drafts.
external_id is stored as `post:<id>` or `draft:<id>` so the two kinds are never confused.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

import httpx

from app.publishing.base import PostPayload, PublishError, PublishResult

GQL = "https://gql.hashnode.com"
MAX_TAGS, MAX_TITLE, MAX_SUBTITLE, MAX_META_TITLE, MAX_META_DESC = 5, 250, 150, 70, 160

Q_PUBLICATION = "query Pub($host: String!) { publication(host: $host) { id url } }"
Q_ME = "query { me { id username } }"
M_PUBLISH = "mutation P($input: PublishPostInput!) { publishPost(input: $input) { post { id slug url } } }"
M_UPDATE = "mutation U($input: UpdatePostInput!) { updatePost(input: $input) { post { id slug url } } }"
M_DRAFT = "mutation D($input: CreateDraftInput!) { createDraft(input: $input) { draft { id slug } } }"
M_REMOVE = "mutation R($input: RemovePostInput!) { removePost(input: $input) { post { id } } }"


def publication_host(blog_url: str) -> str:
    u = blog_url.strip()
    host = urlparse(u if "://" in u else "https://" + u).hostname or ""
    if not host or "." not in host:
        raise ValueError("Enter your Hashnode blog address, e.g. https://yourname.hashnode.dev")
    return host.lower()


def _clip(v: str | None, n: int) -> str:
    v = (v or "").strip()
    return v if len(v) <= n else v[: n - 1].rstrip() + "…"


def _tags(tags: list[str], category: str | None) -> list[dict]:
    out: list[dict] = []
    for t in ([category] if category else []) + tags:
        name = " ".join((t or "").split())[:40]
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        if slug and slug not in (x["slug"] for x in out):
            out.append({"slug": slug, "name": name})
    return out[:MAX_TAGS]


class HashnodePublisher:
    platform = "hashnode"
    unpublish_deletes = True

    def __init__(self, token: str, blog_url: str, client: httpx.AsyncClient | None = None):
        self._token = token.strip()
        self.host = publication_host(blog_url)
        self._client = client

    async def _gql(self, c: httpx.AsyncClient, query: str, variables: dict | None = None) -> dict:
        try:
            r = await c.post(GQL, json={"query": query, "variables": variables or {}}, follow_redirects=False,
                             headers={"Authorization": self._token, "Content-Type": "application/json", "User-Agent": "BlogFlowAI/1.0"})
        except httpx.HTTPError as e:
            raise PublishError(f"Network error talking to Hashnode: {type(e).__name__}", retryable=True) from e
        if r.status_code >= 500 or r.status_code == 429:
            raise PublishError(f"Hashnode server error {r.status_code}", retryable=True)
        try:
            d = r.json()
        except ValueError as e:
            raise PublishError(f"Hashnode returned {r.status_code}: {r.text[:200]}") from e
        errs = d.get("errors") or []
        if errs:
            codes = {(e.get("extensions") or {}).get("code") for e in errs}
            msg = "; ".join(str(e.get("message")) for e in errs)[:300]
            if codes & {"UNAUTHENTICATED", "FORBIDDEN"}:
                raise PublishError(f"Hashnode refused the request (check the access token and that you can post to {self.host}): {msg}")
            err = PublishError(f"Hashnode error: {msg}")
            err.not_found = "NOT_FOUND" in codes  # type: ignore[attr-defined]
            raise err
        if r.status_code >= 400:
            raise PublishError(f"Hashnode returned {r.status_code}")
        return d.get("data") or {}

    async def _publication_id(self, c: httpx.AsyncClient) -> str:
        pub = (await self._gql(c, Q_PUBLICATION, {"host": self.host})).get("publication")
        if not pub:
            raise PublishError(f"No Hashnode blog found at {self.host}")
        return pub["id"]

    def _input(self, post: PostPayload) -> dict:
        body = post.markdown.strip()
        if not body:
            raise PublishError("Article body is empty")
        return {"title": _clip(post.title, MAX_TITLE), "subtitle": _clip(post.excerpt, MAX_SUBTITLE) or None,
                "contentMarkdown": body, "slug": post.slug, "tags": _tags(post.tags, post.category),
                "metaTags": {"title": _clip(post.seo_title, MAX_META_TITLE) or None,
                             "description": _clip(post.meta_description, MAX_META_DESC) or None}}

    async def publish(self, post: PostPayload, *, as_draft: bool, existing_external_id: str | None) -> PublishResult:
        kind, _, ext = (existing_external_id or "").partition(":")
        if as_draft and kind == "post":
            raise PublishError("This post is already live on Hashnode, and Hashnode cannot turn a live post back into a "
                               "draft. Use Republish to update it.")
        if as_draft and kind == "draft":
            raise PublishError("A draft of this post is already in Hashnode, and Hashnode's API cannot update drafts. "
                               "Edit it in the Hashnode editor, or use Publish now to publish this version.")
        inp = self._input(post)
        c = self._client or httpx.AsyncClient(timeout=30)
        try:
            if kind == "post" and ext:
                try:
                    p = (await self._gql(c, M_UPDATE, {"input": {"id": ext, **inp}}))["updatePost"]["post"]
                    return PublishResult(f"post:{p['id']}", p.get("url"), "published")
                except PublishError as e:
                    if not getattr(e, "not_found", False):
                        raise  # otherwise deleted on Hashnode → publish it again below
            pid = await self._publication_id(c)
            if as_draft:
                dr = (await self._gql(c, M_DRAFT, {"input": {"publicationId": pid, **inp}}))["createDraft"]["draft"]
                return PublishResult(f"draft:{dr['id']}", None, "draft")
            p = (await self._gql(c, M_PUBLISH, {"input": {"publicationId": pid, **inp}}))["publishPost"]["post"]
            return PublishResult(f"post:{p['id']}", p.get("url"), "published")
        finally:
            if not self._client:
                await c.aclose()

    async def unpublish(self, external_id: str | None) -> None:
        kind, _, ext = (external_id or "").partition(":")
        if kind != "post" or not ext:
            return
        c = self._client or httpx.AsyncClient(timeout=30)
        try:
            try:
                await self._gql(c, M_REMOVE, {"input": {"id": ext}})
            except PublishError as e:
                if not getattr(e, "not_found", False):
                    raise
        finally:
            if not self._client:
                await c.aclose()

    async def test(self) -> None:
        c = self._client or httpx.AsyncClient(timeout=30)
        try:
            if not (await self._gql(c, Q_ME)).get("me"):
                raise PublishError("Hashnode did not accept the access token")
            await self._publication_id(c)
        finally:
            if not self._client:
                await c.aclose()
