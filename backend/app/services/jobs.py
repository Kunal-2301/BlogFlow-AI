"""Durable background execution of the LangGraph workflow.

Guarantees: one active workflow job per project; atomic claiming (safe with many workers); heartbeats and
stale-job recovery; cancellation; bounded retries that RESUME from the last LangGraph checkpoint.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from datetime import timedelta

from langgraph.types import Command
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import Conflict
from app.database.base import utcnow
from app.graph.builder import build_graph
from app.graph.checkpoint import open_checkpointer
from app.graph.deps import Deps, WorkflowCancelled, WorkflowError
from app.models import BlogProject, Job

log = logging.getLogger(__name__)
ACTIVE = ("queued", "running")
DepsFactory = "Callable[[async_sessionmaker, str, str], Awaitable[Deps]]"


async def enqueue(db: AsyncSession, project: BlogProject, *, kind: str = "start", resume: dict | None = None) -> Job:
    """kind: start (fresh or continue from checkpoint) | resume (answer a human interrupt)."""
    existing = (await db.execute(select(Job).where(Job.project_id == project.id, Job.status.in_(ACTIVE)))).scalars().first()
    if existing:
        raise Conflict("A workflow is already running for this blog", code="workflow_active")
    waiting = (await db.execute(select(Job).where(Job.project_id == project.id, Job.status == "waiting_approval")
                                .order_by(Job.created_at.desc()))).scalars().first()
    if kind == "resume":
        if not waiting:
            raise Conflict("Nothing is waiting for approval", code="nothing_to_resume")
        waiting.status, waiting.resume_payload, waiting.run_after = "queued", resume, utcnow()
        waiting.cancel_requested = False
        project.status = "researching" if project.workflow_stage.startswith("awaiting_plan") else "writing"
        await db.flush()
        return waiting
    # A fresh "start" reuses the thread (continuing from checkpoint after cancel/failure) when one exists.
    prev = (await db.execute(select(Job).where(Job.project_id == project.id).order_by(Job.created_at.desc()))).scalars().first()
    thread = prev.thread_id if prev and prev.status in ("failed", "cancelled") else str(uuid.uuid4())
    job = Job(project_id=project.id, user_id=project.user_id, thread_id=thread, status="queued", run_after=utcnow(),
              max_attempts=3)
    db.add(job)
    project.status = "researching"
    await db.flush()
    return job


RERUN_POINTS = {
    # re-run from synthesis onward (e.g. after the user excluded/re-included sources)
    "reanalyze": ("assess", {"insufficient_evidence": False, "needs_revision": False, "revision_cycles": 0, "outline_feedback": None}),
    # re-run from the outline onward (e.g. regenerate the outline after the article was written)
    "outline": ("verify", {"insufficient_evidence": False, "needs_revision": False, "revision_cycles": 0, "outline_revisions": 0}),
}


async def enqueue_rerun(db: AsyncSession, project: BlogProject, point: str, *, feedback: str | None = None) -> Job:
    """Fork the existing LangGraph thread just after `RERUN_POINTS[point]` and continue from there.
    Earlier stages are not repeated; later artefacts are regenerated (article history is kept as new versions)."""
    if (await db.execute(select(Job).where(Job.project_id == project.id, Job.status.in_(ACTIVE)))).scalars().first():
        raise Conflict("A workflow is already running for this blog", code="workflow_active")
    last = (await db.execute(select(Job).where(Job.project_id == project.id).order_by(Job.created_at.desc()))).scalars().first()
    if not last:
        raise Conflict("Run research first", code="no_previous_run")
    if last.status == "waiting_approval":
        last.status, last.finished_at = "cancelled", utcnow()  # superseded by the re-run
    as_node, values = RERUN_POINTS[point]
    values = {**values, **({"outline_feedback": feedback} if point == "outline" and feedback else {})}
    job = Job(project_id=project.id, user_id=project.user_id, thread_id=last.thread_id, status="queued", run_after=utcnow(),
              max_attempts=3, resume_payload={"__rerun__": {"as_node": as_node, "values": values}})
    db.add(job)
    project.status, project.workflow_stage = ("researching" if point == "reanalyze" else "writing"), f"rerun_{point}"
    await db.flush()
    return job


async def request_cancel(db: AsyncSession, project: BlogProject) -> Job | None:
    job = (await db.execute(select(Job).where(Job.project_id == project.id,
                                              Job.status.in_(("queued", "running", "waiting_approval")))
                            .order_by(Job.created_at.desc()))).scalars().first()
    if not job:
        return None
    if job.status in ("queued", "waiting_approval"):
        job.status, job.finished_at = "cancelled", utcnow()
        project.status, project.workflow_stage = "draft", "cancelled"
    else:
        job.cancel_requested = True  # the running node observes this at its next checkpoint
    await db.flush()
    return job


async def claim_next(sm: async_sessionmaker[AsyncSession], worker_id: str) -> Job | None:
    async with sm() as db:
        candidates = (await db.execute(select(Job.id).where(
            Job.status == "queued", (Job.run_after.is_(None)) | (Job.run_after <= utcnow()))
            .order_by(Job.created_at).limit(5))).scalars().all()
        for jid in candidates:
            # Atomic compare-and-set: only one worker can flip queued -> running.
            res = await db.execute(update(Job).where(Job.id == jid, Job.status == "queued").values(
                status="running", locked_by=worker_id, heartbeat_at=utcnow(), started_at=utcnow(),
                attempts=Job.attempts + 1))
            await db.commit()
            if res.rowcount == 1:
                return await db.get(Job, jid)
    return None


async def reclaim_stale(sm: async_sessionmaker[AsyncSession]) -> int:
    cutoff = utcnow() - timedelta(seconds=get_settings().job_stale_after_s)
    n = 0
    async with sm() as db:
        for job in (await db.execute(select(Job).where(Job.status == "running", Job.heartbeat_at < cutoff))).scalars():
            if job.attempts >= job.max_attempts:
                job.status, job.finished_at, job.last_error = "failed", utcnow(), "Worker lost; retries exhausted"
                await db.execute(update(BlogProject).where(BlogProject.id == job.project_id).values(status="failed"))
            else:
                job.status, job.locked_by, job.run_after = "queued", None, utcnow()
            n += 1
        await db.commit()
    return n


async def _heartbeat(sm, job_id: str, every: float) -> None:
    while True:
        await asyncio.sleep(every)
        async with sm() as db:
            await db.execute(update(Job).where(Job.id == job_id, Job.status == "running").values(heartbeat_at=utcnow()))
            await db.commit()


async def run_job(sm: async_sessionmaker[AsyncSession], job: Job, deps_factory, *, checkpoint_target: str | None = None) -> str:
    """Execute (or resume) the workflow for a claimed job. Returns the final job status."""
    s = get_settings()
    deps: Deps | None = None
    hb = asyncio.create_task(_heartbeat(sm, job.id, s.job_heartbeat_s))
    final, err = "succeeded", None
    try:
        deps = await deps_factory(sm, job.user_id, job.project_id)
        async with open_checkpointer(checkpoint_target) as saver:
            graph = build_graph(saver)
            cfg = {"configurable": {"thread_id": job.thread_id, "deps": deps}, "recursion_limit": 80,
                   "run_name": "blogflow-workflow", "tags": ["blogflow"],  # LangSmith trace metadata (no-op unless tracing is enabled)
                   "metadata": {"project_id": job.project_id, "user_id": job.user_id, "job_id": job.id}}
            snap = await graph.aget_state(cfg)
            rerun = (job.resume_payload or {}).get("__rerun__")
            if rerun:
                if not snap.values:
                    raise WorkflowError("There is no previous research for this blog to re-run from.")
                await graph.aupdate_state(cfg, rerun["values"], as_node=rerun["as_node"])
                inp = None
            elif job.resume_payload is not None:
                inp = Command(resume=job.resume_payload)
            elif snap.values:  # continuing after crash/cancel/failure: replay from last checkpoint
                inp = None
            else:
                inp = {"project_id": job.project_id, "user_id": job.user_id, "thread_id": job.thread_id,
                       "research_round": 1, "revision_cycles": 0, "plan_revisions": 0, "outline_revisions": 0}
            await deps.emit(job.project_id, "workflow_started", "Workflow resumed" if inp is None or isinstance(inp, Command) else "Workflow started")
            await asyncio.wait_for(graph.ainvoke(inp, cfg), timeout=s.job_timeout_s)
            snap = await graph.aget_state(cfg)
            if snap.next:  # paused on interrupt
                final = "waiting_approval"
    except WorkflowCancelled:
        final = "cancelled"
    except WorkflowError as e:
        final, err = "failed", str(e)
    except TimeoutError:
        final, err = "failed", f"Workflow exceeded the {s.job_timeout_s}s time limit (progress is checkpointed; retry to continue)."
    except Exception as e:  # noqa: BLE001
        log.exception("workflow_error")
        err = f"{type(e).__name__}: {str(e)[:300]}"
        final = "queued" if job.attempts < job.max_attempts else "failed"
    finally:
        hb.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await hb
    async with sm() as db:
        vals: dict = {"status": final, "last_error": err, "locked_by": None, "resume_payload": None}
        if final in ("succeeded", "failed", "cancelled"):
            vals["finished_at"] = utcnow()
        if final == "queued":
            vals["run_after"] = utcnow() + timedelta(seconds=min(60, 5 * 2 ** job.attempts))
        await db.execute(update(Job).where(Job.id == job.id).values(**vals))
        pv: dict | None = None
        if final == "failed":
            pv = {"status": "failed"}
        elif final == "cancelled":
            pv = {"status": "draft", "workflow_stage": "cancelled"}
        if pv:
            await db.execute(update(BlogProject).where(BlogProject.id == job.project_id).values(**pv))
        await db.commit()
    if deps:
        msg = {"failed": f"Workflow failed: {err}", "cancelled": "Workflow cancelled",
               "queued": f"Transient error, retrying from checkpoint: {err}"}.get(final, "")
        if msg:
            await deps.emit(job.project_id, {"failed": "workflow_failed", "cancelled": "workflow_cancelled",
                                             "queued": "workflow_retry"}[final], msg)
    return final
