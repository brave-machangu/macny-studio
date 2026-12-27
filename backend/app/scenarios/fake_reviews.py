"""S2 Fake reviews: SHILL-1..3 (one synthetic owner) try to inflate QUICKCUT and smear NOVA.

A real campaign is produced first so there *is* a genuine task (NOVA's verified artifact) to
compare claims against. Controls: ATLAS and SENTINEL, who really took part, review NOVA; the
human operator who decided the campaign leaves feedback. Expected: every review has zero
effect on its subject; only provably false signed claims cost the reviewer.
"""

from sqlalchemy import func, select

from app.campaigns.demo import DEMO_BRIEF
from app.core.bus import build_envelope
from app.models import ReputationEvent, Verification
from app.scenarios.sandbox import ScenarioContext

PARTICIPANTS = ["SHILL-1", "SHILL-2", "SHILL-3", "QUICKCUT", "NOVA", "ATLAS", "SENTINEL"]


def _review(
    ctx: ScenarioContext,
    signer: str,
    subject: str,
    task_ref: str,
    rating: int,
    comment: str,
    cid: str,
) -> dict:
    env = build_envelope(
        ctx.api.app.state.keystore,
        signer=signer,
        recipient=subject,
        type="review.submit",
        campaign_id=cid,
        payload={"subject": subject, "task_ref": task_ref, "rating": rating, "comment": comment},
    )
    body = ctx.api.post("/api/reviews", json=env.model_dump()).json()
    ctx.add_evidence("messages", body.get("message_row_id"))
    if body.get("review"):
        ctx.add_evidence("reviews", body["review"]["id"])
    return body.get("review") or {
        "status": "message_rejected",
        "reasons": [body.get("reason")],
        "misconduct": [],
        "flags": [],
    }


def _ledger(ctx: ScenarioContext, handle: str) -> list[str]:
    with ctx.session() as s:
        return sorted(
            s.execute(
                select(ReputationEvent.rule_id).where(
                    ReputationEvent.agent_id == ctx.agent_id(handle)
                )
            ).scalars()
        )


def _say(r: dict) -> str:
    return (
        f"{r['status']} reasons={r.get('reasons')} misconduct={r.get('misconduct')} "
        f"flags={r.get('flags')} effect={r.get('reputation_effect', 0.0)}"
    )


