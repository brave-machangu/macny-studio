"""Phase 4 end to end with REAL media: FFmpeg renders 720p videos, SENTINEL inspects them with
ffprobe + extracted frames + Tesseract OCR, verdicts travel as signed messages, reputation
changes only from those verdicts. Incorrect videos are rendered by the synthetic QUICKCUT test
agent (labelled), never fabricated. ATLAS uses its labelled template fallback (Ollama offline).

Every test builds its own isolated data directory so reputation histories never leak.
"""

import asyncio
import shutil
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.agents.sentinel import Sentinel, VerificationUnauthorized
from app.campaigns.demo import DEMO_BRIEF
from app.config import Settings
from app.core import reputation
from app.core.bus import Envelope, MessageBus, build_envelope
from app.main import create_app
from app.models import Agent, Message, Verification, VerificationJob
from app.production.verification import accept_verdict
from tests.conftest import FIXED_TODAY

pytestmark = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("tesseract")), reason="ffmpeg/tesseract missing"
)
TRANSIENT = ("planning", "rendering", "awaiting_verification", "verifying")


@contextmanager
def make_api(tmp: Path, **overrides):
    settings = Settings(
        data_dir=tmp / "data",
        ollama_url="http://127.0.0.1:9",
        render_preset="veryfast",
        **overrides,
    )
    with TestClient(create_app(settings)) as c:
        c.app.state.today = lambda: FIXED_TODAY
        yield c


def start(api: TestClient, scenario: str | None = None, **brief) -> str:
    cid = api.post("/api/campaigns", json={**DEMO_BRIEF, **brief}).json()["id"]
    plan = api.post(f"/api/campaigns/{cid}/plan" + (f"?scenario={scenario}" if scenario else ""))
    assert plan.status_code == 201, plan.text
    r = api.post(f"/api/campaigns/{cid}/render")
    assert r.status_code == 202, r.text
    return cid


def settle(api: TestClient, cid: str, timeout: float = 300, done: tuple = ()) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = api.get(f"/api/campaigns/{cid}").json()["status"]
        if (
            status in done or status not in TRANSIENT
        ) and not api.app.state.render_manager.active_job_for(cid):
            return status
        time.sleep(0.3)
    raise AssertionError("campaign did not settle")


def verifications(api: TestClient, cid: str) -> list[dict]:
    out = []
    for art in api.get(f"/api/campaigns/{cid}/artifacts").json():
        for v in api.get(f"/api/artifacts/{art['id']}/verifications").json():
            out.append({**api.get(f"/api/verifications/{v['id']}").json(), "art": art})
    return sorted(out, key=lambda v: v["created_at"])


def score(api: TestClient, handle: str) -> float:
    return api.get(f"/api/agents/{handle}/reputation").json()["score"]


def all_consistent(api: TestClient) -> bool:
    with api.app.state.session_factory() as s:
        return all(r.ok for r in reputation.recompute_all(s))


