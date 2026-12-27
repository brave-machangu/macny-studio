"""Verification jobs and the coordinator's handling of verdicts.

Flow: producer --artifact.submit--> SENTINEL (verify) --verdict.issue--> ATLAS (accept_verdict)
ATLAS re-checks who sent the verdict before anything happens, then moves the campaign,
applies reputation (once per task) and, after confirmed incorrect work, makes at most one
automatic reassignment to a different producer.
"""

import asyncio

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.atlas import Atlas
from app.agents.sentinel import Sentinel, VerificationUnauthorized
from app.campaigns.service import transition_if
from app.core import eventlog, reputation
from app.core.discovery import Weights
from app.models import (
    Agent,
    Artifact,
    Campaign,
    CampaignPlan,
    Message,
    RenderJob,
    Verification,
    VerificationJob,
    utc_now_iso,
)
from app.render import ffmpeg

NEXT_STATUS = {"pass": "verified", "fail": "verification_failed", "needs_review": "needs_review"}
ARTIFACT_STATUS = {"pass": "verified", "fail": "failed", "needs_review": "needs_review"}
REASSIGNABLE = {"incorrect_facts", "poor_quality", "policy_violation"}


class VerdictRejected(ValueError):
    pass


async def run_verification_job(state, job_id: str, cancel: asyncio.Event) -> str | None:
    """Run one verification. Returns a render job id if a reassignment was started."""
    with state.session_factory() as s:
        job = s.get(VerificationJob, job_id)
        cid = job.campaign_id
        try:
            if cancel.is_set():
                raise ffmpeg.ProcessCancelled()
            job.status, job.started_at = "running", utc_now_iso()
            eventlog.append(
                s,
                actor=s.get(Agent, job.verifier_id).handle,
                action="verification.started",
                outcome="running",
                explanation="SENTINEL started independent inspection of the signed submission.",
                evidence_refs=[f"verification_job:{job_id}", f"artifact:{job.artifact_id}"],
                campaign_id=cid,
            )
            s.commit()
            sentinel = Sentinel(state, s.get(Agent, job.verifier_id))
            verification, cached = await sentinel.verify(s, job, cancel)
            job = s.get(VerificationJob, job_id)
            job.status, job.finished_at = "completed", utc_now_iso()
            job.verification_id = verification.id
            s.commit()
            if cached:
                eventlog.append(
                    s,
                    actor=sentinel.agent.handle,
                    action="verification.reused",
                    outcome=verification.verdict,
                    explanation="Same artifact bytes and policy were already "
                    "verified; stored verdict reused, no new effects.",
                    evidence_refs=[f"verification:{verification.id}"],
                    campaign_id=cid,
                )
                transition_if(s, cid, "verifying", NEXT_STATUS[verification.verdict], "SYSTEM")
                s.commit()
                return None
            return accept_verdict(state, s, verification.verdict_message_id, cancel)
        except ffmpeg.ProcessCancelled:
            s.rollback()
            s.expire_all()
            job = s.get(VerificationJob, job_id)
            job.status, job.finished_at = "cancelled", utc_now_iso()
            eventlog.append(
                s,
                actor="SENTINEL",
                action="verification.cancelled",
                outcome="cancelled",
                explanation="Verification stopped; no verdict, no reputation effect.",
                evidence_refs=[f"verification_job:{job_id}"],
                campaign_id=cid,
            )
            transition_if(s, cid, "verifying", "awaiting_verification", "SYSTEM")
            s.commit()
        except Exception as exc:  # noqa: BLE001 - recorded; infrastructure, not the producer
            s.rollback()
            s.expire_all()
            job = s.get(VerificationJob, job_id)
            job.status, job.finished_at = "failed", utc_now_iso()
            job.error = f"{type(exc).__name__}: {exc}"[:1000]
            unauthorized = isinstance(exc, VerificationUnauthorized)
            eventlog.append(
                s,
                actor="SENTINEL",
                action="verification.refused" if unauthorized else "verification.error",
                outcome="failed",
                explanation=job.error[:500],
                evidence_refs=[f"verification_job:{job_id}"],
                campaign_id=cid,
            )
            transition_if(s, cid, "verifying", "awaiting_verification", "SYSTEM")
            s.commit()
    return None


