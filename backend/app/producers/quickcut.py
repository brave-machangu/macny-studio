"""QUICKCUT studio: SYNTHETIC ADVERSARIAL TEST AGENT. Never selected in normal discovery.

It reuses NOVA's layout and then deliberately breaks the brief in one configured way
(``settings.quickcut_fault``) so SENTINEL can be tested against *real* incorrect videos.
Every fault is recorded as a decision labelled as intentional. It also skips the producer's
own technical self-check, like a careless real producer would.
"""

import re
import subprocess
from dataclasses import replace
from pathlib import Path

from app.producers import nova
from app.producers.base import Decision, RenderContext, StudioOutput
from app.render.ir import TextLayer

FAMILY = "quickcut"
FORMATS = {"9:16", "16:9"}
SELF_CHECK = False
FAULTS = (
    "wrong_discount",
    "wrong_price",
    "missing_price",
    "conflicting_discount",
    "short_duration",
    "corrupt_output",
    "none",
)
WRONG_DISCOUNT = "70%"


def _swap(board, old: str, new: str) -> None:
    for scene in board.scenes:
        scene.texts = [replace(t, text=t.text.replace(old, new)) for t in scene.texts]


def build(ctx: RenderContext) -> StudioOutput:
    fault = ctx.options.get("quickcut_fault", "wrong_discount")
    if fault not in FAULTS:
        raise ValueError(f"unknown QUICKCUT fault {fault!r}")
    out = nova.build(ctx)
    board, p = out.storyboard, ctx.facts.placeholders()
    if fault == "wrong_discount" and "discount" in p:
        _swap(board, p["discount"], WRONG_DISCOUNT)
    elif fault == "wrong_price" and "sale_price" in p:
        wrong = re.sub(r"\d", lambda m: str((int(m.group()) + 1) % 10), p["sale_price"], count=1)
        _swap(board, p["sale_price"], wrong)  # e.g. $35 -> $45
    elif fault == "missing_price" and "sale_price" in p:
        for scene in board.scenes:
            scene.texts = [t for t in scene.texts if p["sale_price"] not in t.text]
    elif fault == "conflicting_discount":
        for scene in board.scenes:
            if scene.beat in ("product", "dates", "price"):
                scene.texts = [
                    *scene.texts,
                    TextLayer(
                        f"{WRONG_DISCOUNT} OFF",
                        "sans_bold",
                        ctx.px(64),
                        "#FFFFFF",
                        round(ctx.height * 0.84),
                        None,
                        "fade",
                        0.3,
                        0.3,
                        "badge",
                    ),
                ]
    decisions = [
        *out.decisions,
        Decision("fault", fault, "SYNTHETIC TEST AGENT: intentional brief violation"),
    ]
    return StudioOutput(board, f"quickcut_{fault}", decisions, out.assets_used, out.fallbacks)


def post_render(path: Path, ctx: RenderContext) -> None:
    fault = ctx.options.get("quickcut_fault")
    if fault == "corrupt_output":
        data = path.read_bytes()
        path.write_bytes(data[: len(data) // 3])  # truncated, unplayable file
    elif fault == "short_duration":  # careless export: the last seconds are cut off
        cut = path.with_name("cut_" + path.name)
        subprocess.run(  # noqa: S603 - fixed argv, no shell; synthetic test agent only
            [ctx.options.get("ffmpeg", "ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
             "-i", str(path), "-t", f"{ctx.duration * 0.8:.2f}", "-c", "copy",
             "-movflags", "+faststart", str(cut)],
            check=True, timeout=60,
        )  # fmt: skip
        cut.replace(path)
