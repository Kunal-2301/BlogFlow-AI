from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database.base import utcnow
from app.models import ArticleVersion, BlogProject, BlogTopic, GeneratedArticle
from app.schemas.blog import LENGTH_WORDS, BlogCreate


async def create_blog(db: AsyncSession, user_id: str, body: BlogCreate) -> BlogProject:
    words = body.word_count if body.length == "custom" else LENGTH_WORDS[body.length]
    if words is None:
        from app.core.errors import AppError
        raise AppError("word_count is required when length is 'custom'", code="validation_error", status_code=422)
    p = BlogProject(user_id=user_id, title=body.topic[:300], status="draft", workflow_stage="created")
    db.add(p)
    await db.flush()
    db.add(BlogTopic(project_id=p.id, topic=body.topic, audience=body.audience, style=body.style, depth=body.depth,
                     freshness=body.freshness, length_target=body.length, word_count_target=words, language=body.language,
                     instructions=body.instructions, preferred_domains=body.preferred_domains,
                     blocked_domains=body.blocked_domains, auto_approve_plan=body.auto_approve_plan,
                     auto_approve_outline=body.auto_approve_outline))
    await db.flush()
    return await get_with_topic(db, p.id)


async def get_with_topic(db: AsyncSession, project_id: str) -> BlogProject:
    return (await db.execute(select(BlogProject).where(BlogProject.id == project_id)
                             .options(selectinload(BlogProject.topic)).execution_options(populate_existing=True))).scalar_one()


async def list_blogs(db: AsyncSession, user_id: str, *, status: str | None, q: str | None, category: str | None,
                     page: int, page_size: int, include_archived: bool = False):
    cond = [BlogProject.user_id == user_id]
    if status:
        cond.append(BlogProject.status == status)
    elif not include_archived:
        cond.append(BlogProject.status != "archived")
    if category:
        cond.append(BlogProject.category == category)
    if q:
        like = f"%{q.lower()}%"
        cond.append(or_(func.lower(BlogProject.title).like(like), BlogProject.id.in_(
            select(BlogTopic.project_id).where(func.lower(BlogTopic.topic).like(like)))))
    total = (await db.execute(select(func.count()).select_from(BlogProject).where(*cond))).scalar_one()
    rows = (await db.execute(select(BlogProject).where(*cond).options(selectinload(BlogProject.topic))
                             .order_by(BlogProject.updated_at.desc()).limit(page_size).offset((page - 1) * page_size))).scalars().all()
    return rows, total


async def duplicate_blog(db: AsyncSession, src: BlogProject) -> BlogProject:
    """Copies the request and the current article text; research is NOT copied (new blog = fresh research)."""
    t = (await db.execute(select(BlogTopic).where(BlogTopic.project_id == src.id))).scalar_one()
    p = BlogProject(user_id=src.user_id, title=f"{src.title} (copy)"[:300], status="draft", workflow_stage="created", category=src.category)
    db.add(p)
    await db.flush()
    db.add(BlogTopic(project_id=p.id, **{c.name: getattr(t, c.name) for c in BlogTopic.__table__.columns
                                         if c.name not in ("id", "project_id", "created_at", "updated_at")}))
    ga = (await db.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == src.id))).scalar_one_or_none()
    if ga:
        n = GeneratedArticle(project_id=p.id, title=ga.title, body_markdown=ga.body_markdown, summary=ga.summary, faq=ga.faq,
                             social_description=ga.social_description, word_count=ga.word_count, current_version=1)
        db.add(n)
        await db.flush()
        db.add(ArticleVersion(article_id=n.id, version=1, title=n.title, body_markdown=n.body_markdown, origin="user_edit",
                              note=f"Duplicated from {src.id} (citations not carried over)"))
    await db.flush()
    return await get_with_topic(db, p.id)


async def archive_blog(db: AsyncSession, p: BlogProject) -> BlogProject:
    p.status, p.archived_at = "archived", utcnow()
    await db.flush()
    return p
