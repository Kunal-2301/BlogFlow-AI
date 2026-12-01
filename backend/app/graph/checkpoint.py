"""Persistent LangGraph checkpointer: SQLite file in dev/tests, Postgres in production."""
from __future__ import annotations

from contextlib import asynccontextmanager

from app.core.config import get_settings


@asynccontextmanager
async def open_checkpointer(target: str | None = None):
    target = target or get_settings().checkpoint_url
    if target.startswith(("postgresql://", "postgres://")):
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        async with AsyncPostgresSaver.from_conn_string(target) as saver:
            await saver.setup()
            yield saver
    else:
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
        async with AsyncSqliteSaver.from_conn_string(target) as saver:
            await saver.setup()
            yield saver
