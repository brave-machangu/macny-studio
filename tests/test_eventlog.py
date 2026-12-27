from sqlalchemy import select, text

from app.core import eventlog
from app.core.eventlog import GENESIS_HASH, verify_chain
from app.models import Event


def _append(session, n=3):
    for i in range(n):
        eventlog.append(
            session,
            actor="TEST",
            action="test.event",
            outcome="success",
            explanation=f"event {i}",
            evidence_refs=[f"test:{i}"],
            campaign_id="c-1",
        )
    session.commit()


def test_event_contains_required_fields(session):
    _append(session, 1)
    e = session.execute(select(Event).order_by(Event.seq.desc())).scalars().first()
    assert e.event_id and e.actor == "TEST" and e.action == "test.event"
    assert e.outcome == "success" and e.explanation == "event 0"
    assert e.evidence_refs == ["test:0"] and e.campaign_id == "c-1"
    assert e.timestamp.endswith("Z") and len(e.prev_hash) == 64 and len(e.hash) == 64


def test_events_are_linked(session):
    _append(session)
    events = list(session.execute(select(Event).order_by(Event.seq)).scalars())
    assert events[0].prev_hash == GENESIS_HASH
    for prev, cur in zip(events, events[1:], strict=False):
        assert cur.prev_hash == prev.hash
        assert cur.seq == prev.seq + 1


def test_intact_chain_verifies(session):
    _append(session)
    report = verify_chain(session)
    assert report.ok and report.count == session.query(Event).count()


def test_modified_content_is_detected(session):
    _append(session)
    target = session.query(Event).filter(Event.explanation == "event 1").one()
    session.execute(
        text("UPDATE events SET explanation='rewritten' WHERE seq=:s"), {"s": target.seq}
    )
    session.commit()
    session.expire_all()
    report = verify_chain(session)
    assert not report.ok
    assert report.broken_at_seq == target.seq and report.reason == "content_hash_mismatch"


def test_deleted_event_is_detected(session):
    _append(session)
    target = session.query(Event).filter(Event.explanation == "event 1").one()
    session.execute(text("DELETE FROM events WHERE seq=:s"), {"s": target.seq})
    session.commit()
    session.expire_all()
    report = verify_chain(session)
    assert not report.ok and report.reason == "sequence_gap"


def test_full_rewrite_is_only_detected_against_an_external_anchor(session):
    """Documents the limitation: a consistent full rewrite passes internal verification."""
    _append(session)
    anchor = verify_chain(session).head_hash
    for e in session.execute(select(Event).order_by(Event.seq)).scalars():
        prev = session.execute(
            select(Event.hash).where(Event.seq == e.seq - 1)
        ).scalar_one_or_none()
        e.explanation = e.explanation + " (forged)"
        e.prev_hash = prev or GENESIS_HASH
        e.hash = eventlog.compute_hash(e)
        session.flush()
    session.commit()
    report = verify_chain(session)
    assert report.ok  # internal check cannot see it ...
    assert report.head_hash != anchor  # ... but comparison with the recorded anchor does


def test_tail_truncation_is_only_detected_against_an_anchor(session):
    """Documents the limitation: removing the newest event leaves a valid, shorter chain."""
    _append(session)
    anchor = verify_chain(session)
    session.execute(text("DELETE FROM events WHERE seq=:s"), {"s": anchor.count})
    session.commit()
    report = verify_chain(session)
    assert report.ok and report.count == anchor.count - 1
    assert report.head_hash != anchor.head_hash
