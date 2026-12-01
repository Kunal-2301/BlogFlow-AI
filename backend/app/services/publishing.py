from __future__ import annotations

import json
import logging
import uuid
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError, Conflict, NotFound
from app.database.base import utcnow
from app.models import (
    AuditLog,
    BlogProject,
    GeneratedImage,
    HumanApproval,
    PublishedPost,
    PublishingAccount,
    PublishingJob,
    User,
)
from app.publishing.base import PostPayload, PublisherAdapter, PublishError
from app.publishing.devto import DevtoPublisher
from app.publishing.ghost import GhostPublisher
from app.publishing.hashnode import HashnodePublisher
from app.publishing.kthedev import KthedevPublisher
from app.publishing.native import NativePublisher
from app.publishing.webhook import WebhookPublisher
from app.publishing.wordpress import WordPressPublisher
from app.security.crypto import decrypt_secret
from app.services.render import render_project
from app.services.validation import build_validation_report

log = logging.getLogger(__name__)

# Destinations that only ever receive drafts; publishing happens in that site's own admin.
DRAFT_ONLY_PLATFORMS = {"kthedev"}


async def build_payload(db: AsyncSession, project: BlogProject) -> PostPayload:
    r, ga, seo = await render_project(db, project.id, media_base="")
    img = (await db.execute(select(GeneratedImage).where(GeneratedImage.project_id == project.id,
                                                         GeneratedImage.is_selected))).scalars().first()
    data = Path(img.file_path).read_bytes() if img and Path(img.file_path).exists() else None
    html = r.html if data is None else r.html.replace('src="/', 'src="/')  # cover uploaded separately for remote platforms
    html = html.split("</figure>", 1)[1] if data is not None and html.startswith("<figure>") else html
    return PostPayload(title=ga.title, html=html, markdown=r.cited_markdown, slug=(seo.slug if seo else "") or str(project.id)[:8],
                       excerpt=ga.summary, category=(seo.category if seo else None) or project.category,
                       tags=(seo.tags if seo else []) or [], seo_title=seo.seo_title if seo else ga.title,
                       meta_description=seo.meta_description if seo else ga.summary, cover_image=data,
                       cover_mime=img.mime_type if img else "image/png", cover_alt=img.alt_text if img else "")


async def get_adapter(db: AsyncSession, user_id: str, account_id: str | None) -> tuple[PublisherAdapter, str, str]:
    if account_id is None:
        return NativePublisher(), "native", "native"
    acc = await db.get(PublishingAccount, account_id)
    if not acc or acc.user_id != user_id:
        raise NotFound("Publishing account not found")
    if acc.platform == "wordpress":
        secret = decrypt_secret(acc.encrypted_secret) if acc.encrypted_secret else None
        if not (acc.base_url and acc.username and secret):
            raise AppError("WordPress account is missing URL, username or application password", code="account_incomplete", status_code=422)
        return WordPressPublisher(acc.base_url, acc.username, secret), acc.id, "wordpress"
    if acc.platform == "kthedev":
        raw = decrypt_secret(acc.encrypted_secret) if acc.encrypted_secret else None
        try:
            cfg = json.loads(raw) if raw else {}
        except ValueError:
            cfg = {}
        if not (acc.base_url and acc.username and cfg.get("password") and cfg.get("publishable_key")):
            raise AppError("kthedev.com account is missing the Supabase URL, email, password or publishable key",
                           code="account_incomplete", status_code=422)
        return (KthedevPublisher(acc.base_url, acc.username, cfg["password"], cfg["publishable_key"], cfg.get("site_url")),
                acc.id, "kthedev")
    if acc.platform in ("ghost", "devto", "hashnode"):
        secret = decrypt_secret(acc.encrypted_secret) if acc.encrypted_secret else None
        if not (acc.base_url and secret):
            raise AppError("This account is missing its URL or API key", code="account_incomplete", status_code=422)
        if acc.platform == "ghost":
            return GhostPublisher(acc.base_url, secret), acc.id, "ghost"
        if acc.platform == "devto":
            return DevtoPublisher(secret, acc.base_url), acc.id, "devto"
        return HashnodePublisher(secret, acc.base_url), acc.id, "hashnode"
    if acc.platform == "webhook":
        secret = decrypt_secret(acc.encrypted_secret) if acc.encrypted_secret else None
        if not (acc.base_url and secret):
            raise AppError("Website connection is missing its endpoint URL or signing secret", code="account_incomplete", status_code=422)
        return WebhookPublisher(acc.base_url, secret), acc.id, "webhook"
    return NativePublisher(), "native", "native"


