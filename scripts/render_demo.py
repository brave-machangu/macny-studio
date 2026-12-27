"""Drive the real HTTP API end to end for the three Macny Fashion demo variants.

Each variant changes only the creative style; ATLAS's discovery picks the producer.
Usage (server running on :8000):  python -m scripts.render_demo [--base http://127.0.0.1:8000]
"""

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.campaigns.demo import DEMO_BRIEF  # noqa: E402

VARIANTS = ["lifestyle", "product_showcase", "bold_typography"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--styles", nargs="*", default=VARIANTS)
    args = ap.parse_args()
    results = []
    with httpx.Client(base_url=args.base, timeout=120) as c:
        for style in args.styles:
            brief = {**DEMO_BRIEF, "creative_style": style}
            camp = c.post("/api/campaigns", json=brief).raise_for_status().json()
            t0 = time.time()
            plan = c.post(f"/api/campaigns/{camp['id']}/plan").raise_for_status().json()
            plan_s = time.time() - t0
            producer = plan["plan"]["selected_producer"]["handle"]
            job = c.post(f"/api/campaigns/{camp['id']}/render").raise_for_status().json()
            while job["status"] in ("queued", "running"):
                time.sleep(1)
                job = c.get(f"/api/render-jobs/{job['id']}").json()
            if job["status"] != "completed":
                print(json.dumps(job, indent=2))
                raise SystemExit(f"render for {style} ended with {job['status']}")
            art = c.get(f"/api/artifacts/{job['artifact_id']}").json()
            results.append({
                "style": style, "campaign_id": camp["id"], "producer": producer,
                "strategy_source": plan["strategy_source"], "plan_seconds": round(plan_s, 1),
                "artifact_id": art["id"], "template": art["template_id"],
                "file": art["file_path"], "size_bytes": art["size_bytes"],
                "render_ms": art["render_ms"], "duration": art["duration_seconds"],
                "resolution": f"{art['width']}x{art['height']}",
                "verification_status": art["verification_status"],
            })  # fmt: skip
            print(json.dumps(results[-1]))
    Path("data/demo_results.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
