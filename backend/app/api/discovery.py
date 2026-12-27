from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.core.discovery import DiscoveryRequest, Weights, discover
from app.schemas import DiscoveryOut

router = APIRouter(prefix="/api/discovery", tags=["discovery"])


class DiscoveryPreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["producer", "verifier"] = "producer"
    creative_style: Literal["lifestyle", "product_showcase", "bold_typography"] | None = None
    video_format: Literal["9:16", "16:9"] | None = None
    include_test_agents: bool = False
    min_reputation: float | None = Field(None, ge=0, le=100)


@router.post("/preview", response_model=DiscoveryOut)
def preview(
    body: DiscoveryPreviewIn, request: Request, session: Annotated[Session, Depends(get_session)]
) -> DiscoveryOut:
    """Read-only ranking (nothing is assigned). The query itself is recorded for audit."""
    s = request.app.state.settings
    result = discover(
        session,
        DiscoveryRequest(
            role=body.role,
            creative_style=body.creative_style,
            video_format=body.video_format,
            include_test_agents=body.include_test_agents,
            success_prior=s.discovery_success_prior,
            min_reputation=(
                s.discovery_min_reputation if body.min_reputation is None else body.min_reputation
            ),
        ),
        weights=Weights(
            s.discovery_weight_fit,
            s.discovery_weight_reputation,
            s.discovery_weight_success,
            s.discovery_weight_workload,
        ),
        requested_by="OPERATOR",
        purpose="preview",
    )
    session.commit()
    return DiscoveryOut.from_result(result)
