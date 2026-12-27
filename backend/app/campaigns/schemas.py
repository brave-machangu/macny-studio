"""Campaign request/response schemas with strict validation of business facts."""

import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.claims import check_approved_text
from app.core.facts import (
    canonical_name,
    compute_sale_price,
    weekdays_in_range,
)

Money = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]
Percent = Annotated[Decimal, Field(gt=0, lt=100, max_digits=5, decimal_places=2)]
HexColor = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]
Objective = Literal["product_promotion", "brand_awareness", "seasonal_sale", "event_promotion"]
Currency = Literal["USD", "EUR", "GBP", "ZAR", "ZWG"]
VideoFormat = Literal["9:16", "16:9"]
CreativeStyle = Literal["lifestyle", "product_showcase", "bold_typography"]
_SYNTHETIC_DOMAIN = re.compile(r"^(?:[a-z0-9-]+\.)+(example|test|invalid)$")
MAX_CAMPAIGN_DAYS = 90


class CampaignCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    business_name: str = Field(min_length=2, max_length=60)
    location: str | None = Field(None, min_length=2, max_length=60)
    product: str = Field(min_length=2, max_length=60)
    objective: Objective
    target_audience: str = Field(min_length=3, max_length=160)
    brand_colors: list[HexColor] = Field(min_length=1, max_length=4)
    currency: Currency = "USD"
    original_price: Money | None = None
    discount_percent: Percent | None = None
    sale_price: Money | None = None
    start_date: date
    end_date: date
    call_to_action: str = Field(min_length=3, max_length=60)
    website: str | None = Field(None, max_length=80)
    additional_claims: list[Annotated[str, Field(min_length=3, max_length=80)]] = Field(
        default_factory=list, max_length=3
    )
    duration_seconds: Literal[15, 20, 30] = 15
    video_format: VideoFormat = "9:16"
    creative_style: CreativeStyle = "lifestyle"

    @field_validator("business_name", "product", "location")
    @classmethod
    def _canonical(cls, v: str | None) -> str | None:
        return canonical_name(v) if v is not None else v

    @field_validator("brand_colors")
    @classmethod
    def _upper(cls, v: list[str]) -> list[str]:
        return [c.upper() for c in v]

    @field_validator("website")
    @classmethod
    def _synthetic_website(cls, v: str | None) -> str | None:
        if v is None:
            return v
        host = v.lower().removeprefix("https://").removeprefix("http://").rstrip("/")
        if not _SYNTHETIC_DOMAIN.match(host):
            raise ValueError("website must be a synthetic domain ending in .example/.test/.invalid")
        return host

    @model_validator(mode="after")
    def _consistency(self) -> "CampaignCreate":
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if (self.end_date - self.start_date).days > MAX_CAMPAIGN_DAYS:
            raise ValueError(f"campaign may last at most {MAX_CAMPAIGN_DAYS} days")
        self._check_pricing()
        allowed_days = weekdays_in_range(self.start_date, self.end_date)
        for label, text in [("call_to_action", self.call_to_action)] + [
            (f"additional_claims[{i}]", c) for i, c in enumerate(self.additional_claims)
        ]:
            problems = check_approved_text(text, weekdays_allowed=allowed_days)
            if problems:
                raise ValueError(f"{label} contains unsupported claims: {problems[0]}")
        return self

    def _check_pricing(self) -> None:
        o, d, s = self.original_price, self.discount_percent, self.sale_price
        if s is not None and d is None:
            raise ValueError("sale_price requires discount_percent (and original_price)")
        if d is not None and o is None and s is not None:
            raise ValueError("sale_price requires original_price")
        if d is not None and o is not None:
            expected = compute_sale_price(o, d)
            if expected <= 0:
                raise ValueError("discount produces a non-positive sale price")
            if s is None:
                self.sale_price = expected
            elif s != expected:
                raise ValueError(
                    f"sale_price {s} is inconsistent with original_price {o} and "
                    f"discount_percent {d}% (expected {expected}, ROUND_HALF_UP to 0.01)"
                )


class CampaignFactsOut(BaseModel):
    canonical: dict
    formatted: dict[str, str]
    approved_claims: list[str]
    sha256: str
    integrity_ok: bool


class CampaignOut(BaseModel):
    id: str
    version: int
    parent_campaign_id: str | None
    status: str
    locked: bool
    objective: str
    target_audience: str
    brand_colors: list[str]
    duration_seconds: int
    video_format: str
    creative_style: str
    created_at: str
    facts: CampaignFactsOut


class CampaignEditRequest(BaseModel):
    """Any attempted change. Locked campaigns refuse it; use POST /versions instead."""

    model_config = ConfigDict(extra="allow")


class CampaignVersionCreate(BaseModel):
    """Fields to change in a new version; unspecified fields are copied from the parent."""

    model_config = ConfigDict(extra="forbid")
    changes: dict = Field(min_length=1)
