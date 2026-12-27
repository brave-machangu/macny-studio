"""Job manager: renders and verifications share one bounded slot (default 1; both are
CPU-heavy), support cancellation and stop cleanly on shutdown.

Chaining (each step is a separate, audited job): render completes -> SENTINEL verification
job is queued for the signed submission -> a verdict may queue one reassignment render.
"""

import asyncio
import contextlib

from app.campaigns.service import transition_if
from app.core import eventlog
from app.models import Artifact, CampaignPlan, RenderJob, VerificationJob
from app.production.pipeline import JobRuntime, run_job
from app.production.verification import run_verification_job
from app.render.ffmpeg import ProcessHandle


class RenderManager:
    def __init__(self, state, max_concurrency: int = 1) -> None:
        self._state = state
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._jobs: dict[str, tuple[str, JobRuntime, asyncio.Task]] = {}

    # -- starting work ----------------------------------------------------------------------
    def start(self, job_id: str, campaign_id: str) -> None:
        """Start a render job (kept name for Phase 3 callers)."""
        self._spawn(job_id, campaign_id, self._render)

    def start_verification(self, job_id: str, campaign_id: str) -> None:
        self._spawn(job_id, campaign_id, self._verify)

    def start_execution(self, execution_id: str, campaign_id: str) -> None:
        """Orchestrated run: takes the job slot itself, only around render/verify steps."""
        from app.production.orchestrator import execute

        async def body(job_id: str, rt: JobRuntime):
            await execute(self._state, job_id, rt, self._semaphore)

        self._spawn(execution_id, campaign_id, body, hold_slot=False)

    def _spawn(self, job_id: str, campaign_id: str, body, hold_slot: bool = True) -> None:
        rt = JobRuntime(asyncio.Event(), ProcessHandle())

        async def runner() -> None:
            try:
                if hold_slot:
                    async with self._semaphore:
                        follow_up = await body(job_id, rt)
                else:
                    follow_up = await body(job_id, rt)
            finally:
                self._jobs.pop(job_id, None)
            if follow_up:
                kind, next_id = follow_up
                (self.start if kind == "render" else self.start_verification)(next_id, campaign_id)

        self._jobs[job_id] = (campaign_id, rt, asyncio.create_task(runner()))

    async def _render(self, job_id: str, rt: JobRuntime):
        await run_job(self._state, job_id, rt)
        if not self._state.settings.verify_automatically or rt.cancel.is_set():
            return None
        vjob = queue_verification(self._state, job_id)
        return ("verify", vjob) if vjob else None

    async def _verify(self, job_id: str, rt: JobRuntime):
        render_job = await run_verification_job(self._state, job_id, rt.cancel)
        return ("render", render_job) if render_job else None

    # -- control ----------------------------------------------------------------------------
    def active_job_for(self, campaign_id: str) -> str | None:
        return next((j for j, (c, _, _) in self._jobs.items() if c == campaign_id), None)

    async def cancel_campaign(self, campaign_id: str, timeout: float = 15.0) -> bool:
        cancelled = False
        for cid, rt, task in list(self._jobs.values()):
            if cid != campaign_id:
                continue
            rt.cancel.set()
            with contextlib.suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(task), timeout)
            cancelled = True
        return cancelled

    async def wait(self, job_id: str, timeout: float = 600.0) -> None:
        entry = self._jobs.get(job_id)
        if entry is not None:
            await asyncio.wait_for(asyncio.shield(entry[2]), timeout)

    async def shutdown(self) -> None:
        """Stop every job (kills FFmpeg/Tesseract process groups) so no orphans remain."""
        for _, rt, _ in list(self._jobs.values()):
            rt.cancel.set()
        tasks = [t for _, _, t in self._jobs.values()]
        if tasks:
            await asyncio.wait(tasks, timeout=15)

    @property
    def running(self) -> int:
        return len(self._jobs)


def queue_verification(state, render_job_id: str) -> str | None:
    """After a completed render: queue SENTINEL's job for the signed submission."""
    with state.session_factory() as s:
        rjob = s.get(RenderJob, render_job_id)
        if rjob is None or rjob.status != "completed" or not rjob.artifact_id:
            return None
        artifact = s.get(Artifact, rjob.artifact_id)
        return create_verification_job(s, artifact)


def create_verification_job(s, artifact: Artifact) -> str | None:
    plan = s.get(CampaignPlan, artifact.plan_id)
    if not artifact.submission_message_id or not plan.verifier_id:
        return None
    if not transition_if(s, artifact.campaign_id, "awaiting_verification", "verifying", "SYSTEM"):
        return None
    job = VerificationJob(
        campaign_id=artifact.campaign_id,
        artifact_id=artifact.id,
        submission_message_id=artifact.submission_message_id,
        verifier_id=plan.verifier_id,
    )
    s.add(job)
    s.flush()
    eventlog.append(
        s,
        actor="SYSTEM",
        action="verification.queued",
        outcome="queued",
        explanation="Signed submission queued for the selected verifier.",
        evidence_refs=[
            f"verification_job:{job.id}",
            f"artifact:{artifact.id}",
            f"message:{artifact.submission_message_id}",
        ],
        campaign_id=artifact.campaign_id,
    )
    s.commit()
    return job.id
