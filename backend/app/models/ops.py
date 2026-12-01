from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, IdMixin, TimestampMixin


class Job(Base, IdMixin, TimestampMixin):
    """Durable background job. One *active* workflow job per project (partial uniqueness enforced in service)."""

    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_claim", "status", "run_after"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(24), default="workflow")
    # queued|running|waiting_approval|succeeded|failed|cancelled
    status: Mapped[str] = mapped_column(String(24), default="queued")
    thread_id: Mapped[str] = mapped_column(String(64))
    resume_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    run_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    locked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class WorkflowEvent(Base):
    """Append-only event log: the source of truth for the live workspace (SSE tails this)."""

    __tablename__ = "workflow_events"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(40))
    agent: Mapped[str | None] = mapped_column(String(48), nullable=True)
    message: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AgentExecution(Base, IdMixin, TimestampMixin):
    __tablename__ = "agent_executions"
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    agent: Mapped[str] = mapped_column(String(48))
    status: Mapped[str] = mapped_column(String(16), default="running")  # running|succeeded|failed
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class WorkflowCheckpointRef(Base, IdMixin, TimestampMixin):
    """Index of LangGraph checkpoints (the state itself lives in the LangGraph checkpointer tables)."""

    __tablename__ = "workflow_checkpoints"
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    thread_id: Mapped[str] = mapped_column(String(64), index=True)
    node: Mapped[str] = mapped_column(String(48))
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)


class HumanApproval(Base, IdMixin, TimestampMixin):
    __tablename__ = "human_approvals"
    project_id: Mapped[str] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(24))  # plan|outline|publish
    decision: Mapped[str] = mapped_column(String(16))  # approved|rejected|changes_requested
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)


class ToolExecution(Base, IdMixin, TimestampMixin):
    __tablename__ = "tool_executions"
    project_id: Mapped[str | None] = mapped_column(ForeignKey("blog_projects.id", ondelete="CASCADE"), nullable=True, index=True)
    server: Mapped[str] = mapped_column(String(32))
    tool: Mapped[str] = mapped_column(String(64))
    caller: Mapped[str] = mapped_column(String(48))
    status: Mapped[str] = mapped_column(String(16))
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    args_summary: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class UsageRecord(Base, IdMixin, TimestampMixin):
    __tablename__ = "usage_records"
    __table_args__ = (Index("ix_usage_user_time", "user_id", "created_at"),)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    project_id: Mapped[str | None] = mapped_column(ForeignKey("blog_projects.id", ondelete="SET NULL"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(16))  # llm|search|image
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    agent: Mapped[str | None] = mapped_column(String(48), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    units: Mapped[int] = mapped_column(Integer, default=1)  # requests / images
    estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    cost_known: Mapped[bool] = mapped_column(default=True)  # False when pricing for the model is unknown


class AuditLog(Base, IdMixin):
    __tablename__ = "audit_logs"
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FollowedTopic(Base, IdMixin, TimestampMixin):
    __tablename__ = "followed_topics"
    __table_args__ = (Index("uq_followed_user_topic", "user_id", "topic", unique=True),)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    topic: Mapped[str] = mapped_column(String(200))
