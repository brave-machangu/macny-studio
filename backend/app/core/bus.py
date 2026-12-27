"""Authenticated internal message bus.

Agents never call each other directly; they submit signed ``Envelope`` objects here. Every
envelope (accepted or rejected) is persisted and recorded in the event ledger.

Acceptance pipeline (first failure wins):
  1. payload hash matches payload            -> payload_hash_mismatch
  2. claimed sender is registered            -> unknown_sender
  3. signature verifies with the REGISTRY key -> invalid_signature
  4. timestamp within allowed clock skew     -> timestamp_out_of_window
  5. envelope id / nonce never accepted      -> duplicate_message
  6. recipient is registered                 -> unknown_recipient
  7. message type known + sender has scope   -> unknown_message_type / permission_denied
"""

import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import eventlog, identity, incidents, policy, reputation
from app.core.canonical import canonical_json, sha256_hex
from app.core.identity import KeyStore
from app.models import Agent, Message, utc_now_iso


class Envelope(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    campaign_id: str | None = None
    type: str
    sender: str  # claimed sender handle
    recipient: str
    created_at: str = Field(default_factory=utc_now_iso)
    nonce: str = Field(default_factory=lambda: secrets.token_hex(16))
    payload: dict[str, Any] = Field(default_factory=dict)
    payload_sha256: str = ""
    signature: str = ""

    def signing_bytes(self) -> bytes:
        return canonical_json(self.model_dump(exclude={"signature"}))


def payload_digest(payload: dict[str, Any]) -> str:
    return sha256_hex(canonical_json(payload))


def build_envelope(
    keystore: KeyStore,
    *,
    signer: str,
    sender: str | None = None,
    recipient: str,
    type: str,
    payload: dict[str, Any] | None = None,
    campaign_id: str | None = None,
    created_at: str | None = None,
) -> Envelope:
    """Create and sign an envelope with ``signer``'s private key.

    ``sender`` defaults to ``signer``. Passing a different ``sender`` produces a forged
    envelope; this exists only so adversarial test agents can attempt impersonation.
    """
    payload = payload or {}
    env = Envelope(
        campaign_id=campaign_id,
        type=type,
        sender=sender or signer,
        recipient=recipient,
        payload=payload,
        payload_sha256=payload_digest(payload),
        **({"created_at": created_at} if created_at else {}),
    )
    env.signature = keystore.sign(signer, env.signing_bytes())
    return env


@dataclass(frozen=True)
class BusResult:
    accepted: bool
    reason: str | None
    message_row_id: str
    event_seq: int


def _parse_ts(value: str) -> datetime | None:
    try:
        ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return ts if ts.tzinfo else None


class MessageBus:
    def __init__(
        self,
        session: Session,
        *,
        max_skew_seconds: int = 300,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session = session
        self._max_skew = max_skew_seconds
        self._clock = clock

    def _agent(self, handle: str) -> Agent | None:
        return self._session.execute(
            select(Agent).where(Agent.handle == handle)
        ).scalar_one_or_none()

    def _evaluate(self, env: Envelope) -> tuple[str | None, Agent | None]:
        """Return (rejection reason or None, verified sender or None)."""
        if payload_digest(env.payload) != env.payload_sha256:
            return "payload_hash_mismatch", None
        sender = self._agent(env.sender)
        if sender is None:
            return "unknown_sender", None
        if not identity.verify(sender.public_key, env.signing_bytes(), env.signature):
            return "invalid_signature", None
        ts = _parse_ts(env.created_at)
        if ts is None or abs((self._clock() - ts).total_seconds()) > self._max_skew:
            return "timestamp_out_of_window", sender
        duplicate = self._session.execute(
            select(Message.row_id).where(
                Message.accepted.is_(True),
                or_(Message.envelope_id == env.id, Message.nonce == env.nonce),
            )
        ).first()
        if duplicate is not None:
            return "duplicate_message", sender
        if self._agent(env.recipient) is None:
            return "unknown_recipient", sender
        scope = policy.scope_for_message(env.type)
        if scope is None:
            return "unknown_message_type", sender
        denial = policy.check(sender, scope)
        if denial is not None:
            return f"permission_denied:{denial}", sender
        return None, sender

    def _record(self, env: Envelope, reason: str | None, sender: Agent | None) -> BusResult:
        row = Message(
            envelope_id=env.id,
            campaign_id=env.campaign_id,
            type=env.type,
            claimed_sender=env.sender,
            sender_id=sender.id if sender else None,
            recipient=env.recipient,
            nonce=env.nonce,
            created_at=env.created_at,
            payload=env.payload,
            payload_sha256=env.payload_sha256,
            signature=env.signature,
            accepted=reason is None,
            reject_reason=reason,
        )
        self._session.add(row)
        self._session.flush()
        if reason is None:
            explanation = (
                f"{env.sender} -> {env.recipient}: '{env.type}' accepted (signature verified)."
            )
        elif sender is None:
            explanation = (
                f"Message claiming to be from '{env.sender}' rejected ({reason}); "
                "sender identity could not be verified."
            )
        else:
            explanation = f"{env.sender} -> {env.recipient}: '{env.type}' rejected ({reason})."
        event = eventlog.append(
            self._session,
            actor=sender.handle if sender else "BUS",
            action="message.accepted" if reason is None else "message.rejected",
            outcome="accepted" if reason is None else "rejected",
            explanation=explanation,
            evidence_refs=[f"message:{row.row_id}"],
            campaign_id=env.campaign_id,
            data={"message_type": env.type, "sender": env.sender, "recipient": env.recipient},
        )
        if reason in incidents.BUS_KINDS:
            self._incident(env, reason, sender, row.row_id)
        if sender is not None and reason == "permission_denied:missing_scope":
            # Proven violation: the signature is valid, so this agent really attempted an action
            # outside its permissions (e.g. a producer issuing its own verdict).
            reputation.apply(
                self._session,
                agent_id=sender.id,
                rule_id="UNAUTHORIZED_ACTION",
                evidence_id=row.row_id,
                task_ref=f"message:{row.row_id}",
                campaign_id=env.campaign_id,
                explanation=f"signed '{env.type}' without the required permission",
            )
        return BusResult(reason is None, reason, row.row_id, event.seq)

    def _incident(self, env: Envelope, reason: str, sender: Agent | None, row_id: str) -> None:
        """Record a security incident; penalise only an independently established signer."""
        kind, attributed = incidents.BUS_KINDS[reason], None
        if reason in ("invalid_signature", "unknown_sender"):
            attributed = incidents.signer_of(self._session, env.signing_bytes(), env.signature)
            if reason == "invalid_signature" and attributed is None:
                kind = "forged_unattributed"
        elif reason == "permission_denied:missing_scope":
            attributed = sender  # its own valid signature
        # A replay carries the genuine sender's signature: it proves nothing about who
        # replayed it, so it is never attributed to that (innocent) sender.
        who = attributed.handle if attributed else "unattributed"
        text = {
            "impersonation": f"Message claiming to be '{env.sender}' was signed with "
            f"{who}'s registered key: impersonation refused.",
            "forged_unattributed": f"Message claiming to be '{env.sender}' carries a signature "
            "no registered key produced: refused; signer unknown, nobody penalised.",
            "replay": f"Replay of an already accepted '{env.type}' from '{env.sender}' refused; "
            "the original sender is not blamed (anyone can resend a captured message).",
            "unknown_sender": f"Message from unregistered identity '{env.sender}' refused "
            f"(signer: {who}).",
            "tampered_payload": "Payload does not match its signed digest: refused.",
            "stale_message": f"'{env.type}' from '{env.sender}' is outside the accepted time "
            "window (stale or replayed): refused; not attributed to the named sender.",
            "unauthorized_action": f"{env.sender} signed '{env.type}' without permission.",
        }[kind]
        inc = incidents.record(
            self._session,
            kind=kind,
            explanation=text,
            claimed_identity=env.sender,
            attributed=attributed,
            message_row_id=row_id,
            campaign_id=env.campaign_id,
            details={"reason": reason, "message_type": env.type, "recipient": env.recipient},
        )
        if kind == "impersonation" and attributed is not None:
            reputation.apply(
                self._session,
                agent_id=attributed.id,
                rule_id="IMPERSONATION",
                evidence_id=inc.id,
                task_ref=f"message:{row_id}",
                campaign_id=env.campaign_id,
                explanation=f"signed a '{env.type}' claiming to be {env.sender}",
            )

    def submit(self, env: Envelope) -> BusResult:
        """Validate, persist and log an envelope. Commits the transaction."""
        reason, sender = self._evaluate(env)
        try:
            result = self._record(env, reason, sender)
            self._session.commit()
        except IntegrityError:
            # Concurrent duplicate slipped past the read check; the unique index caught it.
            self._session.rollback()
            result = self._record(env, "duplicate_message", sender)
            self._session.commit()
        return result
