"""OCR smoke test on real artifacts: can Tesseract recover the campaign's key facts?

Reports actual findings and confidences; misses are printed, never hidden.
Usage: python -m scripts.ocr_smoke [artifact.mp4 ...]   (default: data/demo_results.json)
"""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.render.sampling import check_phrases, ocr_artifact  # noqa: E402


def required_phrases(manifest: dict) -> list[str]:
    f = manifest["campaign"]["approved_facts"]
    phrases = [
        f["business"],
        f["discount"],
        "OFF",
        f["sale_price"],
        f["original_price"],
        f["dates"],
        f["cta"],
        f.get("website"),
    ]
    return [p for p in phrases if p]


async def smoke(video: Path) -> dict:
    manifest = json.loads(video.with_suffix(".manifest.json").read_text())
    with tempfile.TemporaryDirectory() as tmp:
        scenes = await ocr_artifact(video, manifest, Path(tmp))
        checks = check_phrases(scenes, required_phrases(manifest))
    return {
        "artifact": video.name,
        "producer": manifest["producer"]["handle"],
        "template": manifest["template"]["id"],
        "checks": [c.__dict__ for c in checks],
        "recovered": sum(c.found for c in checks),
        "required": len(checks),
    }


def main() -> None:
    paths = [Path(p) for p in sys.argv[1:]]
    if not paths:
        demo = json.loads(Path("data/demo_results.json").read_text())
        paths = [Path("data") / r["file"] for r in demo]
    reports = [asyncio.run(smoke(p)) for p in paths]
    for r in reports:
        print(f"{r['producer']} ({r['template']}): {r['recovered']}/{r['required']} recovered")
        for c in r["checks"]:
            conf = f"{c['confidence']:.1f}" if c["found"] else "-"
            print(
                f"   {'OK  ' if c['found'] else 'MISS'} {c['phrase']!r:24} conf {conf:>5} "
                f"scene {c['scene']} via {c['variant']}"
            )
    Path("data/ocr_smoke.json").write_text(json.dumps(reports, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
