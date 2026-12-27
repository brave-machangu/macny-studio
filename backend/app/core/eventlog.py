"""Hash-linked event ledger.

Each event's hash covers its content plus the previous event's hash, so editing, deleting or
reordering any single stored event breaks verification from that point on.

Limitation (documented in docs/TRUST_AND_REPUTATION.md): a hash chain is tamper-*evident*, not
tamper-proof. Anyone with write access to the database can rewrite the whole chain consistently.
Detection then requires comparing against a head hash recorded somewhere the attacker cannot
modify (an "anchor", e.g. noted in a report or committed elsewhere).
"""

import threading
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.canonical import canonical_json, sha256_hex
from app.models import Event, new_id, utc_now_iso

GENESIS_HASH = "0" * 64
_append_lock = threading.Lock()


def compute_hash(event: Event) -> str:
    body = {
        "seq": event.seq,
        "event_id": event.event_id,
        "campaign_id": event.campaign_id,
        "actor": event.actor,
        "action": event.action,
        "outcome": event.outcome,
        "explanation": event.explanation,
        "evidence_refs": list(event.evidence_refs or []),
        "timestamp": event.timestamp,
        "prev_hash": event.prev_hash,
    }
    if event.data is not None:  # absent for pre-Phase-5 rows: their hashes are unchanged
        body["data"] = event.data
    return sha256_hex(canonical_json(body))


def append(
    session: Session,
    *,
    actor: str,
    action: str,
    outcome: str,
    explanation: str,
    evidence_refs: list[str] | None = None,
    campaign_id: str | None = None,
    data: dict | None = None,
) -> Event:
    """Append an event and flush it. The caller owns the transaction (commit/rollback)."""
    with _append_lock:
        last_stmt = select(Event).order_by(Event.seq.desc()).limit(1)
        last = session.execute(last_stmt).scalar_one_or_none()
        event = Event(
            seq=(last.seq + 1) if last else 1,
            event_id=new_id(),
            campaign_id=campaign_id,
            actor=actor,
            action=action,
            outcome=outcome,
            explanation=explanation,
            evidence_refs=list(evidence_refs or []),
            timestamp=utc_now_iso(),
            prev_hash=last.hash if last else GENESIS_HASH,
            data=data,
        )
        event.hash = compute_hash(event)
        session.add(event)
        session.flush()
        return event


@dataclass(frozen=True)
class ChainReport:
    ok: bool
    count: int
    head_hash: str
    broken_at_seq: int | None = None
    reason: str | None = None


def verify_chain(session: Session) -> ChainReport:
    prev_hash = GENESIS_HASH
    expected_seq = 1
    count = 0
    for event in session.execute(select(Event).order_by(Event.seq)).scalars():
        if event.seq != expected_seq:
            return ChainReport(False, count, prev_hash, event.seq, "sequence_gap")
        if event.prev_hash != prev_hash:
            return ChainReport(False, count, prev_hash, event.seq, "prev_hash_mismatch")
        if compute_hash(event) != event.hash:
            return ChainReport(False, count, prev_hash, event.seq, "content_hash_mismatch")
        prev_hash = event.hash
        expected_seq += 1
        count += 1
    return ChainReport(True, count, prev_hash)
