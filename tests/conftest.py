"""Shared pytest fixtures (pytest finds this file automatically).

By default the tests use an in-memory SQLite database, so they run without
Docker. To run them against PostgreSQL instead, set TEST_DATABASE_URL, e.g.
    $env:TEST_DATABASE_URL = "postgresql+psycopg://paypilot:paypilot@localhost:5432/paypilot"
Note: that drops and recreates the PayPilot tables in that database.
"""

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.connection import get_db
from app.database.models import Base
from app.main import app
from scripts.generate_data import build_dataset
from scripts.seed_db import load_dataset

EXTRA_TRANSACTIONS = 10


@pytest.fixture(scope="session")
def dataset() -> dict:
    return build_dataset(extra=EXTRA_TRANSACTIONS)


@pytest.fixture(scope="session")
def engine(dataset: dict) -> Iterator[Engine]:
    url = os.getenv("TEST_DATABASE_URL")
    if url:
        engine = create_engine(url)
    else:
        # One shared in-memory connection, so every session sees the same data.
        engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        load_dataset(session, dataset)
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(engine: Engine) -> Iterator[TestClient]:
    """An HTTP client for the API, wired to the test database instead of the real one."""
    TestSession = sessionmaker(bind=engine)

    def override_get_db() -> Iterator[Session]:
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
