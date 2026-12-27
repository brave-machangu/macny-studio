"""Evidence-backed reputation ledger.

- Score range 0–100; every agent starts at the neutral 50 (``settings.initial_reputation``).
- Each change is a ``ReputationEvent`` with previous score, delta, new score, evidence, task,
  rule and explanation. ``agents.reputation`` is a cache of the last ``new_score``.
- Effects are idempotent: ``idempotency_key = rule:agent:task`` is UNIQUE, so the same rule
  can never affect the same agent twice for the same task (duplicate submissions, replayed
  verdicts and repeated reviews all collapse to one effect).
- Writers are serialised: the first statement of ``apply`` is a write to the agent row, which
  takes SQLite's write lock before the score is read (no lost updates under concurrency).
- ``recompute`` replays the ledger from the neutral start (with the same 0..100 clamping)
  and compares it with the cached score.

Only code paths with persisted evidence call ``apply``: an accepted verdict, a human approval,
or an authenticated policy-violating message. LLM output, unsigned messages, operators and
self-reviews cannot change a score.
"""

from dataclasses import dataclass

from sqlalchemy import func, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core import eventlog
from app.models import (
    Agent,
    Approval,
    Message,
    ReputationEvent,
    Review,
    SecurityIncident,
    Verification,
    new_id,
    utc_now_iso,
)

NEUTRAL = 50.0


@dataclass(frozen=True)
class Rule:
    delta: float
    category: str  # verified_work | poor_quality | incorrect_facts | policy | recovery | delivery
    evidence_type: str  # verification | approval | message
    description: str


# Single source of truth for deltas (change a number here, rerun the tests).
RULES: dict[str, Rule] = {
    "QA_PASS": Rule(
        +5, "verified_work", "verification", "artifact passed independent verification"
    ),
    "RECOVERY_BONUS": Rule(
        +2, "recovery", "verification", "verified pass right after a verified failure"
    ),
    "QA_FAIL": Rule(-8, "poor_quality", "verification", "artifact failed independent verification"),
    "QA_FAIL_FACTS": Rule(
        -6, "incorrect_facts", "verification", "artifact showed wrong or missing commercial facts"
    ),
    "REPEATED_FAILURE": Rule(
        -5, "poor_quality", "verification", "second failure within the last three verified tasks"
    ),
    "POLICY_VIOLATION": Rule(
        -15, "policy", "verification", "artifact misrepresented its producer or campaign"
    ),
    "UNAUTHORIZED_ACTION": Rule(
        -10, "policy", "message", "authenticated message the sender is not permitted to send"
    ),
    "IMPERSONATION": Rule(
        -20, "policy", "incident", "signed a message claiming another agent's identity"
    ),
    "FAKE_REVIEW": Rule(
        -10, "policy", "review", "signed a review whose task claims are provably false"
    ),
    "CAMPAIGN_DELIVERED": Rule(
        +2, "delivery", "approval", "verified campaign approved for release by a human"
    ),
}

# Outcomes that never change reputation (documented, and asserted in tests):
NO_EFFECT = {
    "needs_review": "verification uncertainty is not evidence of bad work",
    "integrity": "a changed file cannot be attributed to the producer",
    "infrastructure": "missing tools, crashes and restarts are not an agent's fault",
    "cancelled": "a human cancellation is not a failure",
}


class EvidenceMissing(ValueError):
    pass


_EVIDENCE_MODELS = {
    "verification": Verification,
    "approval": Approval,
    "message": Message,
    "incident": SecurityIncident,
    "review": Review,
}


def clamp(value: float) -> float:
    return max(0.0, min(100.0, round(value, 4)))


def idempotency_key(rule_id: str, agent_id: str, task_ref: str) -> str:
    return f"{rule_id}:{agent_id}:{task_ref}"


