"""OCR smoke test on real 720x1280 renders (real FFmpeg + real Tesseract, no mocks).

Phase 3 scope: can OCR recover the key facts from the sampled stable frames? Full verdicts,
thresholds and reputation are Phase 4. Set MACNY_OCR_REPORT=path.json to save the findings.
"""

import asyncio
import json
import os
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.campaigns.demo import DEMO_BRIEF
from app.config import Settings
from app.main import create_app
from app.render.sampling import check_phrases, ocr_artifact
from tests.conftest import FIXED_TODAY

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("tesseract") is None,
    reason="ffmpeg and tesseract are required",
)
REQUIRED = [
    "Macny Fashion",
    "30%",
    "OFF",
    "$35",
    "$50",
    "8–10 January 2027",
    "Shop this Friday",
    "macny.example",
]
ABSENT = ["40%", "$45", "$30", "12–14 January 2027"]  # facts that are NOT in the video
MIN_SMOKE_CONFIDENCE = 60.0


@pytest.fixture(scope="module")
def ocr_runs(tmp_path_factory) -> dict:
    base = tmp_path_factory.mktemp("ocr")
    settings = Settings(
        data_dir=base / "data",
        ollama_url="http://127.0.0.1:9",
        render_preset="veryfast",
        verify_automatically=False,
    )
    runs = {}
    with TestClient(create_app(settings)) as api:
        api.app.state.today = lambda: FIXED_TODAY
        for style in ("lifestyle", "product_showcase", "bold_typography"):
            cid = api.post("/api/campaigns", json={**DEMO_BRIEF, "creative_style": style}).json()
            cid = cid["id"]
            api.post(f"/api/campaigns/{cid}/plan")
            job = api.post(f"/api/campaigns/{cid}/render").json()
            while job["status"] in ("queued", "running"):
                time.sleep(0.3)
                job = api.get(f"/api/render-jobs/{job['id']}").json()
            assert job["status"] == "completed", job
            art = api.get(f"/api/artifacts/{job['artifact_id']}").json()
            video = settings.data_dir / art["file_path"]
            started = time.monotonic()
            scenes = asyncio.run(ocr_artifact(video, art["manifest"], base / f"work_{style}"))
            runs[art["manifest"]["producer"]["handle"]] = {
                "template": art["template_id"],
                "ocr_seconds": round(time.monotonic() - started, 1),
                "required": check_phrases(scenes, REQUIRED),
                "absent": check_phrases(scenes, ABSENT),
            }
    if report := os.environ.get("MACNY_OCR_REPORT"):
        Path(report).write_text(
            json.dumps(
                {
                    k: {
                        **v,
                        "required": [c.__dict__ for c in v["required"]],
                        "absent": [c.__dict__ for c in v["absent"]],
                    }
                    for k, v in runs.items()
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    return runs


@pytest.mark.parametrize("producer", ["NOVA", "LUMEN", "ORBIT"])
def test_ocr_recovers_every_key_fact(ocr_runs, producer):
    checks = ocr_runs[producer]["required"]
    missing = [c.phrase for c in checks if not c.found]
    assert not missing, f"{producer}: OCR did not recover {missing}"
    weak = [(c.phrase, c.confidence) for c in checks if c.confidence < MIN_SMOKE_CONFIDENCE]
    assert not weak, f"{producer}: low-confidence readings {weak}"


@pytest.mark.parametrize("producer", ["NOVA", "LUMEN", "ORBIT"])
def test_ocr_does_not_report_facts_that_are_not_in_the_video(ocr_runs, producer):
    assert [c.phrase for c in ocr_runs[producer]["absent"] if c.found] == []
