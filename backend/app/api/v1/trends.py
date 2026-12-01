from __future__ import annotations

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, CurrentUser
from app.api.deps_llm import make_deps
from app.core.errors import AppError, Conflict, NotFound
from app.models import FollowedTopic
from app.search.base import SearchAuthError
from app.services import trends as svc

router = APIRouter(prefix="/trends", tags=["trends"])


class FollowIn(BaseModel):
    topic: str = Field(min_length=2, max_length=200)


class DiscoverIn(BaseModel):
    topics: list[str] | None = Field(default=None, max_length=10)
    freshness: str = Field(default="7d", pattern="^(24h|7d|30d)$")
    suggest_angles: bool = True


@router.get("/topics")
async def list_topics(db: DB, user: CurrentUser):
    rows = (await db.execute(select(FollowedTopic).where(FollowedTopic.user_id == user.id).order_by(FollowedTopic.created_at))).scalars().all()
    return {"items": [{"id": r.id, "topic": r.topic} for r in rows]}


@router.post("/topics", status_code=201)
async def follow(body: FollowIn, db: DB, user: CurrentUser):
    topic = " ".join(body.topic.split())
    if (await db.execute(select(FollowedTopic.id).where(FollowedTopic.user_id == user.id, FollowedTopic.topic == topic))).first():
        raise Conflict("Already following this topic", code="duplicate")
    f = FollowedTopic(user_id=user.id, topic=topic)
    db.add(f)
    await db.flush()
    return {"id": f.id, "topic": f.topic}


@router.delete("/topics/{topic_id}", status_code=204)
async def unfollow(topic_id: str, db: DB, user: CurrentUser):
    f = await db.get(FollowedTopic, topic_id)
    if not f or f.user_id != user.id:
        raise NotFound("Topic not found")
    await db.delete(f)
    return Response(status_code=204)


@router.post("/discover")
async def discover(body: DiscoverIn, db: DB, user: CurrentUser, request: Request):
    """Runs live news searches for the followed topics. Nothing is generated or published automatically."""
    topics = body.topics or [r.topic for r in (await db.execute(select(FollowedTopic).where(FollowedTopic.user_id == user.id))).scalars()]
    if not topics:
        raise AppError("Follow at least one topic first", code="no_topics", status_code=422)
    d = await make_deps(request, user.id, "")
    try:
        return await svc.discover(topics, d.search, freshness=body.freshness, llm=d.llm if body.suggest_angles else None)
    except SearchAuthError as e:
        raise Conflict(f"Search provider credentials are missing or invalid: {e}", code="search_auth") from e
