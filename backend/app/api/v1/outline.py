from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import DB, CurrentUser, OwnedProject
from app.core.errors import Conflict, NotFound
from app.models import BlogOutline, BlogSection, HumanApproval
from app.services import jobs

router = APIRouter(prefix="/blogs/{blog_id}/outline", tags=["outline"])


class SectionIn(BaseModel):
    heading: str = Field(min_length=2, max_length=300)
    level: int = Field(default=2, ge=2, le=3)
    key_points: list[str] = Field(default_factory=list, max_length=12)
    source_ids: list[str] = Field(default_factory=list)
    finding_ids: list[str] = Field(default_factory=list)
    wants_table: bool = False


class OutlineIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    introduction_plan: str = ""
    conclusion_plan: str = ""
    sections: list[SectionIn] = Field(min_length=1, max_length=30)  # order in the list = order in the article


class FeedbackIn(BaseModel):
    feedback: str | None = Field(default=None, max_length=2000)


def _out(o: BlogOutline) -> dict:
    return {"id": o.id, "version": o.version, "title": o.title, "alternative_titles": o.alternative_titles,
            "search_intent": o.search_intent, "angle": o.angle, "introduction_plan": o.introduction_plan,
            "conclusion_plan": o.conclusion_plan, "approved_at": o.approved_at,
            "sections": [{"id": s.id, "position": s.position, "level": s.level, "heading": s.heading, "key_points": s.key_points,
                          "source_ids": s.source_ids, "finding_ids": s.finding_ids, "wants_table": s.wants_table} for s in o.sections]}


async def _current(db, project_id: str) -> BlogOutline:
    o = (await db.execute(select(BlogOutline).where(BlogOutline.project_id == project_id, BlogOutline.is_current)
                          .options(selectinload(BlogOutline.sections)))).scalars().first()
    if not o:
        raise NotFound("No outline yet")
    return o


@router.get("")
async def get_outline(project: OwnedProject, db: DB):
    return _out(await _current(db, project.id))


@router.put("")
async def edit_outline(body: OutlineIn, project: OwnedProject, db: DB):
    """Edit headings/order/sections. Editing an approved outline clears the approval (it must be re-approved)."""
    o = await _current(db, project.id)
    if project.workflow_stage not in ("awaiting_outline_approval", "outlining", "outline_approved"):
        raise Conflict("The outline can only be edited before the article is written; edit the article instead.", code="outline_locked")
    o.title, o.introduction_plan, o.conclusion_plan, o.approved_at = body.title, body.introduction_plan, body.conclusion_plan, None
    for s in list(o.sections):
        await db.delete(s)
    await db.flush()
    for i, s in enumerate(body.sections):
        db.add(BlogSection(outline_id=o.id, position=i, level=s.level, heading=s.heading, key_points=s.key_points,
                           source_ids=s.source_ids, finding_ids=s.finding_ids, wants_table=s.wants_table))
    project.title = body.title
    await db.flush()
    db.expire(o)
    return _out(await _current(db, project.id))


@router.post("/approve", status_code=202)
async def approve(project: OwnedProject, db: DB, user: CurrentUser):
    o = await _current(db, project.id)
    db.add(HumanApproval(project_id=project.id, user_id=user.id, kind="outline", decision="approved"))
    job = await jobs.enqueue(db, project, kind="resume", resume={"decision": "approve"})
    return {"job_id": job.id, "status": job.status, "outline_version": o.version}


@router.post("/regenerate", status_code=202)
async def regenerate(body: FeedbackIn, project: OwnedProject, db: DB, user: CurrentUser):
    """While awaiting approval: revise in place. After the article exists: fork from verification and build a new
    outline (it pauses for approval unless auto-approve is on; the current article stays in version history)."""
    db.add(HumanApproval(project_id=project.id, user_id=user.id, kind="outline", decision="changes_requested", feedback=body.feedback))
    if project.workflow_stage == "awaiting_outline_approval":
        job = await jobs.enqueue(db, project, kind="resume", resume={"decision": "revise", "feedback": body.feedback})
    else:
        job = await jobs.enqueue_rerun(db, project, "outline", feedback=body.feedback)
    return {"job_id": job.id, "status": job.status}


