"""End-to-end production through the HTTP API: discovery-selected producer, signed messages,
persisted artifact, pending verification, cancellation, duplicates and failure recovery."""

import hashlib
import json
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.campaigns.demo import DEMO_BRIEF
from app.config import Settings
from app.core.eventlog import verify_chain
from app.main import create_app
from app.models import Agent, Message, RenderJob
from tests.conftest import FIXED_TODAY

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        ollama_url="http://127.0.0.1:9",
        render_width=360,
        render_height=640,
        render_preset="ultrafast",
        verify_automatically=False,  # Phase 3 tests isolate rendering; Phase 4 tests chain it
        render_crf=28,
        render_threads=2,
    )


@pytest.fixture
def api(settings: Settings):
    with TestClient(create_app(settings)) as c:
        c.app.state.today = lambda: FIXED_TODAY
        yield c


def _planned(api: TestClient, **brief) -> dict:
    camp = api.post("/api/campaigns", json={**DEMO_BRIEF, **brief}).json()
    plan = api.post(f"/api/campaigns/{camp['id']}/plan")
    assert plan.status_code == 201, plan.text
    return {"id": camp["id"], "plan": plan.json()}


def _wait(api: TestClient, job_id: str, timeout: float = 90) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = api.get(f"/api/render-jobs/{job_id}").json()
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.2)
    raise AssertionError("render job did not finish")


def _render(api: TestClient, cid: str) -> dict:
    r = api.post(f"/api/campaigns/{cid}/render")
    assert r.status_code == 202, r.text
    return _wait(api, r.json()["id"])


