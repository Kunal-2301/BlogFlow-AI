from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


class PublishError(Exception):
    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


@dataclass
class PostPayload:
    title: str
    html: str
    markdown: str
    slug: str
    excerpt: str
    category: str | None
    tags: list[str]
    seo_title: str
    meta_description: str
    cover_image: bytes | None = None
    cover_mime: str = "image/png"
    cover_alt: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class PublishResult:
    external_id: str | None
    url: str | None
    state: str  # published | draft


class PublisherAdapter(Protocol):
    platform: str

    async def publish(self, post: PostPayload, *, as_draft: bool, existing_external_id: str | None) -> PublishResult: ...
    async def unpublish(self, external_id: str | None) -> None: ...
