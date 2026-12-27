"""Approved creative assets (assets/catalog.json). Only local, licensed files are usable.

Every entry is checked before use; an invalid entry is skipped with a recorded issue:
- path inside the assets directory (no ``..`` or symlink escape), file exists;
- extension *and* magic bytes are PNG, JPEG or WebP; SHA-256 matches;
- real pixel size (read from the file header) matches ``width``/``height`` (schema v2);
- licence and source recorded. Schema v2 requires ``license.type/holder/scope`` and
  ``source.creator/method``; ``method`` is stated honestly (``ai_generated`` is never shown as
  a photograph);
- ``contains_text`` must be false for anything placed behind facts (product images,
  backgrounds); ``people_present`` requires ``model_release: true``.
Nothing is ever downloaded. Schema v1 entries (string licence/source) remain valid.
"""

import hashlib
import json
import struct
from pathlib import Path

from app.producers.base import Asset

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
KINDS = {"product_image", "logo", "background"}
ROLES = {"hero", "detail", "flatlay", "cutout", "lifestyle"}
LICENSE_TYPES = {"owned", "licensed", "commissioned", "public_domain"}
METHODS = {"photographed", "designed", "ai_generated"}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def image_header(path: Path) -> tuple[str, int, int] | None:
    """(format, width, height) from the file's own header, or None if not PNG/JPEG/WebP."""
    with path.open("rb") as fh:
        head = fh.read(32)
        if head.startswith(b"\x89PNG\r\n\x1a\n") and head[12:16] == b"IHDR":
            w, h = struct.unpack(">II", head[16:24])
            return "png", w, h
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            return _webp_size(head)
        if head[:2] == b"\xff\xd8":
            fh.seek(2)
            return _jpeg_size(fh)
    return None


def _webp_size(head: bytes) -> tuple[str, int, int] | None:
    chunk = head[12:16]
    if chunk == b"VP8X":
        w = int.from_bytes(head[24:27], "little") + 1
        h = int.from_bytes(head[27:30], "little") + 1
        return "webp", w, h
    return ("webp", 0, 0) if chunk in (b"VP8 ", b"VP8L") else None  # size checked by ffprobe


def _jpeg_size(fh) -> tuple[str, int, int] | None:
    while True:
        marker = fh.read(2)
        if len(marker) < 2 or marker[0] != 0xFF:
            return None
        if marker[1] in (0xD8, 0x01) or 0xD0 <= marker[1] <= 0xD7:
            continue
        (length,) = struct.unpack(">H", fh.read(2))
        if 0xC0 <= marker[1] <= 0xCF and marker[1] not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">xHH", fh.read(5))
            return "jpeg", w, h
        fh.seek(length - 2, 1)


def _summaries(e: dict) -> tuple[str, str] | str:
    """(licence summary, source summary) or an issue string. Summaries omit personal names."""
    lic, src = e.get("license"), e.get("source")
    if isinstance(lic, str) and isinstance(src, str) and lic and src:
        return lic, src  # schema v1
    if not isinstance(lic, dict) or not isinstance(src, dict):
        return "licence/source not recorded"
    if lic.get("type") not in LICENSE_TYPES or not lic.get("holder") or not lic.get("scope"):
        return "licence needs type (owned|licensed|commissioned|public_domain), holder, scope"
    if src.get("method") not in METHODS or not src.get("creator"):
        return "source needs creator and method (photographed|designed|ai_generated)"
    return (
        f"{lic['type']}; scope: {lic['scope']}",
        f"{src['method'].replace('_', '-')}, {src.get('created', 'date not recorded')}",
    )


def _validate(assets_dir: Path, e: dict) -> Asset | str:
    root = assets_dir.resolve()
    aid = e.get("id", "?")
    kind = e.get("kind")
    if kind not in KINDS:
        return f"asset {aid}: unknown kind {kind!r}"
    if kind == "product_image" and e.get("role") not in (None, *ROLES):
        return f"asset {aid}: unknown role {e.get('role')!r}"
    path = (assets_dir / e.get("path", "")).resolve()
    if not path.is_relative_to(root):
        return f"asset {aid}: path escapes the assets directory"
    if not path.is_file():
        return f"asset {aid}: file {e.get('path')} is missing"
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        return f"asset {aid}: unsupported file type {path.suffix}"
    header = image_header(path)
    if header is None:
        return f"asset {aid}: file content is not PNG/JPEG/WebP"
    summary = _summaries(e)
    if isinstance(summary, str):
        return f"asset {aid}: {summary}"
    if _sha256(path) != e.get("sha256"):
        return f"asset {aid}: SHA-256 does not match the catalogue"
    fmt, w, h = header
    if w and e.get("width") and (w, h) != (e.get("width"), e.get("height")):
        return f"asset {aid}: real size {w}x{h} differs from catalogue {e['width']}x{e['height']}"
    if kind != "logo" and e.get("contains_text") is True:
        return f"asset {aid}: contains text, cannot be placed behind facts"
    if e.get("people_present") and e.get("model_release") is not True:
        return f"asset {aid}: shows people without a model release"
    focal = e.get("focal_point") or {}
    return Asset(
        aid,
        kind,
        str(path),
        w or e.get("width"),
        h or e.get("height"),
        summary[0],
        summary[1],
        e["sha256"],
        role=e.get("role"),
        focal=(float(focal.get("x", 0.5)), float(focal.get("y", 0.5))),
        safe_crop=e.get("safe_crop", True) is not False,
        method=(e.get("source") or {}).get("method") if isinstance(e.get("source"), dict) else None,
    )


def _entries(assets_dir: Path) -> tuple[list[dict], list[str]]:
    catalog = assets_dir / "catalog.json"
    if not catalog.is_file():
        return [], [f"no asset catalogue at {catalog}"]
    try:
        data = json.loads(catalog.read_text())
        if data.get("version") not in (1, 2):
            return [], [f"unsupported catalogue version {data.get('version')!r}"]
        return list(data.get("assets", [])), []
    except (json.JSONDecodeError, AttributeError):
        return [], ["asset catalogue is not valid JSON"]


def approved(
    assets_dir: Path, kind: str, business: str, product: str | None = None
) -> tuple[list[Asset], list[str]]:
    """Validated assets of ``kind`` for this business (and product), plus issues."""
    entries, issues = _entries(assets_dir)
    found = []
    for e in entries:
        if e.get("kind") != kind or e.get("business", "").lower() != business.lower():
            continue
        if product is not None and e.get("product", "").lower() != product.lower():
            continue
        result = _validate(assets_dir, e)
        (issues.append if isinstance(result, str) else found.append)(result)
    return sorted(found, key=lambda a: a.id), issues


def product_images(assets_dir: Path, business: str, product: str) -> tuple[list[Asset], list[str]]:
    found, issues = approved(assets_dir, "product_image", business, product)
    if not found and not issues:
        issues.append(f"no approved product image for '{business} / {product}'")
    return found, issues


def brand_logos(assets_dir: Path, business: str) -> tuple[list[Asset], list[str]]:
    return approved(assets_dir, "logo", business)
