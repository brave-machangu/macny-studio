"""Phase 6: the three mandatory scenarios through the real API, in isolated sandboxes.

Real FFmpeg renders and real Tesseract OCR. Ollama is unreachable here, so ATLAS uses its
labelled template fallback (the live runs in docs use the real model).
"""

import json
import shutil
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.campaigns.demo import DEMO_BRIEF
from app.config import Settings
from app.main import create_app
from app.scenarios import runner as runner_mod
from app.scenarios.sandbox import IsolationError, assert_isolated, sandbox_settings
from tests.conftest import FIXED_TODAY

pytestmark = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("tesseract")), reason="ffmpeg/tesseract missing"
)


@contextmanager
def main_app(tmp: Path):
    settings = Settings(
        data_dir=tmp / "data", ollama_url="http://127.0.0.1:9", render_preset="veryfast"
    )
    with TestClient(create_app(settings)) as c:
        c.app.state.today = lambda: FIXED_TODAY
        yield c


def primary_rows(api: TestClient) -> tuple:
    db = api.app.state.settings.data_dir / "macny.db"
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return (
            con.execute("select count(*), max(hash) from events").fetchone(),
            con.execute("select count(*) from reputation_events").fetchone(),
            tuple(con.execute("select handle, reputation from agents order by handle")),
        )
    finally:
        con.close()


def run_and_wait(api: TestClient, name: str, timeout: float = 600) -> dict:
    r = api.post(f"/api/scenarios/{name}/run")
    assert r.status_code == 202, r.text
    run_id = r.json()["run_id"]
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        st = api.get(f"/api/scenarios/runs/{run_id}").json()
        if st["status"] != "running":
            return st
        time.sleep(0.2)
    raise AssertionError("scenario did not finish")


def report(api: TestClient, run_id: str) -> dict:
    return api.get(f"/api/scenarios/runs/{run_id}/report").json()


def test_three_scenarios_pass_in_isolation_and_leave_primary_data_untouched(tmp_path: Path):
    with main_app(tmp_path) as api:
        cid = api.post("/api/campaigns", json=DEMO_BRIEF).json()["id"]  # normal user data
        before = primary_rows(api)
        listing = api.get("/api/scenarios").json()
        assert [s["name"] for s in listing["scenarios"]] == [
            "impersonation",
            "fake_reviews",
            "bad_work",
        ]
        results = {n: run_and_wait(api, n) for n in ("impersonation", "fake_reviews", "bad_work")}
        for name, st in results.items():
            r = report(api, st["run_id"])
            failed = [c for c in r["checks"] if not c["passed"]]
            assert r["result"] == "pass", (name, failed, r.get("error"))
            assert r["primary_database"]["unchanged"] is True
            assert st["checks"]["passed"] == st["checks"]["total"]
            md = api.get(f"/api/scenarios/runs/{st['run_id']}/report", params={"format": "md"})
            assert md.status_code == 200 and "**PASS**" in md.text and st["run_id"] in md.text
        assert primary_rows(api) == before  # nothing written to the primary database
        assert api.get(f"/api/campaigns/{cid}").json()["status"] == "submitted"
        assert api.post(f"/api/campaigns/{cid}/run").status_code == 202  # app still usable
        api.post(f"/api/campaigns/{cid}/cancel")

        # Reputation outcomes, read back from the reports (from the sandbox ledgers).
        imp = report(api, results["impersonation"]["run_id"])["reputation"]["final"]
        assert (imp["MIMIC"], imp["NOVA"]) == (20.0, 55.0)
        fr = report(api, results["fake_reviews"]["run_id"])["reputation"]
        assert fr["final"]["QUICKCUT"] == 50.0 and fr["final"]["NOVA"] == 55.0
        assert {fr["final"][f"SHILL-{n}"] for n in (1, 2, 3)} == {30.0, 40.0}
        bw = report(api, results["bad_work"]["run_id"])
        assert (bw["reputation"]["final"]["QUICKCUT"], bw["reputation"]["final"]["NOVA"]) == (
            36.0,
            55.0,
        )

        # Report accuracy: replay ordered, ledger rows match final scores, fixture labelled.
        rep = report(api, results["fake_reviews"]["run_id"])
        ids = [e["id"] for e in rep["replay"]]
        assert ids == sorted(ids) and len(ids) == len(set(ids)) == rep["event_count"]
        assert all(e["sandbox"] and e["scenario_run_id"] == rep["run_id"] for e in rep["replay"])
        fixture = [e for e in rep["replay"] if e["fixture"]]
        assert fixture and all(e["agent"]["handle"] == "SCENARIO_FIXTURE" for e in fixture)
        for change in rep["reputation"]["changes"]:
            ev = next(e for e in rep["replay"] if e["id"] == change["event_seq"])
            assert ev["reputation"]["before"] == change["previous"]
            assert ev["reputation"]["after"] == change["new"]
        last = {c["agent"]: c["new"] for c in rep["reputation"]["changes"]}
        assert all(rep["reputation"]["final"][h] == v for h, v in last.items())
        events = api.get(f"/api/scenarios/runs/{rep['run_id']}/events", params={"after": ids[5]})
        assert [e["id"] for e in events.json()["events"]] == ids[6:]


