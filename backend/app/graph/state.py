from __future__ import annotations

from typing import TypedDict


class BlogState(TypedDict, total=False):
    """Small, serialisable LangGraph state. Bulk data (sources, text, articles) lives in the database;
    the state carries ids, counters and routing decisions so checkpoints stay compact."""
    project_id: str
    user_id: str
    thread_id: str
    research_round: int
    plan_revisions: int
    outline_revisions: int
    revision_cycles: int
    plan_feedback: str | None
    outline_feedback: str | None
    insufficient_evidence: bool
    needs_revision: bool
    execution_status: str
    errors: list[str]
