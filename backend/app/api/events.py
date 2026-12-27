from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.core import eventlog
from app.models import Event
from app.schemas import ChainVerifyOut, EventOut, EventPage

router = APIRouter(prefix="/api/events", tags=["events"])


@router.get("", response_model=EventPage)
def list_events(
    session: Annotated[Session, Depends(get_session)],
    after_seq: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    campaign_id: str | None = None,
    actor: str | None = None,
) -> EventPage:
    stmt = select(Event).where(Event.seq > after_seq).order_by(Event.seq).limit(limit + 1)
    if campaign_id:
        stmt = stmt.where(Event.campaign_id == campaign_id)
    if actor:
        stmt = stmt.where(Event.actor == actor)
    rows = list(session.execute(stmt).scalars())
    has_more = len(rows) > limit
    rows = rows[:limit]
    return EventPage(
        items=[EventOut.model_validate(r) for r in rows],
        next_after_seq=rows[-1].seq if has_more else None,
    )


@router.get("/verify", response_model=ChainVerifyOut)
def verify_events(session: Annotated[Session, Depends(get_session)]) -> ChainVerifyOut:
    report = eventlog.verify_chain(session)
    return ChainVerifyOut(
        ok=report.ok,
        count=report.count,
        head_hash=report.head_hash,
        broken_at_seq=report.broken_at_seq,
        reason=report.reason,
    )