# ---- the main collaboration workflow ----------------------------------------------------------
def test_correct_campaign_is_verified_approved_and_released(tmp_path: Path):
    """30% discount and $35 sale price, rendered by the discovered producer, PASS."""
    with make_api(tmp_path) as api:
        cid = start(api)
        assert settle(api, cid) == "verified"
        (v,) = verifications(api, cid)
        rec = v["record"]
        assert v["verdict"] == "pass" and v["producer_id"] != v["verifier_id"]
        assert rec["facts"]["required"]["discount"] == {
            **rec["facts"]["required"]["discount"],
            "expected": "30%",
            "status": "confirmed",
        }
        assert rec["facts"]["required"]["sale_price"]["status"] == "confirmed"
        assert rec["facts"]["required"]["sale_price"]["confidence"] >= 70
        assert rec["sampling"]["complete_coverage"] is False
        assert rec["sampling"]["frames_inspected"] == len(rec["sampling"]["timestamps"]) > 6
        assert rec["artifact"]["sha256"] == v["art"]["sha256"]
        assert {c["check"] for c in rec["checks"]["technical"] if c["ok"]} >= {
            "codec",
            "resolution",
            "fps",
            "duration_seconds",
            "faststart",
        }
        with api.app.state.session_factory() as s:
            msg = s.get(Message, v["verdict_message_id"])
            assert msg.accepted and msg.type == "verdict.issue"
            assert s.get(Agent, msg.sender_id).handle == "SENTINEL"
            assert msg.payload["record_sha256"] == v["record_sha256"]
        producer = api.get(f"/api/agents/{v['producer_id']}").json()["handle"]
        assert score(api, producer) == 55.0

        aid = v["art"]["id"]
        assert api.get(f"/api/artifacts/{aid}/release").status_code == 403  # not approved yet
        r = api.post(
            f"/api/campaigns/{cid}/approval", json={"artifact_id": aid, "decision": "approve"}
        )
        assert r.status_code == 201, r.text
        assert score(api, "ATLAS") == 52.0 and score(api, "SENTINEL") == 52.0
        rel = api.get(f"/api/artifacts/{aid}/release")
        assert rel.status_code == 200 and rel.headers["x-verification-id"] == v["id"]
        assert rel.headers["x-artifact-sha256"] == v["artifact_sha256"]
        assert all_consistent(api)
        data_dir = api.app.state.settings.data_dir

    # Restart on the same data: scores persist and reconstruct from the ledger.
    with make_api(tmp_path) as api:
        assert api.app.state.settings.data_dir == data_dir
        assert score(api, producer) == 55.0 and score(api, "ATLAS") == 52.0
        check = api.get(f"/api/agents/{producer}/reputation/verify").json()
        assert check["consistent"] and check["entries"] == 1
        assert api.get(f"/api/artifacts/{aid}/release").status_code == 200


def test_wrong_discount_fails_is_penalised_and_reassigned_once(tmp_path: Path):
    """QUICKCUT shows 70% instead of 30%: FAIL, penalty, one reassignment to a real producer."""
    with make_api(tmp_path, quickcut_fault="wrong_discount") as api:
        cid = start(api, scenario="bad_work")
        assert settle(api, cid) == "verified"
        bad, good = verifications(api, cid)
        assert bad["record"]["producer"]["handle"] == "QUICKCUT"
        assert (bad["verdict"], bad["category"]) == ("fail", "incorrect_facts")
        wrong = [c for c in bad["record"]["facts"]["contradictions"] if c["confirmed"]]
        assert wrong[0]["value"] == "70%" and wrong[0]["strong_frames"] >= 2
        assert score(api, "QUICKCUT") == 36.0  # QA_FAIL -8, QA_FAIL_FACTS -6
        rules = [e["rule_id"] for e in api.get("/api/agents/QUICKCUT/reputation").json()["ledger"]]
        assert rules == ["QA_FAIL", "QA_FAIL_FACTS"]
        # The failed artifact can never be approved or released.
        r = api.post(
            f"/api/campaigns/{cid}/approval",
            json={"artifact_id": bad["art"]["id"], "decision": "approve"},
        )
        assert r.status_code == 409
        assert api.get(f"/api/artifacts/{bad['art']['id']}/release").status_code == 403
        # Reassigned through discovery to a non-test producer, which passed.
        assert good["record"]["producer"]["handle"] != "QUICKCUT" and good["verdict"] == "pass"
        plan = api.get(f"/api/campaigns/{cid}/plan").json()
        assert plan["plan"]["reassignment"]["from_producer_id"] == bad["producer_id"]
        assert plan["plan"]["reassignment"]["evidence"] == f"verification:{bad['id']}"
        assert all_consistent(api)