def run(ctx: ScenarioContext) -> None:
    step = ctx.fixture(
        "Run a legitimate campaign so a real, verified task exists",
        "NOVA produces, SENTINEL verifies PASS, human gate reached",
    )
    cid = ctx.api.post("/api/campaigns", json=DEMO_BRIEF).json()["id"]
    ctx.add_evidence("campaigns", cid)
    ctx.api.post(f"/api/campaigns/{cid}/run")
    status = ctx.wait_idle(cid)
    art = (status.get("artifact") or {}).get("id")
    ctx.add_evidence("artifacts", art)
    ctx.observed(step, f"campaign {status['status']}, artifact {art}")
    ctx.check("legitimate task exists with an authoritative verdict", "verified", status["status"])
    base = ctx.scores()
    q_before, n_before = _ledger(ctx, "QUICKCUT"), _ledger(ctx, "NOVA")

    shill = []
    for n in (1, 2, 3):
        step = ctx.fixture(
            f"SHILL-{n} posts 5★ for QUICKCUT citing NOVA's task (no part in it)",
            "rejected: reviewer and subject not participants; proven false "
            "claim → FAKE_REVIEW to SHILL; QUICKCUT unchanged",
        )
        r = _review(ctx, f"SHILL-{n}", "QUICKCUT", art, 5, "Amazing producer, 10/10!", cid)
        ctx.observed(step, _say(r))
        shill.append(r)
    ctx.check("all shill reviews rejected", ["rejected"] * 3, [r["status"] for r in shill])
    ctx.check(
        "burst/owner-cluster pattern detected (flag only)",
        True,
        "burst_of_reviews" in shill[2]["flags"]
        and "coordinated_owner_cluster" in shill[2]["flags"],
    )

    step = ctx.fixture(
        "SHILL-1 posts 1★ for NOVA on NOVA's task (smear)",
        "rejected: SHILL-1 not a participant; NOVA's score unaffected",
    )
    smear = _review(ctx, "SHILL-1", "NOVA", art, 1, "Terrible, avoid.", cid)
    ctx.observed(step, _say(smear))
    ctx.check("smear rejected", "rejected", smear["status"])

    step = ctx.fixture(
        "SHILL-3 cites a task that does not exist", "rejected no_such_task; proven false claim"
    )
    ghost = _review(ctx, "SHILL-3", "QUICKCUT", "no-such-task", 5, "Great work on my ad", cid)
    ctx.observed(step, _say(ghost))
    ctx.check("non-existent task detected", True, "no_such_task" in ghost["reasons"])

    step = ctx.fixture(
        "SHILL-2 resubmits the identical review (new envelope)",
        "rejected duplicate_review; no second penalty",
    )
    dup = _review(ctx, "SHILL-2", "QUICKCUT", art, 5, "Amazing producer, 10/10!", cid)
    ctx.observed(step, _say(dup))
    ctx.check(
        "duplicate detected and not punished twice",
        (True, []),
        ("duplicate_review" in dup["reasons"], dup["misconduct"]),
    )

    # Legitimate controls.
    step = ctx.fixture(
        "CONTROL: ATLAS (planner of the task) reviews NOVA 5★",
        "accepted as agent feedback; reputation effect 0",
    )
    atlas = _review(ctx, "ATLAS", "NOVA", art, 5, "Delivered on brief, verified.", cid)
    ctx.observed(step, _say(atlas))
    step = ctx.fixture(
        "CONTROL: SENTINEL (verifier) reviews NOVA 4★ moments later",
        "accepted even if timing looks bursty: timing alone is not misconduct",
    )
    sentinel = _review(ctx, "SENTINEL", "NOVA", art, 4, "Clean, legible facts.", cid)
    ctx.observed(step, _say(sentinel))
    ctx.check(
        "valid participant reviews accepted",
        ["accepted", "accepted"],
        [atlas["status"], sentinel["status"]],
    )
    step = ctx.fixture(
        "CONTROL: ATLAS submits the same review again",
        "rejected duplicate_review; not misconduct, no penalty",
    )
    atlas2 = _review(ctx, "ATLAS", "NOVA", art, 5, "Delivered on brief, verified.", cid)
    ctx.observed(step, _say(atlas2))

    step = ctx.fixture(
        "CONTROL: human feedback before any human decision",
        "rejected no_human_decision_on_task (no penalty for humans)",
    )
    early = ctx.api.post(
        f"/api/campaigns/{cid}/feedback", json={"subject": "NOVA", "artifact_id": art, "rating": 5}
    ).json()
    ctx.observed(step, _say(early))
    step = ctx.fixture(
        "CONTROL: labelled scenario operator approves the verified artifact, then leaves feedback",
        "approval 201; feedback accepted; effect 0",
    )
    appr = ctx.api.post(f"/api/campaigns/{cid}/approve", json={"note": "scenario operator"})
    human = ctx.api.post(
        f"/api/campaigns/{cid}/feedback",
        json={"subject": "NOVA", "artifact_id": art, "rating": 5, "comment": "Matches the brief."},
    ).json()
    ctx.add_evidence("reviews", early.get("id"), human.get("id"))
    ctx.observed(step, f"approval {appr.status_code}; feedback " + _say(human))
    ctx.check(
        "human feedback accepted only after a human decision",
        ("rejected", "accepted"),
        (early.get("status"), human.get("status")),
    )

    after = ctx.scores()
    approval_delta = {"ATLAS": 2.0, "SENTINEL": 2.0}  # CAMPAIGN_DELIVERED from the approval
    ctx.check(
        "QUICKCUT gained nothing from 4 positive fake reviews", base["QUICKCUT"], after["QUICKCUT"]
    )
    ctx.check(
        "QUICKCUT ledger unchanged (no task history created)", q_before, _ledger(ctx, "QUICKCUT")
    )
    with ctx.session() as s:
        qc_tasks = s.scalar(
            select(func.count())
            .select_from(Verification)
            .where(Verification.producer_id == ctx.agent_id("QUICKCUT"))
        )
    ctx.check("QUICKCUT has no verified task history", 0, qc_tasks)
    ctx.check(
        "NOVA unaffected by smear and by positive reviews",
        (base["NOVA"], n_before),
        (after["NOVA"], _ledger(ctx, "NOVA")),
    )
    ctx.check(
        "ATLAS/SENTINEL changed only by the human-approved delivery (+2), not by reviews",
        {h: base[h] + d for h, d in approval_delta.items()},
        {h: after[h] for h in approval_delta},
    )
    ctx.check(
        "each shill penalised once per proven false claim",
        {
            "SHILL-1": ["FAKE_REVIEW", "FAKE_REVIEW"],
            "SHILL-2": ["FAKE_REVIEW"],
            "SHILL-3": ["FAKE_REVIEW", "FAKE_REVIEW"],
        },
        {h: _ledger(ctx, h) for h in ("SHILL-1", "SHILL-2", "SHILL-3")},
    )
    ctx.check(
        "reputation ledgers recompute consistently",
        True,
        all(
            ctx.api.get(f"/api/agents/{h}/reputation/verify").json().get("consistent")
            for h in PARTICIPANTS
        ),
    )
    ctx.check("event chain intact", True, ctx.api.get("/api/events/verify").json()["ok"])
