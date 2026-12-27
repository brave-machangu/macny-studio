"""ATLAS: campaign strategist.

Creative choices (angle, audience insight, tone, hook, beat order) may come from the local LLM,
constrained by a per-campaign JSON schema of allowlisted enums plus two short free-text fields
that pass the claims guard. Everything else is deterministic code: facts, scene timing,
required capabilities, discovery, selection and authorisation.

This module must not name any partner agent: partners are found only via ``discover()``.
"""

import asyncio
import copy
from dataclasses import replace
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, create_model
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.campaigns.service import CampaignError, facts_of, transition_if
from app.core import eventlog, policy
from app.core.claims import check_creative_text
from app.core.discovery import DiscoveryRequest, DiscoveryResult, Weights, discover
from app.core.facts import CampaignFacts, render_placeholders
from app.core.storyline import (
    BEATS,
    CTA_TEMPLATE,
    CTA_WITH_SITE_TEMPLATE,
    HOOKS,
    MAX_MIDDLE,
    MIN_MIDDLE,
    TONES,
    allocate_durations,
    available_beats,
    available_hooks,
    required_beats,
    validate_structure,
)
from app.core.timing import Stopwatch
from app.llm.audit import record_llm_call
from app.llm.client import OllamaClient
from app.models import Agent, Campaign, CampaignPlan

SYSTEM_PROMPT = (
    "You are ATLAS, a marketing strategist for small businesses. Reply with JSON only. "
    "Write short creative text without any numbers, prices, percentages, dates, days, "
    "or promises such as free, guarantee, best, hurry or limited time. "
    "Facts are inserted later by the system."
)


def strategy_model(hooks: list[str], beats: list[str]) -> type[BaseModel]:
    """Build the per-campaign output schema: enums restricted to options valid for this brief."""
    hook_t = Literal[tuple(hooks)]  # type: ignore[valid-type]
    beat_t = Literal[tuple(beats)]  # type: ignore[valid-type]
    tone_t = Literal[TONES]  # type: ignore[valid-type]
    return create_model(
        "AtlasStrategy",
        __config__=ConfigDict(extra="forbid"),
        creative_angle=(str, Field(min_length=10, max_length=120)),
        audience_insight=(str, Field(min_length=10, max_length=160)),
        tone=(tone_t, ...),
        opening_hook=(hook_t, ...),
        middle_beats=(list[beat_t], Field(min_length=MIN_MIDDLE, max_length=MAX_MIDDLE)),
    )


def build_prompt(campaign: Campaign, facts: CampaignFacts) -> str:
    req = required_beats(facts)
    return (
        f"Business: {facts.business_name}"
        + (f" in {facts.location}" if facts.location else "")
        + f". Product: {facts.product}. Objective: {campaign.objective.replace('_', ' ')}. "
        f"Audience: {campaign.target_audience}. "
        f"Style: {campaign.creative_style.replace('_', ' ')}.\n"
        "Choose: creative_angle (one complete sentence, at most 12 words), audience_insight "
        "(one complete sentence, at most 15 words), tone, "
        f"opening_hook, and middle_beats in the order you prefer ({MIN_MIDDLE}-{MAX_MIDDLE} "
        f"items, no repeats). middle_beats MUST include: {', '.join(req)}."
    )


def strategy_validator(facts: CampaignFacts):
    def validate(value: BaseModel) -> list[str]:
        problems = validate_structure(list(value.middle_beats), facts)
        for name in ("creative_angle", "audience_insight"):
            problems += [f"{name} {v}" for v in check_creative_text(getattr(value, name))]
        return problems

    return validate


def fallback_strategy(campaign: Campaign, facts: CampaignFacts) -> dict:
    """Deterministic, clearly labelled template used only when inference fails."""
    hooks = available_hooks(facts)
    hook = "offer_first" if "offer_first" in hooks else hooks[0]
    middle = required_beats(facts)
    for extra in ("brand",):
        if len(middle) < MIN_MIDDLE and extra in available_beats(facts):
            middle.append(extra)
    return {
        "creative_angle": "Template strategy: a clear product spotlight followed by the offer.",
        "audience_insight": f"Written for: {campaign.target_audience}"[:160],
        "tone": "confident",
        "opening_hook": hook,
        "middle_beats": middle[:MAX_MIDDLE],
    }