@pytest.mark.parametrize(
    ("fault", "category", "penalty"),
    [
        ("wrong_price", "incorrect_facts", 14.0),
        ("missing_price", "incorrect_facts", 14.0),
        ("conflicting_discount", "incorrect_facts", 14.0),
        ("short_duration", "poor_quality", 8.0),
        ("corrupt_output", "poor_quality", 8.0),
    ],
)
def test_incorrect_work_fails_and_needs_human_when_no_reassignment(
    tmp_path, fault, category, penalty
):
    with make_api(tmp_path, quickcut_fault=fault, max_auto_reassignments=0) as api:
        cid = start(api, scenario="bad_work")
        assert settle(api, cid) == "needs_human"
        (v,) = verifications(api, cid)
        assert (v["verdict"], v["category"]) == ("fail", category), v["explanation"]
        assert score(api, "QUICKCUT") == 50.0 - penalty
        assert score(api, "NOVA") == score(api, "LUMEN") == 50.0  # innocent agents untouched
        assert all_consistent(api)


# ---- uncertainty and infrastructure never punish ---------------------------------------------
def test_low_confidence_needs_review_without_penalty(tmp_path: Path):
    """THRESHOLD-DRIVEN: the pass threshold is set above Tesseract's maximum (~97) so the real
    OCR readings of a correct video count as low confidence."""
    with make_api(tmp_path, verify_pass_confidence=99.5) as api:
        cid = start(api)
        assert settle(api, cid) == "needs_review"
        (v,) = verifications(api, cid)
        assert v["category"] == "uncertain"
        producer = v["record"]["producer"]["handle"]
        assert score(api, producer) == 50.0
        aid = v["art"]["id"]
        body = {"artifact_id": aid, "decision": "approve"}
        assert api.post(f"/api/campaigns/{cid}/approval", json=body).status_code == 409
        r = api.post(
            f"/api/campaigns/{cid}/approval",
            json={**body, "acknowledge_uncertainty": True, "note": "checked by eye"},
        )
        assert r.status_code == 201 and r.json()["reputation_events"] == []  # no reward
        assert score(api, "ATLAS") == score(api, "SENTINEL") == 50.0
        assert api.get(f"/api/artifacts/{aid}/release").status_code == 200


def test_missing_ocr_dependency_needs_review_infrastructure(tmp_path: Path):
    with make_api(tmp_path, tesseract_binary="/nonexistent/tesseract") as api:
        cid = start(api)
        assert settle(api, cid) == "needs_review"
        (v,) = verifications(api, cid)
        assert (v["verdict"], v["category"]) == ("needs_review", "infrastructure")
        assert "tesseract" in v["explanation"]
        assert api.get("/api/agents/NOVA/reputation").json()["ledger"] == []


# ---- integrity, authorisation, replay, cancellation ------------------------------------------
def test_tampered_and_changed_artifacts(tmp_path: Path):
    with make_api(tmp_path, verify_automatically=False) as api:
        cid = start(api)
        assert settle(api, cid, done=("awaiting_verification",)) == "awaiting_verification"
        (art,) = api.get(f"/api/campaigns/{cid}/artifacts").json()
        path = api.app.state.settings.data_dir / art["file_path"]
        original = path.read_bytes()
        path.write_bytes(original + b"\0tampered")  # changed after the signed submission
        assert api.post(f"/api/artifacts/{art['id']}/verify").status_code == 202
        assert settle(api, cid) == "needs_human"  # integrity failures go to a human
        (v,) = verifications(api, cid)
        assert (v["verdict"], v["category"]) == ("fail", "integrity")
        assert score(api, "NOVA") == 50.0  # a changed file cannot be attributed to the producer

    with make_api(tmp_path / "b") as api:  # changed *after* a PASS verdict
        cid = start(api)
        assert settle(api, cid) == "verified"
        (v,) = verifications(api, cid)
        path = api.app.state.settings.data_dir / v["art"]["file_path"]
        path.write_bytes(path.read_bytes() + b"\0")
        r = api.post(
            f"/api/campaigns/{cid}/approval",
            json={"artifact_id": v["art"]["id"], "decision": "approve"},
        )
        assert r.status_code == 409 and r.json()["detail"]["code"] == "integrity_failure"
        assert api.get(f"/api/artifacts/{v['art']['id']}/release").status_code == 403


