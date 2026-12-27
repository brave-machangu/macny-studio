"""Approved creative assets (assets/catalog.json). Only local, licensed files are usable.

Every entry is checked: inside the assets directory (no escaping via ``..`` or symlinks), the
file exists, it is PNG/JPEG, its SHA-256 matches, and a licence and source are recorded.
Nothing is ever downloaded.
"""

import hashlib
import json
from pathlib import Path

from app.producers.base import Asset

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def product_images(assets_dir: Path, business: str, product: str) -> tuple[list[Asset], list[str]]:
    """Approved product images for this business/product, plus human-readable issues."""
    catalog = assets_dir / "catalog.json"
    if not catalog.is_file():
        return [], [f"no asset catalogue at {catalog}"]
    try:
        entries = json.loads(catalog.read_text()).get("assets", [])
    except (json.JSONDecodeError, AttributeError):
        return [], ["asset catalogue is not valid JSON"]
    root = assets_dir.resolve()
    found, issues = [], []
    for e in entries:
        if e.get("kind") != "product_image":
            continue
        if (e.get("business", "").lower(), e.get("product", "").lower()) != (
            business.lower(),
            product.lower(),
        ):
            continue
        aid = e.get("id", "?")
        path = (assets_dir / e.get("path", "")).resolve()
        if not path.is_relative_to(root):
            issues.append(f"asset {aid}: path escapes the assets directory")
        elif not path.is_file():
            issues.append(f"asset {aid}: file {e.get('path')} is missing")
        elif path.suffix.lower() not in IMAGE_SUFFIXES:
            issues.append(f"asset {aid}: unsupported file type {path.suffix}")
        elif not e.get("license") or not e.get("source"):
            issues.append(f"asset {aid}: licence/source not recorded")
        elif _sha256(path) != e.get("sha256"):
            issues.append(f"asset {aid}: SHA-256 does not match the catalogue")
        else:
            found.append(
                Asset(
                    aid,
                    "product_image",
                    str(path),
                    e.get("width"),
                    e.get("height"),
                    e["license"],
                    e["source"],
                    e["sha256"],
                )
            )
    if not found and not issues:
        issues.append(f"no approved product image for '{business} / {product}'")
    return sorted(found, key=lambda a: a.id), issues
