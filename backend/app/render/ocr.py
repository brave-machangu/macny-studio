"""Tesseract OCR via its CLI (TSV output with per-word confidence). No Python wrapper needed."""

import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path

from app.render.ffmpeg import run


@dataclass(frozen=True)
class Word:
    text: str
    conf: float
    left: int
    top: int
    width: int
    height: int


@dataclass(frozen=True)
class OCRResult:
    words: list[Word]
    variant: str

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def mean_conf(self) -> float:
        return round(sum(w.conf for w in self.words) / len(self.words), 1) if self.words else 0.0


async def _tesseract(image: Path, psm: int, binary: str) -> list[Word]:
    out, _ = await run(
        [binary, str(image), "stdout", "--psm", str(psm), "-l", "eng", "tsv"],
        timeout=60,
        env={"OMP_THREAD_LIMIT": "1"},  # several single-threaded OCR calls run in parallel
    )
    words = []
    for row in csv.DictReader(io.StringIO(out.decode()), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = (row.get("text") or "").strip()
        conf = float(row.get("conf") or -1)
        if text and conf >= 0:
            words.append(
                Word(
                    text,
                    conf,
                    int(row["left"]),
                    int(row["top"]),
                    int(row["width"]),
                    int(row["height"]),
                )
            )
    return words


LIGHT_VARIANTS = ("gray1", "inv2")  # cheaper pass for extra coverage frames

# Whole-frame variants. Measured on real renders: x2 helps small text, but glyphs above ~200 px
# are lost at x2 ("30%" read as "0%"), so 1x and half-scale passes are kept too.
FRAME_VARIANTS: dict[str, str] = {
    "gray1": "format=gray",
    "gray2": "format=gray,scale=iw*2:-1:flags=lanczos",
    "inv2": "format=gray,scale=iw*2:-1:flags=lanczos,negate",
    "half": "format=gray,scale=iw/2:-1:flags=area",
}
REGION_PAD = 12


@dataclass(frozen=True)
class Region:
    """A rectangle to OCR on its own (text inside filled boxes or on saturated colour is often
    skipped by whole-page segmentation). The crop is still read from the real pixels."""

    x: int
    y: int
    w: int
    h: int
    label: str = ""


async def _ffmpeg_image(ffmpeg: str, src: Path, vf: str, dst: Path) -> Path:
    base = ["-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", str(src)]
    await run([ffmpeg, *base, "-vf", vf, "-frames:v", "1", str(dst)], timeout=60)
    return dst


async def ocr_frame(
    frame: Path,
    work: Path,
    binary: str = "tesseract",
    regions: list[Region] | None = None,
    ffmpeg: str = "ffmpeg",
    frame_size: tuple[int, int] | None = None,
    variants: tuple[str, ...] | None = None,
) -> list[OCRResult]:
    """OCR a frame with several whole-frame variants, then each region crop (if given)."""
    work.mkdir(parents=True, exist_ok=True)
    results = []
    chosen = {k: v for k, v in FRAME_VARIANTS.items() if variants is None or k in variants}
    for name, vf in chosen.items():
        img = await _ffmpeg_image(ffmpeg, frame, vf, work / f"{frame.stem}_{name}.png")
        results.append(OCRResult(await _tesseract(img, 11, binary), f"{name}/psm11"))
    for i, r in enumerate(regions or []):
        x, y = max(0, r.x - REGION_PAD), max(0, r.y - REGION_PAD)
        w, h = r.w + 2 * REGION_PAD, r.h + 2 * REGION_PAD
        if frame_size:
            w, h = min(w, frame_size[0] - x), min(h, frame_size[1] - y)
        if w < 8 or h < 8:
            continue
        vf = f"crop={w}:{h}:{x}:{y},format=gray"
        img = await _ffmpeg_image(ffmpeg, frame, vf, work / f"{frame.stem}_r{i}.png")
        results.append(OCRResult(await _tesseract(img, 6, binary), f"region:{r.label or i}"))
    return results


_DASHES = re.compile(r"[‐‑‒–—―-]")


def normalize(text: str) -> str:
    text = _DASHES.sub("-", text.upper())
    text = re.sub(r"\s*-\s*", "-", text)
    return re.sub(r"\s+", " ", text).strip()


def find_phrase(results: list[OCRResult], phrase: str) -> tuple[bool, float | None, str | None]:
    """Search all OCR variants for a phrase. Returns (found, min word confidence, variant)."""
    target = normalize(phrase)
    best: tuple[bool, float | None, str | None] = (False, None, None)
    for r in results:
        words = [normalize(w.text) for w in r.words]
        joined = " ".join(words)
        if target in joined:
            n = len(target.split())
            confs = []
            for i in range(len(words) - n + 1):
                if " ".join(words[i : i + n]) == target or target in " ".join(words[i : i + n]):
                    confs = [r.words[j].conf for j in range(i, i + n)]
                    break
            conf = min(confs) if confs else r.mean_conf
            if not best[0] or (best[1] is not None and conf > best[1]):
                best = (True, conf, r.variant)
    return best
