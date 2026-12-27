"""Phase 4 benchmark on isolated data (temp dir; never touches data/macny.db).

Measures with the monotonic clock: full SENTINEL verification through the real job path,
then its stages repeated on the same artifact (probe, full decode, frame extraction sequential
vs parallel, OCR, fact evaluation), reputation transactions, and peak memory.
Results: data/benchmarks/verification-<UTC>.json (gitignored).

Usage: python -m scripts.benchmark_verification [--runs 5]
Planning uses the labelled template fallback (Ollama deliberately offline here: this measures
verification, not inference; LLM latency is in the Phase 3 benchmark).
"""

import argparse
import asyncio
import json
import resource
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.campaigns.demo import DEMO_BRIEF  # noqa: E402
from app.campaigns.service import facts_of  # noqa: E402
from app.config import Settings  # noqa: E402
from app.core import reputation  # noqa: E402
from app.core.timing import summarize  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Agent, Artifact, Campaign, CampaignPlan, Verification  # noqa: E402
from app.render import ffmpeg  # noqa: E402
from app.render.ocr import LIGHT_VARIANTS, Region, ocr_frame  # noqa: E402
from app.verification.factcheck import FrameReading, Thresholds, evaluate  # noqa: E402
from app.verification.sampling import plan_samples  # noqa: E402


def ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)


def peak_rss_mb() -> dict:
    to_mb = 1 / 1024  # ru_maxrss is KiB on Linux
    return {
        "python_process_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * to_mb, 1),
        "largest_child_process_mb": round(
            resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * to_mb, 1
        ),
    }


def wait(api: TestClient, cid: str, done: set[str]) -> str:
    while True:
        status = api.get(f"/api/campaigns/{cid}").json()["status"]
        if status in done and not api.app.state.render_manager.active_job_for(cid):
            return status
        time.sleep(0.2)


async def stages(settings: Settings, artifact: Artifact, plan: dict, facts, runs: int) -> dict:
    path = settings.data_dir / artifact.file_path
    manifest = artifact.manifest
    hints = {sc["index"]: sc["texts"] for sc in manifest["scenes"]}
    out: dict[str, list[float]] = {
        k: []
        for k in (
            "probe",
            "decode",
            "extract_sequential",
            "extract_parallel4",
            "ocr_parallel4",
            "evaluate",
        )
    }
    work = settings.data_dir / "bench_tmp"
    for i in range(runs):
        t0 = time.perf_counter()
        probe = await ffmpeg.probe(path)
        out["probe"].append(ms(t0))
        t0 = time.perf_counter()
        assert await ffmpeg.decode_errors(path) is None  # noqa: S101
        out["decode"].append(ms(t0))
        samples = plan_samples(plan, probe.duration, probe.fps)
        ts = [s.timestamp for s in samples]
        t0 = time.perf_counter()
        await ffmpeg.extract_frames(path, ts, work / f"seq{i}", parallel=1)
        out["extract_sequential"].append(ms(t0))
        t0 = time.perf_counter()
        frames = await ffmpeg.extract_frames(path, ts, work / f"par{i}", parallel=4)
        out["extract_parallel4"].append(ms(t0))
        gate = asyncio.Semaphore(4)

        async def read(j, smp, fr, i=i, gate=gate, probe=probe):
            async with gate:
                regions = (
                    [Region(*t["box"], label=t["role"]) for t in hints.get(smp.scene_index, [])]
                    if smp.full
                    else []
                )
                res = await ocr_frame(
                    fr,
                    work / f"o{i}_{j}",
                    regions=regions,
                    frame_size=(probe.width, probe.height),
                    variants=None if smp.full else LIGHT_VARIANTS,
                )
                return FrameReading(smp.timestamp, smp.kind, smp.scene_index, res)

        t0 = time.perf_counter()
        readings = await asyncio.gather(
            *(read(j, s, f) for j, (s, f) in enumerate(zip(samples, frames, strict=True)))
        )
        out["ocr_parallel4"].append(ms(t0))
        t0 = time.perf_counter()
        ev = evaluate(facts, plan, list(readings), Thresholds())
        out["evaluate"].append(ms(t0))
    assert not ev["contradictions"]  # noqa: S101 - correct video: sanity check
    return {k: summarize(v) for k, v in out.items()} | {"frames_per_run": len(ts)}


