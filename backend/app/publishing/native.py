"""Native BlogFlow publishing: the post snapshot is stored in `published_posts` and served by /p/{slug}."""
from __future__ import annotations

from app.publishing.base import PostPayload, PublishResult


class NativePublisher:
    platform = "native"

    def __init__(self, public_base_url: str = ""):
        self.base = public_base_url.rstrip("/")

    async def publish(self, post: PostPayload, *, as_draft: bool, existing_external_id: str | None) -> PublishResult:
        # Nothing remote to call: the service layer persists the snapshot. We only compute the URL.
        return PublishResult(existing_external_id, f"{self.base}/p/{post.slug}", "draft" if as_draft else "published")

    async def unpublish(self, external_id: str | None) -> None:
        return None
