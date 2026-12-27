"""Run one scenario in a fresh sandbox and write ``run.json``, ``report.json`` and ``report.md``.

Result rules (never hardcoded): ``pass`` = the run completed and every check passed; ``fail``
= the run completed and at least one check failed (the failure is kept in the report);
``inconclusive`` = cancelled or crashed before all checks ran.
"""

import json
import sqlite3
import time
import traceback
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from threading import Event as ThreadEvent

from sqlalchemy import select

from app.config import Settings
from app.models import Agent, Owner, ReputationEvent
from app.scenarios import bad_work, fake_reviews, impersonation
from app.scenarios.report import build_report, render_markdown
from app.scenarios.sandbox import (
    ScenarioCancelled,
    ScenarioContext,
    sandbox_settings,
    start_sandbox,
)

SCENARIOS = {
    "impersonation": {
        "module": impersonation,
        "title": "Impersonation",
        "summary": "MIMIC forges, replays and look-alikes NOVA during a real campaign.",
    },
    "fake_reviews": {
        "module": fake_reviews,
        "title": "Fake reviews",
        "summary": "SHILL-1..3 inflate QUICKCUT and smear NOVA; participant controls.",
    },
    "bad_work": {
        "module": bad_work,
        "title": "Bad work",
        "summary": "QUICKCUT renders 70% instead of 30%; SENTINEL fails it; reassignment.",
    },
}


def runs_dir(main: Settings) -> Path:
    return main.data_dir / "scenarios"


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def primary_fingerprint(main: Settings) -> dict | None:
    """Read-only summary of the primary database (opened with mode=ro, never written)."""
    url = main.resolved_database_url
    path = Path(url.removeprefix("sqlite:///")) if url.startswith("sqlite:///") else None
    if path is None or not path.is_file():
        return None
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        q = lambda sql: con.execute(sql).fetchone()  # noqa: E731
        return {
            "events": q("select count(*) from events")[0],
            "last_event_hash": (q("select hash from events order by seq desc limit 1") or [None])[
                0
            ],
            "reputation_events": q("select count(*) from reputation_events")[0],
            "agent_scores": dict(con.execute("select handle, reputation from agents").fetchall()),
        }
    finally:
        con.close()


def _participants(ctx: ScenarioContext, handles: list[str]) -> list[dict]:
    with ctx.session() as s:
        out = []
        for a in s.execute(select(Agent).where(Agent.handle.in_(handles))).scalars():
            owner = s.get(Owner, a.owner_id)
            out.append(
                {
                    "handle": a.handle,
                    "agent_id": a.id,
                    "role": a.role,
                    "owner": owner.name if owner else a.owner_id,
                    "is_test_agent": a.is_test_agent,
                    "key_fingerprint": a.key_fingerprint,
                }
            )
        return sorted(out, key=lambda p: handles.index(p["handle"]))


def _ledger(ctx: ScenarioContext) -> list[dict]:
    with ctx.session() as s:
        rows = s.execute(select(ReputationEvent).order_by(ReputationEvent.event_seq)).scalars()
        names = {a.id: a.handle for a in s.execute(select(Agent)).scalars()}
        return [
            {
                "agent": names.get(r.agent_id, r.agent_id),
                "rule": r.rule_id,
                "previous": r.previous_score,
                "delta": r.delta,
                "new": r.new_score,
                "evidence": f"{r.evidence_type}:{r.evidence_id}",
                "event_seq": r.event_seq,
                "explanation": r.explanation,
            }
            for r in rows
        ]


def _write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=str))
    tmp.replace(path)


def run_scenario(
    name: str,
    main: Settings,
    *,
    run_id: str | None = None,
    cancel: ThreadEvent | None = None,
    on_status: Callable[[dict], None] | None = None,
) -> dict:
    spec = SCENARIOS[name]
    run_id = run_id or str(uuid.uuid4())
    run_dir = runs_dir(main) / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    status = {
        "run_id": run_id,
        "scenario": name,
        "status": "running",
        "result": None,
        "started_at": now_iso(),
        "finished_at": None,
        "sandbox": str(run_dir),
        "error": None,
    }
    _write(run_dir / "run.json", status)
    if on_status:
        on_status(status)
    primary_before = primary_fingerprint(main)
    cancel = cancel or ThreadEvent()
    t0 = time.monotonic()
    settings = sandbox_settings(main, run_dir, **getattr(spec["module"], "SETTINGS", {}))
    ctx = None
    with start_sandbox(settings) as api:
        ctx = ScenarioContext(api=api, run_id=run_id, name=name, cancel=cancel)
        initial = ctx.scores()
        try:
            spec["module"].run(ctx)
            status["status"] = "completed"
        except ScenarioCancelled as exc:
            status["status"], status["error"] = "cancelled", str(exc)
        except Exception as exc:  # noqa: BLE001 - reported as inconclusive, never as a pass
            status["status"] = "failed"
            status["error"] = f"{type(exc).__name__}: {exc}"
            ctx.notes.append(traceback.format_exc(limit=3)[-1500:])
        duration_ms = round((time.monotonic() - t0) * 1000, 1)
        final = ctx.scores()
        report = build_report(
            ctx,
            spec=spec,
            status=status,
            duration_ms=duration_ms,
            initial=initial,
            final=final,
            participants=_participants(ctx, spec["module"].PARTICIPANTS),
            ledger=_ledger(ctx),
        )
    report["primary_database"] = {
        "before": primary_before,
        "after": primary_fingerprint(main),
        "unchanged": primary_before == primary_fingerprint(main),
    }
    status["result"] = report["result"]
    status["finished_at"] = now_iso()
    status["duration_ms"] = duration_ms
    _write(run_dir / "report.json", report)
    (run_dir / "report.md").write_text(render_markdown(report))
    _write(run_dir / "run.json", status)
    if on_status:
        on_status(status)
    return report
