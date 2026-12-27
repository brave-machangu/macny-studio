import dataclasses

import pytest
from sqlalchemy import select

from app.models import Agent, Event
from app.registry import service
from app.registry.service import RegistrationError, profile_drift, sync_agent_profile
from app.registry.specs import ALL_AGENTS


def spec(handle):
    return next(s for s in ALL_AGENTS if s.handle == handle)


def agent(session, handle):
    return session.execute(select(Agent).where(Agent.handle == handle)).scalar_one()


def test_sync_updates_profile_and_preserves_identity(session):
    nova = agent(session, "NOVA")
    nova.reputation = 61.5
    nova.capabilities = ["video.render"]  # simulate an old Phase 1 profile
    session.commit()
    before = (nova.id, nova.public_key, nova.key_fingerprint, nova.owner_id, nova.created_at)
    changed = sync_agent_profile(session, spec("NOVA"))
    assert changed == ["capabilities"]
    nova = agent(session, "NOVA")
    assert (
        nova.id,
        nova.public_key,
        nova.key_fingerprint,
        nova.owner_id,
        nova.created_at,
    ) == before
    assert nova.reputation == 61.5
    assert "specialty.lifestyle" in nova.capabilities
    ev = session.execute(select(Event).order_by(Event.seq.desc())).scalars().first()
    assert ev.action == "agent.profile_updated" and "specialty.lifestyle" in ev.explanation


def test_sync_is_idempotent(session):
    assert sync_agent_profile(session, spec("NOVA")) == []
    assert profile_drift(agent(session, "NOVA"), spec("NOVA")) == {}


def test_owner_change_is_refused_and_refusal_is_committed(settings, session):
    hijack = dataclasses.replace(spec("NOVA"), owner_id="owner-unknown-actor")
    with pytest.raises(RegistrationError) as exc:
        sync_agent_profile(session, hijack)
    assert exc.value.code == "owner_change_refused"
    # A completely separate connection sees the refusal: it was committed, not just flushed.
    from app.db import make_engine, make_session_factory

    other = make_session_factory(make_engine(settings.resolved_database_url))()
    ev = other.execute(select(Event).order_by(Event.seq.desc())).scalars().first()
    assert ev.action == "agent.profile_update_refused" and ev.outcome == "rejected"
    assert agent(other, "NOVA").owner_id == "owner-nova-motion"
    other.close()


def test_refusal_discards_callers_pending_changes(session, keystore):
    agent(session, "ATLAS").description = "uncommitted change"
    bad = dataclasses.replace(spec("NOVA"), owner_id="owner-unknown-actor")
    with pytest.raises(RegistrationError):
        sync_agent_profile(session, bad)
    session.expire_all()
    assert agent(session, "ATLAS").description != "uncommitted change"


def test_test_agent_flag_cannot_change(session):
    with pytest.raises(RegistrationError) as exc:
        sync_agent_profile(session, dataclasses.replace(spec("QUICKCUT"), is_test_agent=False))
    assert exc.value.code == "test_flag_change_refused"


def test_full_sync_adds_new_agents_without_touching_existing(settings, session, keystore):
    lumen = agent(session, "LUMEN")
    session.delete(lumen)
    session.commit()
    (settings.keys_dir / "lumen.pem").unlink()
    keys_before = {a.handle: a.public_key for a in session.query(Agent)}
    report = service.sync_registry(session, keystore, 50.0)
    assert report.created == ["LUMEN"] and report.updated == {}
    after = {a.handle: a.public_key for a in session.query(Agent)}
    assert {h: k for h, k in after.items() if h != "LUMEN"} == keys_before


def test_init_does_not_silently_apply_drift(settings, session, caplog):
    from app.main import initialize

    nova = agent(session, "NOVA")
    nova.capabilities = ["video.render"]
    session.commit()
    engine, factory, _ = initialize(settings)
    with factory() as s:
        assert agent(s, "NOVA").capabilities == ["video.render"]
    engine.dispose()
    assert "scripts.sync_registry" in caplog.text
