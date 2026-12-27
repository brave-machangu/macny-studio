from datetime import date
from decimal import Decimal

import pytest

from app.core.facts import (
    CampaignFacts,
    UnknownPlaceholder,
    compute_sale_price,
    format_date_range,
    format_discount,
    format_money,
    quantize_money,
    render_placeholders,
    weekdays_in_range,
)


def demo_facts(**kw) -> CampaignFacts:
    base = dict(
        business_name="Macny Fashion",
        product="Summer dresses",
        currency="USD",
        start_date=date(2027, 1, 8),
        end_date=date(2027, 1, 10),
        call_to_action="Shop this Friday",
        location="Harare",
        website="macny.example",
        original_price=Decimal("50"),
        discount_percent=Decimal("30"),
        sale_price=Decimal("35.00"),
    )
    base.update(kw)
    return CampaignFacts(**base)


@pytest.mark.parametrize(
    ("original", "discount", "expected"),
    [
        ("50", "30", "35.00"),
        ("19.99", "15", "16.99"),  # 16.9915 -> 16.99
        ("10.05", "50", "5.03"),  # 5.025 -> 5.03 (ROUND_HALF_UP, not banker's 5.02)
        ("0.10", "33.33", "0.07"),  # 0.066670 -> 0.07
        ("999.99", "12.5", "874.99"),  # 874.991250 -> 874.99
    ],
)
def test_sale_price_uses_decimal_half_up(original, discount, expected):
    assert compute_sale_price(Decimal(original), Decimal(discount)) == Decimal(expected)


def test_no_float_error_accumulates():
    # The float version of this sum is 0.30000000000000004
    assert quantize_money(Decimal("0.1") + Decimal("0.2")) == Decimal("0.30")


@pytest.mark.parametrize(
    ("amount", "currency", "text"),
    [("35", "USD", "$35"), ("34.5", "USD", "$34.50"), ("1250", "ZAR", "R1,250"),
     ("35", "ZWG", "ZWG 35"), ("9.99", "EUR", "€9.99")],
)  # fmt: skip
def test_money_formatting(amount, currency, text):
    assert format_money(Decimal(amount), currency) == text


def test_discount_and_date_formatting():
    assert format_discount(Decimal("30.00")) == "30%"
    assert format_discount(Decimal("12.5")) == "12.5%"
    assert format_date_range(date(2027, 1, 8), date(2027, 1, 10)) == "8–10 January 2027"
    assert format_date_range(date(2027, 1, 8), date(2027, 1, 8)) == "8 January 2027"
    assert format_date_range(date(2027, 1, 30), date(2027, 2, 2)) == "30 January – 2 February 2027"


def test_weekdays_in_range():
    assert weekdays_in_range(date(2027, 1, 8), date(2027, 1, 10)) == {
        "friday",
        "saturday",
        "sunday",
    }


def test_placeholders_render_only_approved_facts():
    facts = demo_facts()
    text = render_placeholders("{{discount}} off {{product}} – now {{sale_price}}", facts)
    assert text == "30% off Summer dresses – now $35"
    with pytest.raises(UnknownPlaceholder):
        render_placeholders("{{free_gift}}", facts)


def test_missing_fact_placeholder_is_an_error_not_blank():
    facts = demo_facts(original_price=None, discount_percent=None, sale_price=None)
    with pytest.raises(UnknownPlaceholder):
        render_placeholders("{{discount}} off", facts)


def test_approved_claims_derive_only_from_facts():
    claims = demo_facts().approved_claims()
    assert claims == [
        "Macny Fashion: Summer dresses",
        "30% off Summer dresses",
        "Now $35 (was $50)",
        "Valid 8–10 January 2027",
        "Shop this Friday",
        "macny.example",
    ]


def test_fact_hash_is_stable_and_sensitive():
    assert demo_facts().sha256() == demo_facts().sha256()
    assert demo_facts().sha256() != demo_facts(discount_percent=Decimal("31")).sha256()
