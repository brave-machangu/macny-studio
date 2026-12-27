"""Phase 5 live demo against a running server (real Ollama, FFmpeg, Tesseract).

    uvicorn app.main:app --app-dir backend --port 8000   # in another shell
    python -m scripts.phase5_demo

1. One POST /run for a correct campaign; an SSE observer records every frame; the observer
   disconnects midway and reconnects with Last-Event-ID; the human approves; release.
2. A second campaign is cancelled while rendering; cancel response time and final state.
3. Controlled bad work (scenario=bad_work): FAIL -> reassignment -> PASS -> human rejection.
Writes data/demo/phase5-<timestamp>.json. Nothing here is simulated: every value is read
back from the API.
"""

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.campaigns.demo import DEMO_BRIEF  # noqa: E402

BASE = "http://127.0.0.1:8000"


def frames(lines) -> list[dict]:
    out, cur = [], {}
    for line in lines:
        if not line:
            if "data" in cur and cur.get("event") != "stream.end":
                out.append(json.loads(cur["data"]))
            if cur.get("event") == "stream.end":
                out.append({"stream_end": json.loads(cur["data"])})
            cur = {}
        elif line.startswith(":"):
            out.append({"heartbeat": line})
        elif ": " in line:
            k, v = line.split(": ", 1)
            cur[k] = v
    return out


def observe(cid: str, *, last_id: int | None = None, stop_after: int | None = None) -> list[dict]:
    headers = {"Last-Event-ID": str(last_id)} if last_id is not None else {}
    got: list[dict] = []
    with httpx.stream(
        "GET",
        f"{BASE}/api/campaigns/{cid}/events/stream",
        params={"close_on_idle": True},
        headers=headers,
        timeout=600,
    ) as r:
        cur: list[str] = []
        for line in r.iter_lines():
            cur.append(line)
            if line == "":
                got.extend(frames(cur))
                cur = []
                real = [f for f in got if "id" in f]
                if stop_after and len(real) >= stop_after:
                    break  # simulated browser disconnect: we just close the socket
    return got


def correct_campaign(c: httpx.Client) -> dict:
    cid = c.post("/api/campaigns", json=DEMO_BRIEF).json()["id"]
    t0 = time.monotonic()
    r = c.post(f"/api/campaigns/{cid}/run")
    ack = (time.monotonic() - t0) * 1000
    dup = c.post(f"/api/campaigns/{cid}/run")
    first = observe(cid, stop_after=20)  # disconnect after 20 events
    last = max(f["id"] for f in first if "id" in f)
    time.sleep(2)  # execution continues without any observer
    rest = observe(cid, last_id=last)
    ids = [f["id"] for f in first + rest if "id" in f]
    status = c.get(f"/api/campaigns/{cid}/status").json()
    t1 = time.monotonic()
    appr = c.post(
        f"/api/campaigns/{cid}/approve", json={"artifact_sha256": status["artifact"]["sha256"]}
    )
    rel = c.get(f"/api/artifacts/{status['artifact']['id']}/release")
    final = c.get(f"/api/campaigns/{cid}/status").json()
    timeline = c.get(f"/api/campaigns/{cid}/timeline").json()["events"]
    return {
        "campaign_id": cid,
        "run_status": r.status_code,
        "client_ack_ms": round(ack, 1),
        "duplicate_run": dup.status_code,
        "reconnect_after_id": last,
        "ids_contiguous_no_duplicates": ids == sorted(set(ids))
        and ids == [e["id"] for e in timeline if e["id"] <= max(ids)],
        "frames_before_disconnect": len([f for f in first if "id" in f]),
        "frames_after_reconnect": len([f for f in rest if "id" in f]),
        "status_before_approval": status["status"],
        "execution": status["execution"],
        "partners": status["partners"],
        "verification": status["verification"],
        "approve": appr.status_code,
        "release": rel.status_code,
        "release_sha256": rel.headers.get("X-Artifact-SHA256"),
        "approve_and_release_ms": round((time.monotonic() - t1) * 1000, 1),
        "final_status": final["status"],
        "final_execution": final["execution"],
        "stream_excerpt": [
            {k: f.get(k) for k in ("id", "type", "state", "duration_ms", "progress", "explanation")}
            | {"agent": f["agent"]["handle"]}
            for f in first + rest
            if "id" in f
        ],
    }


def wait_status(c: httpx.Client, cid: str, wanted: str, timeout: float = 300) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end and c.get(f"/api/campaigns/{cid}").json()["status"] != wanted:
        time.sleep(0.1)


def cancelled_campaign(c: httpx.Client) -> dict:
    cid = c.post("/api/campaigns", json=DEMO_BRIEF).json()["id"]
    c.post(f"/api/campaigns/{cid}/run")
    wait_status(c, cid, "rendering")
    time.sleep(1.5)
    t0 = time.monotonic()
    r = c.post(f"/api/campaigns/{cid}/cancel", json={"reason": "demo: client withdrew"})
    client_ms = (time.monotonic() - t0) * 1000
    again = c.post(f"/api/campaigns/{cid}/cancel")
    time.sleep(1)
    status = c.get(f"/api/campaigns/{cid}/status").json()
    return {
        "campaign_id": cid,
        "cancel": r.json(),
        "client_cancel_ms": round(client_ms, 1),
        "repeat_cancel": again.json(),
        "status": status["status"],
        "execution": status["execution"],
        "artifact": status["artifact"],
        "run_again": c.post(f"/api/campaigns/{cid}/run").status_code,
    }


def bad_work(c: httpx.Client) -> dict:
    cid = c.post("/api/campaigns", json=DEMO_BRIEF).json()["id"]
    c.post(f"/api/campaigns/{cid}/run", json={"scenario": "bad_work"})
    observe(cid)
    status = c.get(f"/api/campaigns/{cid}/status").json()
    types = [e["type"] for e in c.get(f"/api/campaigns/{cid}/timeline").json()["events"]]
    rej = c.post(f"/api/campaigns/{cid}/reject", json={"reason": "demo: tone not on brand"})
    return {
        "campaign_id": cid,
        "status": status["status"],
        "execution": status["execution"],
        "reassignment": status["plan"]["reassignment"],
        "verifications_completed": types.count("verification.completed"),
        "reject": rej.status_code,
        "after_reject": rej.json().get("campaign_status"),
    }


def main() -> None:
    with httpx.Client(base_url=BASE, timeout=120) as c:
        before = {a["handle"]: a["reputation"] for a in c.get("/api/agents").json()}
        out = {
            "started_at": datetime.now(UTC).isoformat(),
            "health": c.get("/health").json(),
            "reputation_before": before,
        }
        out["correct"] = correct_campaign(c)
        out["cancelled"] = cancelled_campaign(c)
        out["bad_work"] = bad_work(c)
        out["reputation_after"] = {
            a["handle"]: a["reputation"] for a in c.get("/api/agents").json()
        }
        out["chain"] = c.get("/api/events/verify").json()
    path = Path("data/demo") / f"phase5-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2))
    print(path)
    print(json.dumps({k: v for k, v in out.items() if k != "correct"}, indent=1)[:4000])
    print(json.dumps({k: v for k, v in out["correct"].items() if k != "stream_excerpt"}, indent=1))


if __name__ == "__main__":
    main()
