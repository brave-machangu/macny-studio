import pytest

from app.core.claims import check_approved_text, check_creative_text


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Get a free scarf with every dress", "free_offer"),
        ("Complimentary delivery for you", "free_offer"),
        ("Quality guaranteed or your money back", "guarantee"),
        ("Hurry, these looks are selling out", "false_urgency"),
        ("Last chance to look amazing", "false_urgency"),
        ("Everything in store is reduced", "scope_expansion"),
        ("All products included", "scope_expansion"),
        ("Enjoy 50% off", "numeric_value"),
        ("Half price summer looks", "number_word"),
        ("Pay only $20", "numeric_value"),
        ("Unbeatable prices", "superlative"),
        ("Huge savings on dresses", "price_language"),
        ("Shop on Saturday", "date_reference"),
        ("Fresh looks this weekend", "date_reference"),
    ],
)
def test_unsupported_claims_are_flagged(text, code):
    assert code in {v.code for v in check_creative_text(text)}


def test_clean_creative_text_passes():
    assert check_creative_text("Breezy summer looks that feel bright and effortless") == []


def test_placeholders_are_exempt_but_must_be_known():
    ok = check_creative_text(
        "{{discount}} off {{product}}", allowed_placeholders={"discount", "product"}
    )
    assert ok == []
    bad = check_creative_text("{{free_gift}} today", allowed_placeholders={"discount"})
    assert {v.code for v in bad} >= {"unknown_placeholder", "date_reference"}


def test_approved_text_weekday_must_fall_in_campaign():
    assert check_approved_text("Shop this Friday", weekdays_allowed={"friday", "saturday"}) == []
    bad = check_approved_text("Shop this Monday", weekdays_allowed={"friday", "saturday"})
    assert [v.code for v in bad] == ["weekday_outside_campaign_dates"]


def test_approved_text_still_blocks_unsupported_claims():
    codes = {v.code for v in check_approved_text("Free delivery, hurry!", weekdays_allowed=set())}
    assert {"free_offer", "false_urgency"} <= codes


def test_known_limitation_paraphrase_is_not_caught():
    """Documented limitation: deny-lists cannot catch every paraphrase."""
    assert check_creative_text("Your second dress is on us") == []
