from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.atlas import Atlas
from app.api.deps import get_session
from app.campaigns import service
from app.campaigns.schemas import (
    CampaignCreate,
    CampaignEditRequest,
    CampaignFactsOut,
    CampaignOut,
    CampaignVersionCreate,
)
from app.core.discovery import Weights
from app.models import Agent, Campaign, CampaignPlan
from app.schemas import PlanOut

router = APIRouter(prefix="/api/campaigns", tags=["campaigns"])
PLANNER_CAPABILITY = "campaign.plan"


def to_out(c: Campaign) -> CampaignOut:
    facts = service.facts_of(c)
    return CampaignOut(
        id=c.id,
        version=c.version,
        parent_campaign_id=c.parent_campaign_id,
        status=c.status,
        locked=c.locked,
        objective=c.objective,
        target_audience=c.target_audience,
        brand_colors=c.brand_colors,
        duration_seconds=c.duration_seconds,
        video_format=c.video_format,
        creative_style=c.creative_style,
        created_at=c.created_at,
        facts=CampaignFactsOut(
            canonical=facts.to_canonical_dict(),
            formatted=facts.placeholders(),
            approved_claims=facts.approved_claims(),
            sha256=c.facts_sha256,
            integrity_ok=facts.sha256() == c.facts_sha256,
        ),
    )


def _today(request: Request) -> date:
    return request.app.state.today()


def _get(session: Session, campaign_id: str) -> Campaign:
    c = session.get(Campaign, campaign_id)
    if c is None:
        raise HTTPException(404, f"Campaign '{campaign_id}' not found")
    return c


@router.post("", response_model=CampaignOut, status_code=201)
def create(
    brief: CampaignCreate, request: Request, session: Annotated[Session, Depends(get_session)]
) -> CampaignOut:
    return to_out(service.create_campaign(session, brief, today=_today(request)))


@router.get("", response_model=list[CampaignOut])
def list_all(session: Annotated[Session, Depends(get_session)]) -> list[CampaignOut]:
    return [to_out(c) for c in service.list_campaigns(session)]


@router.get("/{campaign_id}", response_model=CampaignOut)
def get_one(campaign_id: str, session: Annotated[Session, Depends(get_session)]) -> CampaignOut:
    return to_out(_get(session, campaign_id))


@router.patch("/{campaign_id}", status_code=409)
def edit(
    campaign_id: str, body: CampaignEditRequest, session: Annotated[Session, Depends(get_session)]
) -> None:
    """Facts of submitted campaigns are immutable: the attempt is refused and recorded."""
    c = _get(session, campaign_id)
    raise service.refuse_edit(session, c, sorted((body.model_extra or {}).keys()) or ["(none)"])


@router.post("/{campaign_id}/versions", response_model=CampaignOut, status_code=201)
def new_version(
    campaign_id: str,
    body: CampaignVersionCreate,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> CampaignOut:
    parent = _get(session, campaign_id)
    return to_out(service.create_version(session, parent, body.changes, today=_today(request)))


def _planner(session: Session) -> Agent:
    """The coordinating agent is whoever holds campaign.plan (not a partner selection)."""
    agents = session.execute(
        select(Agent)
        .where(Agent.status == "active", Agent.is_test_agent.is_(False))
        .order_by(Agent.handle)
    ).scalars()
    planners = [a for a in agents if PLANNER_CAPABILITY in a.capabilities]
    if not planners:
        raise HTTPException(503, "No active planning agent is registered")
    return planners[0]


@router.post("/{campaign_id}/plan", response_model=PlanOut, status_code=201)
async def plan(
    campaign_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    scenario: Literal["bad_work", "probation"] | None = None,
) -> PlanOut:
    """Plan with ATLAS. ``scenario=bad_work`` is the controlled incorrect-work demo: only
    synthetic test agents are eligible as producer (labelled in the plan and the ledger)."""
    campaign = _get(session, campaign_id)
    settings = request.app.state.settings
    atlas = Atlas(
        session,
        _planner(session),
        request.app.state.llm,
        Weights(
            settings.discovery_weight_fit,
            settings.discovery_weight_reputation,
            settings.discovery_weight_success,
            settings.discovery_weight_workload,
        ),
        settings.discovery_min_reputation,
        settings.discovery_success_prior,
    )
    try:
        result = await atlas.plan(campaign, scenario=scenario)
    except service.CampaignError as exc:
        if exc.code in ("illegal_transition",):
            raise
        _mark_failed(session, campaign_id)
        raise
    except Exception:
        _mark_failed(session, campaign_id)
        raise
    return PlanOut.from_row(result)


def _mark_failed(session: Session, campaign_id: str) -> None:
    session.rollback()
    c = session.get(Campaign, campaign_id)
    if c is not None and c.status in ("planning", "discovering"):
        service.transition_if(session, c.id, c.status, "planning_failed", "SYSTEM")
        session.commit()


@router.get("/{campaign_id}/plan", response_model=PlanOut)
def get_plan(campaign_id: str, session: Annotated[Session, Depends(get_session)]) -> PlanOut:
    _get(session, campaign_id)
    row = session.execute(
        select(CampaignPlan).where(
            CampaignPlan.campaign_id == campaign_id, CampaignPlan.is_current.is_(True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "Campaign has no plan yet")
    return PlanOut.from_row(row)
