"""Phase 5: single-call orchestration, live SSE, reconnection, human control and recovery.

Real FFmpeg + Tesseract wherever a verdict matters. ATLAS uses its labelled template fallback
(Ollama unreachable in tests). The only test double is ``SlowLLM`` below: a LABELLED latency
wrapper around the real (offline) LLM client so cancellation *during planning* is deterministic.
"""

import asyncio
import json
import shutil
import threading
import time
from contextlib import contextmanager, suppress
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.campaigns.demo import DEMO_BRIEF
from app.config import Settings
from app.core import reputation
from app.core.eventlog import verify_chain
from app.main import create_app
from app.models import Agent, CampaignExecution, Verification
from tests.conftest import FIXED_TODAY

pytestmark = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("tesseract")), reason="ffmpeg/tesseract missing"
)


@contextmanager
def make_api(tmp: Path, **overrides):
    opts = {"render_preset": "veryfast", "sse_poll_seconds": 0.05, **overrides}
    settings = Settings(data_dir=tmp / "data", ollama_url="http://127.0.0.1:9", **opts)
    with TestClient(create_app(settings)) as c:
        c.app.state.today = lambda: FIXED_TODAY
        yield c


def create(api: TestClient, **brief) -> str:
    return api.post("/api/campaigns", json={**DEMO_BRIEF, **brief}).json()["id"]


def parse_sse(text: str) -> list[dict]:
    """Return data payloads of real events (skips retry/heartbeat/stream.end)."""
    out = []
    for frame in text.split("\n\n"):
        fields = {}
        for line in frame.splitlines():
            if line.startswith(":") or ": " not in line:
                continue
            k, v = line.split(": ", 1)
            fields[k] = v
        if "data" in fields and fields.get("event") != "stream.end":
            data = json.loads(fields["data"])
            assert str(data["id"]) == fields["id"] and data["type"] == fields["event"]
            out.append(data)
    return out


def stream(api: TestClient, cid: str, **params) -> str:
    r = api.get(f"/api/campaigns/{cid}/events/stream", params={"close_on_idle": True, **params})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    return r.text


def wait_status(api: TestClient, cid: str, wanted: set[str], timeout: float = 120) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        s = api.get(f"/api/campaigns/{cid}/status").json()
        if s["status"] in wanted:
            return s["status"]
        time.sleep(0.05)
    raise AssertionError(f"never reached {wanted}")


def settle(api: TestClient, cid: str) -> dict:
    stream(api, cid)  # returns once no automated work is pending
    return api.get(f"/api/campaigns/{cid}/status").json()


def in_order(types: list[str], expected: list[str]) -> bool:
    it = iter(types)
    return all(any(t == e for t in it) for e in expected)