def bench_reputation(api: TestClient, n: int) -> dict:
    """Apply+commit latency. Evidence rows are LABELLED BENCHMARK FIXTURES in a temp DB."""
    factory = api.app.state.session_factory
    times = []
    with factory() as s:
        lumen = s.execute(select(Agent).where(Agent.handle == "LUMEN")).scalar_one()
        sentinel = s.execute(select(Agent).where(Agent.handle == "SENTINEL")).scalar_one()
        for i in range(n):
            ev = Verification(
                campaign_id="benchmark-fixture",
                artifact_ref="benchmark-fixture",
                producer_id=lumen.id,
                verifier_id=sentinel.id,
                verdict="pass",
            )
            s.add(ev)
            s.flush()
            t0 = time.perf_counter()
            reputation.apply(
                s,
                agent_id=lumen.id,
                rule_id="QA_PASS" if i % 2 else "QA_FAIL",
                evidence_id=ev.id,
                task_ref=f"bench:{i}",
                campaign_id=None,
                explanation="benchmark fixture",
            )
            s.commit()
            times.append(ms(t0))
        t0 = time.perf_counter()
        rec = reputation.recompute(s, lumen.id)
        recompute_ms = ms(t0)
    return {
        "apply_commit": summarize(times),
        "recompute_ms": recompute_ms,
        "recompute_entries": rec.entries,
        "consistent": rec.ok,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5)
    args = ap.parse_args()
    report: dict = {"started": datetime.now(UTC).isoformat(), "runs": args.runs}
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(
            data_dir=Path(tmp) / "data", ollama_url="http://127.0.0.1:9", render_preset="veryfast"
        )
        assert (ROOT / "data") not in settings.data_dir.parents  # noqa: S101
        with TestClient(create_app(settings)) as api:
            full = []
            for _ in range(args.runs):
                t0 = time.perf_counter()
                cid = api.post("/api/campaigns", json=DEMO_BRIEF).json()["id"]
                api.post(f"/api/campaigns/{cid}/plan").raise_for_status()
                api.post(f"/api/campaigns/{cid}/render").raise_for_status()
                status = wait(
                    api, cid, {"verified", "needs_review", "needs_human", "render_failed"}
                )
                total = ms(t0)
                arts = api.get(f"/api/campaigns/{cid}/artifacts").json()
                v = api.get(f"/api/artifacts/{arts[-1]['id']}/verifications").json()[-1]
                rec = api.get(f"/api/verifications/{v['id']}").json()["record"]
                full.append(
                    {
                        "status": status,
                        "verdict": v["verdict"],
                        "campaign_ms": total,
                        "render_ms": arts[-1]["render_ms"],
                        "verification_ms": rec["timings_ms"],
                    }
                )
            report["campaigns"] = full
            report["campaign_ms"] = summarize([f["campaign_ms"] for f in full])
            report["verification_total_ms"] = summarize(
                [f["verification_ms"]["total"] for f in full]
            )
            with api.app.state.session_factory() as s:
                art = s.get(Artifact, arts[-1]["id"])
                plan = s.get(CampaignPlan, art.plan_id).plan
                facts = facts_of(s.get(Campaign, art.campaign_id))
            report["stages"] = asyncio.run(stages(settings, art, plan, facts, args.runs))
            report["reputation"] = bench_reputation(api, 200)
    report["memory"] = peak_rss_mb()
    out = ROOT / "data" / "benchmarks"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"verification-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(report, indent=2))
    print(json.dumps({k: v for k, v in report.items() if k != "campaigns"}, indent=2))
    print(f"\nreport: {path}")


if __name__ == "__main__":
    main()
