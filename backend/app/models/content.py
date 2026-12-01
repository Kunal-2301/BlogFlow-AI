from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, IdMixin, TimestampMixin


class BlogOutline(Base, IdMixin, TimestampMixin):
    __tablename__ = "blog_outlines"
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    alternative_titles: Mapped[list] = mapped_column(JSON, default=list)
    search_intent: Mapped[str] = mapped_column(Text, default="")
    angle: Mapped[str] = mapped_column(Text, default="")
    introduction_plan: Mapped[str] = mapped_column(Text, default="")
    conclusion_plan: Mapped[str] = mapped_column(Text, default="")
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sections: Mapped[list[BlogSection]] = relationship(
        back_populates="outline", cascade="all, delete-orphan", order_by="BlogSection.position")


class BlogSection(Base, IdMixin, TimestampMixin):
    __tablename__ = "blog_sections"
    outline_id: Mapped[str] = mapped_column(ForeignKey("blog_outlines.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    level: Mapped[int] = mapped_column(Integer, default=2)  # 2 = H2, 3 = H3
    heading: Mapped[str] = mapped_column(String(300))
    key_points: Mapped[list] = mapped_column(JSON, default=list)
    finding_ids: Mapped[list] = mapped_column(JSON, default=list)
    source_ids: Mapped[list] = mapped_column(JSON, default=list)
    wants_table: Mapped[bool] = mapped_column(Boolean, default=False)
    outline: Mapped[BlogOutline] = relationship(back_populates="sections")


class GeneratedArticle(Base, IdMixin, TimestampMixin):
    """Current working copy of the article. History lives in article_versions."""

    __tablename__ = "generated_articles"
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), unique=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    body_markdown: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    faq: Mapped[list] = mapped_column(JSON, default=list)
    social_description: Mapped[str] = mapped_column(Text, default="")
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    editorial_review: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    originality_report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    validation_report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    revision_cycles: Mapped[int] = mapped_column(Integer, default=0)


class ArticleVersion(Base, IdMixin, TimestampMixin):
    __tablename__ = "article_versions"
    __table_args__ = (Index("uq_article_version", "article_id", "version", unique=True),)
    article_id: Mapped[str] = mapped_column(ForeignKey("generated_articles.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300))
    body_markdown: Mapped[str] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(String(24))  # ai_draft|ai_revision|user_edit|ai_edit_accepted|restore
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)


class ArticleCitation(Base, IdMixin, TimestampMixin):
    __tablename__ = "article_citations"
    __table_args__ = (Index("uq_citation_article_n", "article_id", "number", unique=True),)
    article_id: Mapped[str] = mapped_column(ForeignKey("generated_articles.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    source_id: Mapped[str] = mapped_column(ForeignKey("research_sources.id", ondelete="CASCADE"))
    claim_id: Mapped[str | None] = mapped_column(ForeignKey("verified_claims.id", ondelete="SET NULL"), nullable=True)


class SeoMetadata(Base, IdMixin, TimestampMixin):
    __tablename__ = "seo_metadata"
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), unique=True)
    seo_title: Mapped[str] = mapped_column(String(200), default="")
    meta_description: Mapped[str] = mapped_column(String(400), default="")
    slug: Mapped[str] = mapped_column(String(200), default="")
    primary_keyword: Mapped[str] = mapped_column(String(200), default="")
    secondary_keywords: Mapped[list] = mapped_column(JSON, default=list)
    related_keywords: Mapped[list] = mapped_column(JSON, default=list)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    category: Mapped[str] = mapped_column(String(80), default="")
    internal_link_suggestions: Mapped[list] = mapped_column(JSON, default=list)
    external_link_suggestions: Mapped[list] = mapped_column(JSON, default=list)
    og_title: Mapped[str] = mapped_column(String(200), default="")
    og_description: Mapped[str] = mapped_column(String(400), default="")
    image_alt: Mapped[str] = mapped_column(String(300), default="")
    checklist: Mapped[list] = mapped_column(JSON, default=list)  # computed deterministic checks


class GeneratedImage(Base, IdMixin, TimestampMixin):
    __tablename__ = "generated_images"
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    origin: Mapped[str] = mapped_column(String(16))  # generated|uploaded
    prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    file_path: Mapped[str] = mapped_column(String(500))
    mime_type: Mapped[str] = mapped_column(String(64), default="image/png")
    alt_text: Mapped[str] = mapped_column(String(300), default="")
    is_selected: Mapped[bool] = mapped_column(Boolean, default=False)
