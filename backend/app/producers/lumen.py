"""LUMEN studio: product showcase. A framed product card dominates the upper frame (approved
product image with slow pan/zoom, or an explicitly labelled typography product card when no
approved image exists), a discount badge, and an emphasised price reveal below."""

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
    validated_scenes,
)
from app.render.ir import Background, BoxLayer, Scene, Storyboard, TextLayer
from app.render.text import contrast, fit, mix

FAMILY = "lumen"
FORMATS = {"9:16", "16:9"}
TRANSITION = 0.35


def choose_template(ctx: RenderContext) -> tuple[Decision, Decision]:
    if ctx.product_images:
        views = by_role(ctx.product_images)
        return (
            Decision("template", "lumen_gallery", f"{len(views)} approved product view(s)"),
            Decision(
                "product_image",
                ", ".join(f"{v.id} ({v.role or 'view'})" for v in views),
                f"views of one product rotate per scene; {views[0].license}; source "
                f"{views[0].source}",
            ),
        )
    why = "; ".join(ctx.asset_issues) or "no approved product image in the asset catalogue"
    return (
        Decision("template", "lumen_type_card", "FALLBACK: " + why),
        Decision(
            "product_image",
            "none",
            "typography product card used instead; no photo is shown or implied",
        ),
    )


def build(ctx: RenderContext) -> StudioOutput:
    if ctx.video_format not in FORMATS:
        raise ProducerDeclined(f"format {ctx.video_format} not supported")
    scenes = validated_scenes(ctx)
    pal = derive_palette(ctx.brand_colors)
    tpl, img_decision = choose_template(ctx)
    W, H, u = ctx.width, ctx.height, ctx.px
    bg = (pal.light, mix(pal.light, pal.primary, 0.08))
    card_color = mix(pal.light, "#FFFFFF", 0.7)
    ink = pal.dark
    price_ink = pal.primary if contrast(pal.primary, pal.light) >= 3 else pal.dark
    margin = round(W * 0.08)
    vertical = H > W
    card = dict(
        x=margin, y=round(H * 0.1), w=W - 2 * margin, h=round(H * (0.5 if vertical else 0.62))
    )
    if not vertical:  # 16:9: card on the left half, text on the right half
        card = dict(x=margin, y=round(H * 0.16), w=round(W * 0.46), h=round(H * 0.68))
    text_area_w = W - 2 * margin if vertical else round(W * 0.38)
    decisions = [
        tpl,
        img_decision,
        Decision(
            "composition",
            "framed product card + badge + price block",
            "product is the hero; price and discount sit directly below it",
        ),
        Decision(
            "transition",
            f"slideleft {TRANSITION}s",
            "a carousel-style slide suits a product showcase",
        ),
        Decision(
            "price_reveal",
            "sale price pops in, original price struck through",
            "clear hierarchy: new price first, old price secondary",
        ),
    ]
    fallbacks, assets_used = [], []
    if tpl.choice == "lumen_type_card":
        fallbacks.append(
            {
                "kind": "product_image",
                "reason": tpl.reason,
                "needed": "an approved product image for "
                f"'{ctx.facts.business_name} / {ctx.facts.product}' in "
                "assets/catalog.json (PNG/JPG, ≥ 1080 px, licence recorded)",
            }
        )
    else:
        assets_used = by_role(ctx.product_images)
    out = []
    for sc in scenes:
        beat, k = sc["beat"], sc["index"]
        start = 0.2 if k == 0 else TRANSITION * 0.8
        shadow = BoxLayer(
            card["x"] + u(10), card["y"] + u(12), card["w"], card["h"], "#000000", 0.14
        )
        border = BoxLayer(
            card["x"] - u(5), card["y"] - u(5), card["w"] + u(10), card["h"] + u(10), pal.primary
        )
        inner = BoxLayer(card["x"], card["y"], card["w"], card["h"], card_color)
        images, card_texts, overlay = [], [], []
        if assets_used:
            view = assets_used[k % len(assets_used)]
            images.append(
                image_layer(
                    view,
                    card["x"],
                    card["y"],
                    card["w"],
                    card["h"],
                    zoom=1.3 if beat == "product" else 1.1,
                    pan=("up", "left", "right", "down")[k % 4],
                    duration=0.4,
                )
            )
        else:
            name = fit(ctx.facts.product.upper(), "sans_bold", card["w"] * 0.8, u(96), u(40), 2)
            y = card["y"] + card["h"] // 2 - len(name.lines) * round(name.size * 1.12) // 2
            for i, line in enumerate(name.lines):
                card_texts.append(
                    TextLayer(
                        line,
                        "sans_bold",
                        name.size,
                        ink,
                        y,
                        None,
                        "fade",
                        start + 0.1 * i,
                        0.5,
                        "headline",
                    )
                )
                y += round(name.size * 1.12)
            biz = fit(ctx.facts.business_name, "ubuntu", card["w"] * 0.7, u(34), u(22), 1)
            card_texts.append(
                TextLayer(
                    biz.lines[0],
                    "ubuntu",
                    biz.size,
                    pal.primary if contrast(pal.primary, card_color) >= 3 else ink,
                    card["y"] + card["h"] - u(70),
                    None,
                    "fade",
                    start,
                    0.5,
                    "kicker",
                )
            )
            rule_w = round(card["w"] * 0.3)
            overlay.append(
                BoxLayer(
                    card["x"] + (card["w"] - rule_w) // 2,
                    y + u(16),
                    rule_w,
                    max(2, u(5)),
                    pal.primary,
                    1.0,
                    "grow_w",
                    start + 0.3,
                    0.5,
                )
            )
        if beat in ("offer", "price", "dates") and ctx.has("discount"):
            badge_text = ctx.resolve("{{discount}} OFF")
            bsize = u(40)
            from app.render.text import width as tw

            bw = round(tw(badge_text, "sans_bold", bsize) + bsize * 1.0)
            bh = round(bsize * 1.8)
            bx, by = card["x"] + card["w"] - bw + u(14), card["y"] - u(22)
            badge_ink = max(
                ["#FFFFFF", pal.light, pal.dark], key=lambda c: contrast(c, pal.primary)
            )
            overlay.append(BoxLayer(bx, by, bw, bh, pal.primary, 1.0, "appear", start, 0.2))
            card_texts.append(
                TextLayer(
                    badge_text,
                    "sans_bold",
                    bsize,
                    badge_ink,
                    by + round(bsize * 0.36),
                    bx + round(bsize * 0.5),
                    "fade",
                    start,
                    0.3,
                    "badge",
                )
            )
        lines = _lines(beat, ctx, ctx.resolve(sc["text_template"]), ink, price_ink, u)
        area_top = card["y"] + card["h"] if vertical else card["y"]
        center_y = (area_top + H * 0.9) / 2 if vertical else H * 0.5
        layers, notes = place_block(
            ctx,
            lines,
            center_y=center_y,
            max_width=text_area_w,
            start=start + 0.15,
            stagger=0.15,
            duration=0.5,
            backgrounds=list(bg),
            fallback_colors=[pal.dark, "#111111"],
        )
        if not vertical:
            layers = [_shift_right(t, W, margin) for t in layers]
        for n in notes:
            decisions.append(Decision("readability", n, "contrast below threshold"))
        # With a photo the card must sit *under* it (images draw below ordinary boxes).
        underlay, boxes = ([shadow, border, inner], []) if images else ([], [shadow, border, inner])
        if beat == "cta":
            cta = next(t for t in layers if t.role == "cta")
            # Dark button: white on the orange primary is only ~3.7:1.
            boxes.append(button_box(ctx, cta, pal.dark, delay=cta.delay))
            ink_on = max(["#FFFFFF", pal.light, pal.primary], key=lambda c: contrast(c, pal.dark))
            layers = [_recolor(t, ink_on) if t.role == "cta" else t for t in layers]
        out.append(
            Scene(
                index=k,
                beat=beat,
                duration=float(sc["duration_seconds"]),
                background=Background("gradient", bg, speed=0.003),
                texts=card_texts + layers,
                boxes=boxes,
                images=images,
                overlay_boxes=overlay,
                underlay_boxes=underlay,
                transition_out="slideleft",
            )
        )
    board = Storyboard(W, H, ctx.fps, float(ctx.duration), TRANSITION, out, tpl.choice)
    return StudioOutput(board, tpl.choice, decisions, assets_used, fallbacks)


