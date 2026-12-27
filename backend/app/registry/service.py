"""Agent registration and idempotent registry initialisation."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import eventlog
from app.core.handles import normalize_handle
from app.core.identity import KeyStore, fingerprint
from app.models import Agent, Owner
from app.registry.specs import ALL_AGENTS, OWNERS, AgentSpec


class RegistrationError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code


def register_agent(
    session: Session, keystore: KeyStore, spec: AgentSpec, initial_reputation: float
) -> tuple[Agent, bool]:
    """Register ``spec`` if absent. Returns (agent, created). Safe to call repeatedly.

    On ``RegistrationError("handle_confusable")`` a refusal event has been added to the
    session; the caller should commit so the refusal is kept in the ledger.
    """
    existing = session.execute(
        select(Agent).where(Agent.handle == spec.handle)
    ).scalar_one_or_none()
    if existing is not None:
        if not keystore.has(spec.handle) or keystore.public_key(spec.handle) != existing.public_key:
            raise RegistrationError(
                "key_mismatch", f"Stored key for {spec.handle} does not match the registry."
            )
        return existing, False

    normalized = normalize_handle(spec.handle)
    clash = session.execute(
        select(Agent).where(Agent.handle_normalized == normalized)
    ).scalar_one_or_none()
    if clash is not None:
        eventlog.append(
            session,
            actor="REGISTRY",
            action="agent.registration_refused",
            outcome="rejected",
            explanation=f"Handle '{spec.handle}' is a look-alike of existing '{clash.handle}'.",
            evidence_refs=[f"agent:{clash.id}"],
        )
        raise RegistrationError(
            "handle_confusable", f"'{spec.handle}' is confusable with '{clash.handle}'."
        )
    if session.get(Owner, spec.owner_id) is None:
        raise RegistrationError("unknown_owner", f"Owner '{spec.owner_id}' does not exist.")
    if keystore.has(spec.handle):
        raise RegistrationError(
            "orphan_key", f"A key for {spec.handle} exists but the agent is not registered."
        )

    public_key = keystore.create(spec.handle)
    agent = Agent(
        handle=spec.handle,
        handle_normalized=normalized,
        display_name=spec.display_name,
        role=spec.role,
        description=spec.description,
        owner_id=spec.owner_id,
        capabilities=list(spec.capabilities),
        permissions=list(spec.permissions),
        is_test_agent=spec.is_test_agent,
        public_key=public_key,
        key_fingerprint=fingerprint(public_key),
        reputation=initial_reputation,
    )
    session.add(agent)
    session.flush()
    kind = "synthetic test agent" if spec.is_test_agent else "agent"
    eventlog.append(
        session,
        actor="REGISTRY",
        action="agent.registered",
        outcome="success",
        explanation=f"Registered {kind} {spec.handle} with key {agent.key_fingerprint}.",
        evidence_refs=[f"agent:{agent.id}"],
    )
    return agent, True


def init_registry(session: Session, keystore: KeyStore, initial_reputation: float) -> int:
    """Create owners and agents that do not exist yet. Returns the number of agents created."""
    for owner in OWNERS:
        if session.get(Owner, owner.id) is None:
            session.add(Owner(id=owner.id, name=owner.name, is_synthetic=True))
    session.flush()
    created = sum(
        register_agent(session, keystore, spec, initial_reputation)[1] for spec in ALL_AGENTS
    )
    session.commit()
    return created
