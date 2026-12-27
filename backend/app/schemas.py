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
