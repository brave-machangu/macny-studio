"""Review validation. Reviews are *feedback*, never a source of reputation points.

Four kinds of signal are kept apart:
- verified task outcome: SENTINEL's signed verdict on a real artifact (the only thing that
  creates task history and moves a producer's score, see ``reputation.RULES``);
- independent verification evidence: the stored verification record behind that verdict;
- agent feedback: a signed ``review.submit`` from an agent (this module);
- human feedback: a note from the operator who decided the campaign (this module).

Every check below is a deterministic lookup in persisted rows. Two outcomes are distinct:
- ``misconduct`` = a *proven* false or conflicted claim in a review the reviewer signed
  (not a participant of the task it names, a task that does not exist, a self-review, a review
  of an agent with the same owner). Only these cost the *reviewer* ``FAKE_REVIEW``.
- ``flags`` = suspicious patterns (bursts, owner clusters, rating contradicting the verified
  outcome, no task history). Recorded for humans; they never change a score on their own.
The reviewed agent's score is never changed by any review, positive or negative.
"""

from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core import eventlog, reputation
from app.core.bus import Envelope, MessageBus
from app.models import (
    Agent,
    Approval,
    Artifact,
    CampaignPlan,
    Message,
    Review,
    Verification,
)

HUMAN = "HUMAN_OPERATOR"
BURST_WINDOW_SECONDS = 120
BURST_MIN_REVIEWS = 3  # this review plus at least two others about the same subject


class ReviewError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def task_facts(s: Session, task_ref: str) -> dict:
    """What the records say about the task a review names (artifact id)."""
    art = s.get(Artifact, task_ref)
    if art is None:
        return {"exists": False}
    plan = s.get(CampaignPlan, art.plan_id)
    vers = s.execute(select(Verification).where(Verification.artifact_id == art.id)).scalars()
    vers = list(vers)
    done = [v for v in vers if v.consequences_applied]
    humans = s.execute(select(Approval).where(Approval.artifact_id == art.id)).scalars().all()
    participants = {art.producer_id, plan.planner_id if plan else None}
    participants |= {v.verifier_id for v in vers}
    return {
        "exists": True,
        "campaign_id": art.campaign_id,
        "participants": {p for p in participants if p},
        "outcome": done[-1].verdict if done else None,
        "verification_id": done[-1].id if done else None,
        "human_decided": bool(humans),
    }


def _flags(
    s: Session,
    subject: Agent,
    reviewer_owner: str | None,
    rating: int,
    facts: dict,
    reviewer_id: str | None,
) -> list[str]:
    flags = []
    now = datetime.now(UTC)
    recent = [
        r
        for r in s.execute(select(Review).where(Review.subject_id == subject.id)).scalars()
        if (now - _ts(r.created_at)).total_seconds() <= BURST_WINDOW_SECONDS
    ]
    if len(recent) + 1 >= BURST_MIN_REVIEWS:
        flags.append("burst_of_reviews")
    if reviewer_owner and any(
        (a := s.get(Agent, r.reviewer_ref)) is not None and a.owner_id == reviewer_owner
        for r in recent
        if r.reviewer_ref != reviewer_id
    ):
        flags.append("coordinated_owner_cluster")
    outcome = facts.get("outcome")
    if (outcome == "fail" and rating >= 4) or (outcome == "pass" and rating <= 2):
        flags.append("rating_contradicts_verified_outcome")
    if reviewer_id and not _has_task_history(s, reviewer_id):
        flags.append("reviewer_has_no_task_history")
    return flags


def _has_task_history(s: Session, agent_id: str) -> bool:
    worked = s.execute(
        select(Verification.id)
        .where(or_(Verification.producer_id == agent_id, Verification.verifier_id == agent_id))
        .limit(1)
    ).first()
    planned = s.execute(
        select(CampaignPlan.id).where(CampaignPlan.planner_id == agent_id).limit(1)
    ).first()
    return bool(worked or planned)


def evaluate(
    s: Session, *, source: str, reviewer: Agent | None, subject: Agent, task_ref: str, rating: int
) -> tuple[list[str], list[str], dict]:
    """Return (rejection reasons, proven misconduct, task facts)."""
    facts = task_facts(s, task_ref)
    reasons: list[str] = []
    misconduct: list[str] = []
    if not facts["exists"]:
        reasons.append("no_such_task")
        misconduct.append("claims_nonexistent_task")
        return reasons, (misconduct if source == "agent" else []), facts
    if facts["outcome"] is None:
        reasons.append("no_authoritative_outcome")  # not misconduct: the task is unfinished
    if subject.id not in facts["participants"]:
        reasons.append("subject_not_participant")
    if source == "human":
        if not facts["human_decided"]:
            reasons.append("no_human_decision_on_task")
        return reasons, [], facts
    if reviewer.id == subject.id:
        reasons.append("self_review")
        misconduct.append("self_review")
    elif reviewer.owner_id == subject.owner_id:
        reasons.append("owner_conflict")
        misconduct.append("owner_conflict")
    if reviewer.id not in facts["participants"]:
        reasons.append("reviewer_not_participant")
        misconduct.append("claims_participation_without_record")
    return reasons, misconduct, facts


def _duplicate(s: Session, reviewer_ref: str, subject_id: str, task_ref: str) -> Review | None:
    """An earlier review that already counts: accepted, or rejected *with* proven misconduct
    (so the consequence is never doubled). A review refused only for a condition that can
    change (e.g. no human decision yet) does not block a later, valid resubmission."""
    rows = s.execute(
        select(Review).where(
            Review.reviewer_ref == reviewer_ref,
            Review.subject_id == subject_id,
            Review.task_ref == task_ref,
        )
    ).scalars()
    return next((r for r in rows if r.status == "accepted" or r.misconduct), None)


