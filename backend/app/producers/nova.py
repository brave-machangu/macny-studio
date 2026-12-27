"""NOVA studio: lifestyle commercial. Serif typography, refined brand palette, gentle motion,
slow gradient drift, soft fades; headlines in the lower third, offers centred."""

from app.producers.base import (
    Decision,
    Line,
    ProducerDeclined,
    RenderContext,
    StudioOutput,
    button_box,
    by_role,
    derive_palette,
    image_layer,
    place_block,
    text_block_bounds,
    validated_scenes,
)
from app.render.ir import Background, BoxLayer, Scene, Storyboard

FAMILY = "nova"
FORMATS = {"9:16", "16:9"}
TRANSITION = 0.5


def choose_template(ctx: RenderContext) -> Decision:
    if ctx.tone in ("elegant", "confident"):
        return Decision(
            "template", "nova_evening", f"tone '{ctx.tone}' suits a dark, refined evening palette"
        )
    return Decision(
        "template", "nova_daylight", f"tone '{ctx.tone}' suits a bright daylight palette"
    )


def lines_for(beat: str, ctx: RenderContext, text: str, ink: str, soft: str, accent: str):
    u = ctx.px
    if beat == "hook":  # the brand header already names the business
        return [Line("", "serif_bold", u(80), u(46), ink, "headline", 3, "slide_up", text=text)]
    if beat == "product":
        return [
            Line("{{product}}", "serif_bold", u(88), u(48), ink, "headline", 2, "slide_up"),
            Line("by {{business}}", "serif", u(36), u(26), soft, "body", 1, "fade"),
        ]
    if beat == "offer":
        return [
            Line(
                "{{discount}}",
                "sans_bold",
                u(220),
                u(120),
                ink,
                "price",
                1,
                "slide_up",
                gap_after=0.05,
            ),
            Line("OFF", "sans_bold", u(70), u(48), accent, "headline", 1, "fade"),
            Line("{{product}}", "serif", u(38), u(26), soft, "body", 1, "fade"),
        ]
    if beat == "price":
        return [
            Line("Now {{sale_price}}", "sans_bold", u(120), u(70), ink, "price", 1, "slide_up"),
            Line(
                "Was {{original_price}}",
                "sans",
                u(48),
                u(32),
                soft,
                "strike",
                1,
                "fade",
                strike=True,
            ),
        ]
    if beat == "dates":
        return [
            Line("Valid", "sans", u(30), u(22), accent, "kicker", 1, "fade", True),
            Line("{{dates}}", "sans_bold", u(66), u(40), ink, "headline", 2, "slide_up"),
        ]
    if beat == "location":
        return [
            Line("{{business}}", "serif_bold", u(80), u(46), ink, "headline", 2, "slide_up"),
            Line("{{location}}", "serif", u(40), u(28), soft, "body", 1, "fade"),
        ]
    if beat == "brand":
        return [Line("{{business}}", "serif_bold", u(90), u(50), ink, "headline", 2, "slide_up")]
    if beat == "cta":
        lines = [
            Line("", "sans_bold", u(54), u(36), ink, "cta", 2, "fade", text=text.split(" · ")[0])
        ]
        if ctx.has("website"):
            lines.append(Line("{{website}}", "sans", u(32), u(22), soft, "body", 1, "fade"))
        return lines
    raise ProducerDeclined(f"NOVA has no layout for beat '{beat}'")


