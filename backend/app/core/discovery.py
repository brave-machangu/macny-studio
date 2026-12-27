"""Registry-based partner discovery: eligibility filters, then explainable weighted ranking.

No agent handle appears in this module. Every candidate considered is recorded with its filter
results and score breakdown in ``discovery_runs`` and summarised in the event ledger.

Scoring (weights configurable, must sum to 1):
  fit         1.0 if the agent declares ``specialty.<style>``, 0.6 if only ``style.<style>``
  reputation  reputation / 100
  success     Beta(a,a)-smoothed verified pass rate: (passes + a) / (verified + 2a), a = 2
              by default (configurable; Phase 2 used a = 1).
              No history -> 0.5 (neutral; neither rewarded nor punished). Only real
              ``verifications`` rows count; nothing is assumed.
  workload    1 / (1 + active assignments)
Tie-break: higher score (rounded to 6 dp), then more verified tasks, then handle A→Z.
"""

from dataclasses import asdict, dataclass, field
from typing import Literal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core import eventlog
from app.models import Agent, Campaign, CampaignPlan, DiscoveryRun, Verification

Role = Literal["producer", "verifier"]
ACTIVE_CAMPAIGN_STATES = (
    "planned",
    "rendering",
    "awaiting_verification",
    "verifying",
    "verification_failed",
)
SPECIALTY_FIT = 1.0
SUPPORTED_FIT = 0.6

ROLE_REQUIREMENTS: dict[str, dict[str, list[str]]] = {
    "producer": {
        "capabilities": ["storyboard.create", "video.render"],
        "permissions": ["task:accept", "artifact:write"],
    },
    "verifier": {
        "capabilities": ["qa.verify.facts", "qa.verify.media"],
        "permissions": ["task:accept", "verdict:write"],
    },
}


@dataclass(frozen=True)
class Weights:
    fit: float = 0.35
    reputation: float = 0.25
    success: float = 0.30
    workload: float = 0.10

    def __post_init__(self) -> None:
        total = self.fit + self.reputation + self.success + self.workload
        if abs(total - 1.0) > 1e-9 or min(asdict(self).values()) < 0:
            raise ValueError("discovery weights must be non-negative and sum to 1.0")


@dataclass(frozen=True)
class DiscoveryRequest:
    role: Role
    creative_style: str | None = None
    video_format: str | None = None
    min_reputation: float = 40.0
    include_test_agents: bool = False
    test_agents_only: bool = False  # controlled scenarios (synthetic adversarial agents)
    # Supervised re-evaluation: only agents a human placed on probation; the minimum
    # reputation is waived for them (that is the point), every other filter still applies.
    probation_only: bool = False
    success_prior: float = 2.0  # Beta(a, a): (passes + a) / (verified + 2a)
    exclude_agent_ids: tuple[str, ...] = ()
    conflict_owner_ids: tuple[str, ...] = ()  # e.g. the selected producer's owner

    def required_capabilities(self) -> list[str]:
        caps = list(ROLE_REQUIREMENTS[self.role]["capabilities"])
        if self.role == "producer":
            if self.video_format:
                caps.append(f"format.{self.video_format}")
            if self.creative_style:
                caps.append(f"style.{self.creative_style}")
        return caps

    def required_permissions(self) -> list[str]:
        return list(ROLE_REQUIREMENTS[self.role]["permissions"])


@dataclass
class Candidate:
    agent_id: str
    handle: str
    owner_id: str
    eligible: bool
    rejection_reasons: list[str] = field(default_factory=list)
    factors: dict[str, float] = field(default_factory=dict)
    weighted: dict[str, float] = field(default_factory=dict)
    score: float | None = None
    rank: int | None = None
    evidence: dict[str, object] = field(default_factory=dict)


@dataclass
class DiscoveryResult:
    run_id: str
    selected: Candidate | None
    candidates: list[Candidate]
    request: DiscoveryRequest
    weights: Weights

    @property
    def eligible(self) -> list[Candidate]:
        return [c for c in self.candidates if c.eligible]


def verified_history(session: Session, agent_id: str) -> tuple[int, int]:
    """(passes, verified_total) from real verifier verdicts (needs_review excluded)."""
    rows = session.execute(
        select(Verification.verdict, func.count())
        .where(Verification.producer_id == agent_id, Verification.verdict.in_(("pass", "fail")))
        .group_by(Verification.verdict)
    ).all()
    counts = dict(rows)
    passes = counts.get("pass", 0)
    return passes, passes + counts.get("fail", 0)


def active_assignments(session: Session, agent_id: str) -> int:
    return session.execute(
        select(func.count())
        .select_from(CampaignPlan)
        .join(Campaign, Campaign.id == CampaignPlan.campaign_id)
        .where(
            CampaignPlan.is_current.is_(True),
            Campaign.status.in_(ACTIVE_CAMPAIGN_STATES),
            or_(CampaignPlan.producer_id == agent_id, CampaignPlan.verifier_id == agent_id),
        )
    ).scalar_one()


