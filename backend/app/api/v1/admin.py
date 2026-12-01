from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.api.deps import DB, require_admin
from app.models import BlogProject, Job, UsageRecord, User

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/overview")
async def overview(db: DB):
    """System-wide counters (admin only). No user content is exposed."""
    return {
        "users": (await db.execute(select(func.count()).select_from(User))).scalar_one(),
        "blogs": (await db.execute(select(func.count()).select_from(BlogProject))).scalar_one(),
        "jobs_by_status": dict((await db.execute(select(Job.status, func.count()).group_by(Job.status))).all()),
        "estimated_cost_usd": round(float((await db.execute(select(func.coalesce(func.sum(UsageRecord.estimated_cost_usd), 0.0)))).scalar_one()), 4),
    }