def build(ctx: RenderContext) -> StudioOutput:
    if ctx.video_format not in FORMATS:
        raise ProducerDeclined(f"format {ctx.video_format} not supported")
    scenes = validated_scenes(ctx)
    pal = derive_palette(ctx.brand_colors)
    tpl = choose_template(ctx)
    if tpl.choice == "nova_evening":
        bg = (pal.dark, _blend(pal.dark, "#000000", 0.25), _blend(pal.dark, pal.primary, 0.45))
        ink, soft, accent = pal.light, _blend(pal.light, pal.dark, 0.25), pal.primary
    else:
        bg = (pal.light, _blend(pal.light, pal.primary, 0.14))
        ink, soft, accent = pal.dark, _blend(pal.dark, pal.light, 0.3), pal.primary
    decisions = [
        tpl,
        Decision(
            "palette",
            f"bg {bg[0]}→{bg[1]}, text {ink}, accent {accent}",
            "derived from the brand colours; contrast verified per line",
        ),
        Decision(
            "motion",
            "slow gradient drift, slide-up headlines, soft fades",
            "gentle lifestyle pacing keeps text readable",
        ),
        Decision(
            "transition",
            f"fade/smoothup {TRANSITION}s",
            "soft transitions match an elegant commercial",
        ),
        Decision(
            "numerals",
            "prices, discount and dates set in a sans face",
            "serif bold numerals were misread in OCR tests (30% as O%, 8 as 6)",
        ),
        Decision(
            "placement",
            "lower third for hook/product, centred for offer/price",
            "lifestyle framing: headline sits low, offers take centre stage",
        ),
    ]
    hero = next((a for a in by_role(ctx.product_images) if a.role == "hero"), None)
    logo = ctx.logos[0] if ctx.logos else None
    dark = tpl.choice == "nova_evening"
    decisions += _asset_decisions(hero, logo, dark)
    fallback_colors = [pal.light, pal.dark, "#FFFFFF", "#111111"]
    margin = round(ctx.width * 0.09)
    out_scenes = []
    for sc in scenes:
        beat = sc["beat"]
        text = ctx.resolve(sc["text_template"])
        center = 0.66 if beat in ("hook", "product", "location") else 0.5
        if hero is not None and sc["index"] == 0:
            center = 0.68  # block ends above the bottom 20 % mobile safe zone
        layers, notes = place_block(
            ctx,
            lines_for(beat, ctx, text, ink, soft, accent),
            center_y=ctx.height * center,
            max_width=ctx.width - 2 * margin,
            start=0.25 if sc["index"] == 0 else TRANSITION * 0.7,
            stagger=0.14,
            duration=0.6,
            backgrounds=list(bg),
            fallback_colors=fallback_colors,
        )
        for note in notes:
            decisions.append(Decision("readability", note, "contrast below threshold"))
        top, bottom = text_block_bounds(layers)
        rule_w = round(ctx.width * 0.18)
        boxes = [
            BoxLayer(
                x=(ctx.width - rule_w) // 2,
                y=bottom + ctx.px(18),
                w=rule_w,
                h=max(2, ctx.px(4)),
                color=accent,
                anim="grow_w",
                delay=layers[0].delay + 0.2,
                duration=0.6,
            )
        ]
        if beat == "cta":
            cta = next(t for t in layers if t.role == "cta")
            button_bg = ink  # light button on dark scenes, dark button on light scenes
            boxes = [button_box(ctx, cta, button_bg, delay=cta.delay)]
            layers = [_on_button(t, button_bg, pal) if t.role == "cta" else t for t in layers]
        images, scrim = [], []
        if hero is not None and sc["index"] == 0:
            # Opening: full-frame product photo, slow push; scrims keep the facts legible.
            images = [
                image_layer(hero, 0, 0, ctx.width, ctx.height, zoom=1.08, pan="up", duration=0.8)
            ]
            tint = pal.dark if dark else pal.light
            scrim = _scrim(ctx, tint)
        if logo is not None and dark and beat == "cta":
            lw = round(ctx.width * 0.46)
            lh = round(lw * (logo.height or 400) / (logo.width or 1200)) // 2 * 2
            images.append(
                image_layer(
                    logo,
                    (ctx.width - lw) // 2,
                    round(ctx.height * 0.15),
                    lw,
                    lh,
                    zoom=1.0,
                    delay=0.2,
                    duration=0.6,
                )
            )
        boxes = scrim + _frame(ctx, soft) + boxes
        layers = _header(ctx, soft) + layers
        out_scenes.append(
            Scene(
                index=sc["index"],
                beat=beat,
                duration=float(sc["duration_seconds"]),
                background=Background("gradient", bg, speed=0.004),
                texts=layers,
                boxes=boxes,
                images=images,
                transition_out="smoothup" if beat == "offer" else "fade",
            )
        )
    board = Storyboard(
        ctx.width, ctx.height, ctx.fps, float(ctx.duration), TRANSITION, out_scenes, tpl.choice
    )
    return StudioOutput(board, tpl.choice, decisions, [], [])


