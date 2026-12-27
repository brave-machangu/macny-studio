"""Deterministic storyline rules: allowlisted hooks and beats, scene timing.

The model chooses *among* these options; it never writes facts, prices or timings.
"""

from decimal import ROUND_DOWN, Decimal

from app.core.facts import CampaignFacts, placeholders_used

# Opening hooks: id -> placeholder template. Only hooks whose placeholders exist are offered.
HOOKS: dict[str, str] = {
    "new_season": "New season at {{business}}",
    "offer_first": "{{discount}} off {{product}}",
    "local_pride": "{{location}}, this one is for you",
    "product_question": "Looking for {{product}}?",
    "price_reveal": "{{product}} now {{sale_price}}",
    "brand_intro": "Meet {{business}}",
}

# Beat -> placeholder template for the scene's headline.
BEATS: dict[str, str] = {
    "product": "{{product}} by {{business}}",
    "offer": "{{discount}} OFF",
    "price": "Now {{sale_price}} (was {{original_price}})",
    "dates": "{{dates}}",
    "brand": "{{business}}",
    "location": "{{business}} · {{location}}",
}
CTA_TEMPLATE = "{{cta}}"
CTA_WITH_SITE_TEMPLATE = "{{cta}} · {{website}}"
TONES = ("warm", "energetic", "elegant", "playful", "confident")
MIN_MIDDLE, MAX_MIDDLE = 2, 4


def available_hooks(facts: CampaignFacts) -> list[str]:
    have = set(facts.placeholders())
    return [h for h, t in HOOKS.items() if placeholders_used(t) <= have]


def available_beats(facts: CampaignFacts) -> list[str]:
    have = set(facts.placeholders())
    return [b for b, t in BEATS.items() if placeholders_used(t) <= have]


def required_beats(facts: CampaignFacts) -> list[str]:
    """Policy: an offer must be shown with its price (if priced) and validity dates."""
    req = ["product"]
    if facts.discount_percent is not None:
        req += ["offer", "dates"]
    if facts.sale_price is not None:
        req.append("price")
    return req


def validate_structure(middle: list[str], facts: CampaignFacts) -> list[str]:
    problems = []
    allowed = set(available_beats(facts))
    if not MIN_MIDDLE <= len(middle) <= MAX_MIDDLE:
        problems.append(f"middle_beats must have {MIN_MIDDLE}-{MAX_MIDDLE} items")
    if len(set(middle)) != len(middle):
        problems.append("middle_beats must not repeat")
    if bad := [b for b in middle if b not in allowed]:
        problems.append(f"beats not allowed for this brief: {bad}")
    if missing := [b for b in required_beats(facts) if b not in middle]:
        problems.append(f"missing required beats: {missing}")
    return problems


def allocate_durations(total_seconds: int, scene_count: int) -> list[Decimal]:
    """Split the duration in tenths of a second: hook and CTA get fixed slots, the rest evenly.

    Sum always equals ``total_seconds`` exactly.
    """
    tenth = Decimal("0.1")
    total = total_seconds * 10
    hook, cta = (25, 30) if total_seconds < 20 else (30, 40)
    middle_count = scene_count - 2
    if middle_count < 1:
        raise ValueError("need at least one middle scene")
    remaining = total - hook - cta
    base = remaining // middle_count
    extra = remaining - base * middle_count
    middle = [base + (1 if i < extra else 0) for i in range(middle_count)]
    tenths = [hook, *middle, cta]
    if sum(tenths) != total or min(tenths) < 10:
        raise ValueError("invalid duration allocation")
    return [(Decimal(t) * tenth).quantize(tenth, rounding=ROUND_DOWN) for t in tenths]
