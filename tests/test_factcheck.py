"""Unit tests for SENTINEL's deterministic fact logic and sampling.

The OCR readings here are CONSTRUCTED INPUTS to pure functions (labelled test data). Real
Tesseract behaviour on real rendered videos is covered in tests/test_verification_e2e.py.
"""

from app.render.ocr import OCRResult, Word
from app.verification.factcheck import (
    FrameReading,
    Thresholds,
    decide,
    evaluate,
    partial_of,
    required_facts,
)
from app.verification.policy import VerificationPolicy
from app.verification.sampling import plan_samples, scene_bounds
from tests.render_helpers import make_ctx

TH = Thresholds()
OK = [{"check": "x", "expected": 1, "actual": 1, "ok": True}]


def reading(t: float, text: str, conf: float = 95.0, scene: int | None = 0) -> FrameReading:
    words = [Word(w, conf, 0, 0, 10, 10) for w in text.split()]
    return FrameReading(t, "scene" if scene is not None else "coverage", scene,
                        [OCRResult(words, "test")])  # fmt: skip


def full_frames(ctx, discount="30%", sale="$35", conf=95.0, extra: str = "") -> list:
    """One reading per planned scene showing that scene's approved text (with overrides)."""
    p = ctx.facts.placeholders()
    out = []
    for sc in ctx.plan["scenes"]:
        text = sc["text_template"]
        for k, v in p.items():
            text = text.replace("{{" + k + "}}", v)
        text = text.replace("30%", discount).replace("$35", sale) + " " + extra
        for t in (sc["index"] * 2.5 + 2.0, sc["index"] * 2.5 + 1.5):
            out.append(reading(t, text, conf, sc["index"]))
    return out


def verdict(ctx, frames, th=TH):
    ev = evaluate(ctx.facts, ctx.plan, frames, th)
    return decide(integrity=OK, identity=OK, technical=OK, facts_eval=ev,
                  dependency_error=None), ev  # fmt: skip


def test_required_facts_come_from_the_approved_plan():
    ctx = make_ctx()
    need = required_facts(ctx.plan)
    assert {"discount", "sale_price", "dates", "business", "cta"} <= set(need)


def test_correct_facts_pass():
    ctx = make_ctx()
    d, ev = verdict(ctx, full_frames(ctx))
    assert d.verdict == "pass", d.reasons
    assert ev["required"]["discount"]["status"] == "confirmed"
    assert ev["contradictions"] == []


def test_wrong_discount_fails():
    ctx = make_ctx()
    d, ev = verdict(ctx, full_frames(ctx, discount="70%"))
    assert d.verdict == "fail" and d.category == "incorrect_facts"
    assert any("70%" in r for r in d.reasons)


def test_wrong_price_is_compared_as_exact_token():
    ctx = make_ctx()
    d, _ = verdict(ctx, full_frames(ctx, sale="$350"))
    assert d.verdict == "fail" and any("$350" in r for r in d.reasons)


def test_conflicting_discount_fails_even_when_correct_one_is_shown():
    ctx = make_ctx()
    d, ev = verdict(ctx, full_frames(ctx, extra="70% OFF"))
    assert ev["required"]["discount"]["status"] == "confirmed"
    assert d.verdict == "fail" and any("70%" in r for r in d.reasons)


def test_single_weak_contradiction_needs_review_not_fail():
    ctx = make_ctx()
    frames = full_frames(ctx) + [reading(14.9, "70% OFF", 60.0, None)]
    d, _ = verdict(ctx, frames)
    assert d.verdict == "needs_review"


def test_partial_read_of_large_digit_is_not_a_contradiction():
    """Regression from a real run: Tesseract read a 220 px '30%' as '0%' (conf 93) in 3 frames."""
    ctx = make_ctx()
    frames = full_frames(ctx) + [reading(t, "0% OFF Summer dresses", 93.0, 2)
                                 for t in (6.6, 7.0, 7.5)]  # fmt: skip
    d, ev = verdict(ctx, frames)
    assert d.verdict == "pass", d.reasons
    assert ev["partial_reads"][0]["partial_of"] == "30%"
    assert partial_of("$5", {"$35", "$50"}) == "$35"
    assert partial_of("70%", {"30%"}) is None


def test_missing_critical_fact_in_legible_scene_fails():
    ctx = make_ctx()
    frames = [f for f in full_frames(ctx)]
    for f in frames:
        f.results = [OCRResult([w for w in r.words if "$35" not in w.text], r.variant)
                     for r in f.results]  # fmt: skip
    d, ev = verdict(ctx, frames)
    assert ev["required"]["sale_price"]["status"] == "missing"
    assert d.verdict == "fail" and any("sale_price" in r for r in d.reasons)


def test_low_confidence_needs_review_and_illegible_missing_is_not_fail():
    ctx = make_ctx()
    d, ev = verdict(ctx, full_frames(ctx, conf=55.0))
    assert ev["required"]["discount"]["status"] == "low_confidence"
    assert d.verdict == "needs_review"
    blank = [reading(f.timestamp, "", 0.0, f.scene_index) for f in full_frames(ctx)]
    d2, _ = verdict(ctx, blank)
    assert d2.verdict == "needs_review"  # unreadable is uncertainty, not proof


def test_verdict_order_integrity_first_then_identity_then_dependencies():
    bad = [{"check": "sha", "expected": "a", "actual": "b", "ok": False}]
    assert decide(integrity=bad, identity=bad, technical=OK, facts_eval=None,
                  dependency_error="x").category == "integrity"  # fmt: skip
    assert decide(integrity=OK, identity=bad, technical=OK, facts_eval=None,
                  dependency_error=None).category == "policy_violation"  # fmt: skip
    d = decide(integrity=OK, identity=OK, technical=OK, facts_eval=None,
               dependency_error="tesseract missing")  # fmt: skip
    assert (d.verdict, d.category) == ("needs_review", "infrastructure")
    assert decide(integrity=OK, identity=OK, technical=bad, facts_eval=None,
                  dependency_error=None).category == "poor_quality"  # fmt: skip


def test_sampling_is_independent_reproducible_and_covers_every_scene():
    ctx = make_ctx()
    a = plan_samples(ctx.plan, 15.0, 30, per_scene=2, coverage_interval=1.0)
    b = plan_samples(ctx.plan, 15.0, 30, per_scene=2, coverage_interval=1.0)
    assert a == b
    bounds = scene_bounds(ctx.plan)
    for index, start, end in bounds:
        stable = [s for s in a if s.scene_index == index and s.full]
        assert len(stable) == 1 and start < stable[0].timestamp < end
    assert all(0 <= s.timestamp < 15.0 for s in a)
    assert any(s.kind == "coverage" for s in a)
    dense = plan_samples(ctx.plan, 15.0, 30, per_scene=3, coverage_interval=0.5)
    assert len(dense) > len(a)
    # A shorter actual video never yields timestamps past its end.
    short = plan_samples(ctx.plan, 12.0, 30)
    assert max(s.timestamp for s in short) < 12.0


def test_policy_hash_changes_with_thresholds():
    from app.config import Settings

    s = Settings()
    h1 = VerificationPolicy.from_settings(s).hash
    s.verify_pass_confidence = 99.0
    assert VerificationPolicy.from_settings(s).hash != h1