def _drafts_only(platform: str) -> None:
    if platform in DRAFT_ONLY_PLATFORMS:
        raise AppError("This destination accepts drafts only: send it as a draft, then publish it from the site's admin.",
                       code="drafts_only", status_code=422)


async def _guard(db: AsyncSession, project: BlogProject, *, confirm: bool, draft: bool) -> dict:
    if not confirm:
        raise AppError("Publishing requires explicit confirmation (confirm=true).", code="approval_required", status_code=422)
    report = await build_validation_report(db, project.id)
    if not draft and not report["ready"]:
        failed = [c["label"] for c in report["checks"] if not c["passed"] and c["severity"] == "critical"]
        raise AppError("Publishing blocked by validation: " + "; ".join(failed), code="validation_failed", status_code=422)
    return report


async def _execute(db: AsyncSession, project: BlogProject, job: PublishingJob, account_id: str | None, user_id: str) -> PublishedPost:
    adapter, account_key, platform = await get_adapter(db, user_id, account_id)
    payload = await build_payload(db, project)
    existing = (await db.execute(select(PublishedPost).where(PublishedPost.project_id == project.id,
                                                             PublishedPost.account_key == account_key))).scalar_one_or_none()
    res = await adapter.publish(payload, as_draft=job.mode == "draft", existing_external_id=existing.external_id if existing else None)
    if existing is None:
        existing = PublishedPost(project_id=project.id, account_key=account_key, platform=platform)
        db.add(existing)
    existing.external_id, existing.url, existing.slug = res.external_id, res.url, payload.slug
    existing.state = res.state
    existing.published_at = utcnow() if res.state == "published" else existing.published_at
    if platform == "native":  # native site serves this snapshot (edits after publishing require republish)
        r, _, _ = await render_project(db, project.id)
        existing.snapshot_title, existing.snapshot_html = payload.title, r.html
        existing.snapshot_meta = {"description": payload.meta_description, "seo_title": payload.seo_title, "published": utcnow().isoformat()}
    return existing


async def publish_now(db: AsyncSession, project: BlogProject, user: User, *, account_id: str | None, draft: bool,
                      confirm: bool, republish: bool = False) -> PublishedPost:
    await _guard(db, project, confirm=confirm, draft=draft)
    _, account_key, platform = await get_adapter(db, user.id, account_id)
    if not draft:
        _drafts_only(platform)
    prior = (await db.execute(select(PublishedPost).where(PublishedPost.project_id == project.id,
                                                          PublishedPost.account_key == account_key))).scalar_one_or_none()
    if prior and prior.state == "published" and not republish and not draft:
        raise Conflict("This blog is already published on this destination. Use republish to update it.", code="already_published")
    # Idempotency: one row per (project, destination, attempt-intent)
    job = PublishingJob(project_id=project.id, user_id=user.id, account_id=account_id, platform=platform,
                        mode="draft" if draft else "publish", status="running", attempts=1,
                        idempotency_key=uuid.uuid4().hex)
    db.add(job)
    db.add(HumanApproval(project_id=project.id, user_id=user.id, kind="publish", decision="approved"))
    await db.flush()
    try:
        post = await _execute(db, project, job, account_id, user.id)
    except PublishError as e:
        job.status, job.last_error = "failed", str(e)
        db.add(AuditLog(user_id=user.id, action="publish_failed", entity="blog", entity_id=project.id, detail={"error": str(e)[:300]}, created_at=utcnow()))
        await db.commit()  # persist the failure record, then surface the error
        raise AppError(f"Publishing failed: {e}", code="publish_failed", status_code=502) from e
    job.status = "succeeded"
    if post.state == "published":
        project.status, project.workflow_stage = "published", "published"
    db.add(AuditLog(user_id=user.id, action="publish" if not draft else "publish_draft", entity="blog", entity_id=project.id,
                    detail={"platform": platform, "url": post.url}, created_at=utcnow()))
    await db.flush()
    return post


async def unpublish(db: AsyncSession, project: BlogProject, user: User, account_id: str | None) -> PublishedPost:
    adapter, account_key, _ = await get_adapter(db, user.id, account_id)
    post = (await db.execute(select(PublishedPost).where(PublishedPost.project_id == project.id,
                                                         PublishedPost.account_key == account_key))).scalar_one_or_none()
    if not post or post.state != "published":
        raise Conflict("Not currently published on this destination", code="not_published")
    try:
        await adapter.unpublish(post.external_id)
    except PublishError as e:
        raise AppError(f"Unpublish failed: {e}", code="unpublish_failed", status_code=502) from e
    post.state = "unpublished"
    if getattr(adapter, "unpublish_deletes", False):  # e.g. Hashnode: the remote post is gone, next publish creates a new one
        post.external_id, post.url = None, None
    project.status, project.workflow_stage = "approved", "unpublished"
    db.add(AuditLog(user_id=user.id, action="unpublish", entity="blog", entity_id=project.id, created_at=utcnow()))
    await db.flush()
    return post


