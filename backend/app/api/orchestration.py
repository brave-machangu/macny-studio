"""Phase 5: single-call execution, live events (SSE), status, timeline and human control.

The events table is the only source of truth for the stream: SSE ids are the hash-chain
sequence numbers, so a client that reconnects with Last-Event-ID gets exactly the events it
missed, in order, without duplicates. A disconnected browser never affects execution (the
stream only reads).
"""

import asyncio
import json
import re
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.agents import get_agent
from app.api.deps import get_session
from app.api.verification import HUMAN, ApprovalIn, approve
from app.campaigns.service import CANCELLABLE, RESTING, STAGES, CampaignError, transition_if
from app.core import eventlog, reputation
from app.models import Agent, Approval, Artifact, Campaign, CampaignExecution, Event, Verification
from app.production.orchestrator import (
    ExecutionConflict,
    create_execution,
    current_plan,
    latest_execution,
    sync_execution_stage,
)

router = APIRouter(tags=["orchestration"])

# Stored ledger action -> public event type (actual events only; nothing is synthesised).
TYPE_MAP = {
    "plan.created": "atlas.strategy_created",
    "artifact.created": "render.completed",
    "reputation.changed": "reputation.updated",
    "artifact.approved": "campaign.approved",
    "artifact.rejected": "campaign.rejected",
    "message.rejected": "security.message_rejected",
}
MESSAGE_TYPES = {
    "task.offer": "atlas.task_offered",
    "task.accept": "producer.task_accepted",
    "task.decline": "producer.task_declined",
    "artifact.submit": "artifact.submitted",
    "verdict.issue": "verification.verdict_signed",
}
STATE_EVENTS = {
    "discovering": "discovery.started",
    "rendering": "render.stage_entered",
    "reassigning": "campaign.reassigning",
    "cancelled": "campaign.state_changed",
}
_ARROW = re.compile(r"→ ([a-z_]+)\.?$")


def event_type(ev: Event) -> str:
    data = ev.data or {}
    if ev.action == "message.accepted":
        return MESSAGE_TYPES.get(data.get("message_type", ""), "message.accepted")
    if ev.action == "discovery.ranked":
        return (
            "discovery.partner_selected" if ev.outcome == "selected" else "discovery.no_candidate"
        )
    if ev.action == "campaign.status_changed":
        return STATE_EVENTS.get(data.get("state", ""), "campaign.state_changed")
    return TYPE_MAP.get(ev.action, ev.action)


def state_after(ev: Event, previous: str) -> str:
    if ev.action != "campaign.status_changed" and not (ev.data or {}).get("state"):
        return previous
    if (ev.data or {}).get("state"):
        return ev.data["state"]
    m = _ARROW.search(ev.explanation)  # pre-Phase-5 rows carry the state only in the text
    return m.group(1) if m else previous


def state_at(s: Session, cid: str, seq: int) -> str:
    """Campaign state as of event ``seq`` (rebuilt from the ledger, not the current row)."""
    rows = (
        s.execute(
            select(Event)
            .where(
                Event.campaign_id == cid,
                Event.seq <= seq,
                Event.action == "campaign.status_changed",
            )
            .order_by(Event.seq.desc())
            .limit(1)
        )
        .scalars()
        .all()
    )
    return state_after(rows[0], "submitted") if rows else "submitted"


def _agents(s: Session) -> dict[str, Agent]:
    return {a.handle: a for a in s.execute(select(Agent)).scalars()}


def event_view(ev: Event, state: str, agents: dict[str, Agent]) -> dict:
    data = ev.data or {}
    agent = agents.get(ev.actor)
    return {
        "id": ev.seq,
        "event_id": ev.event_id,
        "campaign_id": ev.campaign_id,
        "timestamp": ev.timestamp,
        "type": event_type(ev),
        "action": ev.action,
        "outcome": ev.outcome,
        "agent": {
            "handle": ev.actor,
            "agent_id": agent.id if agent else None,
            "kind": "agent" if agent else "system",
            "is_test_agent": bool(agent.is_test_agent) if agent else False,
        },
        "state": state,
        "stage": STAGES.get(state, state),
        "explanation": ev.explanation,
        "evidence_refs": list(ev.evidence_refs or []),
        "duration_ms": data.get("duration_ms"),
        "progress": data.get("progress"),
        "data": data or None,
        "hash": ev.hash,
    }


def _events_after(s: Session, cid: str, after: int, limit: int) -> list[Event]:
    return list(
        s.execute(
            select(Event)
            .where(Event.campaign_id == cid, Event.seq > after)
            .order_by(Event.seq)
            .limit(limit)
        ).scalars()
    )


