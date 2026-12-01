from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, IdMixin, TimestampMixin


class User(Base, IdMixin, TimestampMixin):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(120), default="")
    role: Mapped[str] = mapped_column(String(16), default="user")  # user | admin
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sessions: Mapped[list[UserSession]] = relationship(back_populates="user", cascade="all, delete-orphan")


class UserSession(Base, IdMixin, TimestampMixin):
    """One row per refresh-token family member. Rotation marks the old row used; reuse revokes the family."""

    __tablename__ = "user_sessions"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    family_id: Mapped[str] = mapped_column(String(36), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    user: Mapped[User] = relationship(back_populates="sessions")


class ProviderConfiguration(Base, IdMixin, TimestampMixin):
    """Per-user provider settings. Secrets are Fernet-encrypted and never returned by the API."""

    __tablename__ = "provider_configurations"
    __table_args__ = (Index("uq_provider_user_kind_name", "user_id", "kind", "name", unique=True),)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # llm | search | image
    name: Mapped[str] = mapped_column(String(32))  # openai, gemini, ollama, tavily, brave...
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    encrypted_api_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)


class UserPreferences(Base, IdMixin, TimestampMixin):
    __tablename__ = "user_preferences"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    default_style: Mapped[str] = mapped_column(String(32), default="professional")
    default_depth: Mapped[str] = mapped_column(String(16), default="standard")
    default_length: Mapped[str] = mapped_column(String(16), default="standard")
    default_language: Mapped[str] = mapped_column(String(16), default="en")
    max_tokens_per_run: Mapped[int] = mapped_column(default=400_000)
    budget_limit_usd: Mapped[float | None] = mapped_column(nullable=True)
    warn_cost_usd: Mapped[float] = mapped_column(default=2.0)
    auto_approve_plan: Mapped[bool] = mapped_column(Boolean, default=False)
    agent_models: Mapped[dict] = mapped_column(JSON, default=dict)
    llm_fallback_models: Mapped[list] = mapped_column(JSON, default=list)
