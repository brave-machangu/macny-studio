"""Text fitting, colour contrast and safe text-file handling."""

import re
import unicodedata
from dataclasses import dataclass

from app.render.fonts import metrics

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class TextFitError(ValueError):
    pass


def clean_line(text: str) -> str:
    """Normalise to NFC and refuse control characters (text files must hold one plain line)."""
    text = unicodedata.normalize("NFC", text)
    if _CONTROL.search(text):
        raise TextFitError("text contains control characters")
    return text.strip()


def check_glyphs(text: str, font: str) -> None:
    missing = sorted({c for c in text if not c.isspace() and not metrics(font).has_glyph(c)})
    if missing:
        raise TextFitError(f"font '{font}' has no glyph for {missing}")


def width(text: str, font: str, size: float) -> float:
    return metrics(font).text_width(text, size)


@dataclass(frozen=True)
class Fitted:
    lines: list[str]
    size: int


def fit(
    text: str, font: str, max_width: float, max_size: int, min_size: int, max_lines: int = 3
) -> Fitted:
    """Largest size (step 2px) at which the text wraps into ≤ max_lines within max_width."""
    text = clean_line(text)
    check_glyphs(text, font)
    words = text.split()
    for size in range(max_size, min_size - 1, -2):
        lines: list[str] = []
        current = ""
        ok = True
        for word in words:
            candidate = f"{current} {word}".strip()
            if width(candidate, font, size) <= max_width:
                current = candidate
                continue
            if not current or width(word, font, size) > max_width:
                ok = False
                break
            lines.append(current)
            current = word
        if ok and current:
            lines.append(current)
        if ok and len(lines) <= max_lines:
            return Fitted(lines, size)
    raise TextFitError(f"cannot fit '{text}' in {max_width:.0f}px with ≥{min_size}px type")


def _lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_color: str) -> float:
    r, g, b = (int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def mix(a: str, b: str, t: float) -> str:
    """Blend colour a towards b by t (0..1)."""
    ca = [int(a[i : i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(ca, cb, strict=True))


def min_contrast_for(size_px: int, height: int) -> float:
    """WCAG-style thresholds scaled to frame height: large display text may use 3:1."""
    return 3.0 if size_px >= 0.045 * height else 4.5


def text_box(text: str, font: str, size: int, x: int | None, y: int, frame_w: int) -> list[int]:
    """Final resting bounding box [x, y, w, h] of a drawn line (y_align=font: y is the top)."""
    w = round(width(text, font, size))
    left = (frame_w - w) // 2 if x is None else x
    return [left, y, w, round(size * 1.2)]