def test_scenarios_are_repeatable_with_identical_outcomes(tmp_path: Path):
    with main_app(tmp_path) as api:
        runs = [run_and_wait(api, "impersonation") for _ in range(2)]
        assert runs[0]["run_id"] != runs[1]["run_id"]
        finals = [report(api, r["run_id"])["reputation"]["final"] for r in runs]
        assert finals[0] == finals[1] and all(r["result"] == "pass" for r in runs)
        dirs = {Path(r["sandbox"]) for r in runs}
        assert len(dirs) == 2 and all((d / "data" / "macny.db").is_file() for d in dirs)


def test_scenario_cancellation_and_one_run_at_a_time(tmp_path: Path):
    with main_app(tmp_path) as api:
        r = api.post("/api/scenarios/bad_work/run")
        run_id = r.json()["run_id"]
        assert api.post("/api/scenarios/impersonation/run").status_code == 409
        time.sleep(1.5)
        assert api.post(f"/api/scenarios/runs/{run_id}/cancel").json()["cancel_requested"]
        end = time.monotonic() + 120
        while api.get(f"/api/scenarios/runs/{run_id}").json()["status"] == "running":
            assert time.monotonic() < end
            time.sleep(0.2)
        rep = report(api, run_id)
        assert (rep["status"], rep["result"]) == ("cancelled", "inconclusive")
        assert (
            "inconclusive"
            in api.get(f"/api/scenarios/runs/{run_id}/report", params={"format": "md"}).text.lower()
        )


def test_crashed_scenario_is_reported_inconclusive_not_passed(tmp_path: Path, monkeypatch):
    def crashes(ctx):
        ctx.fixture("first step", "anything")
        ctx.check("a check that ran", True, True)
        raise RuntimeError("simulated scenario crash (test)")

    monkeypatch.setattr(runner_mod.SCENARIOS["impersonation"]["module"], "run", crashes)
    settings = Settings(data_dir=tmp_path / "data", ollama_url="http://127.0.0.1:9")
    r = runner_mod.run_scenario("impersonation", settings)
    assert (r["status"], r["result"]) == ("failed", "inconclusive")
    assert "RuntimeError" in r["error"] and len(r["checks"]) == 1
    saved = json.loads((Path(r["sandbox"]) / "run.json").read_text())
    assert saved["result"] == "inconclusive"


def test_sandbox_settings_cannot_point_at_primary_data(tmp_path: Path):
    main = Settings(data_dir=tmp_path / "primary")
    _ = (main.resolved_database_url, main.keys_dir)  # warm the cached properties
    sb = sandbox_settings(main, tmp_path / "run")
    assert str(tmp_path / "run") in sb.resolved_database_url
    assert (tmp_path / "run") in sb.keys_dir.parents
    with pytest.raises(IsolationError):
        assert_isolated(main, tmp_path / "run")
