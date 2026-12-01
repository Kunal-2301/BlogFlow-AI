from __future__ import annotations

from fastapi import Request

from app.database.session import session_factory
from app.graph.deps import Deps
from app.services.deps_factory import build_deps


async def make_deps(request: Request, user_id: str, project_id: str) -> Deps:
    factory = getattr(request.app.state, "deps_factory", None) or build_deps
    return await factory(session_factory(), user_id, project_id)
