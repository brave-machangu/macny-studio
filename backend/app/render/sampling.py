"""Frame sampling + OCR of an artifact, driven by its manifest (reused by SENTINEL in Phase 4).

Each scene has a stable window (all text fully on screen, no transition); we extract one frame
at its midpoint and OCR it. The manifest only says *where to look*: every reading comes from
the real pixels of the real file.
"""

from dataclasses import dataclass
from pathlib import Path

from app.render import ffmpeg
from app.render.ocr import OCRResult, Region, find_phrase, ocr_frame


@dataclass(frozen=True)
class SceneOCR:
    index: int
    beat: str
    timestamp: float
    frame: Path
    results: list[OCRResult]


@dataclass(frozen=True)
class PhraseCheck:
    phrase: str
    found: bool
    confidence: float | None
    variant: str | None
    scene: int | None


async def ocr_artifact(
    video: Path,
    manifest: dict,
    work: Path,
    *,
    ffmpeg_bin: str = "ffmpeg",
    tesseract_bin: str = "tesseract",
) -> list[SceneOCR]:
    scenes = manifest["scenes"]
    timestamps = [s["sample_timestamp"] for s in scenes]
    frames = await ffmpeg.extract_frames(video, timestamps, work / "frames", ffmpeg_bin)
    size = (manifest["output"]["width"], manifest["output"]["height"])
    out = []
    for scene, ts, frame in zip(scenes, timestamps, frames, strict=True):
        regions = [Region(*t["box"], label=t["role"]) for t in scene["texts"] if "box" in t]
        results = await ocr_frame(
            frame, work / f"scene{scene['index']}", tesseract_bin, regions, ffmpeg_bin, size
        )
        out.append(SceneOCR(scene["index"], scene["beat"], ts, frame, results))
    return out


def check_phrases(scenes: list[SceneOCR], phrases: list[str]) -> list[PhraseCheck]:
    """Best (highest-confidence) sighting of each phrase in any sampled scene."""
    checks = []
    for phrase in phrases:
        best = PhraseCheck(phrase, False, None, None, None)
        for sc in scenes:
            found, conf, variant = find_phrase(sc.results, phrase)
            if found and (not best.found or (conf or 0) > (best.confidence or 0)):
                best = PhraseCheck(phrase, True, conf, variant, sc.index)
        checks.append(best)
    return checks
