from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Forbidden, NotFound, Unauthorized
from app.database.session import get_session
from app.models import BlogProject, User
from app.security.tokens import decode_access_token

bearer = HTTPBearer(auto_error=False)
DB = Annotated[AsyncSession, Depends(get_session)]


async def current_user(db: DB, creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> User:
    if not creds:
        raise Unauthorized("Not authenticated")
    payload = decode_access_token(creds.credentials)
    user = await db.get(User, payload["sub"])
    if not user or not user.is_active:
        raise Unauthorized("User not found or disabled")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def require_admin(user: CurrentUser) -> User:
    if user.role != "admin":
        raise Forbidden("Admin role required")
    return user


async def owned_project(blog_id: str, db: DB, user: CurrentUser) -> BlogProject:
    """Ownership enforced in the backend. Foreign IDs return 404 (no existence leak)."""
    project = await db.get(BlogProject, blog_id)
    if not project or project.user_id != user.id:
        raise NotFound("Blog not found")
    return project


OwnedProject = Annotated[BlogProject, Depends(owned_project)]
