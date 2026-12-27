"""ORBIT studio: kinetic typography. Huge uppercase words entering from alternating sides,
high-contrast scenes alternating between deep ink and the brand colour, sweeping accent bars,
snappy wipes. Vertical (9:16) only."""

from app.producers.base import (
    Decision,
    Line,
    ProducerDeclined,
    RenderContext,
    StudioOutput,
    derive_palette,
    place_block,
    validated_scenes,
)
from app.render.ir import Background, BoxLayer, Scene, Storyboard
from app.render.text import contrast, mix

FAMILY = "orbit"
FORMATS = {"9:16"}
TRANSITION = 0.25


def choose_template(ctx: RenderContext, primary: str) -> Decision:
    ratio = contrast("#FFFFFF", primary)
    if ratio >= 3.0:
        return Decision(
            "template",
            "orbit_brand_burst",
            f"white on brand colour {primary} reaches {ratio:.2f}:1 (≥ 3:1 for "
            "display type), so offer scenes can use the brand colour",
        )
    return Decision(
        "template",
        "orbit_mono_burst",
        f"white on {primary} is only {ratio:.2f}:1; offer scenes stay on deep ink",
    )


def _words(text: str) -> list[str]:
    return text.split()


def build(ctx: RenderContext) -> StudioOutput:
    if ctx.video_format not in FORMATS:
        raise ProducerDeclined(f"ORBIT renders vertical 9:16 only, not {ctx.video_format}")
    scenes = validated_scenes(ctx)
    pal = derive_palette(ctx.brand_colors)
    tpl = choose_template(ctx, pal.primary)
    W, H, u = ctx.width, ctx.height, ctx.px
    ink_bg = mix(pal.dark, "#000000", 0.55)
    loud = {"offer", "price"} if tpl.choice == "orbit_brand_burst" else set()
    decisions = [
        tpl,
        Decision(
            "typography",
            "one word per line, uppercase, sized to full width",
            "kinetic type needs big, simple word units",
        ),
        Decision(
            "motion",
            "words enter from alternating sides, 0.1 s stagger",
            "energetic but each word stops and holds for reading",
        ),
        Decision("transition", f"wipeup/slideup {TRANSITION}s", "snappy, high energy"),
        Decision(
            "old_price",
            "'WAS' label in white, no strike-through",
            "a strike line over the old price on the brand colour was unreadable in OCR tests",
        ),
        Decision(
            "scene_colour",
            "brand colour on " + (", ".join(sorted(loud)) or "none"),
            "colour bursts mark the discount and price reveals",
        ),
    ]
    margin = round(W * 0.07)
    out = []
    for sc in scenes:
        beat, k = sc["beat"], sc["index"]
        bg = pal.primary if beat in loud else ink_bg
        fg = "#FFFFFF"
        accent = pal.light if beat in loud else pal.primary
        start = 0.12 if k == 0 else TRANSITION * 0.8
        text = ctx.resolve(sc["text_template"])
        lines = _lines(beat, ctx, text, fg, accent, u)
        layers, notes = place_block(
            ctx,
            lines,
            center_y=H * 0.5,
            max_width=W - 2 * margin,
            start=start,
            stagger=0.1,
            duration=0.35,
            backgrounds=[bg],
            fallback_colors=["#FFFFFF", "#111111", pal.light],
            alternate=("from_left", "from_right"),
        )
        for n in notes:
            decisions.append(Decision("readability", n, "contrast below threshold"))
        bar_h = u(18)
        boxes = [
            BoxLayer(0, round(H * 0.08), W, bar_h, accent, 1.0, "grow_w", start, 0.35),
            BoxLayer(
                0, round(H * 0.92) - bar_h, W, bar_h, accent, 1.0, "grow_w", start + 0.1, 0.35
            ),
        ]
        out.append(
            Scene(
                index=k,
                beat=beat,
                duration=float(sc["duration_seconds"]),
                background=Background("solid", (bg,)),
                texts=layers,
                boxes=boxes,
                transition_out="wipeup" if k % 2 == 0 else "slideup",
            )
        )
    board = Storyboard(W, H, ctx.fps, float(ctx.duration), TRANSITION, out, tpl.choice)
    return StudioOutput(board, tpl.choice, decisions, [], [])


def _stack(text: str, font: str, big: int, small: int, color: str, role: str) -> list[Line]:
    return [
        Line("", font, big, small, color, role, 1, "from_left", text=w, gap_after=0.02)
        for w in _words(text.upper())
    ]


def _lines(beat, ctx, text, fg, accent, u):
    if beat == "hook":
        return _stack(text, "sans_bold", u(150), u(60), fg, "headline")
    if beat == "product":
        return _stack(ctx.resolve("{{product}}"), "sans_bold", u(160), u(64), fg, "headline") + [
            Line("by {{business}}", "sans", u(40), u(28), accent, "body", 1, upper=True)
        ]
    if beat == "offer":
        return [
            Line("{{discount}}", "sans_bold", u(300), u(160), fg, "price", 1, gap_after=0.0),
            Line("OFF", "sans_bold", u(200), u(100), accent, "price", 1),
        ]
    if beat == "price":
        return [
            Line("{{sale_price}}", "sans_bold", u(280), u(140), fg, "price", 1, gap_after=0.1),
            # No strike line here: on the brand colour it made "$50" unreadable to OCR (conf 35).
            Line("Was {{original_price}}", "sans_bold", u(64), u(40), fg, "body", 1, upper=True),
        ]
    if beat == "dates":
        return [
            Line("Valid", "sans", u(40), u(28), accent, "kicker", 1, upper=True),
            Line("{{dates}}", "sans_bold", u(96), u(52), fg, "headline", 3, upper=True),
        ]
    if beat in ("brand", "location"):
        tpl = "{{business}}" if beat == "brand" else "{{location}}"
        return _stack(ctx.resolve(tpl), "sans_bold", u(150), u(60), fg, "headline")
    if beat == "cta":
        words = _stack(text.split(" · ")[0], "sans_bold", u(120), u(56), fg, "headline")
        words[-1].role = "cta"
        words[-1].color = accent  # last CTA word in the accent colour (contrast-checked)
        if ctx.has("website"):
            words.append(Line("{{website}}", "sans", u(36), u(24), fg, "body", 1, upper=True))
        return words
    raise ProducerDeclined(f"ORBIT has no layout for beat '{beat}'")
