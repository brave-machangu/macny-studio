"""Security incidents: refused actions, with attribution only when it is independently proven.

Attribution rule: a misconduct penalty needs an identity the *application* can establish on
its own. Here that means an Ed25519 signature that verifies against exactly one registered
agent's public key (that agent's private key signed it). A claimed sender name, a key nobody
registered, or a replay of someone else's genuine message proves nothing about who acted, so
those incidents stay unattributed and nobody is penalised.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import eventlog, identity
from app.models import Agent, SecurityIncident

# Bus rejection reason -> incident kind (other rejections are ordinary protocol errors).
BUS_KINDS = {
    "invalid_signature": "impersonation",
    "duplicate_message": "replay",
    "timestamp_out_of_window": "stale_message",
    "unknown_sender": "unknown_sender",
    "payload_hash_mismatch": "tampered_payload",
    "permission_denied:missing_scope": "unauthorized_action",
}


def signer_of(session: Session, message: bytes, signature: str) -> Agent | None:
    """The single registered agent whose key verifies this signature, or None."""
    matches = [
        a
        for a in session.execute(select(Agent)).scalars()
        if identity.verify(a.public_key, message, signature)
    ]
    return matches[0] if len(matches) == 1 else None


def record(
    session: Session,
    *,
    kind: str,
    explanation: str,
    claimed_identity: str | None = None,
    attributed: Agent | None = None,
    message_row_id: str | None = None,
    campaign_id: str | None = None,
    details: dict | None = None,
) -> SecurityIncident:
    """Persist the incident and its ledger event in the caller's transaction."""
    row = SecurityIncident(
        kind=kind,
        claimed_identity=claimed_identity,
        attributed_agent_id=attributed.id if attributed else None,
        attribution="registered_key" if attributed else "none",
        message_row_id=message_row_id,
        campaign_id=campaign_id,
        details=details or {},
    )
    session.add(row)
    session.flush()
    eventlog.append(
        session,
        actor="SECURITY",
        action="security.incident",
        outcome=kind,
        explanation=explanation[:500],
        evidence_refs=[f"incident:{row.id}"]
        + ([f"message:{message_row_id}"] if message_row_id else []),
        campaign_id=campaign_id,
        data={
            "kind": kind,
            "claimed_identity": claimed_identity,
            "attributed_to": attributed.handle if attributed else None,
            "attribution": row.attribution,
        },
    )
    return row
