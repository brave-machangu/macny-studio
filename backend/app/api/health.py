import shutil
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.models import Agent
from app.schemas import HealthOut

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthOut)
async def health(request: Request, session: Annotated[Session, Depends(get_session)]) -> HealthOut:
    try:
        agents = session.execute(select(func.count()).select_from(Agent)).scalar_one()
        database = "ok"
    except Exception:  # noqa: BLE001 - report, don't crash the health probe
        agents, database = 0, "error"

    ollama = "unreachable"
    try:
        async with httpx.AsyncClient(timeout=1.0) as client:
            resp = await client.get(f"{request.app.state.settings.ollama_url}/api/version")
            ollama = "ok" if resp.status_code == 200 else f"http_{resp.status_code}"
    except httpx.HTTPError:
        pass

    return HealthOut(
        status="ok" if database == "ok" else "degraded",
        database=database,
        agents=agents,
        ffmpeg=shutil.which("ffmpeg") is not None,
        tesseract=shutil.which("tesseract") is not None,
        ollama=ollama,
    )
