from __future__ import annotations

import html
import json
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
    platform: str = Field(pattern="^(wordpress|kthedev|webhook|ghost|devto|hashnode)$")
    label: str = Field(min_length=1, max_length=120)
    base_url: str = Field(max_length=500, description="WordPress site URL, the Supabase project URL for kthedev, "
                                                      "or the receiving endpoint on your own website for webhook")
    username: str = Field(default="", max_length=200, description="WordPress username, or the publisher account email for kthedev")
    app_password: str = Field(default="", max_length=200, description="WordPress application password / kthedev password; "
                                                                      "webhook: optional signing secret (generated if empty)")
    publishable_key: str | None = Field(default=None, max_length=1000, description="kthedev only: Supabase publishable key")
    site_url: str | None = Field(default=None, max_length=500, description="kthedev only: public site, for the admin link")


def _acc(a: PublishingAccount, signing_secret: str | None = None) -> dict:
    d = {"id": a.id, "platform": a.platform, "label": a.label, "base_url": a.base_url, "username": a.username, "has_secret": bool(a.encrypted_secret)}
    if signing_secret:  # shown once, right after the website is connected
        d["signing_secret"] = signing_secret
    return d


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
    secret = body.app_password
    shown_secret = None
    if body.platform in ("wordpress", "kthedev") and (not body.username or len(body.app_password) < 4):
        raise AppError("Username and password are required for this platform", code="account_incomplete", status_code=422)
    if body.platform == "ghost":
        from app.publishing.ghost import check_admin_key
        try:
            check_admin_key(body.app_password)
        except ValueError as e:
            raise AppError(str(e), code="invalid_key", status_code=422) from e
        secret = body.app_password.strip()
    if body.platform in ("devto", "hashnode") and len(body.app_password.strip()) < 8:
        raise AppError("Paste the API key / access token for this platform", code="invalid_key", status_code=422)
    if body.platform == "hashnode":
        from app.publishing.hashnode import publication_host
        try:
            publication_host(body.base_url)
        except ValueError as e:
            raise AppError(str(e), code="invalid_url", status_code=422) from e
    if body.platform in ("devto", "hashnode"):
        secret = body.app_password.strip()
    if body.platform == "webhook":
        from app.publishing.webhook import new_signing_secret
        if not body.base_url.startswith("https://"):
            raise AppError("Your website endpoint must start with https://", code="unsafe_url", status_code=422)
        if body.app_password and len(body.app_password) < 16:
            raise AppError("A custom signing secret must be at least 16 characters", code="weak_secret", status_code=422)
        secret = shown_secret = body.app_password or new_signing_secret()
    if body.platform == "kthedev":
        from app.publishing.kthedev import check_publishable_key
        try:
            check_publishable_key(body.publishable_key or "")
        except ValueError as e:
            raise AppError(str(e), code="invalid_key", status_code=422) from e
        if body.site_url and not body.site_url.startswith("https://"):
            raise AppError("Site URL must start with https://", code="unsafe_url", status_code=422)
        secret = json.dumps({"password": body.app_password, "publishable_key": body.publishable_key.strip(),
                             "site_url": (body.site_url or "").rstrip("/") or None})
    a = PublishingAccount(user_id=user.id, platform=body.platform, label=body.label, base_url=body.base_url.rstrip("/"),
                          username=body.username or None, encrypted_secret=encrypt_secret(secret))
    db.add(a)
    await db.flush()
    return _acc(a, shown_secret)


class DetectIn(BaseModel):
    url: str = Field(min_length=4, max_length=500)


@router.post("/publishing/detect")
async def detect_site(body: DetectIn, user: CurrentUser):
    """Look at a website URL and say how BlogFlow can publish to it: WordPress (REST API) or the generic webhook."""
    import re
    from urllib.parse import urlparse

    from app.core.errors import AppError
    from app.security.ssrf import FetchError, UnsafeURL, safe_get
    url = body.url.strip()
    if "://" not in url:
        url = "https://" + url
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise AppError("Enter a website address like https://example.com", code="invalid_url", status_code=422)
    origin = f"{p.scheme}://{p.netloc}"
    site_url = (origin + p.path).rstrip("/")
    if p.hostname in ("dev.to", "www.dev.to"):
        return {"platform": "devto", "reachable": True, "site_url": "https://dev.to"}
    try:
        res = await safe_get(site_url, max_bytes=2_000_000, accept_types=("text/html", "application/xhtml+xml"))
    except UnsafeURL as e:
        raise AppError(f"URL not allowed: {e}", code="unsafe_url", status_code=422) from e
    except FetchError:
        return {"platform": "webhook", "reachable": False, "site_url": site_url, "suggested_endpoint": f"{origin}/api/blogflow"}
    head = res.body[:200_000].decode("utf-8", "ignore")
    link = " ".join(v for k, v in res.headers.items() if k.lower() == "link")
    if "api.w.org" in link or "/wp-content/" in head or "/wp-json/" in head:
        return {"platform": "wordpress", "reachable": True, "site_url": site_url}
    final = urlparse(res.url)
    if re.search(r'<meta[^>]+name=["\']generator["\'][^>]+content=["\']Ghost', head, re.I):
        return {"platform": "ghost", "reachable": True, "site_url": f"{final.scheme}://{final.netloc}"}
    if (final.hostname or "").endswith(".hashnode.dev") or "cdn.hashnode.com" in head:
        return {"platform": "hashnode", "reachable": True, "site_url": f"{final.scheme}://{final.netloc}"}
    return {"platform": "webhook", "reachable": True, "site_url": site_url,
            "suggested_endpoint": f"{urlparse(res.url).scheme}://{urlparse(res.url).netloc}/api/blogflow"}


@router.post("/publishing/accounts/{account_id}/test")
async def test_account(account_id: str, db: DB, user: CurrentUser):
    from app.core.errors import AppError
    from app.publishing.base import PublishError
    a = await db.get(PublishingAccount, account_id)
    if not a or a.user_id != user.id:
        raise NotFound("Account not found")
    adapter, _, _ = await svc.get_adapter(db, user.id, a.id)
    if not hasattr(adapter, "test"):
        raise AppError("Connection test is not available for this platform", code="not_supported", status_code=422)
    try:
        await adapter.test()
    except PublishError as e:
        raise AppError(f"Connection test failed: {e}", code="test_failed", status_code=502) from e
    return {"ok": True}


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
