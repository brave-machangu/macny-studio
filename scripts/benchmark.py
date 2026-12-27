"""Phase 3 benchmark on isolated data: never touches data/macny.db or real campaign history.

Everything runs against a throwaway data directory (temp folder, deleted afterwards) with its
own database, keys and artifacts. Durations use the monotonic clock. Results are written to
data/benchmarks/<UTC timestamp>.json (gitignored) and printed as a table.

Usage:  python -m scripts.benchmark [--runs 2] [--skip-1080] [--keep]
Requires Ollama on localhost:11434 for the LLM sections (otherwise planning uses the labelled
template fallback and the LLM rows are reported as failures, not hidden).
"""

# ruff: noqa: S603, S607  (fixed argv lists of local tools, no shell)
import argparse
import asyncio
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app.campaigns.demo import DEMO_BRIEF  # noqa: E402
from app.config import Settings  # noqa: E402
from app.core.bus import MessageBus, build_envelope  # noqa: E402
from app.core.discovery import DiscoveryRequest, Weights, discover  # noqa: E402
from app.core.timing import summarize  # noqa: E402
from app.main import create_app, initialize  # noqa: E402
from app.producers.registry import STUDIOS  # noqa: E402
from app.render import ffmpeg  # noqa: E402
from app.render.compiler import EncodeSettings  # noqa: E402
from app.render.engine import render  # noqa: E402
from app.render.sampling import check_phrases, ocr_artifact  # noqa: E402

STYLES = {"lifestyle": "NOVA", "product_showcase": "LUMEN", "bold_typography": "ORBIT"}
PHRASES = [
    "Macny Fashion",
    "30%",
    "OFF",
    "$35",
    "$50",
    "8–10 January 2027",
    "Shop this Friday",
    "macny.example",
]


def ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


def rss_wrapper(tmp: Path) -> tuple[str, Path]:
    """An 'ffmpeg' that records its own peak RSS via /usr/bin/time (per process, not cumulative)."""
    tmp.mkdir(parents=True, exist_ok=True)
    log = tmp / "rss.txt"
    script = tmp / "ffmpeg_rss.sh"
    real = shutil.which("ffmpeg")
    # Only the encode (it uses -filter_complex_script) is measured; helper calls such as
    # `ffmpeg -version` must not overwrite the log (a bug in the first benchmark run).
    script.write_text(
        "#!/bin/sh\n"
        f'case "$*" in *filter_complex_script*) exec /usr/bin/time -f "%M" -o "{log}" '
        f'"{real}" "$@";;\n'
        f'*) exec "{real}" "$@";;\nesac\n'
    )
    script.chmod(0o755)
    return str(script), log


def peak_rss_mb(log: Path) -> float | None:
    try:
        return round(int(log.read_text().strip().splitlines()[-1]) / 1024, 1)
    except (OSError, ValueError, IndexError):
        return None


def hardware() -> dict:
    cpu = next(
        (
            ln.split(":", 1)[1].strip()
            for ln in Path("/proc/cpuinfo").read_text().splitlines()
            if ln.startswith("model name")
        ),
        platform.processor(),
    )
    mem_kb = int(
        next(
            ln.split()[1]
            for ln in Path("/proc/meminfo").read_text().splitlines()
            if ln.startswith("MemTotal")
        )
    )
    ver = lambda *a: subprocess.run(a, capture_output=True, text=True).stdout.splitlines()[0]  # noqa: E731
    return {
        "cpu": cpu,
        "logical_cpus": os.cpu_count(),
        "ram_gb": round(mem_kb / 1024**2, 1),
        "kernel": platform.release(),
        "python": platform.python_version(),
        "ffmpeg": ver("ffmpeg", "-version"),
        "tesseract": ver("tesseract", "--version"),
    }


def hw_encoders() -> dict:
    """Try each hardware H.264 encoder for a 0.2 s null encode; report the real outcome."""
    out = {}
    for enc, pre in [
        ("h264_nvenc", []),
        ("h264_qsv", []),
        ("h264_vaapi", ["-vaapi_device", "/dev/dri/renderD128"]),
    ]:
        vf = ["-vf", "format=nv12,hwupload"] if enc == "h264_vaapi" else []
        r = subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                *pre,
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=320x240:d=0.2",
                *vf,
                "-c:v",
                enc,
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
        )
        lines = [ln for ln in r.stderr.splitlines() if ln.strip()]
        keys = ("No capable", "failed", "Error creat", "Device creation", "Cannot load")
        key = [ln for ln in lines if any(k in ln for k in keys)]
        out[enc] = "available" if r.returncode == 0 else " | ".join((key or lines)[:2])[:200]
    return out


