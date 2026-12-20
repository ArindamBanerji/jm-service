from __future__ import annotations
from datetime import datetime, timezone
from collections.abc import Iterator
from itertools import count
from uuid import uuid4
from typing import Any
import os
import time
import pytest
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.engine import make_url
from jm_hosted.main import create_app
from tests.p3_helpers import api_environment, migrated_url, db_client  # noqa: F401


def pytest_configure(config: pytest.Config) -> None:
    """Register markers used by the live deep-learning suite."""
    config.addinivalue_line("markers", "slow: exercises a multi-decision live lifecycle")


DEEP_SPACE_CONFIG: dict[str, Any] = {
    "name": "rl-deep",
    "categories": ["routine", "monitor", "escalate"],
    "actions": ["a", "b", "c"],
    "factors": ["risk", "cost", "urgency", "history", "duration", "tenure"],
    "oracle_policy": "nearest",
}


_reference_ids = count(1)
_idempotency_ids = count(1)
_evi_counter = 0
_space_counter = 0


def _next_evi() -> str:
    global _evi_counter
    _evi_counter += 1
    return f"evi-{_evi_counter:06d}"


def _next_space_name() -> str:
    global _space_counter
    _space_counter += 1
    return f"rl-deep-space-{_space_counter:04d}"


def _deep_headers() -> dict[str, str]:
    key = os.environ.get("JM_TEST_API_KEY", "")
    if key.startswith("Bearer "):
        return {"Authorization": key}
    return {"X-API-Key": key}


def _deep_idempotency() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid4())}


@pytest.fixture
def jm_client() -> Iterator[httpx.Client]:
    """HTTP client for the externally running JM test service."""
    if not os.environ.get("JM_TEST_API_KEY"):
        pytest.skip("JM_TEST_API_KEY is required for the live RL deep suite")
    with httpx.Client(
        base_url=os.environ.get("JM_TEST_BASE_URL", "http://localhost:8000"),
        headers=_deep_headers(),
        timeout=60.0,
        trust_env=False,
    ) as client:
        yield client


def score_one(
    client: httpx.Client,
    space_id: str,
    factors: dict[str, float] | None = None,
    category: str = "routine",
) -> dict[str, Any]:
    """Score one decision with a unique reference and idempotency key."""
    reference_id = f"rl-deep-{next(_reference_ids):06d}"
    response = client.post(
        f"/v1/spaces/{space_id}/score",
        headers=_deep_idempotency(),
        json={
            "reference": {"reference_id": reference_id},
            "category": category,
            "factors": factors or {name: 0.5 for name in DEEP_SPACE_CONFIG["factors"]},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def verify_one(
    client: httpx.Client,
    space_id: str,
    receipt_id: str,
    action: str,
) -> dict[str, Any]:
    """Verify one receipt using the skew-safe Z timestamp format."""
    time.sleep(1)
    response = client.post(
        f"/v1/spaces/{space_id}/verify",
        headers=_deep_idempotency(),
        json={
            "receipt_id": receipt_id,
            "executed_action": action,
            "observed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "evidence_id": _next_evi(),
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def feedback_one(
    client: httpx.Client,
    space_id: str,
    receipt_id: str,
    correct_action: str,
) -> httpx.Response:
    """Submit one explicit expert correction."""
    return client.post(
        f"/v1/spaces/{space_id}/feedback",
        headers=_deep_idempotency(),
        json={"receipt_id": receipt_id, "correct_action": correct_action},
    )


def get_gate(client: httpx.Client, space_id: str) -> dict[str, Any]:
    """Fetch the conservation gate for a space."""
    response = client.get(f"/v1/spaces/{space_id}/gate")
    assert response.status_code == 200, response.text
    return response.json()


def _delete_all_spaces(client: httpx.Client) -> None:
    """Best-effort cleanup for the free-tier one-space tenant limit."""
    try:
        response = client.get("/v1/spaces")
        if response.status_code != 200:
            return
        spaces = response.json().get("items", [])
        for space in spaces:
            try:
                client.delete(f"/v1/spaces/{space['id']}")
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
    except httpx.HTTPError:
        pass


@pytest.fixture(autouse=True, scope="module")
def cleanup_rl_deep_spaces(request: pytest.FixtureRequest) -> Iterator[None]:
    """Remove stale live TB-1 spaces before and after its module runs."""
    if not request.module.__name__.endswith("test_rl_deep") or not os.environ.get("JM_TEST_API_KEY"):
        yield
        return
    with httpx.Client(
        base_url=os.environ.get("JM_TEST_BASE_URL", "http://localhost:8000"),
        headers=_deep_headers(),
        timeout=60.0,
        trust_env=False,
    ) as client:
        _delete_all_spaces(client)
        yield
        _delete_all_spaces(client)


@pytest.fixture
def fresh_space(jm_client: httpx.Client) -> Iterator[str]:
    """Create and clean up a fresh live RL space."""
    _delete_all_spaces(jm_client)
    response = jm_client.post(
        "/v1/spaces", headers=_deep_idempotency(), json={**DEEP_SPACE_CONFIG, "name": _next_space_name()}
    )
    if response.status_code == 409:
        _delete_all_spaces(jm_client)
        response = jm_client.post(
            "/v1/spaces", headers=_deep_idempotency(),
            json={**DEEP_SPACE_CONFIG, "name": _next_space_name()},
        )
    assert response.status_code == 201, response.text
    space_id = str(response.json()["id"])
    try:
        yield space_id
    finally:
        try:
            jm_client.delete(f"/v1/spaces/{space_id}")
        except httpx.HTTPError:
            pass


@pytest.fixture
def open_gate_space(jm_client: httpx.Client, fresh_space: str) -> str:
    """Create a fresh space and open its routine category gate."""
    for _ in range(30):
        scored = score_one(jm_client, fresh_space)
        verify_one(jm_client, fresh_space, str(scored["receipt_id"]), str(scored["action"]))
    gate = get_gate(jm_client, fresh_space)
    routine = next(item for item in gate["categories"] if item["category"] == "routine")
    assert routine["status"] == "OPEN", gate
    return fresh_space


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
    return {"X-API-Key": "demo-owner-a", **_deep_idempotency()}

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
