from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, IdMixin, TimestampMixin


class BlogProject(Base, IdMixin, TimestampMixin):
    __tablename__ = "blog_projects"
    __table_args__ = (Index("ix_projects_user_status", "user_id", "status"),)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    # researching|writing|review_required|draft|approved|scheduled|published|archived|failed
    status: Mapped[str] = mapped_column(String(24), default="draft")
    workflow_stage: Mapped[str] = mapped_column(String(48), default="created")
    category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    topic: Mapped[BlogTopic] = relationship(back_populates="project", uselist=False, cascade="all, delete-orphan")


class BlogTopic(Base, IdMixin, TimestampMixin):
    """The user's request: every field here is consumed by the workflow."""

    __tablename__ = "blog_topics"
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), unique=True)
    topic: Mapped[str] = mapped_column(Text)
    audience: Mapped[str] = mapped_column(String(200), default="general readers")
    style: Mapped[str] = mapped_column(String(32), default="professional")
    depth: Mapped[str] = mapped_column(String(16), default="standard")  # quick|standard|deep
    freshness: Mapped[str] = mapped_column(String(16), default="30d")  # 24h|7d|30d|3m|12m|all
    length_target: Mapped[str] = mapped_column(String(16), default="standard")
    word_count_target: Mapped[int] = mapped_column(Integer, default=1250)
    language: Mapped[str] = mapped_column(String(16), default="en")
    instructions: Mapped[str] = mapped_column(Text, default="")
    preferred_domains: Mapped[list] = mapped_column(JSON, default=list)
    blocked_domains: Mapped[list] = mapped_column(JSON, default=list)
    auto_approve_plan: Mapped[bool] = mapped_column(Boolean, default=False)
    auto_approve_outline: Mapped[bool] = mapped_column(Boolean, default=False)
    project: Mapped[BlogProject] = relationship(back_populates="topic")


class ResearchPlan(Base, IdMixin, TimestampMixin):
    __tablename__ = "research_plans"
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    category: Mapped[str] = mapped_column(String(80), default="")
    objective: Mapped[str] = mapped_column(Text, default="")
    subtopics: Mapped[list] = mapped_column(JSON, default=list)
    research_questions: Mapped[list] = mapped_column(JSON, default=list)
    source_preferences: Mapped[list] = mapped_column(JSON, default=list)
    freshness_notes: Mapped[str] = mapped_column(Text, default="")
    expected_structure: Mapped[list] = mapped_column(JSON, default=list)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SearchQuery(Base, IdMixin, TimestampMixin):
    __tablename__ = "search_queries"
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[str | None] = mapped_column(ForeignKey("research_plans.id", ondelete="SET NULL"), nullable=True)
    query: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16), default="web")  # web|news|papers
    round: Mapped[int] = mapped_column(Integer, default=1)
    provider: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|done|failed
    result_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class ResearchTask(Base, IdMixin, TimestampMixin):
    __tablename__ = "research_tasks"
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)


class ResearchSource(Base, IdMixin, TimestampMixin):
    __tablename__ = "research_sources"
    __table_args__ = (Index("uq_source_project_url", "project_id", "url", unique=True),)
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(2048))
    canonical_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    domain: Mapped[str] = mapped_column(String(255), index=True)
    title: Mapped[str] = mapped_column(Text, default="")
    publisher: Mapped[str | None] = mapped_column(String(255), nullable=True)
    snippet: Mapped[str] = mapped_column(Text, default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at_source: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    date_status: Mapped[str] = mapped_column(String(16), default="unknown")  # verified|reported|unknown
    retrieved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    search_rank: Mapped[int] = mapped_column(Integer, default=0)
    search_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    found_by_query_id: Mapped[str | None] = mapped_column(ForeignKey("search_queries.id", ondelete="SET NULL"), nullable=True)
    excluded: Mapped[bool] = mapped_column(Boolean, default=False)
    duplicate_of_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    extraction: Mapped[ExtractedArticle] = relationship(back_populates="source", uselist=False, cascade="all, delete-orphan")
    assessment: Mapped[SourceAssessment] = relationship(back_populates="source", uselist=False, cascade="all, delete-orphan")


class ExtractedArticle(Base, IdMixin, TimestampMixin):
    __tablename__ = "extracted_articles"
    source_id: Mapped[str] = mapped_column(ForeignKey("research_sources.id", ondelete="CASCADE"), unique=True)
    status: Mapped[str] = mapped_column(String(24), default="pending")  # ok|unavailable|blocked_robots|failed|unsupported
    status_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    text: Mapped[str] = mapped_column(Text, default="")
    headings: Mapped[list] = mapped_column(JSON, default=list)
    key_facts: Mapped[list] = mapped_column(JSON, default=list)
    statistics: Mapped[list] = mapped_column(JSON, default=list)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    injection_flags: Mapped[list] = mapped_column(JSON, default=list)
    source: Mapped[ResearchSource] = relationship(back_populates="extraction")


class SourceAssessment(Base, IdMixin, TimestampMixin):
    __tablename__ = "source_assessments"
    source_id: Mapped[str] = mapped_column(ForeignKey("research_sources.id", ondelete="CASCADE"), unique=True)
    confidence: Mapped[str] = mapped_column(String(16), default="medium")  # high|medium|low|unusable
    relevance: Mapped[str] = mapped_column(String(16), default="medium")
    source_type: Mapped[str] = mapped_column(String(24), default="secondary")  # primary|secondary
    freshness: Mapped[str] = mapped_column(String(16), default="unknown")
    conflicts_of_interest: Mapped[str | None] = mapped_column(Text, nullable=True)
    rationale: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[ResearchSource] = relationship(back_populates="assessment")


class ResearchFinding(Base, IdMixin, TimestampMixin):
    __tablename__ = "research_findings"
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(24))  # fact|attributed_claim|analysis|uncertain|conflict|gap|trend
    statement: Mapped[str] = mapped_column(Text)
    theme: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_ids: Mapped[list] = mapped_column(JSON, default=list)
    supporting_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)


class VerifiedClaim(Base, IdMixin, TimestampMixin):
    __tablename__ = "verified_claims"
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    finding_id: Mapped[str | None] = mapped_column(ForeignKey("research_findings.id", ondelete="SET NULL"), nullable=True)
    claim: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24))  # verified|partially_supported|conflicting|unverified|rejected
    source_ids: Mapped[list] = mapped_column(JSON, default=list)
    contradicting_source_ids: Mapped[list] = mapped_column(JSON, default=list)
    evidence_quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    resolution: Mapped[str | None] = mapped_column(String(24), nullable=True)  # use|qualify|remove