def apply(
    session: Session,
    *,
    agent_id: str,
    rule_id: str,
    evidence_id: str,
    task_ref: str,
    campaign_id: str | None,
    explanation: str,
) -> ReputationEvent | None:
    """Apply one rule once. Returns the ledger row, or None if this effect already exists.

    Joins the caller's transaction (the caller commits): the score change, the ledger row and
    the audit event are committed together or not at all.
    """
    rule = RULES[rule_id]
    if session.get(_EVIDENCE_MODELS[rule.evidence_type], evidence_id) is None:
        raise EvidenceMissing(f"{rule_id} requires an existing {rule.evidence_type} row")
    # 1. Take SQLite's write lock before reading the score: concurrent appliers queue here.
    session.execute(update(Agent).where(Agent.id == agent_id).values(reputation=Agent.reputation))
    agent = session.get(Agent, agent_id, populate_existing=True)
    previous = float(agent.reputation)
    new = clamp(previous + rule.delta)
    # 2. Insert the ledger row unless this rule already affected this agent for this task.
    row_id = new_id()
    inserted = session.execute(
        sqlite_insert(ReputationEvent)
        .values(
            id=row_id,
            agent_id=agent_id,
            rule_id=rule_id,
            category=rule.category,
            previous_score=previous,
            delta=round(new - previous, 4),
            rule_delta=rule.delta,
            new_score=new,
            evidence_type=rule.evidence_type,
            evidence_id=evidence_id,
            task_ref=task_ref,
            campaign_id=campaign_id,
            explanation=explanation[:500],
            idempotency_key=idempotency_key(rule_id, agent_id, task_ref),
            created_at=utc_now_iso(),
        )
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
    ).rowcount
    if inserted == 0:
        return None
    # 3. Update the cached score and the audit log in the same transaction.
    agent.reputation = new
    ev = eventlog.append(
        session,
        actor="REPUTATION",
        action="reputation.changed",
        outcome=rule_id,
        explanation=f"{agent.handle} {previous:g} → {new:g} ({rule.delta:+g}, {rule_id}): "
        f"{explanation}"[:500],
        evidence_refs=[f"{rule.evidence_type}:{evidence_id}", f"reputation:{row_id}"],
        campaign_id=campaign_id,
        data={
            "agent": agent.handle,
            "agent_id": agent.id,
            "rule_id": rule_id,
            "previous_score": previous,
            "new_score": new,
            "delta": round(new - previous, 4),
            "evidence": f"{rule.evidence_type}:{evidence_id}",
        },
    )
    row = session.get(ReputationEvent, row_id)
    row.event_seq = ev.seq
    session.flush()
    return row


def ledger(session: Session, agent_id: str) -> list[ReputationEvent]:
    return list(
        session.execute(
            select(ReputationEvent)
            .where(ReputationEvent.agent_id == agent_id)
            .order_by(ReputationEvent.event_seq)  # strictly monotonic audit sequence
        ).scalars()
    )


@dataclass(frozen=True)
class Recomputation:
    agent_id: str
    handle: str
    stored: float
    recomputed: float
    entries: int
    chain_ok: bool  # each entry's previous_score equals the prior entry's new_score

    @property
    def ok(self) -> bool:
        return self.chain_ok and abs(self.stored - self.recomputed) < 1e-6


def recompute(session: Session, agent_id: str, start: float = NEUTRAL) -> Recomputation:
    """Rebuild the score from the evidence ledger alone and compare it with the cache."""
    agent = session.get(Agent, agent_id)
    score, chain_ok = start, True
    rows = ledger(session, agent_id)
    for row in rows:
        if abs(row.previous_score - score) > 1e-6:
            chain_ok = False
        score = clamp(score + row.rule_delta)
        if abs(row.new_score - score) > 1e-6:
            chain_ok = False
    return Recomputation(
        agent_id, agent.handle, float(agent.reputation), score, len(rows), chain_ok
    )


def recompute_all(session: Session, start: float = NEUTRAL) -> list[Recomputation]:
    ids = session.execute(select(Agent.id).order_by(Agent.handle)).scalars()
    return [recompute(session, i, start) for i in ids]