async def schedule(db: AsyncSession, project: BlogProject, user: User, *, when, account_id: str | None, confirm: bool) -> PublishingJob:
    await _guard(db, project, confirm=confirm, draft=False)
    if when <= utcnow() + timedelta(seconds=30):
        raise AppError("Scheduled time must be in the future", code="invalid_schedule", status_code=422)
    _, _, platform = await get_adapter(db, user.id, account_id)
    _drafts_only(platform)
    pending = (await db.execute(select(PublishingJob).where(PublishingJob.project_id == project.id,
                                                            PublishingJob.status == "pending"))).scalars().first()
    if pending:  # change the scheduled time instead of creating a duplicate
        pending.scheduled_for, pending.account_id, pending.platform = when, account_id, platform
        job = pending
    else:
        job = PublishingJob(project_id=project.id, user_id=user.id, account_id=account_id, platform=platform, mode="publish",
                            status="pending", scheduled_for=when, idempotency_key=uuid.uuid4().hex)
        db.add(job)
    db.add(HumanApproval(project_id=project.id, user_id=user.id, kind="publish", decision="approved", feedback=f"scheduled for {when.isoformat()}"))
    project.status = "scheduled"
    await db.flush()
    return job


async def cancel_schedule(db: AsyncSession, project: BlogProject) -> None:
    jobs = (await db.execute(select(PublishingJob).where(PublishingJob.project_id == project.id,
                                                         PublishingJob.status == "pending"))).scalars().all()
    if not jobs:
        raise Conflict("No scheduled publication to cancel", code="nothing_scheduled")
    for j in jobs:
        j.status = "cancelled"
    project.status = "approved"
    await db.flush()


async def run_due_publishing_jobs(sm: async_sessionmaker[AsyncSession], *, limit: int = 5) -> int:
    """Called by the worker loop. Atomic claim -> execute -> retry with backoff or fail. Re-validates at run time."""
    done = 0
    stale = utcnow() - timedelta(seconds=get_settings().job_stale_after_s * 5)
    async with sm() as db:  # recover jobs whose worker died mid-publish
        await db.execute(update(PublishingJob).where(PublishingJob.status == "running", PublishingJob.locked_at < stale)
                         .values(status="pending", locked_by=None))
        await db.commit()
        ids = (await db.execute(select(PublishingJob.id).where(PublishingJob.status == "pending", PublishingJob.scheduled_for <= utcnow())
                                .order_by(PublishingJob.scheduled_for).limit(limit))).scalars().all()
    for jid in ids:
        async with sm() as db:
            res = await db.execute(update(PublishingJob).where(PublishingJob.id == jid, PublishingJob.status == "pending")
                                   .values(status="running", locked_at=utcnow(), locked_by="worker", attempts=PublishingJob.attempts + 1))
            await db.commit()
            if res.rowcount != 1:
                continue
            job = await db.get(PublishingJob, jid)
            project = await db.get(BlogProject, job.project_id)
            try:
                report = await build_validation_report(db, project.id)
                if not report["ready"]:
                    raise AppError("Validation failed at publish time", code="validation_failed")
                await _execute(db, project, job, job.account_id, job.user_id)
                job.status, job.last_error = "succeeded", None
                project.status, project.workflow_stage = "published", "published"
                db.add(AuditLog(user_id=job.user_id, action="scheduled_publish", entity="blog", entity_id=project.id, created_at=utcnow()))
            except PublishError as e:
                if e.retryable and job.attempts < job.max_attempts:
                    job.status, job.last_error = "pending", str(e)
                    job.scheduled_for = utcnow() + timedelta(minutes=2 ** job.attempts)
                else:
                    job.status, job.last_error = "failed", str(e)
                    project.status = "approved"
            except AppError as e:
                job.status, job.last_error = "failed", e.message
                project.status = "review_required"
            except Exception as e:  # noqa: BLE001
                log.exception("scheduled_publish_error")
                job.status, job.last_error = "failed", f"{type(e).__name__}: {str(e)[:200]}"
                project.status = "approved"
            await db.commit()
            done += 1
    return done


