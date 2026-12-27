"""Scenario reports, built only from the sandbox's stored rows and ledger events."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.orchestration import _agents, event_view, state_after
from app.models import Event

LIMITATIONS = {
    "impersonation": [
        "Attribution proves possession of a registered private key, not who operates it: a "
        "stolen key would be attributed to its owner (no key-revocation flow yet).",
        "Replays and unregistered keys are refused but cannot be attributed to anyone.",
        "The look-alike check normalises a fixed confusable set (0/o, 1/l, 5/s, 4/a, ...); "
        "full Unicode confusables are not covered.",
    ],
    "fake_reviews": [
        "Suspicious-pattern thresholds (3 reviews / 120 s, shared owner) are judgement calls; "
        "they only flag, so a slow, distributed shill network would not be flagged.",
        "Owner identity comes from the registry; agents registered under different synthetic "
        "owners by the same real person would not be linked.",
        "Reviews never change scores, so legitimate feedback has no reputation value either.",
    ],
    "bad_work": [
        "SENTINEL samples 20 frames, not every frame; a contradiction shown for under ~0.5 s "
        "could be missed (the record says complete_coverage: false).",
        "Only one automatic reassignment; a second failure goes to a human.",
        "The fault is injected by a synthetic producer setting (labelled fixture).",
    ],
}


def replay(s: Session, run_id: str) -> list[dict]:
    """Every sandbox event in stream shape, plus reputation before/after where recorded."""
    agents = _agents(s)
    states: dict[str | None, str] = {}
    out = []
    for ev in s.execute(select(Event).order_by(Event.seq)).scalars():
        prev = states.get(ev.campaign_id, "submitted")
        states[ev.campaign_id] = state_after(ev, prev) if ev.campaign_id else prev
        view = event_view(ev, states[ev.campaign_id] if ev.campaign_id else "-", agents)
        data = ev.data or {}
        view["scenario_run_id"] = run_id
        view["sandbox"] = True
        view["fixture"] = bool(data.get("fixture"))
        view["decision"] = ev.outcome
        view["reputation"] = (
            {
                "agent": data.get("agent"),
                "before": data.get("previous_score"),
                "after": data.get("new_score"),
                "delta": data.get("delta"),
                "rule": data.get("rule_id"),
                "reason": ev.explanation,
            }
            if ev.action == "reputation.changed"
            else None
        )
        out.append(view)
    return out


def _result(status: dict, checks: list[dict]) -> str:
    if status["status"] != "completed" or not checks:
        return "inconclusive"
    return "pass" if all(c["passed"] for c in checks) else "fail"


def build_report(
    ctx,
    *,
    spec: dict,
    status: dict,
    duration_ms: float,
    initial: dict,
    final: dict,
    participants: list[dict],
    ledger: list[dict],
) -> dict:
    with ctx.session() as s:
        events = replay(s, ctx.run_id)
    handles = [p["handle"] for p in participants]
    result = _result(status, ctx.checks)
    failed = [c["check"] for c in ctx.checks if not c["passed"]]
    explanation = {
        "pass": f"All {len(ctx.checks)} checks passed against stored evidence.",
        "fail": f"{len(failed)} of {len(ctx.checks)} checks FAILED: {failed}. The failure is "
        "kept as found; see checks and replay.",
        "inconclusive": f"Run ended '{status['status']}' before all checks ran "
        f"({status.get('error')}); results so far are shown, nothing is assumed.",
    }[result]
    return {
        "scenario": ctx.name,
        "title": spec["title"],
        "run_id": ctx.run_id,
        "result": result,
        "status": status["status"],
        "error": status.get("error"),
        "started_at": status["started_at"],
        "duration_ms": duration_ms,
        "sandbox": status["sandbox"],
        "synthetic_participants": participants,
        "reputation": {
            "initial": {h: initial.get(h) for h in handles},
            "final": {h: final.get(h) for h in handles},
            "changes": [r for r in ledger if r["agent"] in handles],
        },
        "attempted_actions": ctx.steps,
        "checks": ctx.checks,
        "evidence": ctx.evidence,
        "explanation": explanation,
        "notes": ctx.notes,
        "limitations": LIMITATIONS[ctx.name],
        "event_count": len(events),
        "replay": events,
    }


def render_markdown(r: dict) -> str:
    icon = {"pass": "PASS", "fail": "FAIL", "inconclusive": "INCONCLUSIVE"}[r["result"]]
    lines = [
        f"# Scenario report: {r['title']} — **{icon}**",
        "",
        f"- Run ID: `{r['run_id']}`  ·  started {r['started_at']}  ·  "
        f"duration {r['duration_ms'] / 1000:.1f} s  ·  status `{r['status']}`",
        f"- Isolated sandbox: `{r['sandbox']}` (own database and keys; synthetic data only)",
        f"- Primary database unchanged: **{(r.get('primary_database') or {}).get('unchanged')}**",
        "",
        r["explanation"],
        "",
        "## Participants (synthetic)",
        "| Agent | Role | Owner | Test agent | Initial | Final |",
        "|---|---|---|---|---|---|",
    ]
    for p in r["synthetic_participants"]:
        h = p["handle"]
        lines.append(
            f"| {h} | {p['role']} | {p['owner']} | {p['is_test_agent']} | "
            f"{r['reputation']['initial'].get(h)} | {r['reputation']['final'].get(h)} |"
        )
    lines += [
        "",
        "## Attempted actions (labelled fixture) and observed response",
        "| # | Action | Expected | Actual |",
        "|---|---|---|---|",
    ]
    for st in r["attempted_actions"]:
        lines.append(f"| {st['n']} | {st['action']} | {st['expected']} | {st['actual']} |")
    lines += [
        "",
        "## Checks (computed from stored rows)",
        "| Result | Check | Expected | Actual |",
        "|---|---|---|---|",
    ]
    for c in r["checks"]:
        mark = "✅" if c["passed"] else "❌"
        lines.append(f"| {mark} | {c['check']} | `{c['expected']}` | `{c['actual']}` |")
    lines += [
        "",
        "## Reputation changes (ledger rows)",
        "| Agent | Rule | Before | Δ | After | Evidence |",
        "|---|---|---|---|---|---|",
    ]
    for c in r["reputation"]["changes"]:
        lines.append(
            f"| {c['agent']} | {c['rule']} | {c['previous']:g} | {c['delta']:+g} | "
            f"{c['new']:g} | `{c['evidence']}` |"
        )
    if not r["reputation"]["changes"]:
        lines.append("| — | none | | | | |")
    lines += ["", "## Evidence IDs"]
    lines += [f"- **{k}**: " + ", ".join(f"`{i}`" for i in v) for k, v in r["evidence"].items()]
    key = [
        e
        for e in r["replay"]
        if e["action"]
        in (
            "scenario.fixture_step",
            "security.incident",
            "message.rejected",
            "review.accepted",
            "review.rejected",
            "reputation.changed",
            "verification.completed",
            "campaign.reassigned",
            "approval.requested",
            "agent.registration_refused",
        )
    ]
    lines += [
        "",
        f"## Key events (of {r['event_count']} recorded; full list in report.json)",
        "| Seq | Time | Actor | Event | Explanation |",
        "|---|---|---|---|---|",
    ]
    for e in key:
        text = e["explanation"].replace("|", "/")[:160]
        lines.append(
            f"| {e['id']} | {e['timestamp'][11:19]} | {e['agent']['handle']} | "
            f"{e['type']} | {text} |"
        )
    lines += ["", "## Limitations"] + [f"- {x}" for x in r["limitations"]]
    if r["notes"]:
        lines += ["", "## Notes"] + [f"- {n}" for n in r["notes"]]
    return "\n".join(lines) + "\n"