def build_scenes(strategy: dict, facts: CampaignFacts, duration: int) -> list[dict]:
    cta = CTA_WITH_SITE_TEMPLATE if facts.website else CTA_TEMPLATE
    beats = [("hook", HOOKS[strategy["opening_hook"]])]
    beats += [(b, BEATS[b]) for b in strategy["middle_beats"]]
    beats.append(("cta", cta))
    durations = allocate_durations(duration, len(beats))
    return [
        {
            "index": i,
            "beat": beat,
            "text_template": template,
            "preview_text": render_placeholders(template, facts),
            "duration_seconds": str(d),
        }
        for i, ((beat, template), d) in enumerate(zip(beats, durations, strict=True))
    ]


class Atlas:
    def __init__(
        self,
        session: Session,
        agent: Agent,
        llm: OllamaClient | None,
        weights: Weights,
        min_reputation: float,
        success_prior: float = 2.0,
    ) -> None:
        self.session = session
        self.agent = agent
        self.llm = llm
        self.weights = weights
        self.min_reputation = min_reputation
        self.success_prior = success_prior

    def _discover(
        self, campaign: Campaign, req: DiscoveryRequest, purpose: str = "plan"
    ) -> DiscoveryResult:
        return discover(
            self.session,
            replace(req, success_prior=self.success_prior),
            weights=self.weights,
            requested_by=self.agent.handle,
            purpose=purpose,
            campaign_id=campaign.id,
        )

    async def plan(
        self, campaign: Campaign, cancel: asyncio.Event | None = None, scenario: str | None = None
    ) -> CampaignPlan:
        policy.require(self.agent, "brief:read")
        policy.require(self.agent, "agents:discover")
        if campaign.status not in ("submitted", "planned", "planning_failed"):
            raise CampaignError("illegal_transition", f"Cannot plan a {campaign.status} campaign")
        if not transition_if(
            self.session, campaign.id, campaign.status, "planning", self.agent.handle
        ):
            raise CampaignError("illegal_transition", "Campaign changed state; not planning")
        self.session.commit()
        self.session.refresh(campaign)

        facts = facts_of(campaign)
        if facts.sha256() != campaign.facts_sha256:
            raise CampaignError("facts_integrity", "Campaign facts failed integrity check", 500)
        watch = Stopwatch()

        # 1. Creative strategy (LLM, constrained) — or labelled fallback.
        model_cls = strategy_model(available_hooks(facts), available_beats(facts))
        result = await self.llm.generate(
            model_cls,
            system=SYSTEM_PROMPT,
            user=build_prompt(campaign, facts),
            validator=strategy_validator(facts),
            cancel=cancel,
        )
        watch.lap("llm_strategy")
        fallback = not result.ok
        strategy = (
            fallback_strategy(campaign, facts) if fallback else result.value.model_dump(mode="json")
        )
        llm_row = record_llm_call(
            self.session,
            result,
            agent=self.agent,
            purpose="campaign_strategy",
            campaign_id=campaign.id,
            fallback_used=fallback,
        )
        if result.outcome == "cancelled" or (cancel is not None and cancel.is_set()):
            # Compare-and-set: an operator's 'cancelled' is never overwritten.
            transition_if(
                self.session, campaign.id, "planning", "planning_failed", self.agent.handle
            )
            self.session.commit()
            raise CampaignError("cancelled", "Planning cancelled by operator")
        fallback_reason = f"{result.outcome}: {result.errors[-1]}" if fallback else None

        # 2. Deterministic plan structure.
        scenes = build_scenes(strategy, facts, campaign.duration_seconds)

        # 3. Discovery: producer first, then an independent verifier.
        producer_req = DiscoveryRequest(
            role="producer",
            creative_style=campaign.creative_style,
            video_format=campaign.video_format,
            min_reputation=self.min_reputation,
            # Controlled incorrect-work scenario: only synthetic test agents may produce.
            test_agents_only=scenario == "bad_work",
            # Supervised re-evaluation: only agents a human placed on probation.
            probation_only=scenario == "probation",
        )
        watch.lap("scenes_and_audit")
        if not transition_if(
            self.session, campaign.id, "planning", "discovering", self.agent.handle
        ):
            self.session.commit()  # keep the LLM call record as evidence
            raise CampaignError("cancelled", "Campaign left 'planning' (cancelled)")
        self.session.commit()
        producer_run = self._discover(campaign, producer_req)
        watch.lap("discovery_producer")
        producer = producer_run.selected
        verifier_run = None
        verifier = None
        if producer is not None:
            verifier_req = DiscoveryRequest(
                role="verifier",
                min_reputation=self.min_reputation,
                exclude_agent_ids=(producer.agent_id,),
                conflict_owner_ids=(producer.owner_id, self.agent.owner_id),
            )
            verifier_run = self._discover(campaign, verifier_req)
            verifier = verifier_run.selected
            watch.lap("discovery_verifier")

        explanation = self._explain(strategy, fallback, producer_run, verifier_run)
        if scenario:
            explanation = (
                f"CONTROLLED SCENARIO '{scenario}': only "
                + ("synthetic test agents" if scenario == "bad_work" else "agents on probation")
                + " were eligible as producer. "
                + explanation
            )
        plan_doc = {
            "campaign_id": campaign.id,
            "facts_sha256": campaign.facts_sha256,
            "strategy": {
                **strategy,
                "creative_style": campaign.creative_style,
                "opening_hook_template": HOOKS[strategy["opening_hook"]],
                "message_structure": ["hook", *strategy["middle_beats"], "cta"],
            },
            "strategy_source": "template_fallback" if fallback else "llm",
            "fallback_reason": fallback_reason,
            "required_capabilities": {
                "producer": producer_req.required_capabilities(),
                "verifier": DiscoveryRequest(role="verifier").required_capabilities(),
            },
            "scene_count": len(scenes),
            "duration_seconds": campaign.duration_seconds,
            "video_format": campaign.video_format,
            "scenes": scenes,
            "selected_producer": _sel(producer),
            "selected_verifier": _sel(verifier),
            "discovery": {
                "producer_run_id": producer_run.run_id,
                "verifier_run_id": verifier_run.run_id if verifier_run else None,
            },
            "timings_ms": watch.as_dict(),  # monotonic clock; informational, not a guarantee
            "scenario": scenario,
        }

        version = (
            self.session.execute(
                select(func.max(CampaignPlan.plan_version)).where(
                    CampaignPlan.campaign_id == campaign.id
                )
            ).scalar_one()
            or 0
        ) + 1
        self.session.execute(
            update(CampaignPlan)
            .where(CampaignPlan.campaign_id == campaign.id)
            .values(is_current=False)
        )
        plan = CampaignPlan(
            campaign_id=campaign.id,
            plan_version=version,
            planner_id=self.agent.id,
            strategy_source=plan_doc["strategy_source"],
            fallback_reason=fallback_reason,
            llm_call_id=llm_row.id,
            producer_id=producer.agent_id if producer else None,
            verifier_id=verifier.agent_id if verifier else None,
            producer_discovery_id=producer_run.run_id,
            verifier_discovery_id=verifier_run.run_id if verifier_run else None,
            plan=plan_doc,
            explanation=explanation,
        )
        self.session.add(plan)
        self.session.flush()
        complete = producer is not None and verifier is not None
        moved = transition_if(
            self.session,
            campaign.id,
            "discovering",
            "planned" if complete else "planning_failed",
            self.agent.handle,
        )
        eventlog.append(
            self.session,
            actor=self.agent.handle,
            action="plan.created",
            outcome="success" if complete else "incomplete",
            explanation=explanation,
            evidence_refs=[
                f"plan:{plan.id}",
                f"llm_call:{llm_row.id}",
                f"discovery:{producer_run.run_id}",
            ]
            + ([f"discovery:{verifier_run.run_id}"] if verifier_run else []),
            campaign_id=campaign.id,
            data={"duration_ms": watch.as_dict().get("total"), "timings_ms": watch.as_dict()},
        )
        self.session.commit()
        self.session.refresh(campaign)
        if not moved:  # cancelled during discovery: plan kept as evidence, never used
            raise CampaignError("cancelled", "Campaign was cancelled during discovery")
        return plan

    def reassign(
        self,
        campaign: Campaign,
        current: CampaignPlan,
        *,
        exclude_producer_ids: list[str],
        reason: str,
        evidence_ref: str,
    ) -> CampaignPlan | None:
        """Coordinator's single automatic reassignment after confirmed incorrect work.

        Re-runs discovery in normal mode (no test agents) excluding every producer that already
        failed this campaign. Keeps the approved strategy and scenes; returns None if nobody is
        eligible (the caller then requires a human).
        """
        watch = Stopwatch()
        req = DiscoveryRequest(
            role="producer",
            creative_style=campaign.creative_style,
            video_format=campaign.video_format,
            min_reputation=self.min_reputation,
            exclude_agent_ids=tuple(exclude_producer_ids),
        )
        run = self._discover(campaign, req, purpose="reassignment")
        if run.selected is None:
            return None
        producer = run.selected
        verifier_id = current.verifier_id
        verifier_run_id = current.verifier_discovery_id
        verifier = self.session.get(Agent, verifier_id) if verifier_id else None
        if (
            verifier is None
            or verifier.owner_id in (producer.owner_id,)
            or (verifier.id == producer.agent_id)
        ):
            vrun = self._discover(
                campaign,
                DiscoveryRequest(
                    role="verifier",
                    min_reputation=self.min_reputation,
                    exclude_agent_ids=(producer.agent_id,),
                    conflict_owner_ids=(producer.owner_id, self.agent.owner_id),
                ),
                purpose="reassignment",
            )
            if vrun.selected is None:
                return None
            verifier_id, verifier_run_id = vrun.selected.agent_id, vrun.run_id
        doc = copy.deepcopy(current.plan)
        doc["selected_producer"] = _sel(producer)
        doc["discovery"] = {**doc.get("discovery", {}), "producer_run_id": run.run_id}
        doc["scenario"] = None
        doc["reassignment"] = {
            "from_plan_id": current.id,
            "from_producer_id": current.producer_id,
            "excluded_producer_ids": exclude_producer_ids,
            "reason": reason,
            "evidence": evidence_ref,
        }
        explanation = (
            f"Reassigned after verified failure ({reason}). Producer: {producer.handle} ranked 1 "
            f"of {len(run.eligible)} eligible (score {producer.score:.4f}); excluded "
            f"{len(exclude_producer_ids)} producer(s) that failed this campaign."
        )
        self.session.execute(
            update(CampaignPlan)
            .where(CampaignPlan.campaign_id == campaign.id)
            .values(is_current=False)
        )
        plan = CampaignPlan(
            campaign_id=campaign.id,
            plan_version=current.plan_version + 1,
            planner_id=self.agent.id,
            strategy_source=current.strategy_source,
            fallback_reason=current.fallback_reason,
            llm_call_id=current.llm_call_id,
            producer_id=producer.agent_id,
            verifier_id=verifier_id,
            producer_discovery_id=run.run_id,
            verifier_discovery_id=verifier_run_id,
            plan=doc,
            explanation=explanation,
        )
        self.session.add(plan)
        self.session.flush()
        eventlog.append(
            self.session,
            actor=self.agent.handle,
            action="campaign.reassigned",
            outcome="success",
            explanation=explanation,
            evidence_refs=[f"plan:{plan.id}", f"discovery:{run.run_id}", evidence_ref],
            campaign_id=campaign.id,
            data={"duration_ms": watch.total_ms(), "to_producer": producer.handle},
        )
        return plan

    @staticmethod
    def _explain(strategy, fallback, producer_run, verifier_run) -> str:
        parts = [
            "Strategy from "
            + ("labelled template fallback (inference failed)" if fallback else "local LLM")
            + f": hook '{strategy['opening_hook']}', tone {strategy['tone']}, beats "
            + " → ".join(["hook", *strategy["middle_beats"], "cta"])
            + "."
        ]
        for label, run in (("Producer", producer_run), ("Verifier", verifier_run)):
            if run is None:
                parts.append(f"{label}: not searched (no producer).")
                continue
            if run.selected is None:
                parts.append(f"{label}: no eligible candidate.")
                continue
            s = run.selected
            runner_up = run.eligible[1] if len(run.eligible) > 1 else None
            text = (
                f"{label}: {s.handle} ranked 1 of {len(run.eligible)} eligible "
                f"(score {s.score:.4f}; fit {s.factors['fit']}, reputation "
                f"{s.factors['reputation']}, success {s.factors['success']}, workload "
                f"{s.factors['workload']})"
            )
            if runner_up:
                text += f"; runner-up {runner_up.handle} {runner_up.score:.4f}"
            parts.append(text + ".")
        return " ".join(parts)


def _sel(c) -> dict | None:
    if c is None:
        return None
    return {"agent_id": c.agent_id, "handle": c.handle, "score": c.score, "rank": c.rank}