def bench_bus_and_discovery(settings: Settings, n: int) -> dict:
    engine, factory, keystore = initialize(settings)
    res = {}
    with factory() as s:
        build, submit, fails = [], [], 0
        for i in range(n):
            t = time.perf_counter()
            env = build_envelope(
                keystore, signer="ATLAS", recipient="NOVA", type="task.offer", payload={"bench": i}
            )
            build.append(ms(t))
            t = time.perf_counter()
            ok = MessageBus(s).submit(env).accepted
            submit.append(ms(t))
            fails += not ok
        res["message_sign"] = {"cold_ms": build[0], **summarize(build[1:])}
        res["message_verify_store"] = {"cold_ms": submit[0], **summarize(submit[1:], fails)}
        disc = []
        for _ in range(n):
            t = time.perf_counter()
            discover(
                s,
                DiscoveryRequest(role="producer", creative_style="lifestyle", video_format="9:16"),
                weights=Weights(),
                requested_by="BENCH",
                purpose="benchmark",
            )
            s.commit()
            disc.append(ms(t))
        res["discovery"] = {"cold_ms": disc[0], **summarize(disc[1:])}
    engine.dispose()
    return res


def unload_model(settings: Settings) -> bool:
    try:
        httpx.post(
            f"{settings.ollama_url}/api/generate",
            json={"model": settings.ollama_model, "keep_alive": 0},
            timeout=30,
        )
        time.sleep(1)
        return True
    except httpx.HTTPError:
        return False


def bench_campaigns(settings: Settings, runs: int, tmp: Path) -> tuple[dict, list[dict]]:
    wrapper, rss_log = rss_wrapper(tmp)
    settings.ffmpeg_binary = wrapper
    plan_ms, llm_ms, llm_fail, e2e_ms, render, stages, rss, artifacts = (
        [],
        [],
        0,
        [],
        {},
        {},
        [],
        [],
    )
    cold = {}
    with TestClient(create_app(settings)) as api:
        cold["model_unloaded"] = unload_model(settings)
        for _ in range(runs):
            for style, handle in STYLES.items():
                t0 = time.perf_counter()
                cid = api.post("/api/campaigns", json={**DEMO_BRIEF, "creative_style": style})
                cid = cid.json()["id"]
                t = time.perf_counter()
                plan = api.post(f"/api/campaigns/{cid}/plan").json()
                p_ms = ms(t)
                timings = plan["plan"].get("timings_ms", {})
                if plan["strategy_source"] != "llm":
                    llm_fail += 1
                if not cold.get("planning_ms"):
                    cold.update(planning_ms=p_ms, llm_ms=timings.get("llm_strategy"))
                else:
                    plan_ms.append(p_ms)
                    if plan["strategy_source"] == "llm":
                        llm_ms.append(timings["llm_strategy"])
                job = api.post(f"/api/campaigns/{cid}/render").json()
                while job["status"] in ("queued", "running"):
                    time.sleep(0.1)
                    job = api.get(f"/api/render-jobs/{job['id']}").json()
                e2e = ms(t0)
                if job["status"] != "completed":
                    render.setdefault(handle, {"ms": [], "fail": 0})["fail"] += 1
                    continue
                e2e_ms.append(e2e)
                art = api.get(f"/api/artifacts/{job['artifact_id']}").json()
                render.setdefault(handle, {"ms": [], "fail": 0})["ms"].append(art["render_ms"])
                for k, v in art["manifest"]["render"]["stages_ms"].items():
                    stages.setdefault(k, []).append(v)
                rss.append(peak_rss_mb(rss_log))
                artifacts.append(
                    {
                        "handle": handle,
                        "path": settings.data_dir / art["file_path"],
                        "manifest": art["manifest"],
                        "size": art["size_bytes"],
                    }
                )
        cancel = bench_cancel(api, settings)
    out = {
        "cold_start": cold,
        "planning_warm": summarize(plan_ms),
        "llm_inference_warm": summarize(llm_ms, llm_fail),
        "render_720p_by_producer": {
            h: {
                **summarize(v["ms"], v["fail"]),
                "size_bytes": [a["size"] for a in artifacts if a["handle"] == h],
            }
            for h, v in render.items()
        },
        "render_stages_ms": {k: summarize(v) for k, v in stages.items()},
        "ffmpeg_peak_rss_mb_720p": {"max": max(filter(None, rss), default=None), "samples": rss},
        "campaign_end_to_end_ms": summarize(e2e_ms),
        "cancellation": cancel,
    }
    return out, artifacts


def bench_cancel(api: TestClient, settings: Settings, n: int = 3) -> dict:
    lat, fails = [], 0
    for _ in range(n):
        cid = api.post("/api/campaigns", json=DEMO_BRIEF).json()["id"]
        api.post(f"/api/campaigns/{cid}/plan")
        job = api.post(f"/api/campaigns/{cid}/render").json()
        while api.get(f"/api/render-jobs/{job['id']}").json()["status"] != "running":
            time.sleep(0.05)
        time.sleep(1.0)
        t = time.perf_counter()
        r = api.post(f"/api/campaigns/{cid}/cancel", json={"reason": "benchmark"})
        took = ms(t)
        final = api.get(f"/api/render-jobs/{job['id']}").json()["status"]
        leftovers = list((settings.data_dir / "render_tmp").glob("*"))
        if r.status_code == 200 and final == "cancelled" and not leftovers:
            lat.append(took)
        else:
            fails += 1
    return {
        "note": "POST /cancel returns after FFmpeg is stopped and temp files removed",
        **summarize(lat, fails),
    }


