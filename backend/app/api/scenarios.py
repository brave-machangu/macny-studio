"""Scenario endpoints. Runs execute in an isolated sandbox (own DB/keys) on a background
thread; the primary database is never written. One scenario at a time (bounded resources)."""

import json
import threading
import uuid
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from app.db import make_engine, make_session_factory
from app.scenarios.report import replay
from app.scenarios.runner import SCENARIOS, run_scenario, runs_dir

router = APIRouter(prefix="/api/scenarios", tags=["scenarios"])


class ScenarioRunner:
    """Holds the single active run and its cancel flag."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.active: tuple[str, threading.Event] | None = None

    def start(self, settings, name: str) -> str:
        with self.lock:
            if self.active is not None:
                raise HTTPException(
                    409,
                    {
                        "code": "scenario_running",
                        "message": "Another scenario run is in progress",
                        "run_id": self.active[0],
                    },
                )
            run_id, cancel = str(uuid.uuid4()), threading.Event()
            self.active = (run_id, cancel)
        started = threading.Event()

        def body() -> None:
            try:
                run_scenario(
                    name, settings, run_id=run_id, cancel=cancel, on_status=lambda _s: started.set()
                )
            finally:
                started.set()
                with self.lock:
                    self.active = None

        threading.Thread(target=body, name=f"scenario-{name}", daemon=True).start()
        started.wait(10)  # run.json exists before we answer
        return run_id

    def cancel(self, run_id: str) -> bool:
        with self.lock:
            if self.active and self.active[0] == run_id:
                self.active[1].set()
                return True
        return False


def _runner(request: Request) -> ScenarioRunner:
    state = request.app.state
    if not hasattr(state, "scenario_runner"):
        state.scenario_runner = ScenarioRunner()
    return state.scenario_runner


def _run_dir(request: Request, run_id: str) -> Path:
    try:
        uuid.UUID(run_id)
    except ValueError as exc:
        raise HTTPException(404, {"code": "not_found", "message": "unknown run"}) from exc
    path = runs_dir(request.app.state.settings) / run_id
    if not (path / "run.json").is_file():
        raise HTTPException(404, {"code": "not_found", "message": "unknown run"})
    return path


@router.get("")
def list_scenarios(request: Request) -> dict:
    root = runs_dir(request.app.state.settings)
    runs = []
    if root.is_dir():
        for d in sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[:50]:
            if (d / "run.json").is_file():
                runs.append(json.loads((d / "run.json").read_text()))
    return {
        "scenarios": [
            {
                "name": k,
                "title": v["title"],
                "summary": v["summary"],
                "participants": v["module"].PARTICIPANTS,
            }
            for k, v in SCENARIOS.items()
        ],
        "active_run": (_runner(request).active or (None,))[0],
        "recent_runs": runs,
    }


@router.post("/{name}/run", status_code=202)
def run(name: str, request: Request) -> dict:
    if name not in SCENARIOS:
        raise HTTPException(
            404, {"code": "unknown_scenario", "message": f"choose {list(SCENARIOS)}"}
        )
    run_id = _runner(request).start(request.app.state.settings, name)
    return {
        "run_id": run_id,
        "scenario": name,
        "status": "running",
        "sandbox": True,
        "status_url": f"/api/scenarios/runs/{run_id}",
        "events_url": f"/api/scenarios/runs/{run_id}/events",
        "report_url": f"/api/scenarios/runs/{run_id}/report",
    }


@router.get("/runs/{run_id}")
def get_run(run_id: str, request: Request) -> dict:
    d = _run_dir(request, run_id)
    status = json.loads((d / "run.json").read_text())
    if (d / "report.json").is_file():
        r = json.loads((d / "report.json").read_text())
        status["checks"] = {
            "passed": sum(c["passed"] for c in r["checks"]),
            "total": len(r["checks"]),
        }
        status["reputation"] = r["reputation"]
        status["primary_database_unchanged"] = r.get("primary_database", {}).get("unchanged")
    return status


@router.post("/runs/{run_id}/cancel")
def cancel(run_id: str, request: Request) -> dict:
    _run_dir(request, run_id)
    return {"run_id": run_id, "cancel_requested": _runner(request).cancel(run_id)}


@router.get("/runs/{run_id}/events")
def events(
    run_id: str,
    request: Request,
    after: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=2000),
) -> dict:
    """Sandbox events (Trust Replay shape), read from the run's own database."""
    db = _run_dir(request, run_id) / "data" / "macny.db"
    if not db.is_file():
        return {"run_id": run_id, "events": [], "next_after": after}
    engine = make_engine(f"sqlite:///{db}")
    try:
        with make_session_factory(engine)() as s:
            rows = [e for e in replay(s, run_id) if e["id"] > after][:limit]
    finally:
        engine.dispose()
    return {
        "run_id": run_id,
        "sandbox": True,
        "count": len(rows),
        "next_after": rows[-1]["id"] if rows else after,
        "events": rows,
    }


@router.get("/runs/{run_id}/report", response_model=None)
def report(
    run_id: str, request: Request, format: Annotated[Literal["json", "md"], Query()] = "json"
):
    d = _run_dir(request, run_id)
    path = d / ("report.json" if format == "json" else "report.md")
    if not path.is_file():
        status = json.loads((d / "run.json").read_text())
        raise HTTPException(409, {"code": "report_not_ready", "message": status["status"]})
    if format == "md":
        return PlainTextResponse(path.read_text(), media_type="text/markdown")
    return json.loads(path.read_text())