def _validate_verdict(s: Session, msg: Message | None) -> Verification:
    if msg is None or not msg.accepted or msg.type != "verdict.issue":
        raise VerdictRejected("not an accepted verdict.issue message")
    verification = s.get(Verification, msg.payload.get("verification_id"))
    if verification is None:
        raise VerdictRejected("verdict refers to an unknown verification")
    if verification.verdict_message_id != msg.row_id:
        raise VerdictRejected("verdict message is not the one recorded for this verification")
    if msg.payload.get("record_sha256") != verification.record_sha256:
        raise VerdictRejected("verdict payload does not match the stored evidence")
    artifact = s.get(Artifact, verification.artifact_id)
    plan = s.get(CampaignPlan, artifact.plan_id)
    producer, verifier = s.get(Agent, artifact.producer_id), s.get(Agent, msg.sender_id)
    if (
        verifier is None
        or verifier.id != plan.verifier_id
        or verifier.id != verification.verifier_id
    ):
        raise VerdictRejected("verdict not sent by the campaign's selected verifier")
    if verifier.id == producer.id:
        raise VerdictRejected("self-verification is not accepted")
    if verifier.owner_id == producer.owner_id:
        raise VerdictRejected("verifier and producer share an owner")
    planner = s.get(Agent, plan.planner_id)
    if msg.recipient != planner.handle:
        raise VerdictRejected("verdict not addressed to the campaign coordinator")
    return verification


def accept_verdict(state, s: Session, message_row_id: str, cancel=None) -> str | None:
    """Coordinator (ATLAS) consumes a signed verdict exactly once."""
    msg = s.get(Message, message_row_id)
    try:
        verification = _validate_verdict(s, msg)
    except VerdictRejected as exc:
        eventlog.append(
            s,
            actor="ATLAS",
            action="verdict.rejected",
            outcome="rejected",
            explanation=str(exc),
            evidence_refs=[f"message:{message_row_id}"],
            campaign_id=msg.campaign_id if msg else None,
        )
        s.commit()
        raise
    if verification.consequences_applied:
        return None  # replay of an already-processed verdict: no second effect
    st = state.settings
    artifact = s.get(Artifact, verification.artifact_id)
    campaign = s.get(Campaign, verification.campaign_id)
    producer = s.get(Agent, verification.producer_id)
    verdict, category = verification.verdict, verification.category
    artifact.verification_status = ARTIFACT_STATUS[verdict]
    moved = transition_if(s, campaign.id, "verifying", NEXT_STATUS[verdict], "ATLAS")
    s.refresh(campaign)
    verification.consequences_applied = True
    if not moved and campaign.status == "cancelled":
        eventlog.append(
            s,
            actor="ATLAS",
            action="verdict.recorded",
            outcome=verdict,
            explanation="Campaign was cancelled during verification: verdict kept "
            "as evidence, no reputation effect.",
            evidence_refs=[f"verification:{verification.id}"],
            campaign_id=campaign.id,
        )
        s.commit()
        return None

    task = f"artifact:{artifact.id}"
    vid = verification.id
    apply = lambda rule, why: reputation.apply(  # noqa: E731
        s,
        agent_id=producer.id,
        rule_id=rule,
        evidence_id=vid,
        task_ref=task,
        campaign_id=campaign.id,
        explanation=why,
    )
    recent = reputation.recent_verdicts(s, producer.id, 3)  # includes this verdict
    if verdict == "pass":
        apply("QA_PASS", "artifact passed independent verification")
        if len(recent) >= 2 and recent[1] == "fail":
            apply("RECOVERY_BONUS", "verified pass after the previous verified failure")
    elif verdict == "fail" and category in ("incorrect_facts", "poor_quality"):
        apply("QA_FAIL", verification.explanation or "verified failure")
        if category == "incorrect_facts":
            apply("QA_FAIL_FACTS", "wrong or missing commercial facts on screen")
        if recent.count("fail") >= 2:
            apply("REPEATED_FAILURE", f"{recent.count('fail')} failures in last {len(recent)}")
    elif verdict == "fail" and category == "policy_violation":
        apply("POLICY_VIOLATION", verification.explanation or "identity/campaign mismatch")
    # needs_review / integrity / infrastructure: deliberately no effect (reputation.NO_EFFECT)
    s.refresh(producer)
    reputation.enforce_suspension(
        s,
        producer,
        below=st.reputation_suspend_below,
        consecutive_fails=st.reputation_consecutive_fail_suspend,
        evidence_ref=f"verification:{vid}",
    )
    reputation.settle_probation(
        s,
        producer,
        verdict=verdict,
        min_reputation=st.discovery_min_reputation,
        evidence_ref=f"verification:{vid}",
    )
    if moved and verdict in ("pass", "needs_review"):
        eventlog.append(
            s,
            actor="ATLAS",
            action="approval.requested",
            outcome="waiting",
            explanation=(
                "Verified artifact" if verdict == "pass" else "Inconclusive verification: artifact"
            )
            + " awaits an explicit human decision; nothing is released automatically.",
            evidence_refs=[f"verification:{vid}", f"artifact:{artifact.id}"],
            campaign_id=campaign.id,
            data={
                "state": NEXT_STATUS[verdict],
                "artifact_id": artifact.id,
                "artifact_sha256": verification.artifact_sha256,
            },
        )
    s.commit()

    if verdict == "fail":
        return _after_failure(state, s, campaign, artifact, verification, cancel)
    return None


