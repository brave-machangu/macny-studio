import pytest
from sqlalchemy import select

from app.core import policy
from app.models import Agent


def _agent(session, handle) -> Agent:
    return session.execute(select(Agent).where(Agent.handle == handle)).scalar_one()


@pytest.mark.parametrize(
    ("handle", "scope", "allowed"),
    [
        ("ATLAS", "task:offer", True),
        ("ATLAS", "agents:discover", True),
        ("ATLAS", "verdict:write", False),
        ("NOVA", "artifact:write", True),
        ("NOVA", "verdict:write", False),
        ("SENTINEL", "verdict:write", True),
        ("SENTINEL", "artifact:write", False),
        ("MIMIC", "artifact:write", False),
        ("SHILL-1", "review:write", True),
        ("SHILL-1", "task:offer", False),
    ],
)
def test_permission_matrix(session, handle, scope, allowed):
    assert (policy.check(_agent(session, handle), scope) is None) is allowed


def test_suspended_agent_is_denied_everything(session):
    atlas = _agent(session, "ATLAS")
    atlas.status = "suspended"
    assert policy.check(atlas, "task:offer") == "agent_suspended"


def test_require_raises_permission_denied(session):
    with pytest.raises(policy.PermissionDenied) as exc:
        policy.require(_agent(session, "SENTINEL"), "artifact:write")
    assert exc.value.reason == "missing_scope"


def test_every_message_type_maps_to_a_scope():
    assert policy.scope_for_message("verdict.issue") == "verdict:write"
    assert policy.scope_for_message("made.up") is None