def _eligibility(agent: Agent, req: DiscoveryRequest) -> list[str]:
    reasons = []
    if agent.is_test_agent and not (req.include_test_agents or req.test_agents_only):
        reasons.append("synthetic_test_agent_excluded")
    if req.test_agents_only and not agent.is_test_agent:
        reasons.append("scenario_requires_test_agent")
    missing_caps = [c for c in req.required_capabilities() if c not in agent.capabilities]
    if missing_caps:
        reasons.append("missing_capabilities:" + ",".join(missing_caps))
    missing_perms = [p for p in req.required_permissions() if p not in agent.permissions]
    if missing_perms:
        reasons.append("missing_permissions:" + ",".join(missing_perms))
    if agent.status != "active":
        reasons.append(f"status_{agent.status}")
    if not agent.available:
        reasons.append("unavailable")
    if req.probation_only and not agent.probation:
        reasons.append("scenario_requires_probation")
    if agent.reputation < req.min_reputation and not (req.probation_only and agent.probation):
        reasons.append(f"reputation_below_{req.min_reputation:g}")
    if agent.id in req.exclude_agent_ids:
        reasons.append("excluded_for_this_task")
    if agent.owner_id in req.conflict_owner_ids:
        reasons.append("owner_conflict")
    return reasons


def _factors(session: Session, agent: Agent, req: DiscoveryRequest) -> tuple[dict, dict]:
    if req.role == "producer" and req.creative_style:
        fit = (
            SPECIALTY_FIT
            if f"specialty.{req.creative_style}" in agent.capabilities
            else SUPPORTED_FIT
        )
    else:
        fit = SPECIALTY_FIT
    passes, verified = verified_history(session, agent.id)
    active = active_assignments(session, agent.id)
    factors = {
        "fit": fit,
        "reputation": round(agent.reputation / 100.0, 6),
        "success": round((passes + req.success_prior) / (verified + 2 * req.success_prior), 6),
        "workload": round(1.0 / (1 + active), 6),
    }
    evidence = {
        "verified_tasks": verified,
        "verified_passes": passes,
        "active_assignments": active,
        "history_note": "no verified history: neutral prior 0.5" if verified == 0 else "",
        "success_prior": f"Beta({req.success_prior:g},{req.success_prior:g})",
        "specialist": fit == SPECIALTY_FIT,
    }
    return factors, evidence


def discover(
    session: Session,
    req: DiscoveryRequest,
    *,
    weights: Weights,
    requested_by: str,
    purpose: str,
    campaign_id: str | None = None,
) -> DiscoveryResult:
    """Run discovery, persist the full candidate record and append a ledger event."""
    agents = session.execute(select(Agent).order_by(Agent.handle)).scalars().all()
    candidates: list[Candidate] = []
    for agent in agents:
        c = Candidate(agent.id, agent.handle, agent.owner_id, eligible=False)
        c.rejection_reasons = _eligibility(agent, req)
        if not c.rejection_reasons:
            c.eligible = True
            c.factors, c.evidence = _factors(session, agent, req)
            w = asdict(weights)
            c.weighted = {k: round(c.factors[k] * w[k], 6) for k in w}
            c.score = round(sum(c.weighted.values()), 6)
        candidates.append(c)

    ranked = sorted(
        (c for c in candidates if c.eligible),
        key=lambda c: (-(c.score or 0.0), -int(c.evidence.get("verified_tasks", 0)), c.handle),
    )
    for i, c in enumerate(ranked, start=1):
        c.rank = i
    selected = ranked[0] if ranked else None
    ordered = ranked + [c for c in candidates if not c.eligible]

    run = DiscoveryRun(
        campaign_id=campaign_id,
        purpose=purpose,
        role=req.role,
        requested_by=requested_by,
        criteria={
            **asdict(req),
            "required_capabilities": req.required_capabilities(),
            "required_permissions": req.required_permissions(),
        },
        weights=asdict(weights),
        candidates=[asdict(c) for c in ordered],
        selected_agent_id=selected.agent_id if selected else None,
    )
    session.add(run)
    session.flush()
    if purpose in ("plan", "reassignment"):  # real campaign decisions are streamed per candidate
        for c in ordered:
            eventlog.append(
                session,
                actor=requested_by,
                action="discovery.candidate_evaluated",
                outcome="eligible" if c.eligible else "rejected",
                explanation=(
                    f"{c.handle} for {req.role}: rank {c.rank}, score {c.score:.4f}"
                    if c.eligible
                    else f"{c.handle} for {req.role}: rejected ({', '.join(c.rejection_reasons)})"
                ),
                evidence_refs=[f"discovery:{run.id}", f"agent:{c.agent_id}"],
                campaign_id=campaign_id,
                data={
                    "role": req.role,
                    "rank": c.rank,
                    "score": c.score,
                    "factors": c.factors,
                    "rejection_reasons": c.rejection_reasons,
                },
            )
    rejected = [f"{c.handle}({c.rejection_reasons[0]})" for c in ordered if not c.eligible]
    if selected:
        summary = (
            f"{requested_by} discovery for {req.role}: {len(ranked)} eligible of "
            f"{len(candidates)}; selected {selected.handle} (score {selected.score:.4f})."
        )
    else:
        summary = f"{requested_by} discovery for {req.role}: no eligible candidate."
    if rejected:
        summary += " Rejected: " + ", ".join(rejected) + "."
    eventlog.append(
        session,
        actor=requested_by,
        action="discovery.ranked",
        outcome="selected" if selected else "no_candidate",
        explanation=summary,
        evidence_refs=[f"discovery:{run.id}"],
        campaign_id=campaign_id,
        data={
            "role": req.role,
            "selected": selected.handle if selected else None,
            "eligible": len(ranked),
            "candidates": len(candidates),
        },
    )
    return DiscoveryResult(run.id, selected, ordered, req, weights)
