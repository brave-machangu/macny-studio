"""Phase 3B: catalogue schema v2 validation and use of the supplied (AI-generated) assets.

Uses the real files in assets/ (verified by SHA-256 at load). The last test renders real
frames: a product photo hidden under an opaque card was a real defect that OCR cannot see.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.assets_catalog import brand_logos, image_header, product_images
from app.producers import lumen, nova
from app.producers.base import image_layer
from app.render.engine import render
from tests.render_helpers import make_ctx
from tests.test_render_ffmpeg import FAST

ASSETS = Path(__file__).resolve().parents[1] / "assets"
BIZ, PRODUCT = "Macny Fashion", "Summer dresses"


def views():
    found, issues = product_images(ASSETS, BIZ, PRODUCT)
    assert not issues, issues
    return found


def logos():
    found, issues = brand_logos(ASSETS, BIZ)
    assert not issues, issues
    return found


def test_supplied_assets_validate_and_are_recorded_as_ai_generated():
    v = views()
    assert {a.role for a in v} == {"hero", "flatlay", "detail"}
    assert all(a.method == "ai_generated" and "ai-generated" in a.source for a in v + logos())
    assert next(a for a in v if a.role == "flatlay").safe_crop is False
    for a in v + logos():  # real header size equals the catalogue (checked during load too)
        assert image_header(Path(a.path))[1:] == (a.width, a.height)
    cat = json.loads((ASSETS / "catalog.json").read_text())["assets"]
    names = {e["license"]["holder"] for e in cat} | {e["source"]["creator"] for e in cat}
    assert not any(n in a.license + a.source for n in names for a in v)  # summaries omit names


def _copy_catalog(tmp: Path, mutate) -> Path:
    shutil.copytree(ASSETS, tmp / "assets")
    cat = json.loads((tmp / "assets/catalog.json").read_text())
    mutate(cat["assets"])
    (tmp / "assets/catalog.json").write_text(json.dumps(cat))
    return tmp / "assets"


@pytest.mark.parametrize(
    ("mutate", "issue"),
    [
        (lambda e: e[1].update(width=999), "real size"),
        (lambda e: e[1].update(sha256="0" * 64), "SHA-256"),
        (lambda e: e[1].update(contains_text=True), "contains text"),
        (lambda e: e[1].update(people_present=True), "model release"),
        (lambda e: e[1]["source"].pop("method"), "source needs"),
        (lambda e: e[1]["license"].update(type="borrowed"), "licence needs"),
        (lambda e: e[1].update(path="../../etc/passwd"), "escapes"),
    ],
)
def test_invalid_v2_entries_are_skipped_with_a_recorded_issue(tmp_path, mutate, issue):
    assets = _copy_catalog(tmp_path, mutate)
    found, issues = product_images(assets, BIZ, PRODUCT)
    assert len(found) == 2 and any(issue in i for i in issues), issues


def test_contain_fit_never_crops_or_stretches_a_no_crop_asset():
    flat = next(a for a in views() if a.role == "flatlay")  # 1080x1350, safe_crop false
    layer = image_layer(flat, 50, 100, 600, 600)
    assert layer.zoom == 1.0 and layer.h == 600 and abs(layer.w / layer.h - 1080 / 1350) < 0.01
    assert layer.x > 50  # centred inside the box


def test_lumen_rotates_three_views_with_the_card_under_the_photo():
    out = lumen.build(make_ctx(images=views()))
    assert out.template_id == "lumen_gallery"
    used = [s.images[0].asset_id for s in out.storyboard.scenes]
    assert len(set(used)) == 3
    for s in out.storyboard.scenes:  # nothing opaque is drawn above the photo
        img = s.images[0]
        assert s.underlay_boxes and not any(
            b.opacity >= 0.99
            and b.x < img.x + img.w
            and img.x < b.x + b.w
            and b.y < img.y + img.h
            and img.y < b.y + b.h
            for b in s.boxes
        )


def test_nova_uses_hero_opening_and_light_logo_only_on_dark_scenes():
    dark = nova.build(make_ctx(tone="elegant", images=views(), logos=logos()))
    first, last = dark.storyboard.scenes[0], dark.storyboard.scenes[-1]
    assert first.images[0].asset_id.endswith("hero-01")
    assert (first.images[0].w, first.images[0].h) == (720, 1280)
    assert any(i.asset_id == "macny-fashion-logo-light" for i in last.images)
    light = nova.build(make_ctx(tone="playful", images=views(), logos=logos()))
    assert not any(
        i.asset_id.startswith("macny-fashion-logo")
        for s in light.storyboard.scenes
        for i in s.images
    )
    assert next(d for d in light.decisions if d.decision == "logo").choice == "omitted"
    # Facts on the photo scene stay out of the bottom 20 % mobile safe zone.
    assert max(t.y + t.size for t in first.texts if t.role != "header") <= 0.8 * 1280


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
async def test_lumen_photo_is_actually_visible_in_rendered_frames(tmp_path):
    out = lumen.build(make_ctx(images=views()))
    video = tmp_path / "lumen.mp4"
    await render(out.storyboard, video, tmp_path / "work", encode=FAST)
    card = out.storyboard.scenes[0].images[0]
    raw = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            "1.5",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-vf",
            f"crop={card.w}:{card.h}:{card.x}:{card.y},scale=32:32,format=gray",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
        check=True,
    ).stdout
    spread = max(raw) - min(raw)
    assert spread > 60, f"card area is nearly uniform (spread {spread}): photo not visible"