def _ramp(
    ctx: RenderContext, tint: str, y0: float, y1: float, a0: float, a1: float, steps: int = 10
) -> list[BoxLayer]:
    """Approximate a vertical gradient with thin opacity bands (FFmpeg drawbox is flat)."""
    H, W = ctx.height, ctx.width
    out = []
    for n in range(steps):
        top, bot = (
            round(H * (y0 + (y1 - y0) * n / steps)),
            round(H * (y0 + (y1 - y0) * (n + 1) / steps)),
        )
        out.append(
            BoxLayer(0, top, W, bot - top, tint, round(a0 + (a1 - a0) * (n + 0.5) / steps, 3))
        )
    return out


def _scrim(ctx: RenderContext, tint: str) -> list[BoxLayer]:
    """Header fade at the top, dense fade under the hook text at the bottom; the dress in the
    middle stays clear (the skirt fades under the text zone)."""
    return (
        _ramp(ctx, tint, 0.0, 0.14, 0.5, 0.0)
        + _ramp(ctx, tint, 0.50, 0.60, 0.0, 0.74)
        + [
            BoxLayer(
                0,
                round(ctx.height * 0.60),
                ctx.width,
                ctx.height - round(ctx.height * 0.60),
                tint,
                0.74,
            )
        ]
    )


def _asset_decisions(hero, logo, dark: bool) -> list[Decision]:
    out = []
    if hero is not None:
        out.append(
            Decision(
                "opening_image",
                hero.id,
                "approved hero view fills the opening "
                f"scene behind a scrim ({hero.license}; source {hero.source})",
            )
        )
    else:
        out.append(Decision("opening_image", "none", "no approved hero image; gradient only"))
    if logo is not None and dark:
        out.append(Decision("logo", logo.id, "light logo on the dark closing scene"))
    elif logo is not None:
        out.append(
            Decision(
                "logo",
                "omitted",
                "only a light logo is approved; it is used on dark backgrounds only",
            )
        )
    return out


def _blend(a: str, b: str, t: float) -> str:
    from app.render.text import mix

    return mix(a, b, t)


def _on_button(layer, button_bg, pal):
    from dataclasses import replace

    from app.render.text import contrast

    color = max([pal.dark, pal.light, "#111111", "#FFFFFF"], key=lambda c: contrast(c, button_bg))
    return replace(layer, color=color)


def _frame(ctx: RenderContext, color: str) -> list[BoxLayer]:
    """Thin inset editorial frame around the mobile safe area."""
    m, t = round(ctx.width * 0.045), max(1, ctx.px(2))
    w, h = ctx.width - 2 * m, ctx.height - 2 * m
    return [
        BoxLayer(m, m, w, t, color, 0.55),
        BoxLayer(m, m + h - t, w, t, color, 0.55),
        BoxLayer(m, m, t, h, color, 0.55),
        BoxLayer(m + w - t, m, t, h, color, 0.55),
    ]


def _header(ctx: RenderContext, color: str) -> list:
    """Consistent brand header (facts only): BUSINESS · LOCATION."""
    from app.render.ir import TextLayer
    from app.render.text import fit

    tpl = "{{business}} · {{location}}" if ctx.has("location") else "{{business}}"
    f = fit(ctx.resolve(tpl, upper=True), "sans", ctx.width * 0.7, ctx.px(24), ctx.px(16), 1)
    return [
        TextLayer(
            f.lines[0],
            "sans",
            f.size,
            color,
            round(ctx.height * 0.085),
            None,
            "none",
            0.0,
            0.0,
            "header",
        )
    ]
