"""Guards for creative text.

Primary defence is *structural*: model output is constrained to allowlisted enums and every fact
enters copy through placeholders that code fills from the locked brief. This module is the
secondary defence for the few short free-text fields. It is a deny-list and therefore incomplete
(paraphrases, other languages and implications can slip through); see docs/AGENT_PROTOCOL.md §6.
SENTINEL's post-render checks and the human approval gate are the further layers.
"""

import re
from dataclasses import dataclass

from app.core.facts import MONTHS, PLACEHOLDER_RE, WEEKDAYS


@dataclass(frozen=True)
class Violation:
    code: str
    match: str

    def __str__(self) -> str:
        return f"{self.code}: '{self.match}'"


_NUMBER_WORDS = (
    "zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|"
    "fifty|hundred|thousand|half|quarter|double|triple|dozen"
)
_PATTERNS: list[tuple[str, str]] = [
    # Numbers / money / percentages must come from placeholders only.
    ("numeric_value", r"\d"),
    ("number_word", rf"\b({_NUMBER_WORDS})\b"),
    ("currency_or_percent", r"[%$€£¥]|\b(usd|eur|gbp|zar|zwg|percent|per cent|dollars?|cents?)\b"),
    (
        "price_language",
        r"\b(price[sd]?|cost[s]?|cheap(er|est)?|bargain|save|saving[s]?|"
        r"discount(ed|s)?|deal[s]?|sale)\b",
    ),
    # Unsupported claims.
    (
        "free_offer",
        r"\b(free|freebie|gratis|giveaway|complimentary|on the house|no charge|"
        r"at no cost|costs? nothing)\b",
    ),
    (
        "guarantee",
        r"\b(guarantee[sd]?|warrant(y|ies|ied)|money[- ]back|risk[- ]free|"
        r"refund[s]?|promise[sd]?)\b",
    ),
    (
        "superlative",
        r"\b(best|#1|number one|cheapest|lowest|unbeatable|top[- ]rated|"
        r"world'?s|ultimate)\b",
    ),
    (
        "false_urgency",
        r"\b(hurry|last chance|today only|tonight only|ends? soon|"
        r"limited[- ]time|while (stocks?|supplies) last|selling out|sold out|"
        r"only \w+ left|now or never|act now|don'?t miss|final hours?|"
        r"countdown|expires?)\b",
    ),
    (
        "scope_expansion",
        r"\b(everything|storewide|store-wide|sitewide|site-wide|all (items|"
        r"products|stock|ranges?|collections?)|entire|any item|bogo|"
        r"buy one get one|clearance|bundle)\b",
    ),
    (
        "date_reference",
        r"\b(today|tonight|tomorrow|yesterday|weekend|week|month|year|"
        r"(" + "|".join(WEEKDAYS) + r")|"
        r"(" + "|".join(m.lower() for m in MONTHS) + r"))\b",
    ),
]
_COMPILED = [(code, re.compile(rx, re.IGNORECASE)) for code, rx in _PATTERNS]


def check_creative_text(
    text: str, *, allowed_placeholders: set[str] | None = None
) -> list[Violation]:
    """Return violations for model-written text. Placeholders are removed before checking."""
    violations: list[Violation] = []
    for match in PLACEHOLDER_RE.finditer(text):
        key = match.group(1)
        if allowed_placeholders is not None and key not in allowed_placeholders:
            violations.append(Violation("unknown_placeholder", match.group(0)))
    stripped = PLACEHOLDER_RE.sub(" ", text)
    for code, rx in _COMPILED:
        found = rx.search(stripped)
        if found:
            violations.append(Violation(code, found.group(0)))
    return violations


# Approved business text (CTA, additional claims) is written by the business, so dates and
# weekday names are allowed, but only if consistent with the campaign dates.
_APPROVED_TEXT_CODES = {"free_offer", "guarantee", "superlative", "false_urgency",
                        "scope_expansion", "currency_or_percent", "numeric_value"}  # fmt: skip


def check_approved_text(text: str, *, weekdays_allowed: set[str]) -> list[Violation]:
    violations = [v for v in check_creative_text(text) if v.code in _APPROVED_TEXT_CODES]
    for day in WEEKDAYS:
        if re.search(rf"\b{day}\b", text, re.IGNORECASE) and day not in weekdays_allowed:
            violations.append(Violation("weekday_outside_campaign_dates", day))
    return violations