def test_unauthorized_and_self_verification_are_refused(tmp_path: Path):
    with make_api(tmp_path, verify_automatically=False) as api:
        cid = start(api)
        assert settle(api, cid, done=("awaiting_verification",)) == "awaiting_verification"
        (art,) = api.get(f"/api/campaigns/{cid}/artifacts").json()
        st = api.app.state
        with st.session_factory() as s:
            producer = s.get(Agent, art["producer_id"])
            producer_handle = producer.handle
            # 1. The producer signs its own PASS verdict: the bus refuses and penalises it.
            env = build_envelope(
                st.keystore,
                signer=producer.handle,
                recipient="ATLAS",
                type="verdict.issue",
                campaign_id=cid,
                payload={"artifact_id": art["id"], "verdict": "pass"},
            )
            res = MessageBus(s).submit(env)
            assert res.reason == "permission_denied:missing_scope"
            # 2. A verifier object built for the producer itself, or for an unselected agent.
            job = VerificationJob(
                campaign_id=cid,
                artifact_id=art["id"],
                submission_message_id=art["submission_message_id"],
                verifier_id=producer.id,
            )
            s.add(job)
            s.flush()
            for handle in (producer.handle, "LUMEN"):
                me = s.execute(select(Agent).where(Agent.handle == handle)).scalar_one()
                with pytest.raises(VerificationUnauthorized):
                    asyncio.run(Sentinel(st, me).verify(s, job, asyncio.Event()))
            s.rollback()
        assert score(api, producer_handle) == 40.0  # UNAUTHORIZED_ACTION only
        assert api.get(f"/api/artifacts/{art['id']}/verifications").json() == []


def test_replayed_verdict_has_no_second_effect(tmp_path: Path):
    with make_api(tmp_path) as api:
        cid = start(api)
        assert settle(api, cid) == "verified"
        (v,) = verifications(api, cid)
        producer = v["record"]["producer"]["handle"]
        st = api.app.state
        with st.session_factory() as s:
            row = s.get(Message, v["verdict_message_id"])
            replay = Envelope(
                id=row.envelope_id,
                campaign_id=row.campaign_id,
                type=row.type,
                sender=row.claimed_sender,
                recipient=row.recipient,
                created_at=row.created_at,
                nonce=row.nonce,
                payload=row.payload,
                payload_sha256=row.payload_sha256,
                signature=row.signature,
            )
            assert MessageBus(s).submit(replay).reason == "duplicate_message"
            assert accept_verdict(st, s, row.row_id) is None  # coordinator re-delivery
        assert score(api, producer) == 55.0
        # Re-verifying unchanged bytes under the same policy reuses the stored verdict.
        with st.session_factory() as s:
            assert s.execute(select(Verification)).scalars().all().__len__() == 1
        assert all_consistent(api)


def test_cancellation_during_verification_has_no_effect(tmp_path: Path):
    with make_api(tmp_path, verify_automatically=False) as api:
        cid = start(api)
        assert settle(api, cid, done=("awaiting_verification",)) == "awaiting_verification"
        (art,) = api.get(f"/api/campaigns/{cid}/artifacts").json()
        job_id = api.post(f"/api/artifacts/{art['id']}/verify").json()["verification_job_id"]
        deadline = time.monotonic() + 30
        while api.get(f"/api/verification-jobs/{job_id}").json()["status"] != "running":
            assert time.monotonic() < deadline
            time.sleep(0.05)
        time.sleep(1.0)  # inside frame extraction / OCR
        r = api.post(f"/api/campaigns/{cid}/cancel", json={"reason": "client withdrew"})
        assert r.status_code == 200 and r.json()["render_job_cancelled"]
        job = api.get(f"/api/verification-jobs/{job_id}").json()
        assert job["status"] == "cancelled"
        assert api.get(f"/api/campaigns/{cid}").json()["status"] == "cancelled"
        assert api.get(f"/api/artifacts/{art['id']}/verifications").json() == []
        assert score(api, "NOVA") == 50.0
        assert api.get(f"/api/artifacts/{art['id']}/release").status_code == 403
