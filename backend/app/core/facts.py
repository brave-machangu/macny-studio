"""Authoritative campaign facts: money arithmetic, canonical formatting and placeholders.

Rounding rules (explicit, tested):
- All money uses ``Decimal``; never float.
- Amounts are quantized to 0.01 with ROUND_HALF_UP.
- sale_price = quantize(original_price * (100 - discount_percent) / 100).
- A sale price supplied by the business must equal that computed value exactly.
- Display: whole amounts drop the decimals ("$35"), others keep two ("$34.99").
- Discounts display without trailing zeros ("30%", "12.5%").
"""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.core.canonical import canonical_json, sha256_hex

CENT = Decimal("0.01")
HUNDRED = Decimal("100")

CURRENCIES: dict[str, tuple[str, str]] = {
    # code: (prefix, suffix)
    "USD": ("$", ""),
    "EUR": ("€", ""),
    "GBP": ("£", ""),
    "ZAR": ("R", ""),
    "ZWG": ("ZWG ", ""),
}
VIDEO_FORMATS = ("9:16", "16:9")
DURATIONS = (15, 20, 30)
CREATIVE_STYLES = ("lifestyle", "product_showcase", "bold_typography")
OBJECTIVES = ("product_promotion", "brand_awareness", "seasonal_sale", "event_promotion")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip


def quantize_money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def compute_sale_price(original: Decimal, discount_percent: Decimal) -> Decimal:
    return quantize_money(original * (HUNDRED - discount_percent) / HUNDRED)


def format_money(amount: Decimal, currency: str) -> str:
    prefix, suffix = CURRENCIES[currency]
    q = quantize_money(amount)
    body = f"{q:,.0f}" if q == q.to_integral_value() else f"{q:,.2f}"
    return f"{prefix}{body}{suffix}"


def format_discount(percent: Decimal) -> str:
    text = format(percent.normalize(), "f")
    return f"{text}%"


def format_date(d: date) -> str:
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def format_date_range(start: date, end: date) -> str:
    if start == end:
        return format_date(start)
    if (start.year, start.month) == (end.year, end.month):
        return f"{start.day}–{end.day} {MONTHS[end.month - 1]} {end.year}"
    if start.year == end.year:
        return f"{start.day} {MONTHS[start.month - 1]} – {format_date(end)}"
    return f"{format_date(start)} – {format_date(end)}"


def canonical_name(value: str) -> str:
    """Business/product names: trimmed, internal whitespace collapsed, casing preserved."""
    return re.sub(r"\s+", " ", value).strip()


def weekdays_in_range(start: date, end: date) -> set[str]:
    days = min((end - start).days, 6) + 1
    return {WEEKDAYS[(start.weekday() + i) % 7] for i in range(days)}


@dataclass(frozen=True)
class CampaignFacts:
    """The approved facts. Everything an ad may state about price, offer and timing."""

    business_name: str
    product: str
    currency: str
    start_date: date
    end_date: date
    call_to_action: str
    location: str | None = None
    website: str | None = None
    original_price: Decimal | None = None
    discount_percent: Decimal | None = None
    sale_price: Decimal | None = None
    additional_claims: tuple[str, ...] = field(default_factory=tuple)

    def to_canonical_dict(self) -> dict:
        def dec(v: Decimal | None) -> str | None:
            return None if v is None else str(v)

        return {
            "business_name": self.business_name,
            "product": self.product,
            "location": self.location,
            "website": self.website,
            "currency": self.currency,
            "original_price": dec(self.original_price),
            "discount_percent": dec(self.discount_percent),
            "sale_price": dec(self.sale_price),
            "start_date": self.start_date.isoformat(),
            "end_date": self.end_date.isoformat(),
            "call_to_action": self.call_to_action,
            "additional_claims": list(self.additional_claims),
        }

    def sha256(self) -> str:
        return sha256_hex(canonical_json(self.to_canonical_dict()))

    def placeholders(self) -> dict[str, str]:
        """Approved placeholder values. Creative text may only reference facts through these."""
        values = {
            "business": self.business_name,
            "product": self.product,
            "dates": format_date_range(self.start_date, self.end_date),
            "cta": self.call_to_action,
        }
        if self.location:
            values["location"] = self.location
        if self.website:
            values["website"] = self.website
        if self.original_price is not None:
            values["original_price"] = format_money(self.original_price, self.currency)
        if self.discount_percent is not None:
            values["discount"] = format_discount(self.discount_percent)
        if self.sale_price is not None:
            values["sale_price"] = format_money(self.sale_price, self.currency)
        return values

    def approved_claims(self) -> list[str]:
        """Canonical statements the business has approved, derived only from the facts."""
        p = self.placeholders()
        claims = [f"{p['business']}: {p['product']}"]
        if "discount" in p:
            claims.append(f"{p['discount']} off {p['product']}")
        if "sale_price" in p and "original_price" in p:
            claims.append(f"Now {p['sale_price']} (was {p['original_price']})")
        elif "original_price" in p:
            claims.append(f"{p['product']} from {p['original_price']}")
        claims.append(f"Valid {p['dates']}")
        claims.append(p["cta"])
        if "website" in p:
            claims.append(p["website"])
        claims.extend(self.additional_claims)
        return claims


PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")


class UnknownPlaceholder(ValueError):
    pass


def render_placeholders(template: str, facts: CampaignFacts) -> str:
    """Substitute approved facts. Unknown or unavailable placeholders are an error, never blank."""
    values = facts.placeholders()

    def sub(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            raise UnknownPlaceholder(key)
        return values[key]

    return PLACEHOLDER_RE.sub(sub, template)


def placeholders_used(template: str) -> set[str]:
    return set(PLACEHOLDER_RE.findall(template))
