"""Phase 6: bus ingress for signed envelopes, reviews/feedback, and security incidents.

Agents talk only through the message bus; this router is just an HTTP door to it (loopback
only). A message is accepted only with a valid signature from the registered key of the
claimed sender, inside the time window, not replayed, and within the sender's permissions.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.agents import get_agent
from app.api.deps import get_session
from app.core import reviews
from app.core.bus import Envelope, MessageBus
from app.models import Agent, Campaign, Review, SecurityIncident

router = APIRouter(tags=["trust"])


def _incidents_for(s: Session, message_row_id: str) -> list[dict]:
    rows = s.execute(
        select(SecurityIncident).where(SecurityIncident.message_row_id == message_row_id)
    ).scalars()
    return [incident_view(s, r) for r in rows]


def incident_view(s: Session, r: SecurityIncident) -> dict:
    who = s.get(Agent, r.attributed_agent_id) if r.attributed_agent_id else None
    return {
        "id": r.id,
        "kind": r.kind,
        "claimed_identity": r.claimed_identity,
        "attributed_to": who.handle if who else None,
        "attribution": r.attribution,
        "message_row_id": r.message_row_id,
        "campaign_id": r.campaign_id,
        "details": r.details,
        "created_at": r.created_at,
    }


@router.post("/api/messages")
def submit_message(env: Envelope, session: Annotated[Session, Depends(get_session)]) -> dict:
    """Submit one signed envelope to the bus. Rejections are 200 with ``accepted: false`` and
    the incident(s) they produced: refusing is the system working, not an HTTP error."""
    if env.type == "review.submit":
        raise HTTPException(422, {"code": "use_reviews", "message": "POST /api/reviews"})
    result = MessageBus(session).submit(env)
    return {
        "accepted": result.accepted,
        "reason": result.reason,
        "message_row_id": result.message_row_id,
        "event_seq": result.event_seq,
        "incidents": _incidents_for(session, result.message_row_id),
    }


@router.post("/api/reviews")
def submit_review(env: Envelope, session: Annotated[Session, Depends(get_session)]) -> dict:
    """Signed agent review. Accepted reviews are feedback only (reputation effect 0)."""
    try:
        result, row = reviews.submit_agent_review(session, MessageBus(session), env)
    except reviews.ReviewError as exc:
        raise HTTPException(422, {"code": exc.code, "message": str(exc)}) from exc
    if row is None:
        return {
            "message_accepted": False,
            "reason": result.reason,
            "review": None,
            "message_row_id": result.message_row_id,
            "incidents": _incidents_for(session, result.message_row_id),
        }
    return {
        "message_accepted": True,
        "reason": None,
        "message_row_id": result.message_row_id,
        "review": reviews.view(row, session),
    }


class FeedbackIn(BaseModel):
    subject: str = Field(..., description="agent handle the feedback is about")
    artifact_id: str
    rating: int = Field(..., ge=1, le=5)
    comment: str = Field("", max_length=500)


@router.post("/api/campaigns/{campaign_id}/feedback", status_code=201)
def human_feedback(
    campaign_id: str, body: FeedbackIn, session: Annotated[Session, Depends(get_session)]
) -> dict:
    """Feedback from the operator who decided the campaign. Stored, never scored."""
    if session.get(Campaign, campaign_id) is None:
        raise HTTPException(404, {"code": "not_found", "message": "campaign not found"})
    subject = get_agent(body.subject, session)
    row = reviews.record(
        session,
        source="human",
        reviewer=None,
        subject=subject,
        task_ref=body.artifact_id,
        rating=body.rating,
        comment=body.comment,
    )
    if row.campaign_id not in (None, campaign_id):
        session.rollback()
        raise HTTPException(409, {"code": "wrong_campaign", "message": "artifact not in campaign"})
    session.commit()
    return reviews.view(row, session)


def _reviews(
    s: Session,
    campaign_id: str | None = None,
    subject_id: str | None = None,
    status: str | None = None,
) -> list[dict]:
    q = select(Review).order_by(Review.created_at)
    if campaign_id:
        q = q.where(Review.campaign_id == campaign_id)
    if subject_id:
        q = q.where(Review.subject_id == subject_id)
    if status:
        q = q.where(Review.status == status)
    return [reviews.view(r, s) for r in s.execute(q).scalars()]


@router.get("/api/reviews")
def list_reviews(
    session: Annotated[Session, Depends(get_session)],
    campaign_id: str | None = None,
    subject: str | None = None,
    status: str | None = Query(None, pattern="^(accepted|rejected)$"),
) -> list[dict]:
    sid = get_agent(subject, session).id if subject else None
    return _reviews(session, campaign_id, sid, status)


@router.get("/api/agents/{agent_ref}/reviews")
def agent_reviews(agent_ref: str, session: Annotated[Session, Depends(get_session)]) -> dict:
    agent = get_agent(agent_ref, session)
    rows = _reviews(session, subject_id=agent.id)
    return {
        "agent": agent.handle,
        "reputation": agent.reputation,
        "accepted": sum(r["status"] == "accepted" for r in rows),
        "rejected": sum(r["status"] == "rejected" for r in rows),
        "note": "Reviews are feedback only; they never change reputation.",
        "reviews": rows,
    }


@router.get("/api/security/incidents")
def list_incidents(
    session: Annotated[Session, Depends(get_session)], campaign_id: str | None = None
) -> list[dict]:
    q = select(SecurityIncident).order_by(SecurityIncident.created_at)
    if campaign_id:
        q = q.where(SecurityIncident.campaign_id == campaign_id)
    return [incident_view(session, r) for r in session.execute(q).scalars()]
