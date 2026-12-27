"""Render job manager: bounded concurrency (default 1), cancellation, clean shutdown."""

import asyncio
import contextlib

from app.production.pipeline import JobRuntime, run_job
from app.render.ffmpeg import ProcessHandle


class RenderManager:
    def __init__(self, state, max_concurrency: int = 1) -> None:
        self._state = state
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._jobs: dict[str, tuple[str, JobRuntime, asyncio.Task]] = {}

    def start(self, job_id: str, campaign_id: str) -> None:
        rt = JobRuntime(asyncio.Event(), ProcessHandle())

        async def runner() -> None:
            try:
                async with self._semaphore:
                    await run_job(self._state, job_id, rt)
            finally:
                self._jobs.pop(job_id, None)

        self._jobs[job_id] = (campaign_id, rt, asyncio.create_task(runner()))

    def active_job_for(self, campaign_id: str) -> str | None:
        return next((j for j, (c, _, _) in self._jobs.items() if c == campaign_id), None)

    async def cancel_campaign(self, campaign_id: str, timeout: float = 15.0) -> bool:
        job = self.active_job_for(campaign_id)
        if job is None:
            return False
        _, rt, task = self._jobs[job]
        rt.cancel.set()
        with contextlib.suppress(TimeoutError, asyncio.CancelledError):
            await asyncio.wait_for(asyncio.shield(task), timeout)
        return True

    async def wait(self, job_id: str, timeout: float = 600.0) -> None:
        entry = self._jobs.get(job_id)
        if entry is not None:
            await asyncio.wait_for(asyncio.shield(entry[2]), timeout)

    async def shutdown(self) -> None:
        """Stop every job (kills FFmpeg process groups) so no orphans survive the app."""
        for _, rt, _ in list(self._jobs.values()):
            rt.cancel.set()
        tasks = [t for _, _, t in self._jobs.values()]
        if tasks:
            await asyncio.wait(tasks, timeout=15)

    @property
    def running(self) -> int:
        return len(self._jobs)
