"""Deterministic permission checks. No LLM output is ever consulted here."""

from app.models import Agent

# Which permission scope each inter-agent message type requires from its sender.
MESSAGE_SCOPES: dict[str, str] = {
    "task.offer": "task:offer",
    "task.accept": "task:accept",
    "task.decline": "task:accept",
    "revision.request": "task:assign",
    "storyboard.submit": "artifact:write",
    "artifact.submit": "artifact:write",
    "verdict.issue": "verdict:write",
    "review.submit": "review:write",
}


class PermissionDenied(Exception):
    def __init__(self, agent_handle: str, scope: str, reason: str) -> None:
        super().__init__(f"{agent_handle} denied {scope}: {reason}")
        self.agent_handle = agent_handle
        self.scope = scope
        self.reason = reason


def check(agent: Agent, scope: str) -> str | None:
    """Return None if allowed, otherwise a short machine-readable denial reason."""
    if agent.status != "active":
        return "agent_suspended"
    if scope not in agent.permissions:
        return "missing_scope"
    return None


def require(agent: Agent, scope: str) -> None:
    reason = check(agent, scope)
    if reason is not None:
        raise PermissionDenied(agent.handle, scope, reason)


def scope_for_message(message_type: str) -> str | None:
    return MESSAGE_SCOPES.get(message_type)
