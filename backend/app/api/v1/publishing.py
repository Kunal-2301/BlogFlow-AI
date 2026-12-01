from __future__ import annotations

import html
from datetime import UTC, datetime

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, CurrentUser, OwnedProject
from app.core.errors import NotFound
from app.models import BlogProject, PublishedPost, PublishingAccount, PublishingJob
from app.security.crypto import encrypt_secret
from app.services import publishing as svc
from app.services.validation import build_validation_report

router = APIRouter(tags=["publishing"])


class PublishIn(BaseModel):
    confirm: bool = Field(default=False, description="Must be true: publishing always needs an explicit user action")
    account_id: str | None = Field(default=None, description="Omit for native BlogFlow publishing")
    draft: bool = False
    republish: bool = False


class ScheduleIn(BaseModel):
    confirm: bool = False
    account_id: str | None = None
    publish_at: datetime


class UnpublishIn(BaseModel):
    account_id: str | None = None


def _post(p) -> dict:
    return {"id": p.id, "platform": p.platform, "state": p.state, "url": p.url, "external_id": p.external_id, "published_at": p.published_at}


@router.get("/blogs/{blog_id}/publish/readiness")
async def readiness(project: OwnedProject, db: DB):
    return await build_validation_report(db, project.id)


@router.post("/blogs/{blog_id}/publish")
async def publish(body: PublishIn, project: OwnedProject, db: DB, user: CurrentUser):
    return _post(await svc.publish_now(db, project, user, account_id=body.account_id, draft=body.draft, confirm=body.confirm, republish=body.republish))


@router.post("/blogs/{blog_id}/schedule")
async def schedule(body: ScheduleIn, project: OwnedProject, db: DB, user: CurrentUser):
    when = body.publish_at if body.publish_at.tzinfo else body.publish_at.replace(tzinfo=UTC)
    j = await svc.schedule(db, project, user, when=when, account_id=body.account_id, confirm=body.confirm)
    return {"job_id": j.id, "status": j.status, "scheduled_for": j.scheduled_for}


@router.delete("/blogs/{blog_id}/schedule", status_code=204)
async def cancel_schedule(project: OwnedProject, db: DB):
    await svc.cancel_schedule(db, project)


@router.post("/blogs/{blog_id}/unpublish")
async def unpublish(body: UnpublishIn, project: OwnedProject, db: DB, user: CurrentUser):
    return _post(await svc.unpublish(db, project, user, body.account_id))


@router.get("/blogs/{blog_id}/publications")
async def publications(project: OwnedProject, db: DB):
    rows = (await db.execute(select(PublishedPost).where(PublishedPost.project_id == project.id))).scalars().all()
    return {"items": [_post(p) for p in rows]}


@router.get("/publishing/jobs")
async def jobs(db: DB, user: CurrentUser, status: str | None = None, upcoming: bool = False, limit: int = Query(50, le=200)):
    q = select(PublishingJob, BlogProject.title).join(BlogProject, BlogProject.id == PublishingJob.project_id).where(PublishingJob.user_id == user.id)
    if status:
        q = q.where(PublishingJob.status == status)
    if upcoming:
        q = q.where(PublishingJob.status == "pending").order_by(PublishingJob.scheduled_for)
    else:
        q = q.order_by(PublishingJob.created_at.desc())
    rows = (await db.execute(q.limit(limit))).all()
    return {"items": [{"id": j.id, "blog_id": j.project_id, "title": t, "platform": j.platform, "mode": j.mode, "status": j.status,
                       "scheduled_for": j.scheduled_for, "attempts": j.attempts, "error": j.last_error} for j, t in rows]}


# ───────── publishing accounts ─────────
class AccountIn(BaseModel):
    platform: str = Field(pattern="^wordpress$")
    label: str = Field(min_length=1, max_length=120)
    base_url: str = Field(max_length=500)
    username: str = Field(max_length=200)
    app_password: str = Field(min_length=4, max_length=200)


def _acc(a: PublishingAccount) -> dict:
    return {"id": a.id, "platform": a.platform, "label": a.label, "base_url": a.base_url, "username": a.username, "has_secret": bool(a.encrypted_secret)}


@router.get("/publishing/accounts")
async def accounts(db: DB, user: CurrentUser):
    rows = (await db.execute(select(PublishingAccount).where(PublishingAccount.user_id == user.id))).scalars().all()
    return {"items": [_acc(a) for a in rows]}


@router.post("/publishing/accounts", status_code=201)
async def add_account(body: AccountIn, db: DB, user: CurrentUser):
    from app.core.errors import AppError
    from app.security.ssrf import UnsafeURL, validate_url
    try:
        await validate_url(body.base_url)
    except UnsafeURL as e:
        raise AppError(f"URL not allowed: {e}", code="unsafe_url", status_code=422) from e
    a = PublishingAccount(user_id=user.id, platform=body.platform, label=body.label, base_url=body.base_url.rstrip("/"),
                          username=body.username, encrypted_secret=encrypt_secret(body.app_password))
    db.add(a)
    await db.flush()
    return _acc(a)


@router.delete("/publishing/accounts/{account_id}", status_code=204)
async def del_account(account_id: str, db: DB, user: CurrentUser):
    a = await db.get(PublishingAccount, account_id)
    if not a or a.user_id != user.id:
        raise NotFound("Account not found")
    await db.delete(a)


# ───────── public native site ─────────
public = APIRouter(tags=["public"])


@public.get("/p/{slug}", response_class=HTMLResponse)
async def public_post(slug: str, db: DB):
    p = (await db.execute(select(PublishedPost).where(PublishedPost.slug == slug, PublishedPost.platform == "native",
                                                      PublishedPost.state == "published"))).scalars().first()
    if not p:
        raise NotFound("Post not found")
    m = p.snapshot_meta or {}
    return HTMLResponse(
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{html.escape(m.get("seo_title") or p.snapshot_title)}</title>'
        f'<meta name="description" content="{html.escape(m.get("description", ""))}">'
        f'<meta property="og:title" content="{html.escape(p.snapshot_title)}"><meta property="og:type" content="article">'
        '<style>body{font:18px/1.7 Georgia,serif;max-width:720px;margin:3rem auto;padding:0 1.2rem;color:#1a1a1a}'
        'img{max-width:100%;height:auto}h1,h2,h3{font-family:system-ui,sans-serif;line-height:1.25}a{color:#0b5fff}'
        'table{border-collapse:collapse}td,th{border:1px solid #ddd;padding:6px 10px}.references{font-size:.9em}</style></head>'
        f'<body><article><h1>{html.escape(p.snapshot_title)}</h1>{p.snapshot_html}</article></body></html>',
        headers={"Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'", "X-Content-Type-Options": "nosniff"})
