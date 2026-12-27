"""Isolated scenario environment.

Every run gets ``data/scenarios/<run_id>/`` with its **own** SQLite database, keys, artifacts
and a freshly seeded registry (every agent at the neutral 50). The real application is
started inside that directory (``create_app`` + its lifespan) and driven through its real HTTP
API in-process, so every validation rule, threshold and policy is the production code path.
The primary database is never opened for writing.

``ScenarioContext`` is what a scenario script uses: the sandbox API client, labelled fixture
steps (what the *scenario* did, as opposed to what the *application* recorded), checks
(expected vs actual, computed from stored rows), and cooperative cancellation.
"""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event as ThreadEvent

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.core import eventlog
from app.models import Agent

FIXTURE = "SCENARIO_FIXTURE"


class ScenarioCancelled(Exception):
    pass


class IsolationError(RuntimeError):
    pass


def sandbox_settings(main: Settings, run_dir: Path, **overrides) -> Settings:
    """Same configuration as the real app (models, thresholds, render preset), own data.

    Built with a fresh validation, not ``model_copy``: the database URL and key directory are
    cached properties, and a copy would silently keep the *primary* paths (found in testing).
    """
    values = {
        **main.model_dump(),
        "data_dir": run_dir / "data",
        "database_url": None,
        "verify_automatically": True,
        "quickcut_fault": "none",
        **overrides,
    }
    settings = type(main)(**values)
    assert_isolated(settings, run_dir)
    return settings


def assert_isolated(settings: Settings, run_dir: Path) -> None:
    """Refuse to start unless the database, keys and data all live inside the run dir."""
    root = run_dir.resolve()
    db = Path(settings.resolved_database_url.removeprefix("sqlite:///")).resolve()
    for label, path in (
        ("database", db),
        ("keys", settings.keys_dir.resolve()),
        ("data", settings.data_dir.resolve()),
    ):
        if root not in path.parents:
            raise IsolationError(f"sandbox {label} path {path} is outside {root}")


@contextmanager
def start_sandbox(settings: Settings) -> Iterator[TestClient]:
    """Run the real application against the sandbox data dir (in-process, no network)."""
    from app.main import create_app  # late import: main includes the scenarios router

    with TestClient(create_app(settings)) as client:
        yield client


@dataclass
class ScenarioContext:
    api: TestClient
    run_id: str
    name: str
    cancel: ThreadEvent
    steps: list[dict] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    evidence: dict[str, list[str]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    t0: float = field(default_factory=time.monotonic)

    # -- bookkeeping ---------------------------------------------------------------------
    def session(self):
        return self.api.app.state.session_factory()

    def fixture(self, action: str, expected: str, **data) -> dict:
        """Record what the scenario (not the application) is about to do. Logged as a
        clearly labelled ledger event so the replay shows the attack next to the response."""
        self.raise_if_cancelled()
        step = {
            "n": len(self.steps) + 1,
            "action": action,
            "expected": expected,
            "actual": None,
            "at_ms": round((time.monotonic() - self.t0) * 1000, 1),
        }
        self.steps.append(step)
        with self.session() as s:
            eventlog.append(
                s,
                actor=FIXTURE,
                action="scenario.fixture_step",
                outcome="attempt",
                explanation=f"[SCENARIO {self.name} {self.run_id[:8]}] step {step['n']}: {action}"[
                    :500
                ],
                evidence_refs=[f"scenario_run:{self.run_id}"],
                data={"scenario_run_id": self.run_id, "step": step["n"], "fixture": True, **data},
            )
            s.commit()
        return step

    def observed(self, step: dict, actual: str) -> None:
        step["actual"] = actual

    def check(self, name: str, expected, actual, passed: bool | None = None, **evidence) -> bool:
        ok = (expected == actual) if passed is None else bool(passed)
        self.checks.append(
            {
                "check": name,
                "expected": expected,
                "actual": actual,
                "passed": ok,
                "evidence": evidence or None,
            }
        )
        return ok

    def add_evidence(self, kind: str, *ids: str | None) -> None:
        bucket = self.evidence.setdefault(kind, [])
        bucket.extend(i for i in ids if i and i not in bucket)

    def raise_if_cancelled(self) -> None:
        if self.cancel.is_set():
            raise ScenarioCancelled("scenario run cancelled by operator")

    # -- helpers on the sandbox ------------------------------------------------------------
    def scores(self) -> dict[str, float]:
        return {a["handle"]: a["reputation"] for a in self.api.get("/api/agents").json()}

    def agent_id(self, handle: str) -> str:
        with self.session() as s:
            return s.execute(select(Agent.id).where(Agent.handle == handle)).scalar_one()

    def wait_idle(self, cid: str, timeout: float = 900) -> dict:
        """Poll the campaign until no automated work is pending; cancel it if asked to."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.cancel.is_set():
                self.api.post(f"/api/campaigns/{cid}/cancel", json={"reason": "scenario cancelled"})
                raise ScenarioCancelled("scenario run cancelled by operator")
            status = self.api.get(f"/api/campaigns/{cid}/status").json()
            if status["resting"]:
                return status
            time.sleep(0.25)
        raise TimeoutError(f"campaign {cid} still running after {timeout:.0f} s")