def _lines(beat, ctx, text, ink, price_ink, u):
    if beat == "hook":
        return [Line("", "sans_bold", u(64), u(38), ink, "headline", 3, "slide_up", text=text)]
    if beat == "product":
        return [
            Line("{{product}}", "sans_bold", u(70), u(40), ink, "headline", 2, "slide_up"),
            Line("by {{business}}", "ubuntu", u(34), u(24), ink, "body", 1, "fade"),
        ]
    if beat == "offer":
        return [
            Line("{{discount}} OFF", "sans_bold", u(120), u(64), price_ink, "price", 1, "pop"),
            Line("{{product}}", "ubuntu", u(38), u(26), ink, "body", 1, "fade"),
        ]
    if beat == "price":
        return [
            Line(
                "{{sale_price}}",
                "sans_bold",
                u(150),
                u(80),
                price_ink,
                "price",
                1,
                "pop",
                gap_after=0.1,
            ),
            Line(
                "Was {{original_price}}",
                "ubuntu",
                u(48),
                u(30),
                ink,
                "strike",
                1,
                "fade",
                strike=True,
            ),
        ]
    if beat == "dates":
        return [
            Line("Valid", "ubuntu", u(32), u(22), ink, "kicker", 1, "fade", True),
            Line("{{dates}}", "sans_bold", u(60), u(36), ink, "headline", 2, "slide_up"),
        ]
    if beat == "location":
        return [
            Line("{{business}}", "sans_bold", u(64), u(40), ink, "headline", 2, "slide_up"),
            Line("{{location}}", "ubuntu", u(38), u(26), ink, "body", 1, "fade"),
        ]
    if beat == "brand":
        return [Line("{{business}}", "sans_bold", u(76), u(44), ink, "headline", 2, "slide_up")]
    if beat == "cta":
        lines = [
            Line("", "sans_bold", u(50), u(34), ink, "cta", 2, "fade", text=text.split(" · ")[0])
        ]
        if ctx.has("website"):
            lines.append(Line("{{website}}", "ubuntu", u(32), u(22), ink, "body", 1, "fade"))
        return lines
    raise ProducerDeclined(f"LUMEN has no layout for beat '{beat}'")


def _recolor(t: TextLayer, color: str) -> TextLayer:
    from dataclasses import replace

    return replace(t, color=color)


def _shift_right(t: TextLayer, W: int, margin: int) -> TextLayer:
    from dataclasses import replace

    from app.render.text import width

    area_left = round(W * 0.54)
    area_w = W - margin - area_left
    return replace(t, x=area_left + round((area_w - width(t.text, t.font, t.size)) / 2))
