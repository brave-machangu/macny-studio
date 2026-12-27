"""FastAPI application factory."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date

from fastapi import FastAPI

from app.api import (
    agents,
    campaigns,
    discovery,
    events,
    health,
    orchestration,
    production,
    scenarios,
    trust,
    verification,
)
from app.config import Settings
from app.core.identity import KeyStore
from app.db import create_schema, make_engine, make_session_factory
from app.errors import install_error_handlers
from app.llm.client import LLMConfig, OllamaClient
from app.models import RenderJob
from app.production.manager import RenderManager
from app.production.orchestrator import recover_executions
from app.production.recovery import recover_interrupted
from app.production.verification import recover_verifications
from app.registry.service import init_registry

log = logging.getLogger("macny")


def initialize(settings: Settings):
    """Create data dir, schema and registry. Idempotent. Returns (engine, factory, keystore)."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(settings.resolved_database_url)
    create_schema(engine)
    factory = make_session_factory(engine)
    keystore = KeyStore(settings.keys_dir)
    with factory() as session:
        created = init_registry(session, keystore, settings.initial_reputation)
    log.info("Registry initialised (%d new agents).", created)
    return engine, factory, keystore


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine, factory, keystore = initialize(settings)
        app.state.settings = settings
        app.state.engine = engine
        app.state.session_factory = factory
        app.state.keystore = keystore
        app.state.today = date.today
        app.state.llm = OllamaClient(
            LLMConfig(
                base_url=settings.ollama_url,
                model=settings.ollama_model,
                timeout_seconds=settings.ollama_timeout_seconds,
                keep_alive=settings.ollama_keep_alive,
                temperature=settings.ollama_temperature,
                num_predict=settings.ollama_num_predict,
                max_attempts=settings.llm_max_attempts,
            )
        )
        app.state.recovery = recover_interrupted(factory, settings.data_dir)
        app.state.render_manager = RenderManager(app.state, settings.render_max_concurrency)
        app.state.verification_recovery = recover_verifications(app.state)
        app.state.execution_recovery = recover_executions(app.state)
        for job_id in app.state.verification_recovery["reassignment_renders"]:
            with factory() as s:
                cid = s.get(RenderJob, job_id).campaign_id
            app.state.render_manager.start(job_id, cid)
        yield
        await app.state.render_manager.shutdown()
        engine.dispose()

    app = FastAPI(title="MACNY Studio", version="0.1.0", lifespan=lifespan)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(agents.router)
    app.include_router(events.router)
    app.include_router(campaigns.router)
    app.include_router(discovery.router)
    app.include_router(production.router)
    app.include_router(verification.router)
    app.include_router(orchestration.router)
    app.include_router(trust.router)
    app.include_router(scenarios.router)

    @app.middleware("http")
    async def loopback_only(request, call_next):
        """No authentication exists, so refuse non-loopback clients (approval, cancel...)."""
        host = request.client.host if request.client else ""
        if not settings.allow_remote_clients and host not in (
            "127.0.0.1",
            "::1",
            "localhost",
            "testclient",
        ):
            from fastapi.responses import JSONResponse

            return JSONResponse(
                {"detail": {"code": "loopback_only", "message": "API is restricted to localhost"}},
                status_code=403,
            )
        return await call_next(request)

    return app


app = create_app()
