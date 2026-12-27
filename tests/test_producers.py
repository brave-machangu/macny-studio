"""Producer studios: distinct creative decisions, fact integrity, assets and declines."""

import ast
import hashlib
import json
import re
import subprocess
from pathlib import Path

import pytest

from app.assets_catalog import product_images
from app.producers import lumen, nova, orbit
from app.producers.base import APPROVED_LITERALS, PlanIntegrityError, ProducerDeclined
from tests.render_helpers import make_ctx

STUDIOS = {"nova": nova, "lumen": lumen, "orbit": orbit}
PRODUCER_SRC = Path(__file__).resolve().parents[1] / "backend" / "app" / "producers"


def _texts(out) -> list[str]:
    return [t.text for s in out.storyboard.scenes for t in s.texts]


@pytest.mark.parametrize("name", STUDIOS)
def test_every_studio_builds_a_board_of_exactly_the_campaign_duration(name):
    out = STUDIOS[name].build(make_ctx())
    board = out.storyboard
    assert sum(s.duration for s in board.scenes) == pytest.approx(15.0)
    assert (board.width, board.height, board.fps) == (720, 1280, 30)
    assert out.decisions and all(d.reason for d in out.decisions)


def test_studios_differ_meaningfully():
    outs = {n: m.build(make_ctx()) for n, m in STUDIOS.items()}
    fonts = {n: {t.font for s in o.storyboard.scenes for t in s.texts} for n, o in outs.items()}
    assert "serif_bold" in fonts["nova"] and "serif_bold" not in fonts["orbit"]
    assert len({o.storyboard.transition_seconds for o in outs.values()}) == 3
    assert len({o.template_id for o in outs.values()}) == 3
    # ORBIT stacks one word per line; LUMEN has a product card in every scene.
    hook = [t.text for t in outs["orbit"].storyboard.scenes[0].texts]
    assert all(" " not in w for w in hook)
    assert all(len(s.boxes) >= 3 for s in outs["lumen"].storyboard.scenes)


def test_nova_template_follows_the_tone():
    assert nova.build(make_ctx(tone="elegant")).template_id == "nova_evening"
    assert nova.build(make_ctx(tone="playful")).template_id == "nova_daylight"


def test_orbit_template_follows_brand_colour_contrast():
    assert orbit.build(make_ctx()).template_id == "orbit_brand_burst"  # white on #E4572E 3.68
    pale = make_ctx(brand_colors=["#F7E26B", "#FFFFFF", "#1D3557"])
    assert orbit.build(pale).template_id == "orbit_mono_burst"


def test_lumen_uses_labelled_typography_fallback_without_an_approved_image():
    out = lumen.build(make_ctx(issues=["no approved product image for 'Macny Fashion'"]))
    assert out.template_id == "lumen_type_card"
    assert out.fallbacks and "assets/catalog.json" in out.fallbacks[0]["needed"]
    assert any("FALLBACK" in d.reason for d in out.decisions)
    assert not any(s.images for s in out.storyboard.scenes)  # no photo is shown or implied


def test_orbit_declines_landscape_and_nova_lumen_lay_it_out():
    with pytest.raises(ProducerDeclined):
        orbit.build(make_ctx(video_format="16:9", size=(1280, 720)))
    for studio in (nova, lumen):
        board = studio.build(make_ctx(video_format="16:9", size=(1280, 720))).storyboard
        for s in board.scenes:
            for t in s.texts:
                x = t.x if t.x is not None else 0
                assert x >= 0 and t.y + t.size <= 720


@pytest.mark.parametrize("name", STUDIOS)
def test_rendered_numbers_come_only_from_locked_facts(name):
    ctx = make_ctx()
    allowed = set(re.findall(r"\d+", " ".join(ctx.facts.placeholders().values())))
    for text in _texts(STUDIOS[name].build(ctx)):
        assert set(re.findall(r"\d+", text)) <= allowed, text


