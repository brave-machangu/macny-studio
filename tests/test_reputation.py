"""Reputation ledger: evidence, idempotency, concurrency, reconstruction, restart, suspension
and proven policy violations through the real signed bus.

Verification rows created with ``_evidence`` are LABELLED TEST FIXTURES standing in for
SENTINEL output (the real SENTINEL path is exercised in tests/test_verification_e2e.py).
"""

import threading

import pytest
from sqlalchemy import func, select

from app.core import reputation
from app.core.bus import MessageBus, build_envelope
from app.core.discovery import DiscoveryRequest, Weights, discover
from app.main import initialize
from app.models import Agent, Event, Message, ReputationEvent, Verification

W = Weights(0.35, 0.25, 0.30, 0.10)


def agent(s, handle) -> Agent:
    return s.execute(select(Agent).where(Agent.handle == handle)).scalar_one()


def _evidence(s, producer: str, verdict: str, tag: str = "x") -> Verification:
    row = Verification(campaign_id=f"test-fixture-{tag}", artifact_ref="test-fixture",
                       producer_id=agent(s, producer).id, verifier_id=agent(s, "SENTINEL").id,
                       verdict=verdict)  # fmt: skip
    s.add(row)
    s.flush()
    return row


def _apply(s, handle, rule, evidence, task="artifact:t1"):
    return reputation.apply(s, agent_id=agent(s, handle).id, rule_id=rule,
                            evidence_id=evidence.id if hasattr(evidence, "id") else evidence,
                            task_ref=task, campaign_id=None, explanation="test")  # fmt: skip


def test_every_rule_names_its_evidence_and_neutral_start(session):
    assert all(r.evidence_type in ("verification", "approval", "message", "incident", "review")
               for r in reputation.RULES.values())  # fmt: skip
    assert {"needs_review", "integrity", "infrastructure", "cancelled"} <= set(reputation.NO_EFFECT)
    assert {a.reputation for a in session.execute(select(Agent)).scalars()} == {50.0}


def test_no_change_without_persisted_evidence(session):
    with pytest.raises(reputation.EvidenceMissing):
        _apply(session, "NOVA", "QA_PASS", "no-such-verification")
    assert agent(session, "NOVA").reputation == 50.0
    assert reputation.count_entries(session) == 0


def test_entry_is_complete_and_duplicates_have_no_effect(session):
    ev = _evidence(session, "NOVA", "pass")
    row = _apply(session, "NOVA", "QA_PASS", ev)
    session.commit()
    assert (row.previous_score, row.delta, row.new_score) == (50.0, 5.0, 55.0)
    assert (row.rule_id, row.evidence_type, row.evidence_id, row.task_ref) == (
        "QA_PASS",
        "verification",
        ev.id,
        "artifact:t1",
    )
    assert row.explanation and row.created_at and row.event_seq
    # The same rule for the same task never applies twice (duplicate submission / replay).
    assert _apply(session, "NOVA", "QA_PASS", ev) is None
    ev2 = _evidence(session, "NOVA", "pass", "dup")
    assert _apply(session, "NOVA", "QA_PASS", ev2) is None  # new evidence, same task
    session.commit()
    assert agent(session, "NOVA").reputation == 55.0
    changed = select(func.count()).select_from(Event).where(Event.action == "reputation.changed")
    assert session.execute(changed).scalar_one() == 1


def test_scores_clamp_and_ledger_reconstructs_exactly(session):
    for i in range(8):
        _apply(session, "QUICKCUT", "QA_FAIL", _evidence(session, "QUICKCUT", "fail", str(i)),
               task=f"artifact:{i}")  # fmt: skip
    session.commit()
    q = agent(session, "QUICKCUT")
    assert q.reputation == 0.0  # 50 - 8*8 clamped at 0
    rows = reputation.ledger(session, q.id)
    assert [r.new_score for r in rows] == [42, 34, 26, 18, 10, 2, 0, 0]
    assert (rows[6].previous_score, rows[6].delta, rows[6].rule_delta) == (2.0, -2.0, -8.0)
    r = reputation.recompute(session, q.id)
    assert r.ok and r.recomputed == 0.0 and r.entries == 8
    # Tampering with the cached score is detected by reconstruction.
    q.reputation = 77.0
    session.commit()
    assert not reputation.recompute(session, q.id).ok


def test_concurrent_updates_lose_nothing(initialized):
    factory, _ = initialized
    with factory() as s:
        nova = agent(s, "NOVA").id
        evidence = [_evidence(s, "NOVA", "fail", str(i)).id for i in range(12)]
        s.commit()
    errors = []

    def worker(i: int) -> None:
        try:
            with factory() as s:
                # 12 distinct tasks, each applied by two racing threads (24 attempts).
                reputation.apply(s, agent_id=nova, rule_id="QA_FAIL", evidence_id=evidence[i % 12],
                                 task_ref=f"artifact:{i % 12}", campaign_id=None,
                                 explanation="concurrency test")  # fmt: skip
                s.commit()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(24)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    with factory() as s:
        assert reputation.count_entries(s) == 12
        r = reputation.recompute(s, nova)
        assert r.ok, r
        assert r.stored == 0.0  # 50 - 12*8, clamped stepwise


