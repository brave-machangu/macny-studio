import os
import stat

import pytest
from sqlalchemy import func, select

from app.core.eventlog import verify_chain
from app.main import initialize
from app.models import Agent, Event, Owner
from app.registry.service import RegistrationError, register_agent
from app.registry.specs import ALL_AGENTS, PRIMARY_AGENTS, TEST_AGENTS, AgentSpec

EXPECTED = {
    "ATLAS", "NOVA", "SENTINEL", "LUMEN", "ORBIT",
    "MIMIC", "SHILL-1", "SHILL-2", "SHILL-3", "QUICKCUT",
}  # fmt: skip


def _count(session, model) -> int:
    return session.execute(select(func.count()).select_from(model)).scalar_one()


def test_database_initialization_creates_all_agents(session):
    agents = list(session.execute(select(Agent)).scalars())
    assert {a.handle for a in agents} == EXPECTED
    assert _count(session, Owner) == 8


def test_every_profile_has_required_fields(session):
    for agent in session.execute(select(Agent)).scalars():
        assert agent.id and agent.display_name and agent.owner_id
        assert isinstance(agent.capabilities, list) and isinstance(agent.permissions, list)
        assert agent.available is True and agent.status == "active"
        assert agent.public_key and agent.key_fingerprint
        assert agent.reputation == 50.0
        assert agent.created_at.endswith("Z")


def test_identities_and_owners_are_distinct_for_primary_agents(session):
    primary = [a for a in session.execute(select(Agent)).scalars() if not a.is_test_agent]
    assert len(primary) == 5
    assert len({a.id for a in primary}) == 5
    assert len({a.public_key for a in primary}) == 5
    assert len({a.owner_id for a in primary}) == 5


def test_test_agents_are_flagged_and_separate_from_primary(session):
    flags = {a.handle: a.is_test_agent for a in session.execute(select(Agent)).scalars()}
    assert all(not flags[s.handle] for s in PRIMARY_AGENTS)
    assert all(flags[s.handle] for s in TEST_AGENTS)
    primary_owners = {s.owner_id for s in PRIMARY_AGENTS}
    assert primary_owners.isdisjoint({s.owner_id for s in TEST_AGENTS})


def test_repeated_initialization_is_idempotent(settings, initialized):
    factory, _ = initialized
    with factory() as s:
        before = (_count(s, Agent), _count(s, Event), [a.public_key for a in s.query(Agent)])
    engine, factory2, _ = initialize(settings)
    engine2, factory3, _ = initialize(settings)
    with factory3() as s:
        after = (_count(s, Agent), _count(s, Event), [a.public_key for a in s.query(Agent)])
        assert verify_chain(s).ok
    engine.dispose()
    engine2.dispose()
    assert before == after
    assert before[1] == len(ALL_AGENTS)  # one agent.registered event per agent, no duplicates


def test_registry_persists_across_restart(settings, initialized):
    factory, _ = initialized
    with factory() as s:
        nova_id = s.execute(select(Agent.id).where(Agent.handle == "NOVA")).scalar_one()
    engine, factory2, _ = initialize(settings)  # fresh engine = simulated restart
    with factory2() as s:
        assert s.execute(select(Agent.id).where(Agent.handle == "NOVA")).scalar_one() == nova_id
    engine.dispose()


def test_private_keys_are_files_with_owner_only_permissions(settings, initialized):
    keys = sorted(settings.keys_dir.glob("*.pem"))
    assert len(keys) == len(ALL_AGENTS)
    assert stat.S_IMODE(os.stat(settings.keys_dir).st_mode) == 0o700
    for key in keys:
        assert stat.S_IMODE(os.stat(key).st_mode) == 0o600


def test_registry_key_mismatch_is_detected(settings, session, keystore):
    nova = session.execute(select(Agent).where(Agent.handle == "NOVA")).scalar_one()
    nova.public_key = session.execute(
        select(Agent.public_key).where(Agent.handle == "ATLAS")
    ).scalar_one()
    session.commit()
    spec = next(s for s in ALL_AGENTS if s.handle == "NOVA")
    with pytest.raises(RegistrationError) as exc:
        register_agent(session, keystore, spec, 50.0)
    assert exc.value.code == "key_mismatch"


def test_new_agent_registration_and_event(session, keystore):
    spec = AgentSpec(
        handle="PIXEL",
        display_name="Pixel",
        role="video_producer",
        owner_id="owner-nova-motion",
        description="extra",
        capabilities=["video.render"],
        permissions=["task:accept"],
    )
    agent, created = register_agent(session, keystore, spec, 50.0)
    session.commit()
    assert created and agent.handle == "PIXEL"
    last = session.execute(select(Event).order_by(Event.seq.desc())).scalars().first()
    assert last.action == "agent.registered" and f"agent:{agent.id}" in last.evidence_refs


@pytest.mark.parametrize("handle", ["N0VA", "nova", "At1as", "SENT1NEL", "N-O-V-A"])
def test_lookalike_handles_are_refused(settings, session, keystore, handle):
    keys_before = sorted(settings.keys_dir.glob("*.pem"))
    nova_key = keystore.public_key("NOVA")
    spec = AgentSpec(handle, "Imposter", "x", "owner-unknown-actor", "", [], [])
    with pytest.raises(RegistrationError) as exc:
        register_agent(session, keystore, spec, 50.0)
    assert exc.value.code == "handle_confusable"
    # No key was created and no existing key was touched.
    assert sorted(settings.keys_dir.glob("*.pem")) == keys_before
    assert keystore.public_key("NOVA") == nova_key
    session.commit()
    refused = session.execute(select(Event).order_by(Event.seq.desc())).scalars().first()
    assert refused.action == "agent.registration_refused" and refused.outcome == "rejected"


def test_unknown_owner_is_refused(session, keystore):
    spec = AgentSpec("ORPHAN", "Orphan", "x", "owner-does-not-exist", "", [], [])
    with pytest.raises(RegistrationError) as exc:
        register_agent(session, keystore, spec, 50.0)
    assert exc.value.code == "unknown_owner"