def _campaign(s: Session, cid: str) -> Campaign:
    c = s.get(Campaign, cid)
    if c is None:
        raise HTTPException(404, {"code": "not_found", "message": f"campaign {cid} not found"})
    return c


def _resting(request: Request, s: Session, cid: str) -> bool:
    status = s.get(Campaign, cid).status
    return status in RESTING and not request.app.state.render_manager.active_job_for(cid)


# ---- execution ------------------------------------------------------------------------------
class RunIn(BaseModel):
    scenario: Literal["bad_work", "probation"] | None = None


@router.post("/api/campaigns/{campaign_id}/run", status_code=202)
async def run(
    campaign_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    body: RunIn | None = None,
) -> dict:
    """Start the whole workflow asynchronously; returns immediately with the execution id.
    Stops at the human approval gate. 409 for duplicates or non-runnable states."""
    t0 = time.monotonic()
    campaign = _campaign(session, campaign_id)
    try:
        ex = create_execution(
            request.app.state, session, campaign, body.scenario if body else None, t0
        )
    except ExecutionConflict as exc:
        raise HTTPException(
            409, {"code": exc.code, "message": str(exc), "execution_id": exc.execution_id}
        ) from exc
    request.app.state.render_manager.start_execution(ex.id, campaign_id)
    return {
        "execution_id": ex.id,
        "campaign_id": campaign_id,
        "status": "running",
        "acknowledge_ms": ex.metrics["acknowledge_ms"],
        "events": f"/api/campaigns/{campaign_id}/events/stream",
        "status_url": f"/api/campaigns/{campaign_id}/status",
    }


@router.get("/api/executions/{execution_id}")
def get_execution(execution_id: str, session: Annotated[Session, Depends(get_session)]) -> dict:
    ex = session.get(CampaignExecution, execution_id)
    if ex is None:
        raise HTTPException(404, {"code": "not_found", "message": "execution not found"})
    return _execution_view(ex)


def _execution_view(ex: CampaignExecution | None) -> dict | None:
    if ex is None:
        return None
    return {
        "id": ex.id,
        "status": ex.status,
        "stage": ex.stage,
        "scenario": ex.scenario,
        "error": ex.error,
        "started_at": ex.started_at,
        "automation_finished_at": ex.automation_finished_at,
        "human_decision_at": ex.human_decision_at,
        "metrics": ex.metrics or {},
    }


