"""Pure verification logic: turn OCR readings into fact findings and a verdict.

No I/O here, so every rule is unit-testable. Inputs are per-frame OCR results; outputs are
plain dicts stored as evidence.

Commercial claims checked:
- **Required facts**: every placeholder the *approved plan* puts on screen. Numbers (discount,
  prices) are compared as exact tokens ("$35" ≠ "$350"); text facts by normalised phrase.
- **Contradictions**: any percentage, money amount, year or day range that is not an approved
  value. A contradiction is *confirmed* only if read with high confidence in several frames;
  weaker sightings are "possible" and lead to human review, never to a penalty.
"""

import re
from dataclasses import dataclass, field

from app.core.facts import CampaignFacts
from app.render.ocr import OCRResult, find_phrase

CRITICAL = ("discount", "sale_price", "dates", "business")
NUMERIC = ("discount", "sale_price", "original_price")

_PERCENT = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,2})?)\s?%")
_YEAR = re.compile(r"(?<!\d)(20\d{2})(?!\d)")
_DAYS = re.compile(r"(?<![\d$€£])(\d{1,2})\s?[-–—]\s?(\d{1,2})(?![\d%])")


@dataclass(frozen=True)
class Thresholds:
    pass_confidence: float = 70.0
    contradiction_confidence: float = 85.0
    contradiction_min_frames: int = 2
    legible_confidence: float = 80.0


@dataclass
class FrameReading:
    """All OCR results for one sampled frame."""

    timestamp: float
    kind: str  # scene | coverage
    scene_index: int | None
    results: list[OCRResult] = field(default_factory=list)


def _money_regex(sample: str) -> re.Pattern:
    prefix = re.match(r"^[^\d]*", sample).group(0).strip()
    return re.compile(re.escape(prefix) + r"\s?(\d{1,3}(?:,\d{3})*(?:\.\d{2})?)(?!\d)")


def _spans(result: OCRResult) -> tuple[str, list[tuple[int, int, float]]]:
    text, spans = "", []
    for w in result.words:
        start = len(text)
        text += w.text + " "
        spans.append((start, start + len(w.text), w.conf))
    return text, spans


def _conf(spans, start: int, end: int) -> float:
    confs = [c for s, e, c in spans if s < end and e > start]
    return min(confs) if confs else 0.0


def tokens(
    result: OCRResult, money_re: re.Pattern, money_prefix: str
) -> list[tuple[str, str, float]]:
    """(kind, normalised value, confidence) for every numeric claim in one OCR result."""
    text, spans = _spans(result)
    out = []
    for m in _PERCENT.finditer(text):
        out.append(("percent", f"{m.group(1)}%", _conf(spans, m.start(), m.end())))
    for m in money_re.finditer(text):
        out.append(("money", f"{money_prefix}{m.group(1)}", _conf(spans, m.start(), m.end())))
    for m in _YEAR.finditer(text):
        out.append(("year", m.group(1), _conf(spans, m.start(), m.end())))
    for m in _DAYS.finditer(text):
        value = f"{int(m.group(1))}-{int(m.group(2))}"
        out.append(("days", value, _conf(spans, m.start(), m.end())))
    return out


def expected_tokens(facts: CampaignFacts) -> dict[str, set[str]]:
    p = facts.placeholders()
    allowed: dict[str, set[str]] = {"percent": set(), "money": set(), "year": set(), "days": set()}
    if "discount" in p:
        allowed["percent"].add(p["discount"])
    for key in ("sale_price", "original_price"):
        if key in p:
            allowed["money"].add(p[key].replace(" ", ""))
    allowed["year"] |= {str(facts.start_date.year), str(facts.end_date.year)}
    if (facts.start_date.year, facts.start_date.month) == (
        facts.end_date.year,
        facts.end_date.month,
    ):
        allowed["days"].add(f"{facts.start_date.day}-{facts.end_date.day}")
    # Numbers that are part of approved names/texts (e.g. "Collection 2027") are allowed too.
    for key in ("business", "product", "cta", "location", "website"):
        if key in p:
            for y in _YEAR.findall(p[key]):
                allowed["year"].add(y)
            for m in _PERCENT.finditer(p[key]):
                allowed["percent"].add(f"{m.group(1)}%")
    return allowed


def _digits(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit() or ch in ".,-")


def partial_of(value: str, allowed: set[str]) -> str | None:
    """The approved value this token is a fragment of, if any."""
    v = _digits(value)
    for a in sorted(allowed):
        d = _digits(a)
        if v and v != d and (d.endswith(v) or d.startswith(v)):
            return a
    return None


def required_facts(plan: dict) -> dict[str, list[int]]:
    """Placeholder -> scene indexes that must show it, taken from the approved plan."""
    need: dict[str, list[int]] = {}
    for sc in plan["scenes"]:
        for ph in re.findall(r"\{\{\s*([a-z_]+)\s*\}\}", sc["text_template"]):
            need.setdefault(ph, []).append(sc["index"])
    return need


