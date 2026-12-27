"""Local fonts (system-installed, freely licensed: DejaVu, Ubuntu Font Licence) and exact
advance-width measurement read from the TrueType tables (no extra dependency).
"""

import struct
from functools import lru_cache
from pathlib import Path

# Only static font files are listed. Note: on this system Ubuntu-B/-C/-L/-M.ttf are symlinks to
# one *variable* font, and FFmpeg drawtext renders only its default (Regular) instance, so those
# names would silently all look the same. They are deliberately not offered.
FONT_FILES: dict[str, str] = {
    "serif_bold": "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "serif": "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "sans_bold": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "sans": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "mono_bold": "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "ubuntu": "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
}


class FontError(RuntimeError):
    pass


def font_path(key: str) -> str:
    try:
        path = FONT_FILES[key]
    except KeyError as exc:
        raise FontError(f"unknown font '{key}'") from exc
    if not Path(path).is_file():
        raise FontError(f"font file missing: {path}")
    return path


class FontMetrics:
    """Advance widths from 'cmap' (format 4) + 'hmtx'. Kerning is ignored (small effect)."""

    def __init__(self, path: str) -> None:
        data = Path(path).read_bytes()
        num_tables = struct.unpack(">H", data[4:6])[0]
        tables = {}
        for i in range(num_tables):
            tag, _, offset, length = struct.unpack(">4sIII", data[12 + 16 * i : 28 + 16 * i])
            tables[tag.decode("latin-1")] = (offset, length)
        self.units_per_em = struct.unpack(">H", data[tables["head"][0] + 18 :][:2])[0]
        n_hmetrics = struct.unpack(">H", data[tables["hhea"][0] + 34 :][:2])[0]
        hmtx = tables["hmtx"][0]
        self._advances = [
            struct.unpack(">H", data[hmtx + 4 * i : hmtx + 4 * i + 2])[0] for i in range(n_hmetrics)
        ]
        self._cmap = self._read_cmap4(data, tables["cmap"][0])

    @staticmethod
    def _read_cmap4(data: bytes, base: int) -> dict[int, int]:
        n = struct.unpack(">H", data[base + 2 : base + 4])[0]
        sub = None
        for i in range(n):
            pid, eid, off = struct.unpack(">HHI", data[base + 4 + 8 * i : base + 12 + 8 * i])
            if struct.unpack(">H", data[base + off : base + off + 2])[0] == 4 and (
                (pid, eid) in ((3, 1), (0, 3), (0, 4)) or sub is None
            ):
                sub = base + off
        if sub is None:
            raise FontError("font has no format-4 cmap")
        seg = struct.unpack(">H", data[sub + 6 : sub + 8])[0] // 2
        ends = sub + 14
        starts = ends + 2 * seg + 2
        deltas = starts + 2 * seg
        ranges = deltas + 2 * seg
        mapping: dict[int, int] = {}
        for s in range(seg):
            end = struct.unpack(">H", data[ends + 2 * s : ends + 2 * s + 2])[0]
            start = struct.unpack(">H", data[starts + 2 * s : starts + 2 * s + 2])[0]
            delta = struct.unpack(">h", data[deltas + 2 * s : deltas + 2 * s + 2])[0]
            roff = struct.unpack(">H", data[ranges + 2 * s : ranges + 2 * s + 2])[0]
            if start == 0xFFFF:
                continue
            for code in range(start, end + 1):
                if roff == 0:
                    gid = (code + delta) & 0xFFFF
                else:
                    addr = ranges + 2 * s + roff + 2 * (code - start)
                    gid = struct.unpack(">H", data[addr : addr + 2])[0]
                    if gid:
                        gid = (gid + delta) & 0xFFFF
                if gid:
                    mapping[code] = gid
        return mapping

    def has_glyph(self, ch: str) -> bool:
        return ord(ch) in self._cmap

    def advance(self, ch: str) -> int:
        gid = self._cmap.get(ord(ch), 0)
        return self._advances[min(gid, len(self._advances) - 1)]

    def text_width(self, text: str, size: float) -> float:
        return sum(self.advance(c) for c in text) * size / self.units_per_em


@lru_cache(maxsize=16)
def metrics(key: str) -> FontMetrics:
    return FontMetrics(font_path(key))