def _after_failure(state, s, campaign, artifact, verification, cancel=None) -> str | None:
    st = state.settings
    plan = s.get(CampaignPlan, artifact.plan_id)
    plans = (
        s.execute(select(CampaignPlan).where(CampaignPlan.campaign_id == campaign.id))
        .scalars()
        .all()
    )
    used = sum(1 for p in plans if (p.plan or {}).get("reassignment"))
    reason = None
    if verification.category not in REASSIGNABLE:
        reason = f"{verification.category} failure needs a human decision"
    elif used >= st.max_auto_reassignments:
        reason = f"automatic reassignment limit ({st.max_auto_reassignments}) reached"
    new_plan = None
    if reason is None:  # the reassignment itself is a visible, cancellable stage
        if not transition_if(s, campaign.id, "verification_failed", "reassigning", "ATLAS"):
            s.commit()
            return None  # cancelled meanwhile
        s.commit()
        if cancel is not None and cancel.is_set():
            return None
        failed = sorted(
            set(
                s.execute(
                    select(Verification.producer_id).where(
                        Verification.campaign_id == campaign.id, Verification.verdict == "fail"
                    )
                ).scalars()
            )
        )
        atlas = Atlas(
            s,
            s.get(Agent, plan.planner_id),
            None,
            Weights(
                st.discovery_weight_fit,
                st.discovery_weight_reputation,
                st.discovery_weight_success,
                st.discovery_weight_workload,
            ),
            st.discovery_min_reputation,
            st.discovery_success_prior,
        )
        new_plan = atlas.reassign(
            campaign,
            plan,
            exclude_producer_ids=failed,
            reason=f"{verification.category}: {verification.explanation}"[:300],
            evidence_ref=f"verification:{verification.id}",
        )
        if new_plan is None:
            reason = "no other eligible producer"
    from_state = (
        "reassigning"
        if s.get(Campaign, campaign.id, populate_existing=True).status == "reassigning"
        else "verification_failed"
    )
    if new_plan is None:
        transition_if(s, campaign.id, from_state, "needs_human", "ATLAS")
        eventlog.append(
            s,
            actor="ATLAS",
            action="campaign.needs_human",
            outcome="blocked",
            explanation=f"Human intervention required: {reason}.",
            evidence_refs=[f"verification:{verification.id}"],
            campaign_id=campaign.id,
        )
        s.commit()
        return None
    if not transition_if(s, campaign.id, "reassigning", "rendering", "ATLAS"):
        s.commit()  # cancelled during reassignment: the new plan stays as evidence, no render
        return None
    job = RenderJob(campaign_id=campaign.id, plan_id=new_plan.id, producer_id=new_plan.producer_id)
    s.add(job)
    s.flush()
    eventlog.append(
        s,
        actor="ATLAS",
        action="render.queued",
        outcome="queued",
        explanation="Automatic reassignment render (1 of 1 allowed).",
        evidence_refs=[f"render_job:{job.id}", f"plan:{new_plan.id}"],
        campaign_id=campaign.id,
    )
    s.commit()
    return job.id


def recover_verifications(state) -> dict:
    """Startup: finish verdicts that were stored but not yet consumed (crash between the two
    commits), then reset interrupted verification jobs. Never re-applies effects."""
    resumed, interrupted, renders = [], [], []
    with state.session_factory() as s:
        pending = (
            s.execute(
                select(Verification).where(
                    Verification.verdict_message_id.is_not(None),
                    Verification.consequences_applied.is_(False),
                )
            )
            .scalars()
            .all()
        )
        for v in pending:
            render_job = accept_verdict(state, s, v.verdict_message_id)
            resumed.append(v.id)
            if render_job:
                renders.append(render_job)
        jobs = (
            s.execute(
                select(VerificationJob).where(VerificationJob.status.in_(("queued", "running")))
            )
            .scalars()
            .all()
        )
        for job in jobs:
            job.status, job.finished_at = "failed", utc_now_iso()
            job.error = "interrupted: service restarted before verification finished"
            transition_if(s, job.campaign_id, "verifying", "awaiting_verification", "SYSTEM")
            eventlog.append(
                s,
                actor="SYSTEM",
                action="verification.interrupted",
                outcome="failed",
                explanation=job.error + " (no verdict, no reputation effect)",
                evidence_refs=[f"verification_job:{job.id}"],
                campaign_id=job.campaign_id,
            )
            interrupted.append(job.id)
        s.commit()
    return {
        "resumed_verdicts": resumed,
        "interrupted_verifications": interrupted,
        "reassignment_renders": renders,
    }