async def bench_ocr(artifacts: list[dict], tmp: Path) -> dict:
    extract, ocr, recovered, conf_min = [], [], {}, {}
    for i, a in enumerate(artifacts):
        stamps = a["manifest"]["verification_samples"]
        t = time.perf_counter()
        await ffmpeg.extract_frames(a["path"], stamps, tmp / f"x{i}")
        extract.append(ms(t))
        t = time.perf_counter()
        scenes = await ocr_artifact(a["path"], a["manifest"], tmp / f"o{i}")
        ocr.append(ms(t))
        checks = check_phrases(scenes, PHRASES)
        recovered.setdefault(a["handle"], []).append(sum(c.found for c in checks))
        found = [c.confidence for c in checks if c.found]
        conf_min[a["handle"]] = min(found + [conf_min.get(a["handle"], 100.0)])
    return {
        "frame_extraction_ms": summarize(extract),
        "ocr_per_artifact_ms": summarize(ocr),
        "phrases_recovered_of_8": recovered,
        "min_confidence": conf_min,
    }


async def bench_1080(tmp: Path) -> dict:
    from tests.render_helpers import make_ctx

    wrapper, log = rss_wrapper(tmp)
    enc = EncodeSettings(preset="medium", crf=20, threads=4)
    out = {}
    for handle, studio in STUDIOS.items():
        board = studio.build(make_ctx(size=(1080, 1920))).storyboard
        t = time.perf_counter()
        res = await render(
            board, tmp / f"{handle}_1080.mp4", tmp / f"w{handle}", encode=enc, ffmpeg_bin=wrapper
        )
        took = ms(t)
        probe = await ffmpeg.probe(res.output)
        manifest = {"scenes": [], "output": {"width": 1080, "height": 1920}}
        for scene, tm in zip(board.scenes, res.compiled.timings, strict=True):
            from app.render.text import text_box

            manifest["scenes"].append(
                {
                    "index": scene.index,
                    "beat": scene.beat,
                    "sample_timestamp": tm.sample_timestamp,
                    "texts": [
                        {"role": x.role, "box": text_box(x.text, x.font, x.size, x.x, x.y, 1080)}
                        for x in scene.texts
                    ],
                }
            )
        scenes = await ocr_artifact(res.output, manifest, tmp / f"ocr{handle}")
        checks = check_phrases(scenes, PHRASES)
        out[handle] = {
            "render_ms": took,
            "size_bytes": probe.size_bytes,
            "peak_rss_mb": peak_rss_mb(log),
            "duration": probe.duration,
            "ocr_recovered_of_8": sum(c.found for c in checks),
        }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=2, help="campaign runs per style")
    ap.add_argument("--bus-samples", type=int, default=200)
    ap.add_argument("--skip-1080", action="store_true")
    ap.add_argument("--keep", action="store_true", help="keep the isolated temp directory")
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="macny-bench-"))
    settings = Settings(data_dir=tmp / "data")
    if settings.data_dir.resolve() == (ROOT / "data").resolve():
        raise SystemExit("refusing to benchmark against the real data directory")
    started = datetime.now(UTC)
    report: dict = {
        "started_utc": started.isoformat(timespec="seconds"),
        "isolated_data_dir": str(settings.data_dir),
        "hardware": hardware(),
        "hw_encoders": hw_encoders(),
        "settings": {
            "render": f"{settings.render_width}x{settings.render_height}",
            "preset": settings.render_preset,
            "crf": settings.render_crf,
            "threads": settings.render_threads,
            "model": settings.ollama_model,
        },
    }
    out_dir = ROOT / "data" / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"benchmark-{started:%Y%m%dT%H%M%SZ}.json"

    def save() -> None:  # after every section: a late failure never loses earlier results
        out.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str))

    def section(name: str, fn) -> object:
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001 - recorded in the report, not hidden
            report[name] = {"error": f"{type(exc).__name__}: {exc}"}
            result = None
        else:
            report[name] = result if not isinstance(result, tuple) else result[0]
        save()
        print(f"[{name}] done", flush=True)
        return result

    try:
        section("bus_and_discovery", lambda: bench_bus_and_discovery(settings, args.bus_samples))
        campaigns = section("campaigns", lambda: bench_campaigns(settings, args.runs, tmp))
        if campaigns:
            section("ocr", lambda: asyncio.run(bench_ocr(campaigns[1], tmp / "ocr")))
        if not args.skip_1080:
            section("render_1080p", lambda: asyncio.run(bench_1080(tmp / "r1080")))
    finally:
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)
    report["finished_utc"] = datetime.now(UTC).isoformat(timespec="seconds")
    save()
    print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    print(f"\nSaved {out}")


if __name__ == "__main__":
    main()
