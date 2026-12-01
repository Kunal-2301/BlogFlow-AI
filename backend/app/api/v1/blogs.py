from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.deps import DB, CurrentUser, OwnedProject
from app.schemas.blog import BlogCreate, BlogOut, BlogUpdate, Page
from app.services import blogs as svc

router = APIRouter(prefix="/blogs", tags=["blogs"])


@router.post("", response_model=BlogOut, status_code=201)
async def create(body: BlogCreate, db: DB, user: CurrentUser):
    return await svc.create_blog(db, user.id, body)


@router.get("", response_model=Page)
async def list_(db: DB, user: CurrentUser, status: str | None = None, q: Annotated[str | None, Query(max_length=200)] = None,
                category: str | None = None, page: Annotated[int, Query(ge=1)] = 1,
                page_size: Annotated[int, Query(ge=1, le=100)] = 20, include_archived: bool = False):
    rows, total = await svc.list_blogs(db, user.id, status=status, q=q, category=category, page=page, page_size=page_size,
                                       include_archived=include_archived)
    return Page(items=[BlogOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.get("/{blog_id}", response_model=BlogOut)
async def get(project: OwnedProject, db: DB):
    return await svc.get_with_topic(db, project.id)


@router.put("/{blog_id}", response_model=BlogOut)
async def update(body: BlogUpdate, project: OwnedProject, db: DB):
    t = (await svc.get_with_topic(db, project.id)).topic
    data = body.model_dump(exclude_unset=True)
    for k in ("title", "category"):
        if k in data:
            setattr(project, k, data[k])
    for k in ("topic", "audience", "style", "instructions"):
        if data.get(k) is not None:
            setattr(t, k, data[k])
    await db.flush()
    return await svc.get_with_topic(db, project.id)


@router.delete("/{blog_id}", status_code=204)
async def delete(project: OwnedProject, db: DB):
    import shutil
    from pathlib import Path

    from app.core.config import get_settings
    pid = project.id
    await db.delete(project)  # DB cascades to research, article, versions, jobs, events
    await db.flush()
    shutil.rmtree(Path(get_settings().media_dir) / pid, ignore_errors=True)  # stored cover images
    return Response(status_code=204)


@router.post("/{blog_id}/duplicate", response_model=BlogOut, status_code=201)
async def duplicate(project: OwnedProject, db: DB):
    return await svc.duplicate_blog(db, project)


@router.post("/{blog_id}/archive", response_model=BlogOut)
async def archive(project: OwnedProject, db: DB):
    await svc.archive_blog(db, project)
    return await svc.get_with_topic(db, project.id)
