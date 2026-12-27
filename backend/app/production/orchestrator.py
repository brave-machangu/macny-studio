"""Single-call campaign orchestration (POST /api/campaigns/{id}/run).

One asynchronous execution drives the existing services in order and stops at the human
approval gate; it never approves or releases anything itself:

    validate + locked facts -> ATLAS planning (LLM) -> discovery (producer, verifier)
    -> producer accepts signed offer -> render -> signed submission -> SENTINEL verification
    -> reputation (coordinator) -> at most one reassignment -> approval.requested (stop)

Every step is the Phase 2–4 code path (no duplicate logic). Every state change is a
compare-and-set, so a cancellation or a newer decision is never overwritten by this worker.
CPU-heavy steps (render, verify) take the shared job slot; LLM planning does not.
Durations are measured with the monotonic clock; human waiting time is kept separate.
"""

import asyncio
import time
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agents.atlas import Atlas
from app.campaigns.service import STAGES, CampaignError, transition_if
from app.core import eventlog
from app.core.discovery import Weights
from app.models import (
    Agent,
    Artifact,
    Campaign,
    CampaignExecution,
    CampaignPlan,
    Event,
    RenderJob,
    Verification,
    utc_now_iso,
)
from app.production.pipeline import JobRuntime, run_job
from app.production.verification import run_verification_job

# Where /run may start from, and which step it resumes at (retryable states included).
RUNNABLE = {
    "submitted": "plan",
    "planning_failed": "plan",
    "planned": "render",
    "render_failed": "render",
    "awaiting_verification": "verify",
}
MAX_RENDERS = 2  # the original render + the single automatic reassignment


class ExecutionConflict(CampaignError):
    def __init__(self, message: str, execution_id: str | None = None) -> None:
        super().__init__("execution_in_progress", message, 409)
        self.execution_id = execution_id


@dataclass
class _Clock:
    t0: float

    def ms(self) -> float:
        return round((time.monotonic() - self.t0) * 1000, 1)


def _emit(
    s: Session,
    action: str,
    cid: str,
    text: str,
    refs: list[str],
    *,
    actor: str = "ATLAS",
    outcome: str = "info",
    **data,
) -> None:
    eventlog.append(
        s,
        actor=actor,
        action=action,
        outcome=outcome,
        explanation=text,
        evidence_refs=refs,
        campaign_id=cid,
        data=data or None,
    )


def current_plan(s: Session, cid: str) -> CampaignPlan | None:
    return s.execute(
        select(CampaignPlan).where(
            CampaignPlan.campaign_id == cid, CampaignPlan.is_current.is_(True)
        )
    ).scalar_one_or_none()


def active_execution(s: Session, cid: str) -> CampaignExecution | None:
    return s.execute(
        select(CampaignExecution).where(
            CampaignExecution.campaign_id == cid, CampaignExecution.status == "running"
        )
    ).scalar_one_or_none()


