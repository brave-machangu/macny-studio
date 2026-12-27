"""FastAPI application factory."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import agents, events, health
from app.config import Settings
from app.core.identity import KeyStore
from app.db import create_schema, make_engine, make_session_factory
from app.errors import install_error_handlers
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
        yield
        engine.dispose()

    app = FastAPI(title="MACNY Studio", version="0.1.0", lifespan=lifespan)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(agents.router)
    app.include_router(events.router)
    return app


app = create_app()