# ---- suspension -----------------------------------------------------------------------------
def recent_verdicts(session: Session, producer_id: str, limit: int) -> list[str]:
    """Most recent pass/fail verdicts first (needs_review excluded: not evidence)."""
    return list(
        session.execute(
            select(Verification.verdict)
            .where(
                Verification.producer_id == producer_id, Verification.verdict.in_(("pass", "fail"))
            )
            .order_by(Verification.created_at.desc())
            .limit(limit)
        ).scalars()
    )


def suspension_reason(
    session: Session, agent: Agent, *, below: float, consecutive_fails: int
) -> str | None:
    if agent.reputation < below:
        return f"reputation {agent.reputation:g} below {below:g}"
    recent = recent_verdicts(session, agent.id, consecutive_fails)
    if len(recent) == consecutive_fails and all(v == "fail" for v in recent):
        return f"{consecutive_fails} consecutive verified failures"
    return None


def enforce_suspension(
    session: Session, agent: Agent, *, below: float, consecutive_fails: int, evidence_ref: str
) -> bool:
    """Suspend (never delete) an agent with a sufficiently poor verified record."""
    if agent.status != "active":
        return False
    reason = suspension_reason(session, agent, below=below, consecutive_fails=consecutive_fails)
    if reason is None:
        return False
    agent.status = "suspended"
    eventlog.append(
        session,
        actor="REPUTATION",
        action="agent.suspended",
        outcome="suspended",
        explanation=f"{agent.handle} automatically suspended: {reason}. History is "
        "kept; a human can reinstate after review.",
        evidence_refs=[evidence_ref, f"agent:{agent.id}"],
        campaign_id=None,
    )
    return True


def count_entries(session: Session) -> int:
    return session.execute(select(func.count()).select_from(ReputationEvent)).scalar_one()


# ---- probation (supervised re-evaluation) ----------------------------------------------------
def settle_probation(
    session: Session, agent: Agent, *, verdict: str, min_reputation: float, evidence_ref: str
) -> str | None:
    """After a verdict on work by an agent on probation: a FAIL suspends it again; a PASS that
    lifts its earned score back to the discovery minimum ends probation. The score itself only
    ever changes through the normal verified-work rules above."""
    if not agent.probation or verdict == "needs_review":
        return None
    if verdict == "fail":
        agent.probation, agent.status, outcome = False, "suspended", "probation_failed"
        text = f"{agent.handle} failed supervised re-evaluation: suspended for human review."
    elif agent.reputation >= min_reputation:
        agent.probation, outcome = False, "probation_completed"
        text = (
            f"{agent.handle} earned {agent.reputation:g} ≥ {min_reputation:g} through "
            "independently verified work: normal discovery eligibility restored."
        )
    else:
        outcome = "probation_continues"
        text = (
            f"{agent.handle} passed but is at {agent.reputation:g} < {min_reputation:g}: "
            "remains on probation."
        )
    eventlog.append(
        session,
        actor="REPUTATION",
        action=f"agent.{outcome}",
        outcome=outcome,
        explanation=text,
        evidence_refs=[evidence_ref, f"agent:{agent.id}"],
        campaign_id=None,
    )
    return outcome


def grant_probation(session: Session, agent: Agent, *, reason: str, actor: str) -> None:
    """Human decision: allow an agent below the discovery minimum to be *considered* for
    supervised re-evaluation campaigns. Grants no points; never callable by an agent."""
    if agent.is_test_agent is None:
        raise ValueError("unknown agent")
    agent.probation = True
    if agent.status == "suspended":
        agent.status = "active"
    eventlog.append(
        session,
        actor=actor,
        action="agent.probation_granted",
        outcome="probation",
        explanation=f"{agent.handle} placed on supervised probation at "
        f"{agent.reputation:g}: {reason}. Score unchanged; only independently verified "
        "work in probation campaigns can change it.",
        evidence_refs=[f"agent:{agent.id}"],
        campaign_id=None,
    )
