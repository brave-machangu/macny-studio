import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.campaigns import service
from app.core import eventlog
from app.models import Artifact, Campaign, CampaignPlan, RenderJob
from app.production.pipeline import file_sha256

router = APIRouter(tags=["production"])
UNVERIFIED_NOTICE = (
    "UNVERIFIED: this artifact has not been approved by the independent verifier. "
    "It must not be published or released."
)
NOTICES = {
    "verified": "PREVIEW: passed independent verification, awaiting human approval. Not released.",
    "needs_review": "PREVIEW: verification was inconclusive; human review required. Not released.",
    "failed": "FAILED independent verification: must not be published or released.",
    "approved": "PREVIEW copy. Approved by a human; the released file is served by /release.",
    "rejected_by_human": "REJECTED by a human reviewer: must not be published or released.",
}


def notice_for(status: str) -> str:
    return NOTICES.get(status, UNVERIFIED_NOTICE)


class RenderJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    campaign_id: str
    plan_id: str
    producer_id: str
    status: str
    error: str | None
    artifact_id: str | None
    created_at: str
    started_at: str | None
    finished_at: str | None


class ArtifactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    campaign_id: str
    producer_id: str
    created_at: str
    file_path: str
    sha256: str
    size_bytes: int
    width: int
    height: int
    duration_seconds: float
    fps: float
    codec: str
    render_ms: int
    template_id: str
    verification_status: str
    manifest_sha256: str
    submission_message_id: str | None
    notice: str = ""
    manifest: dict | None = None


class CancelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field("operator request", min_length=3, max_length=200)


def _artifact_out(a: Artifact, with_manifest: bool) -> ArtifactOut:
    out = ArtifactOut.model_validate(a)
    out.notice = notice_for(a.verification_status)
    out.manifest = a.manifest if with_manifest else None
    return out


def _campaign(session: Session, campaign_id: str) -> Campaign:
    c = session.get(Campaign, campaign_id)
    if c is None:
        raise HTTPException(404, f"Campaign '{campaign_id}' not found")
    return c


@router.post("/api/campaigns/{campaign_id}/render", response_model=RenderJobOut, status_code=202)
async def start_render(
    campaign_id: str, request: Request, session: Annotated[Session, Depends(get_session)]
) -> RenderJob:
    """Queue rendering by the producer that discovery selected in the current plan."""
    manager = request.app.state.render_manager
    campaign = _campaign(session, campaign_id)
    if manager.active_job_for(campaign_id):
        raise service.CampaignError("render_in_progress", "A render job is already running")
    if campaign.status not in ("planned", "render_failed"):
        raise service.CampaignError(
            "illegal_transition", f"Cannot render a campaign in status '{campaign.status}'"
        )
    plan = session.execute(
        select(CampaignPlan).where(
            CampaignPlan.campaign_id == campaign_id, CampaignPlan.is_current.is_(True)
        )
    ).scalar_one_or_none()
    if plan is None or plan.producer_id is None or plan.verifier_id is None:
        raise service.CampaignError("plan_incomplete", "Plan has no selected producer/verifier")
    service.transition(session, campaign, "rendering", "OPERATOR")
    job = RenderJob(campaign_id=campaign_id, plan_id=plan.id, producer_id=plan.producer_id)
    session.add(job)
    session.flush()
    eventlog.append(
        session,
        actor="OPERATOR",
        action="render.queued",
        outcome="queued",
        explanation=f"Render requested; producer from plan v{plan.plan_version}.",
        evidence_refs=[f"render_job:{job.id}", f"plan:{plan.id}"],
        campaign_id=campaign_id,
    )
    session.commit()
    manager.start(job.id, campaign_id)
    return job


@router.get("/api/render-jobs/{job_id}", response_model=RenderJobOut)
def get_job(job_id: str, session: Annotated[Session, Depends(get_session)]) -> RenderJob:
    job = session.get(RenderJob, job_id)
    if job is None:
        raise HTTPException(404, "Render job not found")
    return job


@router.get("/api/campaigns/{campaign_id}/artifacts", response_model=list[ArtifactOut])
def list_artifacts(
    campaign_id: str, session: Annotated[Session, Depends(get_session)]
) -> list[ArtifactOut]:
    _campaign(session, campaign_id)
    rows = session.execute(
        select(Artifact).where(Artifact.campaign_id == campaign_id).order_by(Artifact.created_at)
    ).scalars()
    return [_artifact_out(a, False) for a in rows]


@router.get("/api/artifacts/{artifact_id}", response_model=ArtifactOut)
def get_artifact(
    artifact_id: str, session: Annotated[Session, Depends(get_session)]
) -> ArtifactOut:
    a = session.get(Artifact, artifact_id)
    if a is None:
        raise HTTPException(404, "Artifact not found")
    return _artifact_out(a, True)


@router.get("/api/artifacts/{artifact_id}/preview")
async def preview(
    artifact_id: str, request: Request, session: Annotated[Session, Depends(get_session)]
) -> FileResponse:
    """Stream the MP4 for review. Marked unverified; integrity is re-checked before serving."""
    a = session.get(Artifact, artifact_id)
    if a is None:
        raise HTTPException(404, "Artifact not found")
    path = request.app.state.settings.data_dir / a.file_path
    if not path.is_file():
        raise HTTPException(404, "Artifact file is missing")
    digest = await asyncio.to_thread(file_sha256, path)
    if digest != a.sha256:
        eventlog.append(
            session,
            actor="SYSTEM",
            action="artifact.integrity_failed",
            outcome="rejected",
            explanation="Stored file no longer matches its digest.",
            evidence_refs=[f"artifact:{a.id}"],
            campaign_id=a.campaign_id,
        )
        session.commit()
        raise service.CampaignError("integrity_failure", "Artifact file digest mismatch")
    return FileResponse(
        path,
        media_type="video/mp4",
        headers={
            "X-Verification-Status": a.verification_status,
            "X-MACNY-Notice": notice_for(a.verification_status),
            "Cache-Control": "no-store",
        },
    )


@router.post("/api/campaigns/{campaign_id}/cancel")
async def cancel(
    campaign_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    body: CancelIn | None = None,
) -> dict:
    reason = body.reason if body else "operator request"
    campaign = _campaign(session, campaign_id)
    if campaign.status not in service.CANCELLABLE:
        raise service.CampaignError(
            "illegal_transition", f"Cannot cancel a campaign in status '{campaign.status}'"
        )
    previous = campaign.status
    service.transition(session, campaign, "cancelled", "OPERATOR")
    eventlog.append(
        session,
        actor="OPERATOR",
        action="campaign.cancelled",
        outcome="cancelled",
        explanation=f"Cancelled by operator from '{previous}': {reason}",
        evidence_refs=[f"campaign:{campaign_id}"],
        campaign_id=campaign_id,
    )
    session.commit()
    job_cancelled = await request.app.state.render_manager.cancel_campaign(campaign_id)
    return {
        "campaign_id": campaign_id,
        "status": "cancelled",
        "previous_status": previous,
        "render_job_cancelled": job_cancelled,
    }
