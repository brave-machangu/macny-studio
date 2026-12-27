"""Verification, human approval, release and reputation endpoints.

Rendering, verification and approval are separate steps. Release requires all of: the exact
artifact bytes were verified (PASS, or NEEDS_REVIEW explicitly acknowledged by a human), the file
is unchanged since then, the campaign is approved and not cancelled. FAIL is never releasable.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.agents import get_agent
from app.api.deps import get_session
from app.campaigns.service import CampaignError, transition_if
from app.core import eventlog, reputation
from app.models import (
    Agent,
    Approval,
    Artifact,
    Campaign,
    CampaignPlan,
    ReputationEvent,
    Verification,
    VerificationJob,
)
from app.production.manager import create_verification_job
from app.production.orchestrator import record_human_decision, sync_execution_stage
from app.production.pipeline import file_sha256

router = APIRouter(tags=["verification"])
HUMAN = "HUMAN_OPERATOR"


class VerificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    campaign_id: str
    artifact_id: str | None
    artifact_sha256: str | None
    producer_id: str
    verifier_id: str
    verdict: str
    category: str | None
    explanation: str | None
    ocr_min_confidence: float | None
    record_sha256: str | None
    submission_message_id: str | None
    verdict_message_id: str | None
    consequences_applied: bool | None
    duration_ms: int | None
    created_at: str
    record: dict | None = None


class VerificationJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    campaign_id: str
    artifact_id: str
    verifier_id: str
    status: str
    error: str | None
    verification_id: str | None
    created_at: str
    started_at: str | None
    finished_at: str | None


class ApprovalIn(BaseModel):
    artifact_id: str
    artifact_sha256: str | None = Field(None, description="optional: bind to these exact bytes")
    decision: Literal["approve", "reject"]
    note: str = Field("", max_length=500)
    acknowledge_uncertainty: bool = False


class ReasonIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=300)


class ReputationEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    rule_id: str
    category: str
    previous_score: float
    delta: float
    new_score: float
    evidence_type: str
    evidence_id: str
    task_ref: str
    campaign_id: str | None
    explanation: str
    created_at: str


def _get(session: Session, model, key: str, name: str):
    row = session.get(model, key)
    if row is None:
        raise HTTPException(404, {"code": "not_found", "message": f"{name} {key} not found"})
    return row


def _latest_verification(session: Session, artifact_id: str) -> Verification | None:
    return session.execute(
        select(Verification)
        .where(Verification.artifact_id == artifact_id)
        .order_by(Verification.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def _conflict(code: str, message: str) -> HTTPException:
    return HTTPException(409, {"code": code, "message": message})


# ---- verification ---------------------------------------------------------------------------
@router.post("/api/artifacts/{artifact_id}/verify", status_code=202)
async def request_verification(
    artifact_id: str, request: Request, session: Annotated[Session, Depends(get_session)]
) -> dict:
    """Queue SENTINEL for an artifact awaiting verification (normally automatic)."""
    artifact = _get(session, Artifact, artifact_id, "artifact")
    manager = request.app.state.render_manager
    if manager.active_job_for(artifact.campaign_id):
        raise _conflict("job_in_progress", "A render or verification is already running")
    job_id = create_verification_job(session, artifact)
    if job_id is None:
        campaign = session.get(Campaign, artifact.campaign_id)
        raise _conflict(
            "illegal_transition", f"Campaign is '{campaign.status}', not awaiting verification"
        )
    manager.start_verification(job_id, artifact.campaign_id)
    return {"verification_job_id": job_id, "status": "queued"}


@router.get("/api/verification-jobs/{job_id}", response_model=VerificationJobOut)
def get_verification_job(job_id: str, session: Annotated[Session, Depends(get_session)]):
    return _get(session, VerificationJob, job_id, "verification job")


@router.get("/api/verifications/{verification_id}", response_model=VerificationOut)
def get_verification(verification_id: str, session: Annotated[Session, Depends(get_session)]):
    return _get(session, Verification, verification_id, "verification")


@router.get("/api/artifacts/{artifact_id}/verifications", response_model=list[VerificationOut])
def artifact_verifications(artifact_id: str, session: Annotated[Session, Depends(get_session)]):
    _get(session, Artifact, artifact_id, "artifact")
    rows = (
        session.execute(
            select(Verification)
            .where(Verification.artifact_id == artifact_id)
            .order_by(Verification.created_at)
        )
        .scalars()
        .all()
    )
    return [VerificationOut.model_validate(r).model_copy(update={"record": None}) for r in rows]


# ---- human approval -------------------------------------------------------------------------
@router.post("/api/campaigns/{campaign_id}/approval", status_code=201)
def approve(
    campaign_id: str,
    body: ApprovalIn,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> dict:
    st = request.app.state.settings
    campaign = _get(session, Campaign, campaign_id, "campaign")
    artifact = _get(session, Artifact, body.artifact_id, "artifact")
    if artifact.campaign_id != campaign.id:
        raise _conflict("wrong_campaign", "Artifact does not belong to this campaign")
    ver = _latest_verification(session, artifact.id)
    if ver is None:
        raise _conflict("not_verified", "Artifact has not been independently verified")
    if ver.verdict == "fail" and body.decision == "approve":
        raise _conflict(
            "verification_failed",
            "A failed artifact cannot be approved; a human may only reject it",
        )
    if body.decision == "reject" and len(body.note.strip()) < 3:
        raise _conflict("reason_required", "A rejection must record a reason (note)")
    allowed = ("verified", "needs_review") + (("needs_human",) if body.decision == "reject" else ())
    if campaign.status not in allowed:
        raise _conflict("illegal_transition", f"Campaign is '{campaign.status}'")
    if body.artifact_sha256 and body.artifact_sha256 != ver.artifact_sha256:
        raise _conflict(
            "artifact_mismatch", "The decision names different bytes than were verified"
        )
    if (
        body.decision == "approve"
        and ver.verdict == "needs_review"
        and not body.acknowledge_uncertainty
    ):
        raise _conflict(
            "uncertainty_not_acknowledged",
            "Verification was inconclusive; set acknowledge_uncertainty after "
            "reviewing the evidence: " + (ver.explanation or ""),
        )
    current = file_sha256(st.data_dir / artifact.file_path)
    if current != ver.artifact_sha256 and body.decision == "approve":
        raise _conflict("integrity_failure", "File changed since verification; re-verify")
    approval = Approval(
        campaign_id=campaign.id,
        artifact_id=artifact.id,
        artifact_sha256=current,
        verification_id=ver.id,
        decision=body.decision,
        acknowledged_uncertainty=body.acknowledge_uncertainty,
        note=body.note,
        actor=HUMAN,
    )
    session.add(approval)
    session.flush()
    new_status = "approved" if body.decision == "approve" else "human_rejected"
    if not transition_if(session, campaign.id, campaign.status, new_status, HUMAN):
        session.rollback()
        raise _conflict("illegal_transition", "Campaign changed state; reload and retry")
    artifact.verification_status = "approved" if body.decision == "approve" else "rejected_by_human"
    eventlog.append(
        session,
        actor=HUMAN,
        action=f"artifact.{body.decision}d",
        outcome=new_status,
        explanation=f"Human {body.decision}d artifact (verdict {ver.verdict}"
        + (", uncertainty acknowledged" if body.acknowledge_uncertainty else "")
        + f"). {body.note}".strip(),
        evidence_refs=[f"approval:{approval.id}", f"verification:{ver.id}"],
        campaign_id=campaign.id,
        data={
            "state": new_status,
            "artifact_id": artifact.id,
            "artifact_sha256": current,
            "verdict": ver.verdict,
            "decision": body.decision,
        },
    )
    record_human_decision(session, campaign.id, body.decision)
    rewarded = []
    if body.decision == "approve" and ver.verdict == "pass":  # uncertain work earns nothing
        plan = session.get(CampaignPlan, artifact.plan_id)
        for agent_id in (plan.planner_id, ver.verifier_id):
            row = reputation.apply(
                session,
                agent_id=agent_id,
                rule_id="CAMPAIGN_DELIVERED",
                evidence_id=approval.id,
                task_ref=f"artifact:{artifact.id}",
                campaign_id=campaign.id,
                explanation="verified campaign approved by a human",
            )
            if row:
                rewarded.append(row.id)
    session.commit()
    return {
        "approval_id": approval.id,
        "campaign_status": new_status,
        "verification_id": ver.id,
        "verdict": ver.verdict,
        "reputation_events": rewarded,
    }


@router.get("/api/artifacts/{artifact_id}/release")
def release(
    artifact_id: str, request: Request, session: Annotated[Session, Depends(get_session)]
) -> FileResponse:
    st = request.app.state.settings
    artifact = _get(session, Artifact, artifact_id, "artifact")
    campaign = session.get(Campaign, artifact.campaign_id)
    approval = session.execute(
        select(Approval)
        .where(Approval.artifact_id == artifact.id, Approval.decision == "approve")
        .order_by(Approval.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    ver = session.get(Verification, approval.verification_id) if approval else None
    if approval is None or ver is None or ver.verdict == "fail":
        raise HTTPException(
            403,
            {
                "code": "not_released",
                "message": "Only verified, human-approved artifacts are "
                "released. Use /preview for labelled previews.",
            },
        )
    if campaign.status not in ("approved", "released"):
        raise HTTPException(
            403, {"code": "not_released", "message": f"Campaign is '{campaign.status}'"}
        )
    path = st.data_dir / artifact.file_path
    if (
        not path.is_file()
        or file_sha256(path) != approval.artifact_sha256
        or approval.artifact_sha256 != ver.artifact_sha256
    ):
        raise _conflict("integrity_failure", "File differs from the verified, approved bytes")
    if transition_if(session, campaign.id, "approved", "released", HUMAN):  # first delivery
        eventlog.append(
            session,
            actor=HUMAN,
            action="campaign.released",
            outcome="released",
            explanation="The human-approved, verified artifact was delivered "
            f"(sha256 {approval.artifact_sha256[:12]}…).",
            evidence_refs=[
                f"approval:{approval.id}",
                f"verification:{ver.id}",
                f"artifact:{artifact.id}",
            ],
            campaign_id=campaign.id,
            data={
                "state": "released",
                "artifact_id": artifact.id,
                "artifact_sha256": approval.artifact_sha256,
            },
        )
        sync_execution_stage(session, campaign.id)
        session.commit()
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=f"{campaign.id}-{artifact.id}.mp4",
        headers={
            "X-Verification-Id": ver.id,
            "X-Approval-Id": approval.id,
            "X-Verification-Status": ver.verdict,
            "X-Artifact-SHA256": approval.artifact_sha256,
        },
    )


# ---- reputation and suspension --------------------------------------------------------------
@router.get("/api/agents/{agent_ref}/reputation")
def agent_reputation(agent_ref: str, session: Annotated[Session, Depends(get_session)]) -> dict:
    agent = get_agent(agent_ref, session)
    rows = reputation.ledger(session, agent.id)
    return {
        "agent_id": agent.id,
        "handle": agent.handle,
        "score": agent.reputation,
        "status": agent.status,
        "neutral_start": reputation.NEUTRAL,
        "ledger": [ReputationEventOut.model_validate(r).model_dump() for r in rows],
    }


@router.get("/api/agents/{agent_ref}/reputation/verify")
def verify_reputation(agent_ref: str, session: Annotated[Session, Depends(get_session)]) -> dict:
    agent = get_agent(agent_ref, session)
    r = reputation.recompute(session, agent.id)
    return {
        "agent_id": r.agent_id,
        "handle": r.handle,
        "stored": r.stored,
        "recomputed": r.recomputed,
        "entries": r.entries,
        "chain_ok": r.chain_ok,
        "consistent": r.ok,
    }


@router.get("/api/reputation/rules")
def reputation_rules() -> dict:
    return {
        "rules": {
            k: {
                "delta": r.delta,
                "category": r.category,
                "evidence_type": r.evidence_type,
                "description": r.description,
            }
            for k, r in reputation.RULES.items()
        },
        "no_effect": reputation.NO_EFFECT,
    }


def _set_status(session: Session, agent: Agent, status: str, reason: str) -> dict:
    previous = agent.status
    if status == "active" and previous != "suspended":
        raise CampaignError("illegal_transition", f"Agent is '{previous}', not suspended")
    agent.status = status
    eventlog.append(
        session,
        actor=HUMAN,
        action=f"agent.{'reinstated' if status == 'active' else 'suspended'}",
        outcome=status,
        explanation=f"{agent.handle}: {previous} → {status} by human review: {reason}. "
        "Reputation score and history unchanged.",
        evidence_refs=[f"agent:{agent.id}"],
        campaign_id=None,
    )
    session.commit()
    return {
        "agent_id": agent.id,
        "handle": agent.handle,
        "status": status,
        "previous_status": previous,
        "reputation": agent.reputation,
    }


@router.post("/api/agents/{agent_ref}/suspend")
def suspend(agent_ref: str, body: ReasonIn, session: Annotated[Session, Depends(get_session)]):
    return _set_status(session, get_agent(agent_ref, session), "suspended", body.reason)


@router.post("/api/agents/{agent_ref}/reinstate")
def reinstate(agent_ref: str, body: ReasonIn, session: Annotated[Session, Depends(get_session)]):
    """Human review lifts a suspension. It never edits the score: a reinstated agent with a low
    score is still filtered by discovery's minimum reputation until it earns verified work."""
    return _set_status(session, get_agent(agent_ref, session), "active", body.reason)


__all__ = ["router", "ReputationEvent"]
