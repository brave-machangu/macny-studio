from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_session
from app.models import Agent
from app.schemas import AgentOut

router = APIRouter(prefix="/api/agents", tags=["agents"])


@router.get("", response_model=list[AgentOut])
def list_agents(
    session: Annotated[Session, Depends(get_session)],
    include_test: bool = Query(True, description="Include synthetic adversarial test agents"),
    capability: str | None = Query(None),
) -> list[Agent]:
    stmt = (
        select(Agent).options(joinedload(Agent.owner)).order_by(Agent.is_test_agent, Agent.handle)
    )
    if not include_test:
        stmt = stmt.where(Agent.is_test_agent.is_(False))
    agents = list(session.execute(stmt).scalars())
    if capability:
        agents = [a for a in agents if capability in a.capabilities]
    return agents


@router.get("/{agent_ref}", response_model=AgentOut)
def get_agent(agent_ref: str, session: Annotated[Session, Depends(get_session)]) -> Agent:
    """Look up an agent by id, or by handle (case-insensitive)."""
    agent = (
        session.get(Agent, agent_ref)
        or session.execute(
            select(Agent).where(Agent.handle == agent_ref.upper())
        ).scalar_one_or_none()
    )
    if agent is None:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_ref}' not found")
    return agent
