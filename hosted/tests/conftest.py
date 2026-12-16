from __future__ import annotations
from datetime import datetime, timezone
from collections.abc import Iterator
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.engine import make_url
from jm_hosted.main import create_app
from tests.p3_helpers import api_environment, migrated_url, db_client  # noqa: F401


@pytest.fixture(scope="session")
def recovery_postgres_url() -> str:
    """Prepare the explicitly authorized local PostgreSQL recovery database."""
    url = make_url("postgresql+asyncpg://postgres:postgres@localhost:5433/jm_test")
    if url.host not in {"localhost", "127.0.0.1"} or url.port != 5433 or url.database != "jm_test":
        pytest.fail("Recovery tests may only use the local jm_test database")
    maintenance = create_engine(url.set(drivername="postgresql+psycopg2", database="postgres"),
                                isolation_level="AUTOCOMMIT")
    try:
        try:
            with maintenance.connect() as connection:
                exists = connection.scalar(text("SELECT 1 FROM pg_database WHERE datname = :name"),
                                           {"name": "jm_test"})
                if not exists:
                    connection.exec_driver_sql("CREATE DATABASE jm_test")
        except SQLAlchemyError:
            pytest.skip("Recovery tests require local PostgreSQL at localhost:5433")
    finally:
        maintenance.dispose()
    return url.render_as_string(hide_password=False)

@pytest.fixture
def client(api_environment: None) -> Iterator[TestClient]:
    with TestClient(create_app(in_memory=True)) as client:
        yield client

@pytest.fixture
def headers() -> dict[str, str]:
    return {"X-API-Key": "demo-owner-a", "Idempotency-Key": str(uuid4())}

@pytest.fixture
def sample_space_config() -> dict:
    return {"name": "scheduling", "categories": ["routine", "warranty", "recall", "body", "diagnostic"], "actions": ["schedule_am", "schedule_pm", "next_day", "waitlist", "refer"], "factors": ["vehicle_age", "history", "tenure", "day", "tech", "duration"], "oracle_policy": "show_rate_v1"}

@pytest.fixture
def sample_score_input() -> dict:
    return {"reference": {"reference_id": "svc-apt-2024-03-15-001", "reference_tags": ["dealer_15000", "routine"]}, "category": "routine", "factors": {"vehicle_age": .8, "history": .3, "tenure": .9, "day": .1, "tech": .6, "duration": .4}}

@pytest.fixture
def frozen_clock() -> datetime:
    return datetime(2026,12,3,tzinfo=timezone.utc)

@pytest.fixture
def created_space(client: TestClient, headers: dict, sample_space_config: dict) -> str:
    response=client.post('/v1/spaces',headers=headers,json=sample_space_config)
    assert response.status_code==201, response.text
    return response.json()['id']