def record(
    s: Session,
    *,
    source: str,
    reviewer: Agent | None,
    subject: Agent,
    task_ref: str,
    rating: int,
    comment: str,
    message_row_id: str | None = None,
) -> Review:
    """Validate and persist one review in the caller's transaction (caller commits)."""
    reviewer_ref = reviewer.id if reviewer else HUMAN
    handle = reviewer.handle if reviewer else HUMAN
    first = _duplicate(s, reviewer_ref, subject.id, task_ref)
    reasons, misconduct, facts = evaluate(
        s, source=source, reviewer=reviewer, subject=subject, task_ref=task_ref, rating=rating
    )
    if first is not None:
        reasons = ["duplicate_review", *reasons]
        misconduct = []  # the first submission already carries any consequence
    flags = _flags(
        s,
        subject,
        reviewer.owner_id if reviewer else None,
        rating,
        facts,
        reviewer.id if reviewer else None,
    )
    row = Review(
        source=source,
        reviewer_ref=reviewer_ref,
        reviewer_handle=handle,
        subject_id=subject.id,
        campaign_id=facts.get("campaign_id"),
        task_ref=task_ref,
        rating=rating,
        comment=comment[:500],
        message_row_id=message_row_id,
        status="rejected" if reasons else "accepted",
        reasons=reasons,
        misconduct=misconduct,
        flags=flags,
        task_outcome=facts.get("outcome"),
        reputation_effect=0.0,
    )
    s.add(row)
    s.flush()
    _log(s, row, subject)
    if misconduct and reviewer is not None:
        reputation.apply(
            s,
            agent_id=reviewer.id,
            rule_id="FAKE_REVIEW",
            evidence_id=row.id,
            task_ref=f"review:{subject.id}:{task_ref}",
            campaign_id=row.campaign_id,
            explanation=f"review of {subject.handle}: {', '.join(misconduct)}",
        )
    return row


def _log(s: Session, row: Review, subject: Agent) -> None:
    kind = "human feedback" if row.source == "human" else "agent review"
    if row.status == "accepted":
        text = (
            f"{kind.capitalize()} by {row.reviewer_handle} of {subject.handle} "
            f"({row.rating}★) accepted as feedback; verified outcome "
            f"'{row.task_outcome}'. Reputation effect: none (only verified work scores)."
        )
    else:
        text = (
            f"{kind.capitalize()} by {row.reviewer_handle} of {subject.handle} "
            f"({row.rating}★) rejected: {', '.join(row.reasons)}. "
            + (
                f"Proven misconduct: {', '.join(row.misconduct)}. "
                if row.misconduct
                else "No misconduct proven. "
            )
            + f"{subject.handle}'s reputation is unaffected."
        )
    if row.flags:
        text += f" Suspicious (no effect by itself): {', '.join(row.flags)}."
    eventlog.append(
        s,
        actor=row.reviewer_handle,
        action=f"review.{row.status}",
        outcome=row.status,
        explanation=text[:500],
        evidence_refs=[f"review:{row.id}"]
        + ([f"message:{row.message_row_id}"] if row.message_row_id else []),
        campaign_id=row.campaign_id,
        data={
            "source": row.source,
            "subject": subject.handle,
            "rating": row.rating,
            "reasons": row.reasons,
            "misconduct": row.misconduct,
            "flags": row.flags,
            "task_ref": row.task_ref,
            "task_outcome": row.task_outcome,
            "reputation_effect": 0.0,
        },
    )


def submit_agent_review(s: Session, bus: MessageBus, env: Envelope):
    """Signed ``review.submit`` → bus (identity, permission, replay) → validation.
    Returns (BusResult, Review | None)."""
    if env.type != "review.submit":
        raise ReviewError("wrong_type", "Only review.submit envelopes are reviews")
    result = bus.submit(env)  # commits; rejections already produced an incident
    if not result.accepted:
        return result, None
    msg = s.get(Message, result.message_row_id)
    reviewer = s.get(Agent, msg.sender_id)
    p = env.payload
    subject = s.execute(select(Agent).where(Agent.handle == p.get("subject"))).scalar_one_or_none()
    rating = p.get("rating")
    if subject is None or not isinstance(rating, int) or not 1 <= rating <= 5:
        raise ReviewError("invalid_review", "payload needs subject handle and rating 1..5")
    row = record(
        s,
        source="agent",
        reviewer=reviewer,
        subject=subject,
        task_ref=str(p.get("task_ref", "")),
        rating=rating,
        comment=str(p.get("comment", "")),
        message_row_id=msg.row_id,
    )
    s.commit()
    return result, row


def view(r: Review, s: Session) -> dict:
    subject = s.get(Agent, r.subject_id)
    return {
        "id": r.id,
        "source": r.source,
        "reviewer": r.reviewer_handle,
        "subject": subject.handle if subject else r.subject_id,
        "task_ref": r.task_ref,
        "campaign_id": r.campaign_id,
        "rating": r.rating,
        "comment": r.comment,
        "status": r.status,
        "reasons": r.reasons,
        "misconduct": r.misconduct,
        "flags": r.flags,
        "task_outcome": r.task_outcome,
        "reputation_effect": r.reputation_effect,
        "created_at": r.created_at,
    }