def test_render_produces_persisted_pending_artifact(api: TestClient, settings: Settings):
    c = _planned(api)
    assert c["plan"]["strategy_source"] == "template_fallback"  # Ollama is offline in tests
    job = _render(api, c["id"])
    assert job["status"] == "completed", job
    art = api.get(f"/api/artifacts/{job['artifact_id']}").json()
    assert art["verification_status"] == "pending_verification"
    assert "UNVERIFIED" in art["notice"]
    assert (art["width"], art["height"], art["codec"]) == (360, 640, "h264")
    assert art["duration_seconds"] == pytest.approx(15.0, abs=0.05)
    path = settings.data_dir / art["file_path"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == art["sha256"]
    assert path.stat().st_size == art["size_bytes"]
    manifest_file = path.with_suffix(".manifest.json")
    assert hashlib.sha256(manifest_file.read_bytes()).hexdigest() == art["manifest_sha256"]
    m = json.loads(manifest_file.read_text())
    assert m["file"]["sha256"] == art["sha256"]
    assert m["verification_status"] == "pending_verification"
    assert len(m["verification_samples"]) == len(m["scenes"])
    assert m["campaign"]["approved_facts"]["sale_price"] == "$35"
    assert all("box" in t for s in m["scenes"] for t in s["texts"])
    assert api.get(f"/api/campaigns/{c['id']}").json()["status"] == "awaiting_verification"
    listing = api.get(f"/api/campaigns/{c['id']}/artifacts").json()
    assert [a["id"] for a in listing] == [art["id"]]
    assert not list((settings.data_dir / "render_tmp").glob("*"))  # temp work removed


def test_producer_is_the_one_discovery_selected(api: TestClient):
    for style, template_prefix in [
        ("lifestyle", "nova_"),
        ("product_showcase", "lumen_"),
        ("bold_typography", "orbit_"),
    ]:
        c = _planned(api, creative_style=style)
        selected = c["plan"]["plan"]["selected_producer"]
        job = _render(api, c["id"])
        assert job["status"] == "completed", job
        assert job["producer_id"] == selected["agent_id"]
        art = api.get(f"/api/artifacts/{job['artifact_id']}").json()
        assert art["template_id"].startswith(template_prefix)


def test_signed_handshake_and_submission_are_on_the_bus(api: TestClient):
    c = _planned(api)
    job = _render(api, c["id"])
    with api.app.state.session_factory() as s:
        msgs = (
            s.execute(
                select(Message).where(Message.campaign_id == c["id"]).order_by(Message.received_at)
            )
            .scalars()
            .all()
        )
        handles = {a.id: a.handle for a in s.execute(select(Agent)).scalars()}
        flow = [(m.type, handles[m.sender_id], m.accepted) for m in msgs]
        assert ("task.offer", "ATLAS", True) in flow
        assert ("task.accept", "NOVA", True) in flow
        assert ("artifact.submit", "NOVA", True) in flow
        sub = next(m for m in msgs if m.type == "artifact.submit")
        art = api.get(f"/api/artifacts/{job['artifact_id']}").json()
        assert art["submission_message_id"] == sub.row_id
        assert sub.recipient == c["plan"]["plan"]["selected_verifier"]["handle"]
        assert sub.payload["sha256"] == art["sha256"]
        assert verify_chain(s).ok
    events = api.get("/api/events", params={"campaign_id": c["id"], "limit": 100}).json()
    actions = [e["action"] for e in events["items"]]
    assert "producer.decisions" in actions and "artifact.created" in actions
    assert "verdict.issue" not in actions  # rendering never implies approval


def test_preview_is_marked_unverified_and_integrity_checked(api: TestClient, settings):
    job = _render(api, _planned(api)["id"])
    r = api.get(f"/api/artifacts/{job['artifact_id']}/preview")
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4"
    assert r.headers["x-verification-status"] == "pending_verification"
    assert "UNVERIFIED" in r.headers["x-macny-notice"]
    art = api.get(f"/api/artifacts/{job['artifact_id']}").json()
    with (settings.data_dir / art["file_path"]).open("ab") as fh:
        fh.write(b"tampered")
    r = api.get(f"/api/artifacts/{job['artifact_id']}/preview")
    assert r.status_code == 409 and r.json()["type"] == "integrity_failure"


def test_invalid_state_transitions_are_rejected(api: TestClient):
    camp = api.post("/api/campaigns", json=DEMO_BRIEF).json()
    r = api.post(f"/api/campaigns/{camp['id']}/render")  # not planned yet
    assert r.status_code == 409 and r.json()["type"] == "illegal_transition"
    c = _planned(api)
    assert _render(api, c["id"])["status"] == "completed"
    r = api.post(f"/api/campaigns/{c['id']}/render")  # already awaiting verification
    assert r.status_code == 409
    assert api.post("/api/campaigns/nope/render").status_code == 404
    assert api.get("/api/artifacts/nope").status_code == 404


def test_duplicate_render_is_refused_while_one_is_running(api: TestClient, settings):
    settings.render_preset = "slow"
    settings.render_width, settings.render_height = 720, 1280
    c = _planned(api)
    first = api.post(f"/api/campaigns/{c['id']}/render")
    assert first.status_code == 202
    dup = api.post(f"/api/campaigns/{c['id']}/render")
    assert dup.status_code == 409 and dup.json()["type"] == "render_in_progress"
    api.post(f"/api/campaigns/{c['id']}/cancel", json={"reason": "test cleanup"})
    _wait(api, first.json()["id"])


def test_cancel_stops_render_and_releases_nothing(api: TestClient, settings):
    settings.render_preset = "slow"
    settings.render_width, settings.render_height = 720, 1280
    c = _planned(api)
    job_id = api.post(f"/api/campaigns/{c['id']}/render").json()["id"]
    for _ in range(100):
        if api.get(f"/api/render-jobs/{job_id}").json()["status"] == "running":
            break
        time.sleep(0.05)
    time.sleep(0.5)
    r = api.post(f"/api/campaigns/{c['id']}/cancel", json={"reason": "operator test"})
    assert r.status_code == 200 and r.json()["render_job_cancelled"] is True
    job = _wait(api, job_id)
    assert job["status"] == "cancelled" and job["artifact_id"] is None
    assert api.get(f"/api/campaigns/{c['id']}").json()["status"] == "cancelled"
    assert api.get(f"/api/campaigns/{c['id']}/artifacts").json() == []
    assert not list((settings.data_dir / "render_tmp").glob("*"))
    assert not list((settings.data_dir / "artifacts").glob(f"{c['id']}/*"))
    again = api.post(f"/api/campaigns/{c['id']}/cancel")  # Phase 5: idempotent
    assert again.status_code == 200 and again.json()["already_cancelled"] is True
    actions = [
        e["action"]
        for e in api.get("/api/events", params={"campaign_id": c["id"], "limit": 100}).json()[
            "items"
        ]
    ]
    assert "campaign.cancelled" in actions and "render.cancelled" in actions


def test_cancel_does_not_delete_completed_artifacts(api: TestClient, settings):
    c = _planned(api)
    job = _render(api, c["id"])
    assert api.post(f"/api/campaigns/{c['id']}/cancel").status_code == 200
    art = api.get(f"/api/artifacts/{job['artifact_id']}").json()
    assert (settings.data_dir / art["file_path"]).is_file()


def test_render_failure_is_recorded_and_recoverable(api: TestClient, settings):
    c = _planned(api)
    settings.ffmpeg_binary = "/bin/false"
    job = _render(api, c["id"])
    assert job["status"] == "failed" and "ProcessFailed" in job["error"]
    assert api.get(f"/api/campaigns/{c['id']}").json()["status"] == "render_failed"
    assert api.get(f"/api/campaigns/{c['id']}/artifacts").json() == []
    assert not list((settings.data_dir / "render_tmp").glob("*"))
    settings.ffmpeg_binary = "ffmpeg"
    retry = _render(api, c["id"])
    assert retry["status"] == "completed"
    with api.app.state.session_factory() as s:
        statuses = [
            j.status
            for j in s.execute(
                select(RenderJob)
                .where(RenderJob.campaign_id == c["id"])
                .order_by(RenderJob.created_at)
            ).scalars()
        ]
    assert statuses == ["failed", "completed"]  # the failure stays in the audit trail


def test_unavailable_producer_declines_over_the_bus(api: TestClient):
    c = _planned(api)
    with api.app.state.session_factory() as s:
        producer = s.get(Agent, c["plan"]["plan"]["selected_producer"]["agent_id"])
        producer.available = False
        s.commit()
    job = _render(api, c["id"])
    assert job["status"] == "declined" and "not active and available" in job["error"]
    assert api.get(f"/api/campaigns/{c['id']}").json()["status"] == "render_failed"
    with api.app.state.session_factory() as s:
        types = [
            m.type
            for m in s.execute(select(Message).where(Message.campaign_id == c["id"])).scalars()
        ]
    assert "task.decline" in types and "artifact.submit" not in types


def test_restart_reconciles_interrupted_jobs_and_orphan_files(settings: Settings):
    """Simulate a crash mid-render: the next start must not leave the campaign stuck."""
    with TestClient(create_app(settings)) as api:
        api.app.state.today = lambda: FIXED_TODAY
        c = _planned(api)
        with api.app.state.session_factory() as s:
            from app.campaigns.service import transition
            from app.models import Campaign, CampaignPlan

            camp = s.get(Campaign, c["id"])
            plan = s.execute(select(CampaignPlan).where(CampaignPlan.campaign_id == c["id"]))
            plan = plan.scalar_one()
            transition(s, camp, "rendering", "OPERATOR")
            s.add(
                RenderJob(
                    id="job-crashed",
                    campaign_id=c["id"],
                    plan_id=plan.id,
                    producer_id=plan.producer_id,
                    status="running",
                )
            )
            s.commit()
    # Leftovers a crash would leave behind.
    (settings.data_dir / "render_tmp" / "job-crashed").mkdir(parents=True)
    orphan_dir = settings.data_dir / "artifacts" / c["id"]
    orphan_dir.mkdir(parents=True)
    (orphan_dir / "never-committed.mp4").write_bytes(b"partial")

    with TestClient(create_app(settings)) as api:
        report = api.app.state.recovery
        assert report.interrupted_jobs == ["job-crashed"]
        assert report.temp_dirs_removed == 1
        assert len(report.quarantined_files) == 1
        assert api.get("/api/render-jobs/job-crashed").json()["status"] == "failed"
        assert api.get(f"/api/campaigns/{c['id']}").json()["status"] == "render_failed"
        assert not (orphan_dir / "never-committed.mp4").exists()
        assert (settings.data_dir / report.quarantined_files[0]).exists()  # kept, not deleted
        assert api.get("/api/events/verify").json()["ok"]