def latest_execution(s: Session, cid: str) -> CampaignExecution | None:
    return s.execute(
        select(CampaignExecution)
        .where(CampaignExecution.campaign_id == cid)
        .order_by(CampaignExecution.started_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def queue_render(s: Session, cid: str, from_status: str, actor: str) -> str:
    """planned|render_failed -> rendering, plus a render job for the current plan."""
    plan = current_plan(s, cid)
    if plan is None or plan.producer_id is None or plan.verifier_id is None:
        raise CampaignError("plan_incomplete", "Plan has no selected producer/verifier")
    if not transition_if(s, cid, from_status, "rendering", actor):
        raise CampaignError("illegal_transition", "Campaign changed state before rendering")
    job = RenderJob(campaign_id=cid, plan_id=plan.id, producer_id=plan.producer_id)
    s.add(job)
    s.flush()
    eventlog.append(
        s,
        actor=actor,
        action="render.queued",
        outcome="queued",
        explanation=f"Render requested; producer from plan v{plan.plan_version}.",
        evidence_refs=[f"render_job:{job.id}", f"plan:{plan.id}"],
        campaign_id=cid,
    )
    s.commit()
    return job.id


def create_execution(
    state, s: Session, campaign: Campaign, scenario: str | None, ack_t0: float
) -> CampaignExecution:
    """Validate and record a new execution (duplicate requests get 409)."""
    existing = active_execution(s, campaign.id)
    if existing is not None or state.render_manager.active_job_for(campaign.id):
        raise ExecutionConflict(
            "This campaign is already being processed", existing.id if existing else None
        )
    if campaign.status not in RUNNABLE:
        raise CampaignError(
            "illegal_transition", f"Cannot run a campaign in status '{campaign.status}'"
        )
    ex = CampaignExecution(
        campaign_id=campaign.id,
        scenario=scenario,
        stage=STAGES.get(campaign.status, campaign.status),
        metrics={},
    )
    s.add(ex)
    try:
        s.flush()
    except IntegrityError as exc:  # a concurrent duplicate won the unique index
        s.rollback()
        raise ExecutionConflict("This campaign is already being processed") from exc
    ex.metrics = {"acknowledge_ms": round((time.monotonic() - ack_t0) * 1000, 1)}
    _emit(
        s,
        "campaign.started",
        campaign.id,
        f"Orchestrated execution started from '{campaign.status}' "
        f"(next step: {RUNNABLE[campaign.status]}"
        + (f", controlled scenario '{scenario}'" if scenario else "")
        + ").",
        [f"execution:{ex.id}", f"campaign:{campaign.id}"],
        actor="OPERATOR",
        outcome="running",
        state=campaign.status,
        execution_id=ex.id,
    )
    s.commit()
    return ex


def _atlas(state, s: Session) -> Atlas:
    st = state.settings
    planner = s.execute(select(Agent).where(Agent.handle == "ATLAS")).scalar_one()
    return Atlas(
        s,
        planner,
        state.llm,
        Weights(
            st.discovery_weight_fit,
            st.discovery_weight_reputation,
            st.discovery_weight_success,
            st.discovery_weight_workload,
        ),
        st.discovery_min_reputation,
        st.discovery_success_prior,
    )


def _set_stage(s: Session, ex_id: str, stage: str) -> None:
    ex = s.get(CampaignExecution, ex_id)
    ex.stage = stage
    s.commit()


async def _plan(state, s: Session, ex: CampaignExecution, rt: JobRuntime, m: dict) -> bool:
    campaign = s.get(Campaign, ex.campaign_id)
    _set_stage(s, ex.id, "planning")
    _emit(
        s,
        "atlas.planning_started",
        campaign.id,
        "ATLAS started the creative strategy with the local LLM (facts are locked).",
        [f"execution:{ex.id}"],
        outcome="running",
        state="planning",
    )
    s.commit()
    clock = _Clock(time.monotonic())
    plan = await _atlas(state, s).plan(campaign, cancel=rt.cancel, scenario=ex.scenario)
    m["planning_total_ms"] = clock.ms()
    timings = plan.plan.get("timings_ms", {})
    m["planning_llm_ms"] = timings.get("llm_strategy")
    m["discovery_ms"] = round(
        (timings.get("discovery_producer") or 0) + (timings.get("discovery_verifier") or 0), 1
    )
    m["strategy_source"] = plan.strategy_source
    s.refresh(campaign)
    return campaign.status == "planned"


async def _render_and_verify(
    state,
    ex_id: str,
    cid: str,
    render_job: str | None,
    rt: JobRuntime,
    slot: asyncio.Semaphore,
    m: dict,
) -> None:
    """Render (optional) and verify; follow at most one reassignment render."""
    from app.production.manager import create_verification_job, queue_verification

    renders = 0
    while True:
        if render_job is not None:
            renders += 1
            with state.session_factory() as s:
                _set_stage(s, ex_id, "rendering")
            clock = _Clock(time.monotonic())
            async with slot:
                await run_job(state, render_job, rt)
            m.setdefault("render_ms", []).append(clock.ms())
            if rt.cancel.is_set():
                return
            vjob = queue_verification(state, render_job)
        else:
            with state.session_factory() as s:
                art = s.execute(
                    select(Artifact)
                    .where(Artifact.campaign_id == cid)
                    .order_by(Artifact.created_at.desc())
                    .limit(1)
                ).scalar_one()
                vjob = create_verification_job(s, art)
        if vjob is None:  # render failed / cancelled: nothing to verify
            return
        with state.session_factory() as s:
            _set_stage(s, ex_id, "verifying")
        clock = _Clock(time.monotonic())
        async with slot:
            next_render = await run_verification_job(state, vjob, rt.cancel)
        m.setdefault("verification_ms", []).append(clock.ms())
        if next_render is None or renders >= MAX_RENDERS or rt.cancel.is_set():
            return
        with state.session_factory() as s:
            ev = s.execute(
                select(Event)
                .where(Event.campaign_id == cid, Event.action == "campaign.reassigned")
                .order_by(Event.seq.desc())
                .limit(1)
            ).scalar_one_or_none()
            m["reassignment_ms"] = (ev.data or {}).get("duration_ms") if ev else None
        render_job = next_render


def _finish(state, ex_id: str, m: dict, clock: _Clock, error: str | None = None) -> None:
    """Record the outcome from the campaign's *stored* state (never assume success)."""
    with state.session_factory() as s:
        ex = s.get(CampaignExecution, ex_id)
        campaign = s.get(Campaign, ex.campaign_id)
        status = campaign.status
        m["automated_total_ms"] = clock.ms()
        if status == "cancelled":
            ex.status = "cancelled"
        elif status in ("verified", "needs_review"):
            ex.status = "awaiting_human"
        else:
            ex.status = "failed"
        ex.stage = STAGES.get(status, status)
        ex.error = error or ex.error
        ex.automation_finished_at = utc_now_iso()
        ex.metrics = {**(ex.metrics or {}), **m}
        if ex.status == "failed":
            reason = error or {
                "planning_failed": "no complete plan (no eligible producer or verifier)",
                "render_failed": "rendering failed (retryable)",
                "needs_human": "verification failed and no automatic reassignment remains",
                "awaiting_verification": "verification could not complete (retryable)",
            }.get(status, f"stopped in '{status}'")
            ex.error = reason
            _emit(
                s,
                "campaign.failed",
                campaign.id,
                f"Automated execution stopped: {reason}. "
                "Nothing was released; a human can retry or review.",
                [f"execution:{ex.id}"],
                outcome="failed",
                state=status,
                duration_ms=m["automated_total_ms"],
            )
        elif ex.status == "awaiting_human":
            _emit(
                s,
                "execution.awaiting_human",
                campaign.id,
                f"Automated work finished in {m['automated_total_ms'] / 1000:.1f} s; waiting "
                "for an explicit human approval or rejection.",
                [f"execution:{ex.id}"],
                outcome="waiting",
                state=status,
                duration_ms=m["automated_total_ms"],
            )
        s.commit()


async def execute(state, ex_id: str, rt: JobRuntime, slot: asyncio.Semaphore) -> None:
    clock = _Clock(time.monotonic())
    m: dict = {}
    error = None
    try:
        with state.session_factory() as s:
            ex = s.get(CampaignExecution, ex_id)
            cid = ex.campaign_id
            step = RUNNABLE.get(s.get(Campaign, cid).status)
            if step == "plan":
                if not await _plan(state, s, ex, rt, m):
                    return
                step = "render"
            render_job = None
            if step == "render":
                status = s.get(Campaign, cid).status
                render_job = queue_render(s, cid, status, "ATLAS")
        await _render_and_verify(state, ex_id, cid, render_job, rt, slot, m)
    except CampaignError as exc:
        if exc.code != "cancelled":
            error = f"{exc.code}: {exc}"
    except Exception as exc:  # noqa: BLE001 - recorded; the campaign is never marked successful
        error = f"{type(exc).__name__}: {exc}"[:500]
        with state.session_factory() as s:  # leave a retryable state, never a stale 'running'
            cid = s.get(CampaignExecution, ex_id).campaign_id
            for frm, to in (
                ("planning", "planning_failed"),
                ("discovering", "planning_failed"),
                ("rendering", "render_failed"),
                ("verifying", "awaiting_verification"),
                ("reassigning", "needs_human"),
            ):
                if transition_if(s, cid, frm, to, "SYSTEM"):
                    break
            s.commit()
    finally:
        _finish(state, ex_id, m, clock, error)


def sync_execution_stage(s: Session, cid: str) -> None:
    """After a human action the latest execution's stage mirrors the campaign state, so status
    snapshots never show 'awaiting approval' for a decided campaign (history stays in events)."""
    ex = latest_execution(s, cid)
    campaign = s.get(Campaign, cid)
    if ex is not None and campaign is not None and ex.status != "running":
        ex.stage = STAGES.get(campaign.status, campaign.status)


def record_human_decision(s: Session, cid: str, decision: str) -> None:
    """Human waiting time = wall-clock gap between automation end and the decision."""
    sync_execution_stage(s, cid)
    ex = latest_execution(s, cid)
    if ex is None or ex.automation_finished_at is None or ex.human_decision_at:
        return
    from datetime import datetime

    def parse(t: str) -> datetime:
        return datetime.fromisoformat(t.replace("Z", "+00:00"))

    now = utc_now_iso()
    ex.human_decision_at = now
    ex.status = "completed"
    ex.metrics = {
        **(ex.metrics or {}),
        "human_decision": decision,
        "human_wait_ms": round(
            (parse(now) - parse(ex.automation_finished_at)).total_seconds() * 1000, 1
        ),
    }


__all__ = [
    "RUNNABLE",
    "ExecutionConflict",
    "execute",
    "create_execution",
    "queue_render",
    "record_human_decision",
    "current_plan",
    "latest_execution",
    "Verification",
]


def recover_executions(state) -> dict:
    """Startup: nothing runs after a restart, so no 'running' row or transient state may stay.

    planning/discovering -> planning_failed, reassigning -> needs_human (retry or human), and
    every running execution -> interrupted. Interrupted work is never marked successful.
    """
    moved, interrupted = [], []
    with state.session_factory() as s:
        for frm, to in (
            ("planning", "planning_failed"),
            ("discovering", "planning_failed"),
            ("reassigning", "needs_human"),
        ):
            for c in s.execute(select(Campaign).where(Campaign.status == frm)).scalars().all():
                if transition_if(s, c.id, frm, to, "SYSTEM"):
                    _emit(
                        s,
                        "campaign.interrupted",
                        c.id,
                        f"Service restarted during '{frm}': moved to '{to}' (retryable; no "
                        "agent is penalised).",
                        [f"campaign:{c.id}"],
                        actor="SYSTEM",
                        outcome="interrupted",
                        state=to,
                    )
                    moved.append(c.id)
        running = (
            s.execute(select(CampaignExecution).where(CampaignExecution.status == "running"))
            .scalars()
            .all()
        )
        for ex in running:
            ex.status, ex.error = "interrupted", "service restarted during automated execution"
            ex.stage = STAGES.get(s.get(Campaign, ex.campaign_id).status, "failed")
            _emit(
                s,
                "campaign.failed",
                ex.campaign_id,
                "Automated execution interrupted by a restart; the campaign is in a retryable "
                "or human-review state. POST /run resumes from the last safe point.",
                [f"execution:{ex.id}"],
                actor="SYSTEM",
                outcome="interrupted",
                state=s.get(Campaign, ex.campaign_id).status,
            )
            interrupted.append(ex.id)
        s.commit()
    return {"campaigns_moved": moved, "executions_interrupted": interrupted}
