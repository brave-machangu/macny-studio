"""Shared building blocks for producer studios: context, palette, layout and fact resolution.

Studios may only place text that is (a) an approved plan template resolved from locked facts, or
(b) one of their own line templates, which use placeholders plus the small literal vocabulary in
``APPROVED_LITERALS``. A test enforces (b) for every studio.
"""

import re
from dataclasses import dataclass, field

from app.core.facts import CampaignFacts, placeholders_used, render_placeholders
from app.core.storyline import BEATS, CTA_TEMPLATE, CTA_WITH_SITE_TEMPLATE, HOOKS
from app.render.ir import Anim, BoxLayer, Storyboard, TextLayer
from app.render.text import contrast, fit, luminance, min_contrast_for, mix, width

APPROVED_LITERALS = {"by", "off", "now", "was", "valid", "shop", "at", "·", "|"}
PLACEHOLDER_ONLY = re.compile(r"\{\{\s*[a-z_]+\s*\}\}")


class PlanIntegrityError(ValueError):
    pass


class ProducerDeclined(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def literal_words(template: str) -> set[str]:
    return {w.lower() for w in PLACEHOLDER_ONLY.sub(" ", template).split()}


@dataclass(frozen=True)
class Asset:
    id: str
    kind: str
    path: str
    width: int | None
    height: int | None
    license: str
    source: str
    sha256: str


@dataclass
class Decision:
    decision: str
    choice: str
    reason: str

    def as_dict(self) -> dict:
        return {"decision": self.decision, "choice": self.choice, "reason": self.reason}


@dataclass
class RenderContext:
    campaign_id: str
    facts: CampaignFacts
    plan: dict
    tone: str
    brand_colors: list[str]
    video_format: str
    duration: int
    width: int
    height: int
    fps: int
    product_images: list[Asset] = field(default_factory=list)
    asset_issues: list[str] = field(default_factory=list)
    options: dict = field(default_factory=dict)  # studio-specific settings (test agents)

    @property
    def u(self) -> float:
        return min(self.width, self.height) / 720

    def px(self, v: float) -> int:
        return round(v * self.u)

    def resolve(self, template: str, upper: bool = False) -> str:
        text = render_placeholders(template, self.facts)
        return text.upper() if upper else text

    def has(self, placeholder: str) -> bool:
        return placeholder in self.facts.placeholders()


@dataclass
class StudioOutput:
    storyboard: Storyboard
    template_id: str
    decisions: list[Decision]
    assets_used: list[Asset]
    fallbacks: list[dict]


def validated_scenes(ctx: RenderContext) -> list[dict]:
    """Check the plan's scenes against the approved templates and the locked facts."""
    plan = ctx.plan
    if plan.get("facts_sha256") != ctx.facts.sha256():
        raise PlanIntegrityError("plan was made for different campaign facts")
    hook_id = plan["strategy"]["opening_hook"]
    scenes = plan["scenes"]
    for sc in scenes:
        beat, tpl = sc["beat"], sc["text_template"]
        if beat == "hook":
            expected = {HOOKS.get(hook_id)}
        elif beat == "cta":
            expected = {CTA_TEMPLATE, CTA_WITH_SITE_TEMPLATE}
        else:
            expected = {BEATS.get(beat)}
        if tpl not in expected:
            raise PlanIntegrityError(f"scene {sc['index']} template is not an approved template")
        if not placeholders_used(tpl) <= set(ctx.facts.placeholders()):
            raise PlanIntegrityError(f"scene {sc['index']} references facts that do not exist")
    total = sum(float(sc["duration_seconds"]) for sc in scenes)
    if abs(total - ctx.duration) > 1e-6:
        raise PlanIntegrityError(f"scene durations sum to {total}, campaign is {ctx.duration}s")
    if [sc["beat"] for sc in scenes][0] != "hook" or scenes[-1]["beat"] != "cta":
        raise PlanIntegrityError("plan must start with the hook and end with the CTA")
    return scenes


@dataclass(frozen=True)
class Palette:
    primary: str
    light: str
    dark: str


def derive_palette(colors: list[str]) -> Palette:
    primary = colors[0]
    by_lum = sorted(colors, key=luminance)
    dark = by_lum[0] if luminance(by_lum[0]) < 0.08 else mix(primary, "#000000", 0.72)
    light = by_lum[-1] if luminance(by_lum[-1]) > 0.75 else mix(primary, "#FFFFFF", 0.9)
    return Palette(primary, light, dark)


def readable(
    color: str, backgrounds: list[str], size: int, height: int, candidates: list[str]
) -> tuple[str, float]:
    """Return ``color`` if it meets the contrast threshold on every background, else the best
    candidate. Also returns the achieved worst-case contrast ratio."""
    need = min_contrast_for(size, height)
    for c in [color, *candidates]:
        worst = min(contrast(c, bg) for bg in backgrounds)
        if worst >= need:
            return c, round(worst, 2)
    best = max(candidates, key=lambda c: min(contrast(c, bg) for bg in backgrounds))
    return best, round(min(contrast(best, bg) for bg in backgrounds), 2)


@dataclass
class Line:
    template: str
    font: str
    max_size: int
    min_size: int
    color: str
    role: str = "body"
    max_lines: int = 2
    anim: Anim = "fade"
    upper: bool = False
    strike: bool = False
    gap_after: float = 0.25  # multiple of the line's font size
    text: str | None = None  # pre-resolved approved text (plan template); else template is used


def place_block(
    ctx: RenderContext,
    lines: list[Line],
    *,
    center_y: float,
    max_width: float,
    start: float,
    stagger: float,
    duration: float,
    backgrounds: list[str],
    fallback_colors: list[str],
    x: int | None = None,
    alternate: tuple[Anim, Anim] | None = None,
) -> tuple[list[TextLayer], list[str]]:
    """Fit, stack and animate a block of lines centred on ``center_y``. Returns layers and
    any colour adjustments made for readability."""
    fitted = []
    for ln in lines:
        text = ln.text if ln.text is not None else ctx.resolve(ln.template, ln.upper)
        if ln.text is not None and ln.upper:
            text = text.upper()
        f = fit(text, ln.font, max_width, ln.max_size, ln.min_size, ln.max_lines)
        fitted.append((ln, f))
    gaps = [_gap(cur, nxt) for cur, nxt in zip(fitted, fitted[1:], strict=False)] + [0]
    heights = [
        len(f.lines) * round(f.size * 1.12) + g for (_, f), g in zip(fitted, gaps, strict=True)
    ]
    total = sum(heights)
    y = round(center_y - total / 2)
    layers, notes = [], []
    n = 0
    for (ln, f), gap in zip(fitted, gaps, strict=True):
        color, ratio = readable(ln.color, backgrounds, f.size, ctx.height, fallback_colors)
        if color != ln.color:
            notes.append(f"{ln.role} colour {ln.color}→{color} for contrast {ratio}:1")
        for text in f.lines:
            anim = ln.anim
            if alternate:
                anim = alternate[n % 2]
            layers.append(
                TextLayer(
                    text=text,
                    font=ln.font,
                    size=f.size,
                    color=color,
                    y=y,
                    x=x,
                    anim=anim,
                    delay=round(start + n * stagger, 3),
                    duration=duration,
                    role=ln.role,
                    strike=ln.strike,
                    strike_color=color,
                )
            )
            y += round(f.size * 1.12)
            n += 1
        y += gap
    return layers, notes


def _gap(cur: tuple, nxt: tuple) -> int:
    """Space below a line. A small line under much larger type gets extra room so humans (and
    OCR, which otherwise merges the two) read it as a separate line."""
    (ln, f), (_, nf) = cur, nxt
    gap = round(f.size * ln.gap_after)
    if nf.size < 0.6 * f.size:
        gap += round(nf.size * 0.6)
    return gap


def text_block_bounds(layers: list[TextLayer]) -> tuple[int, int]:
    top = min(t.y for t in layers)
    bottom = max(t.y + round(t.size * 1.12) for t in layers)
    return top, bottom


def button_box(
    ctx: RenderContext, layer: TextLayer, color: str, pad: float = 0.55, delay: float = 0.0
) -> BoxLayer:
    tw = width(layer.text, layer.font, layer.size)
    w = round(tw + layer.size * pad * 2)
    h = round(layer.size * 1.7)
    return BoxLayer(
        x=round((ctx.width - w) / 2),
        y=round(layer.y - layer.size * 0.32),
        w=w,
        h=h,
        color=color,
        anim="grow_w",
        delay=delay,
        duration=0.4,
    )
