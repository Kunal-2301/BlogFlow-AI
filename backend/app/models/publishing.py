from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, IdMixin, TimestampMixin


class PublishingAccount(Base, IdMixin, TimestampMixin):
    __tablename__ = "publishing_accounts"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(24))  # native | wordpress | kthedev
    label: Mapped[str] = mapped_column(String(120))
    base_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    username: Mapped[str | None] = mapped_column(String(200), nullable=True)
    encrypted_secret: Mapped[str | None] = mapped_column(Text, nullable=True)


class PublishingJob(Base, IdMixin, TimestampMixin):
    __tablename__ = "publishing_jobs"
    __table_args__ = (Index("ix_pubjobs_due", "status", "scheduled_for"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[str | None] = mapped_column(ForeignKey("publishing_accounts.id", ondelete="SET NULL"), nullable=True)
    platform: Mapped[str] = mapped_column(String(24))
    mode: Mapped[str] = mapped_column(String(16))  # publish | draft
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|running|succeeded|failed|cancelled
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    locked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True)


class PublishedPost(Base, IdMixin, TimestampMixin):
    __tablename__ = "published_posts"
    __table_args__ = (Index("uq_post_project_account", "project_id", "account_key", unique=True),)
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    account_key: Mapped[str] = mapped_column(String(40))  # account id or "native"
    platform: Mapped[str] = mapped_column(String(24))
    external_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    slug: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    state: Mapped[str] = mapped_column(String(16), default="published")  # draft|published|unpublished
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    snapshot_title: Mapped[str] = mapped_column(String(300), default="")
    snapshot_html: Mapped[str] = mapped_column(Text, default="")  # native site serves this
    snapshot_meta: Mapped[dict] = mapped_column(JSON, default=dict)
