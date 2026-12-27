from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.bus import MessageBus, build_envelope
from app.core.eventlog import verify_chain
from app.models import Agent, Event, Message


@pytest.fixture
def bus(session) -> MessageBus:
    return MessageBus(session, max_skew_seconds=300)


def _offer(keystore, **overrides):
    args = dict(
        signer="ATLAS",
        recipient="NOVA",
        type="task.offer",
        payload={"role": "producer", "campaign": "demo"},
    )
    args.update(overrides)
    return build_envelope(keystore, **args)


def test_valid_message_is_accepted_persisted_and_logged(session, keystore, bus):
    result = bus.submit(_offer(keystore))
    assert result.accepted and result.reason is None
    row = session.get(Message, result.message_row_id)
    assert row.accepted and row.sender_id is not None
    event = session.execute(select(Event).where(Event.seq == result.event_seq)).scalar_one()
    assert event.action == "message.accepted" and event.actor == "ATLAS"
    assert f"message:{row.row_id}" in event.evidence_refs


def test_impersonation_with_wrong_key_is_rejected(session, keystore, bus):
    forged = _offer(keystore, signer="MIMIC", sender="NOVA", recipient="ATLAS", type="task.accept")
    result = bus.submit(forged)
    assert not result.accepted and result.reason == "invalid_signature"
    row = session.get(Message, result.message_row_id)
    assert row.sender_id is None and row.claimed_sender == "NOVA"
    event = session.execute(select(Event).where(Event.seq == result.event_seq)).scalar_one()
    assert event.actor == "BUS" and "could not be verified" in event.explanation


def test_tampered_payload_is_rejected(keystore, bus):
    env = _offer(keystore)
    env.payload["role"] = "verifier"
    assert bus.submit(env).reason == "payload_hash_mismatch"


def test_tampered_payload_with_recomputed_hash_fails_signature(keystore, bus):
    from app.core.bus import payload_digest

    env = _offer(keystore)
    env.payload["role"] = "verifier"
    env.payload_sha256 = payload_digest(env.payload)
    assert bus.submit(env).reason == "invalid_signature"


def test_tampered_routing_fails_signature(keystore, bus):
    env = _offer(keystore)
    env.recipient = "QUICKCUT"
    assert bus.submit(env).reason == "invalid_signature"


def test_unknown_sender_is_rejected(keystore, bus):
    keystore.create("GHOST")
    assert bus.submit(_offer(keystore, signer="GHOST")).reason == "unknown_sender"


def test_duplicate_message_replay_is_rejected(session, keystore, bus):
    env = _offer(keystore)
    assert bus.submit(env).accepted
    replay = bus.submit(env.model_copy(deep=True))
    assert not replay.accepted and replay.reason == "duplicate_message"
    accepted = session.execute(
        select(Message).where(Message.envelope_id == env.id, Message.accepted.is_(True))
    ).all()
    assert len(accepted) == 1


def test_reused_nonce_with_new_id_is_rejected(keystore, bus):
    first = _offer(keystore)
    assert bus.submit(first).accepted
    second = _offer(keystore)
    second.nonce = first.nonce
    second.signature = keystore.sign("ATLAS", second.signing_bytes())
    assert bus.submit(second).reason == "duplicate_message"


@pytest.mark.parametrize("delta", [timedelta(minutes=-10), timedelta(minutes=10)])
def test_stale_or_future_timestamp_is_rejected(keystore, session, delta):
    ts = (datetime.now(UTC) + delta).isoformat().replace("+00:00", "Z")
    bus = MessageBus(session, max_skew_seconds=300)
    assert bus.submit(_offer(keystore, created_at=ts)).reason == "timestamp_out_of_window"


def test_unknown_recipient_is_rejected(keystore, bus):
    assert bus.submit(_offer(keystore, recipient="NOBODY")).reason == "unknown_recipient"


def test_unknown_message_type_is_rejected(keystore, bus):
    assert bus.submit(_offer(keystore, type="money.transfer")).reason == "unknown_message_type"


def test_permission_enforced_on_messages(keystore, bus):
    # NOVA is authenticated but lacks verdict:write
    env = _offer(keystore, signer="NOVA", recipient="ATLAS", type="verdict.issue")
    assert bus.submit(env).reason == "permission_denied:missing_scope"


def test_suspended_sender_is_rejected(session, keystore, bus):
    nova = session.execute(select(Agent).where(Agent.handle == "NOVA")).scalar_one()
    nova.status = "suspended"
    session.commit()
    env = _offer(keystore, signer="NOVA", recipient="ATLAS", type="task.accept")
    assert bus.submit(env).reason == "permission_denied:agent_suspended"


def test_all_bus_traffic_keeps_chain_valid(session, keystore, bus):
    bus.submit(_offer(keystore))
    bus.submit(_offer(keystore, signer="MIMIC", sender="ATLAS"))
    assert verify_chain(session).ok
