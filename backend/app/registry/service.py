"""Agent registration, explicit profile synchronisation and idempotent initialisation.

Transaction rule: ``register_agent`` and ``sync_agent_profile`` own their transaction. On
success they commit; on refusal they roll back pending changes, commit a refusal event to the
ledger and then raise, so refusals are always retained.
"""

import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import eventlog
from app.core.handles import normalize_handle
from app.core.identity import KeyStore, fingerprint
from app.models import Agent, Owner
from app.registry.specs import ALL_AGENTS, OWNERS, AgentSpec

log = logging.getLogger(__name__)

# Fields an explicit sync may change. Identity (id, handle, keys), owner, reputation,
# status and history are never touched by a profile sync.
SYNCABLE_FIELDS = ("display_name", "role", "description", "capabilities", "permissions")


class RegistrationError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code


def _refuse(
    session: Session, code: str, detail: str, action: str, refs: list[str]
) -> RegistrationError:
    session.rollback()
    eventlog.append(
        session,
        actor="REGISTRY",
        action=action,
        outcome="rejected",
        explanation=detail,
        evidence_refs=refs,
    )
    session.commit()
    return RegistrationError(code, detail)


def _get(session: Session, handle: str) -> Agent | None:
    return session.execute(select(Agent).where(Agent.handle == handle)).scalar_one_or_none()


def register_agent(
    session: Session, keystore: KeyStore, spec: AgentSpec, initial_reputation: float
) -> tuple[Agent, bool]:
    """Register ``spec`` if absent. Returns (agent, created). Safe to call repeatedly."""
    existing = _get(session, spec.handle)
    if existing is not None:
        if not keystore.has(spec.handle) or keystore.public_key(spec.handle) != existing.public_key:
            raise _refuse(
                session,
                "key_mismatch",
                f"Stored key for {spec.handle} does not match the registry.",
                "agent.key_mismatch",
                [f"agent:{existing.id}"],
            )
        return existing, False

    normalized = normalize_handle(spec.handle)
    clash = session.execute(
        select(Agent).where(Agent.handle_normalized == normalized)
    ).scalar_one_or_none()
    if clash is not None:
        raise _refuse(
            session,
            "handle_confusable",
            f"Handle '{spec.handle}' is a look-alike of existing '{clash.handle}'.",
            "agent.registration_refused",
            [f"agent:{clash.id}"],
        )
    if session.get(Owner, spec.owner_id) is None:
        raise _refuse(
            session,
            "unknown_owner",
            f"Owner '{spec.owner_id}' does not exist; '{spec.handle}' not registered.",
            "agent.registration_refused",
            [f"owner:{spec.owner_id}"],
        )
    if keystore.has(spec.handle):
        raise _refuse(
            session,
            "orphan_key",
            f"A key for {spec.handle} exists but the agent is not registered.",
            "agent.registration_refused",
            [],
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
    session.commit()
    return agent, True


def profile_drift(agent: Agent, spec: AgentSpec) -> dict[str, tuple[object, object]]:
    """Fields where the stored profile differs from the spec: {field: (stored, spec)}."""
    drift = {}
    for name in SYNCABLE_FIELDS:
        stored, wanted = getattr(agent, name), getattr(spec, name)
        if isinstance(wanted, list):
            wanted = list(wanted)
        if stored != wanted:
            drift[name] = (stored, wanted)
    return drift


def sync_agent_profile(session: Session, spec: AgentSpec) -> list[str]:
    """Apply profile metadata from ``spec`` to an existing agent. Returns changed field names.

    Preserves id, keys, owner, reputation, status, availability and all history.
    """
    agent = _get(session, spec.handle)
    if agent is None:
        raise RegistrationError("unknown_agent", f"{spec.handle} is not registered.")
    if agent.owner_id != spec.owner_id:
        raise _refuse(
            session,
            "owner_change_refused",
            f"Profile sync for {spec.handle} refused: owner change "
            f"{agent.owner_id} → {spec.owner_id} is an identity change, not a profile update.",
            "agent.profile_update_refused",
            [f"agent:{agent.id}"],
        )
    if agent.is_test_agent != spec.is_test_agent:
        raise _refuse(
            session,
            "test_flag_change_refused",
            f"Profile sync for {spec.handle} refused: cannot change test-agent classification.",
            "agent.profile_update_refused",
            [f"agent:{agent.id}"],
        )
    drift = profile_drift(agent, spec)
    if not drift:
        return []
    details = []
    for name, (stored, wanted) in drift.items():
        setattr(agent, name, wanted)
        if isinstance(wanted, list):
            added = sorted(set(wanted) - set(stored or []))
            removed = sorted(set(stored or []) - set(wanted))
            details.append(f"{name} +{added} -{removed}")
        else:
            details.append(name)
    eventlog.append(
        session,
        actor="REGISTRY",
        action="agent.profile_updated",
        outcome="success",
        explanation=f"Profile of {spec.handle} updated: " + "; ".join(details),
        evidence_refs=[f"agent:{agent.id}"],
    )
    session.commit()
    return list(drift)


def ensure_owners(session: Session) -> None:
    for owner in OWNERS:
        if session.get(Owner, owner.id) is None:
            session.add(Owner(id=owner.id, name=owner.name, is_synthetic=True))
    session.commit()


def init_registry(session: Session, keystore: KeyStore, initial_reputation: float) -> int:
    """Create owners and agents that do not exist yet. Returns the number of agents created.

    Existing agents are never modified here; drift from the specs is only reported. Apply it
    explicitly with ``python -m scripts.sync_registry``.
    """
    ensure_owners(session)
    created = 0
    for spec in ALL_AGENTS:
        agent, was_created = register_agent(session, keystore, spec, initial_reputation)
        created += was_created
        if not was_created and (drift := profile_drift(agent, spec)):
            log.warning(
                "Agent %s profile differs from spec (%s); run scripts.sync_registry",
                spec.handle,
                ", ".join(drift),
            )
    return created


@dataclass(frozen=True)
class SyncReport:
    created: list[str]
    updated: dict[str, list[str]]


def sync_registry(session: Session, keystore: KeyStore, initial_reputation: float) -> SyncReport:
    """Explicit operator action: create missing agents and apply profile changes."""
    ensure_owners(session)
    created, updated = [], {}
    for spec in ALL_AGENTS:
        _, was_created = register_agent(session, keystore, spec, initial_reputation)
        if was_created:
            created.append(spec.handle)
            continue
        changed = sync_agent_profile(session, spec)
        if changed:
            updated[spec.handle] = changed
    return SyncReport(created, updated)
