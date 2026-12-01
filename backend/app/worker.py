"""Background worker: python -m app.worker. Runs workflow jobs and due publishing jobs."""
from __future__ import annotations

import asyncio
import logging
import signal
import uuid

from app.core.logging import configure_logging
from app.database.session import get_engine, session_factory
from app.services import jobs
from app.services.deps_factory import build_deps

log = logging.getLogger("worker")


async def worker_loop(stop: asyncio.Event, *, concurrency: int = 2, poll_s: float = 2.0, deps_factory=build_deps,
                      checkpoint_target: str | None = None) -> None:
    sm = session_factory()
    wid = f"w-{uuid.uuid4().hex[:8]}"
    running: set[asyncio.Task] = set()
    ticks = 0
    while not stop.is_set():
        if ticks % 5 == 0:
            await jobs.reclaim_stale(sm)
            try:
                from app.services.publishing import run_due_publishing_jobs
                await run_due_publishing_jobs(sm)
            except ImportError:
                pass
        ticks += 1
        running = {t for t in running if not t.done()}
        while len(running) < concurrency and (job := await jobs.claim_next(sm, wid)):
            log.info("claimed job %s", job.id)
            running.add(asyncio.create_task(jobs.run_job(sm, job, deps_factory, checkpoint_target=checkpoint_target)))
        try:
            await asyncio.wait_for(stop.wait(), timeout=poll_s)
        except TimeoutError:
            pass
    if running:
        await asyncio.gather(*running, return_exceptions=True)


async def main() -> None:
    configure_logging()
    get_engine()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    await worker_loop(stop)


if __name__ == "__main__":
    asyncio.run(main())