@pytest.mark.parametrize("name", STUDIOS)
def test_changed_facts_change_the_video_text(name):
    out = STUDIOS[name].build(make_ctx(discount_percent=20, sale_price="40"))
    joined = " ".join(_texts(out))
    assert "20%" in joined and "$40" in joined and "30%" not in joined and "$35" not in joined


def test_studio_line_templates_use_only_placeholders_and_approved_literals():
    for path in PRODUCER_SRC.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Line":
                tpl = node.args[0]
                if isinstance(tpl, ast.Constant) and tpl.value:
                    words = re.sub(r"\{\{\s*[a-z_]+\s*\}\}", " ", tpl.value).lower().split()
                    assert set(words) <= APPROVED_LITERALS, (path.name, tpl.value)


def test_tampered_plans_are_refused():
    ctx = make_ctx()
    ctx.plan["facts_sha256"] = "0" * 64
    with pytest.raises(PlanIntegrityError):
        nova.build(ctx)
    ctx = make_ctx()
    ctx.plan["scenes"][1]["text_template"] = "Free gift with every dress"  # unvalidated text
    with pytest.raises(PlanIntegrityError):
        lumen.build(ctx)
    ctx = make_ctx()
    ctx.plan["scenes"][1]["duration_seconds"] = "9.0"
    with pytest.raises(PlanIntegrityError):
        orbit.build(ctx)


# --- asset catalogue -------------------------------------------------------------------------
def _write_catalog(assets: Path, entries: list[dict]) -> None:
    (assets / "catalog.json").write_text(json.dumps({"version": 1, "assets": entries}))


def _test_image(path: Path) -> str:
    """TEST FIXTURE: a synthetic FFmpeg test pattern, not a product photo."""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=800x1000",
            "-frames:v",
            "1",
            str(path),
        ],
        check=True,
    )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _entry(**kw) -> dict:
    base = {
        "id": "dress-1",
        "kind": "product_image",
        "path": "products/dress.png",
        "business": "Macny Fashion",
        "product": "Summer dresses",
        "license": "test fixture (synthetic)",
        "source": "ffmpeg testsrc2",
        "width": 800,
        "height": 1000,
    }
    return {**base, **kw}


def test_catalogue_accepts_only_verified_licensed_local_images(tmp_path: Path):
    assets = tmp_path / "assets"
    digest = _test_image(assets / "products/dress.png")
    _write_catalog(assets, [_entry(sha256=digest)])
    found, issues = product_images(assets, "Macny Fashion", "Summer dresses")
    assert [a.id for a in found] == ["dress-1"] and not issues

    for bad, expected in [
        (_entry(sha256="0" * 64), "SHA-256"),
        (_entry(sha256=digest, license=""), "licence"),
        (_entry(sha256=digest, path="../outside.png"), "escapes"),
        (_entry(sha256=digest, path="products/missing.png"), "missing"),
    ]:
        _write_catalog(assets, [bad])
        found, issues = product_images(assets, "Macny Fashion", "Summer dresses")
        assert not found and expected in issues[0]


def test_missing_catalogue_and_other_products_report_what_is_needed(tmp_path: Path):
    found, issues = product_images(tmp_path, "Macny Fashion", "Summer dresses")
    assert not found and "no asset catalogue" in issues[0]
    _write_catalog(tmp_path, [_entry(product="Hats", sha256="x")])
    found, issues = product_images(tmp_path, "Macny Fashion", "Summer dresses")
    assert not found and "no approved product image" in issues[0]


def test_lumen_gallery_frames_an_approved_image(tmp_path: Path):
    assets = tmp_path / "assets"
    _write_catalog(assets, [_entry(sha256=_test_image(assets / "products/dress.png"))])
    images, issues = product_images(assets, "Macny Fashion", "Summer dresses")
    out = lumen.build(make_ctx(images=images, issues=issues))
    assert out.template_id == "lumen_gallery" and out.assets_used[0].id == "dress-1"
    assert all(s.images and s.images[0].asset_id == "dress-1" for s in out.storyboard.scenes)
