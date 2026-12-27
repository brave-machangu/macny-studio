"""SQLAlchemy ORM models. Private keys are never stored in the database."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def new_id() -> str:
    return str(uuid.uuid4())


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


class Owner(Base):
    __tablename__ = "owners"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=True)

    agents: Mapped[list["Agent"]] = relationship(back_populates="owner")


class Agent(Base):
    __tablename__ = "agents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    handle: Mapped[str] = mapped_column(String(64), unique=True)
    handle_normalized: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    owner_id: Mapped[str] = mapped_column(ForeignKey("owners.id"))
    capabilities: Mapped[list[str]] = mapped_column(JSON, default=list)
    permissions: Mapped[list[str]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | suspended
    # Phase 5: human-granted supervised re-evaluation for agents below the discovery threshold.
    probation: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=False)
    available: Mapped[bool] = mapped_column(Boolean, default=True)
    is_test_agent: Mapped[bool] = mapped_column(Boolean, default=False)
    public_key: Mapped[str] = mapped_column(String(100))  # base64 raw Ed25519 public key
    key_fingerprint: Mapped[str] = mapped_column(String(64))
    reputation: Mapped[float] = mapped_column(Float)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)

    owner: Mapped[Owner] = relationship(back_populates="agents")


class Message(Base):
    """Every envelope submitted to the bus, accepted or rejected."""

    __tablename__ = "messages"

    row_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    envelope_id: Mapped[str] = mapped_column(String(64), index=True)
    campaign_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    type: Mapped[str] = mapped_column(String(64))
    claimed_sender: Mapped[str] = mapped_column(String(64))
    sender_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id"), nullable=True)
    recipient: Mapped[str] = mapped_column(String(64))
    nonce: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[str] = mapped_column(String(40))
    received_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)
    payload: Mapped[dict] = mapped_column(JSON)
    payload_sha256: Mapped[str] = mapped_column(String(64))
    signature: Mapped[str] = mapped_column(Text)
    accepted: Mapped[bool] = mapped_column(Boolean)
    reject_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        # Defence in depth: the database itself refuses two *accepted* messages that reuse
        # an envelope id or a nonce.
        Index("uq_accepted_envelope", "envelope_id", unique=True, sqlite_where=accepted.is_(True)),
        Index("uq_accepted_nonce", "nonce", unique=True, sqlite_where=accepted.is_(True)),
    )


class Event(Base):
    """Append-only, hash-linked ledger entry (source for Trust Replay)."""

    __tablename__ = "events"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(36), unique=True, default=new_id)
    campaign_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(32))
    explanation: Mapped[str] = mapped_column(Text)
    evidence_refs: Mapped[list[str]] = mapped_column(JSON, default=list)
    timestamp: Mapped[str] = mapped_column(String(40))
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)
    # Phase 5: structured details (state, duration_ms, progress, message_type). Hashed when set.
    data: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Campaign(Base):
    """A synthetic marketing brief. Fact columns are immutable once ``locked`` (see facts.py)."""

    __tablename__ = "campaigns"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    version: Mapped[int] = mapped_column(Integer, default=1)
    parent_campaign_id: Mapped[str | None] = mapped_column(
        ForeignKey("campaigns.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), default="submitted")
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    # Authoritative facts (stored canonically; money as strings to keep Decimal exactness)
    business_name: Mapped[str] = mapped_column(String(100))
    location: Mapped[str | None] = mapped_column(String(100), nullable=True)
    product: Mapped[str] = mapped_column(String(100))
    objective: Mapped[str] = mapped_column(String(40))
    target_audience: Mapped[str] = mapped_column(String(200))
    brand_colors: Mapped[list[str]] = mapped_column(JSON, default=list)
    currency: Mapped[str] = mapped_column(String(3))
    original_price: Mapped[str | None] = mapped_column(String(20), nullable=True)
    discount_percent: Mapped[str | None] = mapped_column(String(10), nullable=True)
    sale_price: Mapped[str | None] = mapped_column(String(20), nullable=True)
    start_date: Mapped[str] = mapped_column(String(10))
    end_date: Mapped[str] = mapped_column(String(10))
    call_to_action: Mapped[str] = mapped_column(String(80))
    website: Mapped[str | None] = mapped_column(String(100), nullable=True)
    additional_claims: Mapped[list[str]] = mapped_column(JSON, default=list)
    duration_seconds: Mapped[int] = mapped_column(Integer)
    video_format: Mapped[str] = mapped_column(String(8))
    creative_style: Mapped[str] = mapped_column(String(40))
    facts_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)


class LLMCall(Base):
    """Audit record of one structured inference request (validated result only, no raw text)."""

    __tablename__ = "llm_calls"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    campaign_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id"), nullable=True)
    purpose: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(64))
    prompt_sha256: Mapped[str] = mapped_column(String(64))
    schema_name: Mapped[str] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(32))  # success|invalid_output|timeout|...
    attempts: Mapped[int] = mapped_column(Integer)
    duration_ms: Mapped[int] = mapped_column(Integer)
    validation_errors: Mapped[list[str]] = mapped_column(JSON, default=list)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)


class DiscoveryRun(Base):
    """Every discovery query with every candidate considered and why."""

    __tablename__ = "discovery_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    campaign_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    purpose: Mapped[str] = mapped_column(String(20))  # plan | preview
    role: Mapped[str] = mapped_column(String(20))  # producer | verifier
    requested_by: Mapped[str] = mapped_column(String(64))
    criteria: Mapped[dict] = mapped_column(JSON)
    weights: Mapped[dict] = mapped_column(JSON)
    candidates: Mapped[list[dict]] = mapped_column(JSON)
    selected_agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)


class CampaignPlan(Base):
    __tablename__ = "campaign_plans"
    __table_args__ = (UniqueConstraint("campaign_id", "plan_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"), index=True)
    plan_version: Mapped[int] = mapped_column(Integer)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    planner_id: Mapped[str] = mapped_column(ForeignKey("agents.id"))
    strategy_source: Mapped[str] = mapped_column(String(32))  # llm | template_fallback
    fallback_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    llm_call_id: Mapped[str | None] = mapped_column(ForeignKey("llm_calls.id"), nullable=True)
    producer_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id"), nullable=True)
    verifier_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id"), nullable=True)
    producer_discovery_id: Mapped[str] = mapped_column(ForeignKey("discovery_runs.id"))
    verifier_discovery_id: Mapped[str | None] = mapped_column(
        ForeignKey("discovery_runs.id"), nullable=True
    )
    plan: Mapped[dict] = mapped_column(JSON)
    explanation: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)


class Verification(Base):
    """SENTINEL verdicts. Discovery reads pass/fail rows as verified history.

    One row per (artifact, artifact digest, policy): re-running verification with the same
    policy on the same bytes returns the stored verdict instead of a new one.
    """

    __tablename__ = "verifications"
    __table_args__ = (
        Index(
            "ux_verification_artifact_policy",
            "artifact_id",
            "artifact_sha256",
            "policy_hash",
            unique=True,
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    campaign_id: Mapped[str] = mapped_column(String(36), index=True)
    artifact_ref: Mapped[str] = mapped_column(String(100))
    producer_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)
    verifier_id: Mapped[str] = mapped_column(ForeignKey("agents.id"))
    verdict: Mapped[str] = mapped_column(String(16))  # pass | fail | needs_review
    findings: Mapped[list[dict]] = mapped_column(JSON, default=list)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)
    # Phase 4
    artifact_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    artifact_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    manifest_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    policy_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    record: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    record_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ocr_min_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    submission_message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    verdict_message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    consequences_applied: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)


class VerificationJob(Base):
    __tablename__ = "verification_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"), index=True)
    artifact_id: Mapped[str] = mapped_column(ForeignKey("artifacts.id"))
    submission_message_id: Mapped[str] = mapped_column(String(36))
    verifier_id: Mapped[str] = mapped_column(ForeignKey("agents.id"))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    # queued | running | completed | failed | cancelled
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)
    started_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    finished_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class ReputationEvent(Base):
    """Append-only reputation ledger. ``idempotency_key`` makes every effect happen once:
    the same rule can never apply twice to the same agent for the same task."""

    __tablename__ = "reputation_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)
    rule_id: Mapped[str] = mapped_column(String(40))
    category: Mapped[str] = mapped_column(String(32))
    previous_score: Mapped[float] = mapped_column(Float)
    delta: Mapped[float] = mapped_column(Float)  # applied change (after 0..100 clamping)
    rule_delta: Mapped[float] = mapped_column(Float)  # configured change
    new_score: Mapped[float] = mapped_column(Float)
    evidence_type: Mapped[str] = mapped_column(String(32))
    evidence_id: Mapped[str] = mapped_column(String(36))
    task_ref: Mapped[str] = mapped_column(String(80))
    campaign_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    explanation: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    event_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)


class Approval(Base):
    """Human release decision, bound to the exact verified bytes."""

    __tablename__ = "approvals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"), index=True)
    artifact_id: Mapped[str] = mapped_column(ForeignKey("artifacts.id"), index=True)
    artifact_sha256: Mapped[str] = mapped_column(String(64))
    verification_id: Mapped[str] = mapped_column(ForeignKey("verifications.id"))
    decision: Mapped[str] = mapped_column(String(16))  # approve | reject
    acknowledged_uncertainty: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(64), default="OPERATOR")
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)


class RenderJob(Base):
    """One request to produce a video for a campaign (audit of queue/run/cancel/failure)."""

    __tablename__ = "render_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"), index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("campaign_plans.id"))
    producer_id: Mapped[str] = mapped_column(ForeignKey("agents.id"))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    # queued | running | completed | failed | cancelled | declined
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    artifact_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)
    started_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    finished_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class Artifact(Base):
    """A produced file. Status starts at pending_verification; only the verifier changes it."""

    __tablename__ = "artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"), index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("campaign_plans.id"))
    render_job_id: Mapped[str] = mapped_column(ForeignKey("render_jobs.id"))
    producer_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="video")
    file_path: Mapped[str] = mapped_column(String(300))  # relative to data_dir
    manifest_path: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    manifest_sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    duration_seconds: Mapped[float] = mapped_column(Float)
    fps: Mapped[float] = mapped_column(Float)
    codec: Mapped[str] = mapped_column(String(20))
    render_ms: Mapped[int] = mapped_column(Integer)
    template_id: Mapped[str] = mapped_column(String(40))
    verification_status: Mapped[str] = mapped_column(String(32), default="pending_verification")
    submission_message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    manifest: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)


class CampaignExecution(Base):
    """One orchestrated run of a campaign (POST /api/campaigns/{id}/run)."""

    __tablename__ = "campaign_executions"
    __table_args__ = (
        # At most one running execution per campaign (duplicate-request protection).
        Index(
            "ux_execution_running",
            "campaign_id",
            unique=True,
            sqlite_where=text("status = 'running'"),
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="running")
    # running | awaiting_human | completed | failed | cancelled | interrupted
    stage: Mapped[str] = mapped_column(String(32), default="created")
    scenario: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)
    automation_finished_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    human_decision_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class SecurityIncident(Base):
    """A refused, security-relevant action. ``attributed_agent_id`` is set only when the
    responsible identity is independently established (a signature that verifies against that
    agent's registered key); otherwise the incident is recorded as unattributed."""

    __tablename__ = "security_incidents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    # impersonation | replay | forged_unattributed | unknown_sender | tampered_payload |
    # unauthorized_action | lookalike_registration | fake_review
    claimed_identity: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attributed_agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    attribution: Mapped[str] = mapped_column(String(32), default="none")  # registered_key | none
    message_row_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    campaign_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)


class Review(Base):
    """Feedback about an agent. Never a source of reputation points: only verified task
    outcomes change scores. A *proven* false claim in a signed review is misconduct."""

    __tablename__ = "reviews"
    __table_args__ = (Index("ix_review_key", "reviewer_ref", "subject_id", "task_ref"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source: Mapped[str] = mapped_column(String(16))  # agent | human
    reviewer_ref: Mapped[str] = mapped_column(String(64))  # agent id or HUMAN_OPERATOR
    reviewer_handle: Mapped[str] = mapped_column(String(64))
    subject_id: Mapped[str] = mapped_column(String(36), index=True)
    campaign_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    task_ref: Mapped[str] = mapped_column(String(80))  # artifact id the review is about
    rating: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str] = mapped_column(Text, default="")
    message_row_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(16))  # accepted | rejected
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    misconduct: Mapped[list] = mapped_column(JSON, default=list)  # proven violations only
    flags: Mapped[list] = mapped_column(JSON, default=list)  # suspicious patterns, no effect
    task_outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reputation_effect: Mapped[float] = mapped_column(Float, default=0.0)  # subject: always 0
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)