# ---- complete campaign ------------------------------------------------------------------------
def test_single_call_campaign_streams_stops_at_gate_then_releases(tmp_path: Path):
    with make_api(tmp_path) as api:
        cid = create(api)
        t0 = time.monotonic()
        r = api.post(f"/api/campaigns/{cid}/run")
        ack = time.monotonic() - t0
        assert r.status_code == 202 and ack < 2.0, (r.text, ack)
        ex_id = r.json()["execution_id"]
        dup = api.post(f"/api/campaigns/{cid}/run")
        assert dup.status_code == 409 and dup.json()["detail"]["code"] == "execution_in_progress"

        # Two read-only observers in parallel see the identical ordered stream.
        results: dict[int, str] = {}

        def observe(i: int) -> None:
            results[i] = stream(api, cid)

        threads = [threading.Thread(target=observe, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(300)
        a, b = parse_sse(results[0]), parse_sse(results[1])
        ids = [e["id"] for e in a]
        assert ids == [e["id"] for e in b] and ids == sorted(set(ids))  # ordered, no duplicates
        types = [e["type"] for e in a]
        assert in_order(
            types,
            [
                "campaign.started",
                "atlas.planning_started",
                "discovery.started",
                "discovery.candidate_evaluated",
                "discovery.partner_selected",
                "atlas.strategy_created",
                "atlas.task_offered",
                "producer.task_accepted",
                "render.completed",
                "artifact.submitted",
                "verification.started",
                "verification.fact_checked",
                "verification.verdict_signed",
                "verification.completed",
                "reputation.updated",
                "approval.requested",
                "execution.awaiting_human",
            ],
        ), types
        last = a[-1]
        assert last["state"] == "verified" and last["stage"] == "awaiting_human_approval"
        facts = [e for e in a if e["type"] == "verification.fact_checked"]
        assert facts[-1]["progress"] == {
            "done": len(facts),
            "total": len(facts),
            "unit": "required facts",
        }
        assert next(e for e in a if e["type"] == "render.completed")["duration_ms"] > 0
        assert all(e["agent"]["handle"] and e["timestamp"] and e["explanation"] for e in a)

        # Nothing was approved or released automatically.
        status = api.get(f"/api/campaigns/{cid}/status").json()
        assert status["status"] == "verified" and status["approval"]["required"] is True
        assert status["execution"]["id"] == ex_id
        assert status["execution"]["status"] == "awaiting_human"
        aid = status["artifact"]["id"]
        assert api.get(f"/api/artifacts/{aid}/release").status_code == 403
        m = status["execution"]["metrics"]
        assert {
            "acknowledge_ms",
            "planning_total_ms",
            "discovery_ms",
            "render_ms",
            "verification_ms",
            "automated_total_ms",
        } <= set(m)

        # Reconnection: Last-Event-ID / ?after give exactly the missed events.
        cut = ids[len(ids) // 2]
        tail = parse_sse(stream(api, cid, follow=False, after=cut))
        assert [e["id"] for e in tail] == [i for i in ids if i > cut]
        hdr = api.get(
            f"/api/campaigns/{cid}/events/stream",
            params={"follow": False},
            headers={"Last-Event-ID": str(cut)},
        )
        assert [e["id"] for e in parse_sse(hdr.text)] == [i for i in ids if i > cut]
        assert tail[0]["state"] == next(e for e in a if e["id"] == tail[0]["id"])["state"]
        tl = api.get(f"/api/campaigns/{cid}/timeline").json()
        assert [e["id"] for e in tl["events"]] == ids

        # Human approval bound to the verified bytes, then release.
        bad = api.post(f"/api/campaigns/{cid}/approve", json={"artifact_sha256": "0" * 64})
        assert bad.status_code == 409 and bad.json()["detail"]["code"] == "artifact_mismatch"
        ok = api.post(
            f"/api/campaigns/{cid}/approve", json={"artifact_sha256": status["artifact"]["sha256"]}
        )
        assert ok.status_code == 201, ok.text
        rel = api.get(f"/api/artifacts/{aid}/release")
        assert rel.status_code == 200
        final = api.get(f"/api/campaigns/{cid}/status").json()
        assert final["status"] == "released" and final["release"]["released"]
        assert final["execution"]["status"] == "completed"
        assert final["execution"]["stage"] == "released"  # Phase 6: stage mirrors the outcome
        assert final["execution"]["metrics"]["human_wait_ms"] >= 0
        assert "human_wait_ms" not in m  # automated metrics never include human time
        more = parse_sse(stream(api, cid, follow=False, after=ids[-1]))
        assert [e["type"] for e in more][-2:] == ["campaign.state_changed", "campaign.released"]
        with api.app.state.session_factory() as s:
            assert all(r.ok for r in reputation.recompute_all(s))
            assert verify_chain(s).ok


def test_failed_work_is_reassigned_and_human_rejection_needs_reason(tmp_path: Path):
    with make_api(tmp_path, quickcut_fault="wrong_discount") as api:
        cid = create(api)
        assert (
            api.post(f"/api/campaigns/{cid}/run", json={"scenario": "bad_work"}).status_code == 202
        )
        status = settle(api, cid)  # no observer was connected while it ran
        assert status["status"] == "verified"
        assert status["plan"]["reassignment"]["from_producer_id"]
        events = api.get(f"/api/campaigns/{cid}/timeline").json()["events"]  # full recovery
        types = [e["type"] for e in events]
        assert in_order(
            types,
            [
                "verification.completed",
                "reputation.updated",
                "campaign.reassigning",
                "campaign.reassigned",
                "render.stage_entered",
                "render.completed",
                "verification.completed",
                "approval.requested",
            ],
        )
        assert status["execution"]["metrics"]["reassignment_ms"] is not None
        assert len(status["execution"]["metrics"]["render_ms"]) == 2
        assert api.post(f"/api/campaigns/{cid}/reject", json={"reason": ""}).status_code == 422
        r = api.post(f"/api/campaigns/{cid}/reject", json={"reason": "brand tone not right"})
        assert r.status_code == 201 and r.json()["campaign_status"] == "human_rejected"
        decided = api.get(f"/api/campaigns/{cid}/status").json()["execution"]
        assert (decided["status"], decided["stage"]) == ("completed", "rejected")
        assert api.get(f"/api/artifacts/{status['artifact']['id']}/release").status_code == 403
        assert api.get("/api/agents/QUICKCUT/reputation").json()["score"] == 36.0


# ---- cancellation -----------------------------------------------------------------------------
class SlowLLM:
    """LABELLED TEST DOUBLE: waits (up to 30 s) for cancellation, then delegates to the real,
    offline OllamaClient. It adds latency only; it never fabricates model output."""

    def __init__(self, real) -> None:
        self.real = real
        self.waiting = threading.Event()

    async def generate(self, *args, cancel=None, **kwargs):
        self.waiting.set()
        if cancel is not None:
            with suppress(TimeoutError):
                await asyncio.wait_for(cancel.wait(), 30)
        return await self.real.generate(*args, cancel=cancel, **kwargs)


def test_cancel_during_planning_is_final_idempotent_and_penalises_no_one(tmp_path: Path):
    with make_api(tmp_path, sse_heartbeat_seconds=0.2) as api:
        slow = SlowLLM(api.app.state.llm)
        api.app.state.llm = slow
        cid = create(api)
        assert api.post(f"/api/campaigns/{cid}/run").status_code == 202
        assert slow.waiting.wait(10)
        body: dict = {}
        th = threading.Thread(target=lambda: body.update(text=stream(api, cid)))
        th.start()
        time.sleep(0.6)  # stream is open while ATLAS waits: heartbeats keep it alive
        t0 = time.monotonic()
        r = api.post(f"/api/campaigns/{cid}/cancel", json={"reason": "client withdrew"})
        assert r.status_code == 200 and r.json()["previous_status"] == "planning"
        assert time.monotonic() - t0 < 5
        again = api.post(f"/api/campaigns/{cid}/cancel")
        assert again.status_code == 200 and again.json()["already_cancelled"]
        th.join(30)
        assert ": heartbeat" in body["text"]
        types = [e["type"] for e in parse_sse(body["text"])]
        assert "campaign.cancelled" in types and "atlas.strategy_created" not in types
        status = api.get(f"/api/campaigns/{cid}/status").json()
        assert status["status"] == "cancelled" and status["execution"]["status"] == "cancelled"
        assert "cancel_response_ms" in status["execution"]["metrics"]
        assert api.post(f"/api/campaigns/{cid}/run").status_code == 409  # cancelled is final
        assert {
            a["score"]
            for a in (
                api.get(f"/api/agents/{h}/reputation").json() for h in ("ATLAS", "NOVA", "SENTINEL")
            )
        } == {50.0}


@pytest.mark.parametrize("stage", ["rendering", "verifying"])
def test_cancel_during_render_and_verification(tmp_path: Path, stage: str):
    with make_api(tmp_path, render_preset="slow" if stage == "rendering" else "veryfast") as api:
        cid = create(api)
        assert api.post(f"/api/campaigns/{cid}/run").status_code == 202
        wait_status(api, cid, {stage})
        time.sleep(0.5)
        r = api.post(f"/api/campaigns/{cid}/cancel", json={"reason": "stop"})
        assert r.status_code == 200 and r.json()["render_job_cancelled"] is True
        status = settle(api, cid)
        assert status["status"] == "cancelled" and status["execution"]["status"] == "cancelled"
        assert status["approval"]["decision"] is None and not status["release"]["eligible"]
        assert api.post(f"/api/campaigns/{cid}/approve", json={}).status_code in (409,)
        with api.app.state.session_factory() as s:
            assert reputation.count_entries(s) == 0  # nobody penalised for a human decision
            if stage == "verifying":
                assert s.execute(select(Verification)).scalars().all() == []


def test_cancelled_reassignment_starts_no_render(tmp_path: Path):
    """Cancel while the coordinator is between the FAIL and the reassignment render."""
    from app.production import verification as coord

    with make_api(tmp_path, quickcut_fault="wrong_discount") as api:
        original = coord.Atlas.reassign
        cancelled = threading.Event()

        def reassign_then_cancel(self, campaign, *a, **kw):  # wraps the real method
            with api.app.state.session_factory() as s:
                from app.campaigns.service import transition_if

                assert transition_if(s, campaign.id, "reassigning", "cancelled", "OPERATOR")
                s.commit()
            cancelled.set()
            return original(self, campaign, *a, **kw)

        coord.Atlas.reassign = reassign_then_cancel
        try:
            cid = create(api)
            api.post(f"/api/campaigns/{cid}/run", json={"scenario": "bad_work"})
            status = settle(api, cid)
        finally:
            coord.Atlas.reassign = original
        assert cancelled.is_set() and status["status"] == "cancelled"
        assert status["execution"]["status"] == "cancelled"
        r = api.get(f"/api/campaigns/{cid}/timeline").json()["events"]
        assert sum(e["type"] == "render.completed" for e in r) == 1  # no second render


# ---- failure recovery -------------------------------------------------------------------------
def test_no_eligible_producer_or_verifier_fails_explicitly(tmp_path: Path):
    with make_api(tmp_path) as api:
        with api.app.state.session_factory() as s:
            for a in s.execute(select(Agent).where(Agent.role.like("%producer%"))).scalars():
                a.available = False
            s.commit()
        cid = create(api)
        api.post(f"/api/campaigns/{cid}/run")
        status = settle(api, cid)
        assert status["status"] == "planning_failed" and status["execution"]["status"] == "failed"
        assert "no eligible producer" in status["execution"]["error"]
        assert status["next_actions"][0] == "run"  # retryable
    with make_api(tmp_path / "b") as api:
        api.post("/api/agents/SENTINEL/suspend", json={"reason": "verifier outage"})
        cid = create(api)
        api.post(f"/api/campaigns/{cid}/run")
        status = settle(api, cid)
        assert status["status"] == "planning_failed"
        types = [e["type"] for e in api.get(f"/api/campaigns/{cid}/timeline").json()["events"]]
        assert "discovery.no_candidate" in types and types[-1] == "campaign.failed"


def test_render_failure_and_database_error_leave_retryable_states(tmp_path: Path, monkeypatch):
    with make_api(tmp_path, ffmpeg_binary="/nonexistent/ffmpeg") as api:
        cid = create(api)
        api.post(f"/api/campaigns/{cid}/run")
        status = settle(api, cid)
        assert status["status"] == "render_failed" and status["execution"]["status"] == "failed"
        assert score_all(api) == {50.0}  # infrastructure failure is nobody's fault

    from app.production import manager

    def broken(*_a, **_k):
        raise OperationalError("INSERT verification_jobs", {}, Exception("database is locked"))

    monkeypatch.setattr(manager, "queue_verification", broken)
    with make_api(tmp_path / "b") as api:
        cid = create(api)
        api.post(f"/api/campaigns/{cid}/run")
        status = settle(api, cid)
        assert status["status"] == "awaiting_verification"  # never marked successful
        assert status["execution"]["status"] == "failed"
        assert "OperationalError" in status["execution"]["error"]
        monkeypatch.undo()
        assert api.post(f"/api/campaigns/{cid}/run").status_code == 202  # resumes at verify
        assert settle(api, cid)["status"] == "verified"


def score_all(api: TestClient) -> set[float]:
    return {a["reputation"] for a in api.get("/api/agents").json()}


def test_restart_interrupts_execution_and_run_resumes(tmp_path: Path):
    with make_api(tmp_path) as api:
        slow = SlowLLM(api.app.state.llm)
        api.app.state.llm = slow
        cid = create(api)
        api.post(f"/api/campaigns/{cid}/run")
        assert slow.waiting.wait(10)
        # Leave the TestClient while ATLAS is mid-planning: lifespan shutdown = a restart.
    with make_api(tmp_path) as api:
        status = api.get(f"/api/campaigns/{cid}/status").json()
        assert status["status"] == "planning_failed"
        assert status["execution"]["status"] in ("interrupted", "cancelled", "failed")
        with api.app.state.session_factory() as s:
            assert (
                s.execute(select(CampaignExecution).where(CampaignExecution.status == "running"))
                .scalars()
                .all()
                == []
            )
        assert api.post(f"/api/campaigns/{cid}/run").status_code == 202
        assert settle(api, cid)["status"] == "verified"


# ---- access control and probation -------------------------------------------------------------
def test_api_refuses_non_loopback_clients(tmp_path: Path):
    settings = Settings(data_dir=tmp_path / "data", ollama_url="http://127.0.0.1:9")
    with TestClient(create_app(settings), client=("203.0.113.7", 50000)) as remote:
        r = remote.post("/api/campaigns/x/approve", json={})
        assert r.status_code == 403 and r.json()["detail"]["code"] == "loopback_only"


def test_probation_allows_supervised_reevaluation_without_free_points(tmp_path: Path):
    """LABELLED FIXTURE verdicts bring LUMEN below the discovery minimum."""
    with make_api(tmp_path) as api:
        with api.app.state.session_factory() as s:
            lumen = s.execute(select(Agent).where(Agent.handle == "LUMEN")).scalar_one()
            sentinel = s.execute(select(Agent).where(Agent.handle == "SENTINEL")).scalar_one()
            for i in range(2):
                v = Verification(
                    campaign_id="test-fixture",
                    artifact_ref="test-fixture",
                    producer_id=lumen.id,
                    verifier_id=sentinel.id,
                    verdict="fail",
                )
                s.add(v)
                s.flush()
                reputation.apply(
                    s,
                    agent_id=lumen.id,
                    rule_id="QA_FAIL",
                    evidence_id=v.id,
                    task_ref=f"fixture:{i}",
                    campaign_id=None,
                    explanation="fixture",
                )
            s.commit()
        assert api.get("/api/agents/LUMEN").json()["reputation"] == 34.0
        brief = {"creative_style": "product_showcase"}
        normal = api.post(f"/api/campaigns/{create(api, **brief)}/plan").json()
        assert normal["producer_id"] != lumen.id  # below 40: not selected normally
        assert api.post("/api/agents/NOVA/probation", json={"reason": "x" * 5}).status_code == 409
        r = api.post("/api/agents/LUMEN/probation", json={"reason": "reviewed past failures"})
        assert r.status_code == 200 and r.json()["reputation"] == 34.0  # no points granted
        sup = api.post(
            f"/api/campaigns/{create(api, **brief)}/plan", params={"scenario": "probation"}
        ).json()
        assert sup["producer_id"] == lumen.id and "probation" in sup["explanation"]
        with api.app.state.session_factory() as s:
            agent = s.get(Agent, lumen.id)
            assert (
                reputation.settle_probation(
                    s, agent, verdict="pass", min_reputation=40, evidence_ref="test"
                )
                == "probation_continues"
            )
            assert (
                reputation.settle_probation(
                    s, agent, verdict="fail", min_reputation=40, evidence_ref="test"
                )
                == "probation_failed"
            )
            assert agent.status == "suspended" and agent.probation is False
