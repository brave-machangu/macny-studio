"""Shared builders for Phase 3 tests: a real campaign row + an ATLAS-shaped plan (built with
ATLAS's own deterministic scene builder; no LLM output is faked)."""

from app.agents.atlas import build_scenes, fallback_strategy
from app.campaigns.demo import DEMO_BRIEF
from app.campaigns.schemas import CampaignCreate
from app.campaigns.service import _row_from_brief, facts_of
from app.producers.base import RenderContext


def make_ctx(
    *,
    tone: str = "elegant",
    video_format: str = "9:16",
    size: tuple[int, int] = (720, 1280),
    beats: list[str] | None = None,
    hook: str | None = None,
    images=None,
    issues=None,
    logos=None,
    **brief_overrides,
) -> RenderContext:
    brief = {**DEMO_BRIEF, "video_format": video_format, **brief_overrides}
    row = _row_from_brief(CampaignCreate.model_validate(brief))
    facts = facts_of(row)
    strategy = fallback_strategy(row, facts)
    strategy["tone"] = tone
    if beats is not None:
        strategy["middle_beats"] = beats
    if hook is not None:
        strategy["opening_hook"] = hook
    plan = {
        "facts_sha256": facts.sha256(),
        "strategy": strategy,
        "scenes": build_scenes(strategy, facts, row.duration_seconds),
    }
    return RenderContext(
        "test-campaign",
        facts,
        plan,
        tone,
        list(row.brand_colors),
        video_format,
        row.duration_seconds,
        size[0],
        size[1],
        30,
        images or [],
        issues or [],
        logos=logos or [],
    )
