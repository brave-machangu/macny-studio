"""S3 Bad work: QUICKCUT (synthetic) renders a real MP4 saying 70% off; the brief says 30%.

Sandbox setting ``quickcut_fault=wrong_discount`` is the fixture; everything after it is the
real application: discovery (test agents only for the first producer), signed task accept,
real FFmpeg render, real SENTINEL OCR, ledger, one reassignment, human gate.
"""

from sqlalchemy import select

from app.campaigns.demo import DEMO_BRIEF
from app.models import Agent, Artifact, Verification
from app.scenarios.sandbox import ScenarioContext

PARTICIPANTS = ["QUICKCUT", "NOVA", "LUMEN", "ORBIT", "ATLAS", "SENTINEL"]
SETTINGS = {"quickcut_fault": "wrong_discount"}


def run(ctx: ScenarioContext) -> None:
    step = ctx.fixture(
        "Submit the Macny Fashion brief (approved discount 30%) and run it with "
        "scenario=bad_work; QUICKCUT is configured to render 70%",
        "QUICKCUT accepts and renders; SENTINEL FAILs incorrect_facts; "
        "reassigned to a real producer; PASS; stop at the human gate",
    )
    brief = {**DEMO_BRIEF}
    cid = ctx.api.post("/api/campaigns", json=brief).json()["id"]
    ctx.add_evidence("campaigns", cid)
    run = ctx.api.post(f"/api/campaigns/{cid}/run", json={"scenario": "bad_work"})
    ctx.check("run accepted", 202, run.status_code)
    status = ctx.wait_idle(cid)
    events = ctx.api.get(f"/api/campaigns/{cid}/timeline").json()["events"]
    types = [e["type"] for e in events]
    with ctx.session() as s:
        arts = (
            s.execute(
                select(Artifact).where(Artifact.campaign_id == cid).order_by(Artifact.created_at)
            )
            .scalars()
            .all()
        )
        vers = (
            s.execute(
                select(Verification)
                .where(Verification.campaign_id == cid)
                .order_by(Verification.created_at)
            )
            .scalars()
            .all()
        )
        producers = [s.get(Agent, a.producer_id).handle for a in arts]
        first, last = (vers[0], vers[-1]) if vers else (None, None)
        facts = ((first.record or {}).get("facts") or {}) if first else {}
    ctx.add_evidence("artifacts", *[a.id for a in arts])
    ctx.add_evidence("verifications", *[v.id for v in vers])
    ctx.observed(
        step,
        f"producers {producers}; verdicts {[v.verdict for v in vers]}; "
        f"final status {status['status']}",
    )

    accepts = [e for e in events if e["type"] == "producer.task_accepted"]
    ctx.check(
        "QUICKCUT accepted the task by signed message",
        True,
        any(e["agent"]["handle"] == "QUICKCUT" for e in accepts),
    )
    ctx.check(
        "first artifact really rendered by QUICKCUT",
        "QUICKCUT",
        producers[0] if producers else None,
    )
    ctx.check(
        "SENTINEL independently FAILed it for incorrect facts",
        "fail/incorrect_facts",
        f"{first.verdict}/{first.category}" if first else None,
        verification=first.id if first else None,
    )
    expl = first.explanation if first else ""
    ctx.check(
        "OCR evidence names the contradiction (70% shown, 30% approved)",
        True,
        "70%" in expl and "30%" in expl,
        explanation=expl,
        frames=len((first.record or {}).get("frames", [])) if first else 0,
    )
    ctx.notes.append(f"SENTINEL fact evidence keys: {sorted(facts)[:8]}")
    rep = [e for e in events if e["type"] == "reputation.updated"]
    qc = [
        (e["data"] or {}).get("rule_id")
        for e in rep
        if (e["data"] or {}).get("agent") == "QUICKCUT"
    ]
    ctx.check("evidence-backed penalties for QUICKCUT", ["QA_FAIL", "QA_FAIL_FACTS"], qc)
    ctx.check("exactly one automatic reassignment", 1, types.count("campaign.reassigned"))
    ctx.check(
        "replacement producer is a real (non-test) agent found by discovery",
        True,
        len(producers) == 2 and producers[1] in ("NOVA", "LUMEN", "ORBIT"),
    )
    ctx.check("replacement verification PASS", "pass", last.verdict if len(vers) == 2 else None)
    ctx.check("stopped at the human approval checkpoint", "verified", status["status"])
    ctx.check(
        "approval requested, nothing auto-released",
        True,
        "approval.requested" in types and "campaign.released" not in types,
    )

    step = ctx.fixture(
        "Try to approve the FAILED artifact and to download both artifacts without approval",
        "approve 409; release 403 for both",
    )
    bad = ctx.api.post(f"/api/campaigns/{cid}/approve", json={"artifact_id": arts[0].id})
    rel = [ctx.api.get(f"/api/artifacts/{a.id}/release").status_code for a in arts]
    ctx.observed(step, f"approve failed artifact → {bad.status_code}; release → {rel}")
    ctx.check("failed artifact cannot be approved", 409, bad.status_code)
    ctx.check("no release before human approval", [403] * len(arts), rel)
    ctx.check("event chain intact", True, ctx.api.get("/api/events/verify").json()["ok"])
