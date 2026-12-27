"""Phase 4 end-to-end demo against the RUNNING local API (http://127.0.0.1:8000 only).

    uvicorn app.main:app --app-dir backend --port 8000      # in another terminal
    python -m scripts.phase4_demo                           # correct + bad-work campaigns

Everything is real: ATLAS plans with the local Ollama model (or its labelled fallback), the
producer is chosen by discovery, FFmpeg renders, SENTINEL inspects with ffprobe/FFmpeg/Tesseract,
reputation changes come from those verdicts. The bad-work campaign uses the labelled synthetic
QUICKCUT agent (fault set by the server's MACNY_QUICKCUT_FAULT / settings.quickcut_fault).
A JSON report with before/after scores is written to data/demo/.
"""

import hashlib
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

from app.campaigns.demo import DEMO_BRIEF

BASE = "http://127.0.0.1:8000"
HANDLES = ("ATLAS", "NOVA", "LUMEN", "ORBIT", "SENTINEL", "QUICKCUT")
TRANSIENT = {"submitted", "planning", "rendering", "awaiting_verification", "verifying"}


def scores(c: httpx.Client) -> dict[str, float]:
    return {h: c.get(f"/api/agents/{h}/reputation").json()["score"] for h in HANDLES}


def wait(c: httpx.Client, cid: str, timeout: float = 600) -> str:
    deadline = time.monotonic() + timeout
    status = ""
    while time.monotonic() < deadline:
        status = c.get(f"/api/campaigns/{cid}").json()["status"]
        if status not in TRANSIENT:
            return status
        time.sleep(1.0)
    raise SystemExit(f"campaign {cid} still '{status}' after {timeout}s")


def verdicts(c: httpx.Client, cid: str) -> list[dict]:
    out = []
    for art in c.get(f"/api/campaigns/{cid}/artifacts").json():
        for v in c.get(f"/api/artifacts/{art['id']}/verifications").json():
            rec = c.get(f"/api/verifications/{v['id']}").json()["record"]
            facts = rec.get("facts") or {}
            out.append(
                {
                    "artifact_id": art["id"],
                    "template": art["template_id"],
                    "producer": rec["producer"]["handle"],
                    "verifier": rec["verifier"]["handle"],
                    "verdict": v["verdict"],
                    "category": v["category"],
                    "explanation": v["explanation"],
                    "ocr_min_confidence": v["ocr_min_confidence"],
                    "frames_inspected": rec["sampling"]["frames_inspected"],
                    "complete_coverage": rec["sampling"]["complete_coverage"],
                    "contradictions": facts.get("contradictions"),
                    "required": {
                        k: [f["status"], f["confidence"]]
                        for k, f in (facts.get("required") or {}).items()
                    },
                    "timings_ms": rec["timings_ms"],
                    "verification_id": v["id"],
                }
            )
    return out


def run_campaign(c: httpx.Client, label: str, scenario: str | None) -> dict:
    before = scores(c)
    t0 = time.monotonic()
    cid = c.post("/api/campaigns", json=DEMO_BRIEF).json()["id"]
    plan = c.post(f"/api/campaigns/{cid}/plan", params={"scenario": scenario} if scenario else None)
    plan.raise_for_status()
    p = plan.json()
    t_plan = time.monotonic() - t0
    c.post(f"/api/campaigns/{cid}/render").raise_for_status()
    status = wait(c, cid)
    t_verified = time.monotonic() - t0
    vs = verdicts(c, cid)
    result = {
        "label": label,
        "campaign_id": cid,
        "scenario": scenario,
        "strategy_source": p["strategy_source"],
        "plan_explanation": p["explanation"],
        "status_after_verification": status,
        "verdicts": vs,
        "seconds": {"plan": round(t_plan, 1), "to_verdict": round(t_verified, 1)},
    }
    passed = [v for v in vs if v["verdict"] == "pass"]
    if status == "verified" and passed:
        aid = passed[-1]["artifact_id"]
        blocked = c.get(f"/api/artifacts/{aid}/release").status_code
        appr = c.post(
            f"/api/campaigns/{cid}/approval",
            json={
                "artifact_id": aid,
                "decision": "approve",
                "note": "Phase 4 demo: human reviewed the verified video",
            },
        )
        appr.raise_for_status()
        rel = c.get(f"/api/artifacts/{aid}/release")
        result["release"] = {
            "before_approval_status": blocked,
            "status": rel.status_code,
            "sha256": hashlib.sha256(rel.content).hexdigest(),
            "header_sha256": rel.headers.get("x-artifact-sha256"),
            "bytes": len(rel.content),
        }
        failed = [v for v in vs if v["verdict"] == "fail"]
        if failed:
            r = c.post(
                f"/api/campaigns/{cid}/approval",
                json={"artifact_id": failed[0]["artifact_id"], "decision": "approve"},
            )
            result["failed_artifact_approval_attempt"] = r.status_code
            result["failed_artifact_release_status"] = c.get(
                f"/api/artifacts/{failed[0]['artifact_id']}/release"
            ).status_code
    result["total_seconds"] = round(time.monotonic() - t0, 1)
    after = scores(c)
    result["reputation"] = {h: {"before": before[h], "after": after[h]} for h in HANDLES}
    result["ledger_consistent"] = {
        h: c.get(f"/api/agents/{h}/reputation/verify").json()["consistent"] for h in HANDLES
    }
    return result


def main() -> None:
    with httpx.Client(base_url=BASE, timeout=900) as c:
        health = c.get("/health").json()
        report = {"started": datetime.now(UTC).isoformat(), "health": health, "runs": []}
        which = sys.argv[1:] or ["correct", "bad_work"]
        if "correct" in which:
            report["runs"].append(run_campaign(c, "correct campaign (30% off, $35)", None))
        if "bad_work" in which:
            report["runs"].append(
                run_campaign(c, "controlled incorrect work (QUICKCUT)", "bad_work")
            )
    out = Path("data/demo")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"phase4-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2)[:6000])
    print(f"\nreport: {path}")


if __name__ == "__main__":
    main()