# ---- status / timeline / stream -------------------------------------------------------------
@router.get("/api/campaigns/{campaign_id}/status")
def status(
    campaign_id: str, request: Request, session: Annotated[Session, Depends(get_session)]
) -> dict:
    """Everything a dashboard needs in one call (all values read from stored rows)."""
    c = _campaign(session, campaign_id)
    plan = current_plan(session, campaign_id)
    agents = {a.id: a for a in session.execute(select(Agent)).scalars()}

    def partner(agent_id: str | None, run_key: str) -> dict | None:
        a = agents.get(agent_id) if agent_id else None
        if a is None:
            return None
        sel = (plan.plan or {}).get(run_key) or {}
        return {
            "agent_id": a.id,
            "handle": a.handle,
            "reputation": a.reputation,
            "status": a.status,
            "score": sel.get("score"),
            "is_test_agent": a.is_test_agent,
        }

    art = session.execute(
        select(Artifact)
        .where(Artifact.campaign_id == campaign_id)
        .order_by(Artifact.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    ver = session.execute(
        select(Verification)
        .where(Verification.campaign_id == campaign_id)
        .order_by(Verification.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    appr = session.execute(
        select(Approval)
        .where(Approval.campaign_id == campaign_id)
        .order_by(Approval.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    last = session.execute(
        select(Event.seq)
        .where(Event.campaign_id == campaign_id)
        .order_by(Event.seq.desc())
        .limit(1)
    ).scalar_one_or_none()
    awaiting = c.status in ("verified", "needs_review", "needs_human")
    approved_art = appr.artifact_id if appr and appr.decision == "approve" else None
    return {
        "campaign_id": c.id,
        "business": c.business_name,
        "status": c.status,
        "stage": STAGES.get(c.status, c.status),
        "resting": _resting(request, session, c.id),
        "active_job_id": request.app.state.render_manager.active_job_for(c.id),
        "execution": _execution_view(latest_execution(session, c.id)),
        "plan": {
            "id": plan.id,
            "version": plan.plan_version,
            "strategy_source": plan.strategy_source,
            "reassignment": (plan.plan or {}).get("reassignment"),
        }
        if plan
        else None,
        "partners": {
            "producer": partner(plan.producer_id, "selected_producer"),
            "verifier": partner(plan.verifier_id, "selected_verifier"),
        }
        if plan
        else None,
        "artifact": {
            "id": art.id,
            "sha256": art.sha256,
            "template_id": art.template_id,
            "verification_status": art.verification_status,
            "preview_url": f"/api/artifacts/{art.id}/preview",
        }
        if art
        else None,
        "verification": {
            "id": ver.id,
            "verdict": ver.verdict,
            "category": ver.category,
            "explanation": ver.explanation,
            "artifact_id": ver.artifact_id,
            "ocr_min_confidence": ver.ocr_min_confidence,
        }
        if ver
        else None,
        "approval": {
            "required": awaiting,
            "decision": appr.decision if appr else None,
            "artifact_id": appr.artifact_id if appr else None,
            "acknowledged_uncertainty": appr.acknowledged_uncertainty if appr else None,
        },
        "release": {
            "eligible": c.status in ("approved", "released"),
            "released": c.status == "released",
            "url": f"/api/artifacts/{approved_art}/release"
            if approved_art and c.status in ("approved", "released")
            else None,
        },
        "next_actions": _next_actions(c.status, ver),
        "last_event_id": last,
    }


def _next_actions(status: str, ver: Verification | None) -> list[str]:
    actions = {
        "submitted": ["run"],
        "planning_failed": ["run"],
        "planned": ["run"],
        "render_failed": ["run"],
        "awaiting_verification": ["run"],
        "verified": ["approve", "reject"],
        "needs_review": ["approve (acknowledge_uncertainty)", "reject"],
        "needs_human": ["reject"],
        "approved": ["release"],
    }.get(status, [])
    return actions + (["cancel"] if status in CANCELLABLE else [])


@router.get("/api/campaigns/{campaign_id}/timeline")
def timeline(
    campaign_id: str,
    session: Annotated[Session, Depends(get_session)],
    after: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=2000),
) -> dict:
    """Historical events in order, in exactly the shape the stream sends (for recovery)."""
    _campaign(session, campaign_id)
    agents = _agents(session)
    state = state_at(session, campaign_id, after)
    out = []
    for ev in _events_after(session, campaign_id, after, limit):
        state = state_after(ev, state)
        out.append(event_view(ev, state, agents))
    return {
        "campaign_id": campaign_id,
        "after": after,
        "count": len(out),
        "next_after": out[-1]["id"] if out else after,
        "events": out,
    }


def _frame(view: dict) -> str:
    return f"id: {view['id']}\nevent: {view['type']}\ndata: {json.dumps(view)}\n\n"


@router.get("/api/campaigns/{campaign_id}/events/stream")
async def stream(
    campaign_id: str,
    request: Request,
    after: int = Query(0, ge=0, description="resume after this event id"),
    follow: bool = Query(True, description="false: send history and close"),
    close_on_idle: bool = Query(False, description="close once no automated work is pending"),
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    st = request.app.state
    with st.session_factory() as s:
        _campaign(s, campaign_id)
    start = int(last_event_id) if last_event_id and last_event_id.isdigit() else after

    async def gen():
        last = start
        with st.session_factory() as s:
            agents, state = _agents(s), state_at(s, campaign_id, last)
        yield f"retry: {int(st.settings.sse_retry_ms)}\n\n"
        beat = time.monotonic()
        while True:
            if await request.is_disconnected():
                return  # reader gone: nothing to clean up but this generator
            with st.session_factory() as s:
                rows = _events_after(s, campaign_id, last, 200)
                idle = not rows and _resting(request, s, campaign_id)
                status_now = s.get(Campaign, campaign_id).status
            for ev in rows:
                state = state_after(ev, state)
                if ev.actor not in agents:
                    with st.session_factory() as s:
                        agents = _agents(s)
                yield _frame(event_view(ev, state, agents))
                last = ev.seq
            if rows:
                beat = time.monotonic()
                continue
            if not follow or (close_on_idle and idle):
                end = {
                    "last_event_id": last,
                    "state": status_now,
                    "reason": "history" if not follow else "idle",
                }
                yield f"event: stream.end\ndata: {json.dumps(end)}\n\n"
                return
            if time.monotonic() - beat >= st.settings.sse_heartbeat_seconds:
                yield f": heartbeat {int(time.time())}\n\n"
                beat = time.monotonic()
            await asyncio.sleep(st.settings.sse_poll_seconds)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---- human control --------------------------------------------------------------------------
class ApproveIn(BaseModel):
    artifact_id: str | None = None
    artifact_sha256: str | None = None
    acknowledge_uncertainty: bool = False
    note: str = Field("", max_length=500)


class RejectIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)
    artifact_id: str | None = None


def _decision_artifact(s: Session, cid: str, artifact_id: str | None) -> str:
    if artifact_id:
        return artifact_id
    ver = s.execute(
        select(Verification)
        .where(Verification.campaign_id == cid)
        .order_by(Verification.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if ver is None or ver.artifact_id is None:
        raise HTTPException(409, {"code": "not_verified", "message": "Nothing awaits a decision"})
    return ver.artifact_id


@router.post("/api/campaigns/{campaign_id}/approve", status_code=201)
def approve_campaign(
    campaign_id: str,
    body: ApproveIn,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> dict:
    aid = _decision_artifact(session, campaign_id, body.artifact_id)
    return approve(
        campaign_id,
        ApprovalIn(
            artifact_id=aid,
            decision="approve",
            note=body.note,
            artifact_sha256=body.artifact_sha256,
            acknowledge_uncertainty=body.acknowledge_uncertainty,
        ),
        request,
        session,
    )


@router.post("/api/campaigns/{campaign_id}/reject", status_code=201)
def reject_campaign(
    campaign_id: str,
    body: RejectIn,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> dict:
    aid = _decision_artifact(session, campaign_id, body.artifact_id)
    return approve(
        campaign_id,
        ApprovalIn(artifact_id=aid, decision="reject", note=body.reason),
        request,
        session,
    )


class ProbationIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=300)


@router.post("/api/agents/{agent_ref}/probation")
def probation(
    agent_ref: str, body: ProbationIn, session: Annotated[Session, Depends(get_session)]
) -> dict:
    """Human review places a low-scored agent on supervised probation (no points granted)."""
    agent = get_agent(agent_ref, session)
    min_rep = 40.0
    if agent.reputation >= min_rep and agent.status == "active":
        raise CampaignError("not_needed", f"{agent.handle} is already eligible for discovery")
    reputation.grant_probation(session, agent, reason=body.reason, actor=HUMAN)
    session.commit()
    return {
        "agent_id": agent.id,
        "handle": agent.handle,
        "probation": True,
        "status": agent.status,
        "reputation": agent.reputation,
    }


async def cancel_campaign(request: Request, session: Session, cid: str, reason: str) -> dict:
    """Idempotent cancellation used by POST /cancel."""
    t0 = time.monotonic()
    campaign = _campaign(session, cid)
    previous = campaign.status
    if previous == "cancelled":
        return {
            "campaign_id": cid,
            "status": "cancelled",
            "previous_status": "cancelled",
            "already_cancelled": True,
            "render_job_cancelled": False,
            "stopped_ms": 0.0,
        }
    if previous not in CANCELLABLE or not transition_if(
        session, cid, previous, "cancelled", "OPERATOR"
    ):
        session.rollback()
        session.refresh(campaign)
        if campaign.status == "cancelled":
            return {
                "campaign_id": cid,
                "status": "cancelled",
                "already_cancelled": True,
                "previous_status": "cancelled",
                "render_job_cancelled": False,
                "stopped_ms": 0.0,
            }
        raise CampaignError(
            "illegal_transition", f"Cannot cancel a campaign in '{campaign.status}'"
        )
    eventlog.append(
        session,
        actor="OPERATOR",
        action="campaign.cancelled",
        outcome="cancelled",
        explanation=f"Cancelled by operator from '{previous}': {reason}. Work stops; "
        "evidence is kept; nothing will be released; no agent is penalised.",
        evidence_refs=[f"campaign:{cid}"],
        campaign_id=cid,
        data={"state": "cancelled", "previous_state": previous},
    )
    session.commit()
    stopped = await request.app.state.render_manager.cancel_campaign(cid)
    with request.app.state.session_factory() as s:  # e.g. approved -> cancelled after a decision
        sync_execution_stage(s, cid)
        s.commit()
    with request.app.state.session_factory() as s:
        ex = latest_execution(s, cid)
        if ex is not None and ex.status in ("running", "awaiting_human", "cancelled"):
            ex.status = "cancelled"
            ex.stage = "cancelled"
            ex.metrics = {
                **(ex.metrics or {}),
                "cancel_response_ms": round((time.monotonic() - t0) * 1000, 1),
            }
            s.commit()
    return {
        "campaign_id": cid,
        "status": "cancelled",
        "previous_status": previous,
        "already_cancelled": False,
        "render_job_cancelled": stopped,
        "stopped_ms": round((time.monotonic() - t0) * 1000, 1),
    }
