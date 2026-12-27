"""API response schemas. Only public fields are declared, so private keys cannot leak."""

from pydantic import BaseModel, ConfigDict


class OwnerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    is_synthetic: bool


class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    handle: str
    display_name: str
    role: str
    description: str
    owner: OwnerOut
    capabilities: list[str]
    permissions: list[str]
    status: str
    available: bool
    is_test_agent: bool
    public_key: str
    key_fingerprint: str
    reputation: float
    created_at: str


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    seq: int
    event_id: str
    campaign_id: str | None
    actor: str
    action: str
    outcome: str
    explanation: str
    evidence_refs: list[str]
    timestamp: str
    prev_hash: str
    hash: str


class EventPage(BaseModel):
    items: list[EventOut]
    next_after_seq: int | None


class ChainVerifyOut(BaseModel):
    ok: bool
    count: int
    head_hash: str
    broken_at_seq: int | None
    reason: str | None
    limitation: str = (
        "Tamper-evident, not tamper-proof: an actor able to rewrite the whole chain is only "
        "detected by comparing head_hash with an externally recorded anchor."
    )


class HealthOut(BaseModel):
    status: str
    database: str
    agents: int
    ffmpeg: bool
    tesseract: bool
    ollama: str


class CandidateOut(BaseModel):
    agent_id: str
    handle: str
    owner_id: str
    eligible: bool
    rejection_reasons: list[str]
    factors: dict[str, float]
    weighted: dict[str, float]
    score: float | None
    rank: int | None
    evidence: dict


class DiscoveryOut(BaseModel):
    run_id: str
    role: str
    weights: dict[str, float]
    required_capabilities: list[str]
    selected: CandidateOut | None
    candidates: list[CandidateOut]

    @classmethod
    def from_result(cls, r) -> "DiscoveryOut":
        from dataclasses import asdict

        cands = [CandidateOut(**asdict(c)) for c in r.candidates]
        return cls(
            run_id=r.run_id,
            role=r.request.role,
            weights=asdict(r.weights),
            required_capabilities=r.request.required_capabilities(),
            selected=CandidateOut(**asdict(r.selected)) if r.selected else None,
            candidates=cands,
        )


class PlanOut(BaseModel):
    id: str
    campaign_id: str
    plan_version: int
    strategy_source: str
    fallback_reason: str | None
    llm_call_id: str | None
    producer_id: str | None
    verifier_id: str | None
    explanation: str
    plan: dict
    created_at: str

    @classmethod
    def from_row(cls, row) -> "PlanOut":
        return cls(
            id=row.id,
            campaign_id=row.campaign_id,
            plan_version=row.plan_version,
            strategy_source=row.strategy_source,
            fallback_reason=row.fallback_reason,
            llm_call_id=row.llm_call_id,
            producer_id=row.producer_id,
            verifier_id=row.verifier_id,
            explanation=row.explanation,
            plan=row.plan,
            created_at=row.created_at,
        )