def evaluate(facts: CampaignFacts, plan: dict, frames: list[FrameReading], th: Thresholds) -> dict:
    p = facts.placeholders()
    money_sample = p.get("sale_price") or p.get("original_price") or "$0"
    money_re = _money_regex(money_sample)
    money_prefix = re.match(r"^[^\d]*", money_sample).group(0).replace(" ", "")
    allowed = expected_tokens(facts)

    # 1. Every numeric claim seen, per frame (best confidence per frame).
    seen: dict[tuple[str, str], dict[float, float]] = {}
    for fr in frames:
        for res in fr.results:
            for kind, value, conf in tokens(res, money_re, money_prefix):
                per_frame = seen.setdefault((kind, value), {})
                per_frame[fr.timestamp] = max(per_frame.get(fr.timestamp, 0.0), conf)

    # 2. Required facts from the approved plan.
    required = required_facts(plan)
    fact_results = {}
    for key, scenes in sorted(required.items()):
        expected = p.get(key)
        if expected is None:
            continue
        if key in NUMERIC:
            kind = "percent" if key == "discount" else "money"
            sightings = seen.get((kind, expected.replace(" ", "")), {})
            conf = max(sightings.values()) if sightings else None
            frames_found = sorted(sightings)
        else:
            best, frames_found = None, []
            for fr in frames:
                found, c, _ = find_phrase(fr.results, expected)
                if found:
                    frames_found.append(fr.timestamp)
                    best = c if best is None else max(best, c)
            conf = best
        if conf is None:
            status = "missing"
        elif conf >= th.pass_confidence:
            status = "confirmed"
        else:
            status = "low_confidence"
        legible = any(
            _scene_legible(fr, th)
            for fr in frames
            if fr.kind == "scene" and fr.scene_index in scenes
        )
        fact_results[key] = {
            "expected": expected,
            "status": status,
            "confidence": round(conf, 1) if conf is not None else None,
            "frames": frames_found[:10],
            "scenes": scenes,
            "critical": key in CRITICAL,
            "scene_legible": legible,
        }

    # 3. Contradictory numeric claims. A token whose digits are a strict prefix/suffix of an
    # approved value ("0%" inside a large "30%": OCR dropped a glyph) is a partial read, not an
    # independent claim; it is kept as evidence but can never confirm a contradiction.
    contradictions, partial_reads = [], []
    for (kind, value), per_frame in sorted(seen.items()):
        if value in allowed[kind]:
            continue
        parent = partial_of(value, allowed[kind])
        if parent is not None:
            partial_reads.append(
                {
                    "kind": kind,
                    "value": value,
                    "partial_of": parent,
                    "frames": sorted(per_frame)[:10],
                    "max_confidence": round(max(per_frame.values()), 1),
                }
            )
            continue
        strong = [t for t, c in per_frame.items() if c >= th.contradiction_confidence]
        confirmed = len(strong) >= th.contradiction_min_frames
        contradictions.append(
            {
                "kind": kind,
                "value": value,
                "confirmed": confirmed,
                "max_confidence": round(max(per_frame.values()), 1),
                "frames": sorted(per_frame)[:10],
                "strong_frames": len(strong),
                "expected": sorted(allowed[kind]),
            }
        )

    confs = [f["confidence"] for f in fact_results.values() if f["confidence"] is not None]
    return {
        "required": fact_results,
        "contradictions": contradictions,
        "partial_reads": partial_reads,
        "extracted": {
            f"{k}:{v}": {"frames": len(pf), "max_confidence": round(max(pf.values()), 1)}
            for (k, v), pf in sorted(seen.items())
        },
        "ocr_min_confidence": round(min(confs), 1) if confs else None,
    }


def _scene_legible(fr: FrameReading, th: Thresholds) -> bool:
    return any(
        w.conf >= th.legible_confidence and len(w.text) >= 3 for r in fr.results for w in r.words
    )


def _bad(checks: list[dict]) -> list[str]:
    return [
        f"{c['check']}: expected {c['expected']}, got {c['actual']}" for c in checks if not c["ok"]
    ]


def _has_partial(facts_eval: dict, expected: str) -> bool:
    exp = expected.replace(" ", "")
    return any(r["partial_of"] == exp for r in facts_eval.get("partial_reads", []))


@dataclass(frozen=True)
class Decision:
    verdict: str  # pass | fail | needs_review
    category: str
    reasons: list[str]


def decide(
    *,
    integrity: list[dict],
    identity: list[dict],
    technical: list[dict],
    facts_eval: dict | None,
    dependency_error: str | None,
) -> Decision:
    """Ordered rules: provable problems first (FAIL), then uncertainty (NEEDS_REVIEW)."""
    if _bad(integrity):
        return Decision("fail", "integrity", _bad(integrity))
    if _bad(identity):
        return Decision("fail", "policy_violation", _bad(identity))
    if dependency_error:
        return Decision("needs_review", "infrastructure", [dependency_error])
    if _bad(technical):
        return Decision("fail", "poor_quality", _bad(technical))
    if facts_eval is None:
        return Decision("needs_review", "infrastructure", ["facts were not evaluated"])
    wrong = [
        f"shows {c['value']} ({c['kind']}) but approved is {', '.join(c['expected']) or 'none'}"
        for c in facts_eval["contradictions"]
        if c["confirmed"]
    ]
    missing_critical = [
        f"required {k} '{f['expected']}' not visible in legible scene(s) {f['scenes']}"
        for k, f in facts_eval["required"].items()
        if f["status"] == "missing"
        and f["critical"]
        and f["scene_legible"]
        and not _has_partial(facts_eval, f["expected"])
    ]
    if wrong or missing_critical:
        return Decision("fail", "incorrect_facts", wrong + missing_critical)
    uncertain = [
        f"{k} '{f['expected']}': {f['status']}"
        + (f" (confidence {f['confidence']})" if f["confidence"] is not None else "")
        for k, f in facts_eval["required"].items()
        if f["status"] != "confirmed"
    ] + [
        f"possible {c['kind']} {c['value']} (max confidence {c['max_confidence']}, "
        f"{c['strong_frames']} strong frame(s))"
        for c in facts_eval["contradictions"]
        if not c["confirmed"]
    ]
    if uncertain:
        return Decision("needs_review", "uncertain", uncertain)
    return Decision("pass", "verified", ["all mandatory checks passed"])
