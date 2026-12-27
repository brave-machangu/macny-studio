"""Phase 6 unit tests: incident attribution, review validation, evidence requirements.

Fixture verification/artifact rows below are LABELLED test fixtures (no rendering needed for
pure rule checks); every scenario-level test uses real renders (tests/test_scenarios.py).
"""

import base64

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import select

from app.core import reputation, reviews
from app.core.bus import MessageBus, build_envelope
from app.models import Agent, ReputationEvent, SecurityIncident


@pytest.fixture
def bus(session) -> MessageBus:
    return MessageBus(session)


def agent(s, handle: str) -> Agent:
    return s.execute(select(Agent).where(Agent.handle == handle)).scalar_one()


def rules(s, handle: str) -> list[str]:
    a = agent(s, handle)
    return [
        r.rule_id
        for r in s.execute(
            select(ReputationEvent).where(ReputationEvent.agent_id == a.id)
        ).scalars()
    ]


def incident(s, row_id: str) -> SecurityIncident:
    return s.execute(
        select(SecurityIncident).where(SecurityIncident.message_row_id == row_id)
    ).scalar_one()


def test_forgery_with_registered_key_is_attributed_and_penalised(session, keystore, bus):
    env = build_envelope(
        keystore, signer="MIMIC", sender="NOVA", recipient="ATLAS", type="task.accept"
    )
    r = bus.submit(env)
    inc = incident(session, r.message_row_id)
    assert (r.reason, inc.kind, inc.attribution) == (
        "invalid_signature",
        "impersonation",
        "registered_key",
    )
    assert inc.attributed_agent_id == agent(session, "MIMIC").id
    assert rules(session, "MIMIC") == ["IMPERSONATION"] and rules(session, "NOVA") == []


def test_unregistered_key_and_replay_are_never_attributed(session, keystore, bus):
    env = build_envelope(keystore, signer="NOVA", recipient="ATLAS", type="task.accept")
    assert bus.submit(env).accepted
    replay = bus.submit(env)  # the genuine NOVA envelope again
    assert replay.reason == "duplicate_message"
    assert incident(session, replay.message_row_id).attributed_agent_id is None
    outsider = build_envelope(keystore, signer="NOVA", recipient="ATLAS", type="task.accept")
    outsider.signature = base64.b64encode(
        Ed25519PrivateKey.generate().sign(outsider.signing_bytes())
    ).decode()
    r = bus.submit(outsider)
    inc = incident(session, r.message_row_id)
    assert (inc.kind, inc.attributed_agent_id) == ("forged_unattributed", None)
    assert (
        rules(session, "NOVA") == []
        and session.scalar(
            select(ReputationEvent.id).where(ReputationEvent.rule_id == "IMPERSONATION")
        )
        is None
    )


def test_new_rules_require_persisted_evidence(session):
    nova = agent(session, "NOVA")
    for rule in ("IMPERSONATION", "FAKE_REVIEW"):
        with pytest.raises(reputation.EvidenceMissing):
            reputation.apply(
                session,
                agent_id=nova.id,
                rule_id=rule,
                evidence_id="missing",
                task_ref="t",
                campaign_id=None,
                explanation="no evidence",
            )


@pytest.fixture
def verified_task(session, monkeypatch) -> str:
    """LABELLED TEST DOUBLE for the task lookup only: NOVA produced, ATLAS planned and
    SENTINEL verified task 'T1' with a PASS. The validation rules under test are real; the
    real lookup against rendered artifacts runs in tests/test_scenarios.py."""
    ids = {agent(session, h).id for h in ("ATLAS", "NOVA", "SENTINEL")}
    decided = {"value": False}

    def facts(_s, task_ref: str) -> dict:
        if task_ref != "T1":
            return {"exists": False}
        return {
            "exists": True,
            "campaign_id": None,
            "participants": ids,
            "outcome": "pass",
            "verification_id": "fixture",
            "human_decided": decided["value"],
        }

    monkeypatch.setattr(reviews, "task_facts", facts)
    return "T1"


def review(session, keystore, signer, subject, task, rating=5):
    env = build_envelope(
        keystore,
        signer=signer,
        recipient=subject,
        type="review.submit",
        payload={"subject": subject, "task_ref": task, "rating": rating},
    )
    return reviews.submit_agent_review(session, MessageBus(session), env)[1]


def test_participant_review_is_feedback_only(session, keystore, verified_task):
    before = agent(session, "NOVA").reputation
    r = review(session, keystore, "ATLAS", "NOVA", verified_task)
    assert r.status == "accepted" and r.reputation_effect == 0 and r.task_outcome == "pass"
    assert agent(session, "NOVA").reputation == before and rules(session, "ATLAS") == []
    dup = review(session, keystore, "ATLAS", "NOVA", verified_task)
    assert dup.status == "rejected" and dup.reasons[0] == "duplicate_review" and not dup.misconduct
    assert rules(session, "ATLAS") == []  # duplicate of a valid review is not misconduct


def test_unsupported_reviews_never_reward_and_proven_lies_cost_the_reviewer(
    session, keystore, verified_task
):
    qc = agent(session, "QUICKCUT").reputation
    for n in (1, 2, 3):
        r = review(session, keystore, f"SHILL-{n}", "QUICKCUT", verified_task)
        assert r.status == "rejected" and "claims_participation_without_record" in r.misconduct
    assert "burst_of_reviews" in r.flags and "coordinated_owner_cluster" in r.flags
    assert agent(session, "QUICKCUT").reputation == qc  # zero effect on the subject
    again = review(session, keystore, "SHILL-1", "QUICKCUT", verified_task)
    assert again.reasons[0] == "duplicate_review"
    assert rules(session, "SHILL-1") == ["FAKE_REVIEW"]  # once, not twice


def test_timing_flags_alone_never_penalise(session, keystore, verified_task):
    for h in ("SHILL-1", "SHILL-2"):
        review(session, keystore, h, "NOVA", verified_task, rating=1)
    ok = review(session, keystore, "SENTINEL", "NOVA", verified_task, rating=4)
    assert ok.status == "accepted" and "burst_of_reviews" in ok.flags
    assert rules(session, "SENTINEL") == []


def test_human_feedback_requires_a_decision_and_can_resubmit(session, verified_task):
    nova = agent(session, "NOVA")
    early = reviews.record(
        session,
        source="human",
        reviewer=None,
        subject=nova,
        task_ref=verified_task,
        rating=5,
        comment="",
    )
    assert early.reasons == ["no_human_decision_on_task"] and not early.misconduct
    # Not a duplicate once the blocking condition is resolved (tested end-to-end in S2).
    assert reviews._duplicate(session, "HUMAN_OPERATOR", nova.id, verified_task) is None