def test_reputation_survives_restart(settings):
    engine, factory, _ = initialize(settings)
    with factory() as s:
        _apply(s, "LUMEN", "QA_PASS", _evidence(s, "LUMEN", "pass"))
        s.commit()
    engine.dispose()
    engine, factory, _ = initialize(settings)  # registry init must not reset scores
    with factory() as s:
        lumen = agent(s, "LUMEN")
        assert lumen.reputation == 55.0
        assert reputation.recompute(s, lumen.id).ok
    engine.dispose()


def test_suspension_excludes_from_discovery_and_keeps_history(session):
    orbit = agent(session, "ORBIT")
    evs = [_evidence(session, "ORBIT", "fail", str(i)) for i in range(3)]
    for i, ev in enumerate(evs):
        _apply(session, "ORBIT", "QA_FAIL", ev, task=f"artifact:{i}")
    assert reputation.enforce_suspension(session, orbit, below=20, consecutive_fails=3,
                                         evidence_ref=f"verification:{evs[-1].id}")  # fmt: skip
    session.commit()
    assert orbit.status == "suspended" and orbit.reputation == 26.0
    run = discover(session, DiscoveryRequest(role="producer", creative_style="bold_typography"),
                   weights=W, requested_by="TEST", purpose="preview")  # fmt: skip
    assert "ORBIT" not in [c.handle for c in run.eligible]
    assert len(reputation.ledger(session, orbit.id)) == 3


def test_human_reinstate_never_edits_score(client):
    nova = client.get("/api/agents/NOVA").json()
    assert client.post("/api/agents/NOVA/reinstate", json={"reason": "review"}).status_code == 409
    r = client.post("/api/agents/NOVA/suspend", json={"reason": "manual review"})
    assert r.json()["status"] == "suspended"
    r = client.post("/api/agents/NOVA/reinstate", json={"reason": "reviewed evidence"})
    assert r.json()["status"] == "active" and r.json()["reputation"] == nova["reputation"]
    assert client.get("/api/agents/NOVA/reputation").json()["ledger"] == []


def test_signed_unauthorized_verdict_is_penalised_forged_one_is_not(session, keystore):
    """Producer self-verification via the bus: LUMEN lacks verdict:write."""
    bus = MessageBus(session)
    env = build_envelope(keystore, signer="LUMEN", recipient="ATLAS", type="verdict.issue",
                         payload={"verdict": "pass", "artifact_id": "own-work"})  # fmt: skip
    res = bus.submit(env)
    assert not res.accepted and res.reason == "permission_denied:missing_scope"
    lumen = agent(session, "LUMEN")
    session.refresh(lumen)
    assert lumen.reputation == 40.0
    (row,) = reputation.ledger(session, lumen.id)
    assert (row.rule_id, row.evidence_type, row.evidence_id) == (
        "UNAUTHORIZED_ACTION",
        "message",
        res.message_row_id,
    )
    assert session.get(Message, res.message_row_id).sender_id == lumen.id
    # A forged message *claiming* to be LUMEN (signed by MIMIC) proves nothing about LUMEN.
    forged = build_envelope(keystore, signer="MIMIC", sender="LUMEN", recipient="ATLAS",
                            type="verdict.issue", payload={"verdict": "pass"})  # fmt: skip
    assert bus.submit(forged).reason == "invalid_signature"
    session.refresh(lumen)
    assert lumen.reputation == 40.0
    assert reputation.recompute(session, lumen.id).ok


def test_reputation_api_exposes_ledger_and_verification(client):
    rules = client.get("/api/reputation/rules").json()
    assert rules["rules"]["QA_PASS"]["delta"] == 5
    v = client.get("/api/agents/SENTINEL/reputation/verify").json()
    assert v["consistent"] and v["stored"] == v["recomputed"] == 50.0


def test_no_rule_produces_positive_effect_from_reviews(session):
    """Reviews are not evidence of verified work: the only review-backed rule (Phase 6,
    FAKE_REVIEW) penalises the *reviewer* for a proven false claim; none rewards anyone."""
    assert all(r.delta < 0 for r in reputation.RULES.values() if r.evidence_type == "review")
    positive = {k for k, r in reputation.RULES.items() if r.delta > 0}
    assert {reputation.RULES[k].evidence_type for k in positive} <= {"verification", "approval"}
    assert ReputationEvent.__table__.c.idempotency_key.unique
