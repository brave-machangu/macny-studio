from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.core.identity import KeyStore
from app.main import create_app, initialize

FIXED_TODAY = date(2026, 12, 27)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    # Never touch the real data/macny.db during tests.
    return Settings(data_dir=tmp_path / "data", ollama_url="http://127.0.0.1:9")


@pytest.fixture
def initialized(settings: Settings) -> tuple[sessionmaker[Session], KeyStore]:
    engine, factory, keystore = initialize(settings)
    yield factory, keystore
    engine.dispose()


@pytest.fixture
def session(initialized) -> Iterator[Session]:
    factory, _ = initialized
    with factory() as s:
        yield s


@pytest.fixture
def keystore(initialized) -> KeyStore:
    return initialized[1]


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as c:
        c.app.state.today = lambda: FIXED_TODAY
        yield c
