import os
from typing import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

# Ensure test environment
os.environ["APP_ENV"] = "testing"
os.environ["APP_DEBUG"] = "true"  # routes are fixed at import; never follow a local .env
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from app.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.worker.redis import get_redis_client, reset_redis_client

# Test SQLite in-memory engine
test_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


@pytest.fixture(scope="session")
def setup_test_db():
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def db_session(setup_test_db) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = TestingSessionLocal(bind=connection)

    yield session

    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture(autouse=True)
def clean_redis():
    reset_redis_client()
    client = get_redis_client()
    if hasattr(client, "flushall"):
        client.flushall()
    yield


@pytest.fixture
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    def override_get_settings():
        return Settings(
            APP_ENV="testing",
            APP_DEBUG=True,
            APP_URL="",  # never inherit a real public URL from .env
            DATABASE_URL="sqlite:///:memory:",
            WEBHOOK_SECRET_GLOBAL="test_global_secret_123",
            SECRET_KEY="test_secret_key_at_least_32_characters_long",
        )

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = override_get_settings

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
