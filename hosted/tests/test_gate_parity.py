from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, cast
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, insert, select, update

from jm_hosted.db.models import observations, spaces
from jm_hosted.main import create_app
from jm_hosted.storage.flows import _qualification_records
from jm_hosted.routers.regime import _regime_meta
from tests.p2_helpers import score_case, verify_case
from tests.p3_helpers import score as db_score, tenant


HEADERS = {"X-API-Key": "demo-owner-a"}
CONFIG = {"name": "parity", "categories": ["routine"], "actions": ["do", "wait"],
          "factors": ["age"], "oracle_policy": "fixture"}


def _db_setup(client: TestClient) -> tuple[str, dict[str, str], str]:
    tenant_id, headers = tenant(client)
    response = client.post("/v1/spaces", headers=headers, json=CONFIG)
    assert response.status_code == 201, response.text
    return response.json()["id"], headers, tenant_id


def _db_verify(client: TestClient, space_id: str, headers: dict[str, str],
               score: dict[str, Any], evidence_id: str | None = None) -> dict[str, Any]:
    evidence_id = evidence_id or f"evidence_{uuid4()}"
    observed_at = datetime.now(timezone.utc)
    response = client.post(f"/v1/spaces/{space_id}/verify", headers=headers, json={
        "receipt_id": score["receipt_id"], "evidence_id": evidence_id,
        "observed_at": observed_at.isoformat(), "executed_action": score["action"],
    })
    assert response.status_code == 200, response.text
    return response.json()


def _insert_regime(migrated_url: str, tenant_id: str, space_id: str, *, category: str = "routine") -> UUID:
    event_id = uuid4()
    engine = create_engine(migrated_url)
    with engine.begin() as connection:
        connection.execute(insert(_regime_meta).values(
            id=str(event_id), tenant_id=tenant_id, space_id=space_id, detected_at=datetime.now(timezone.utc),
            regime_type="accuracy_drop", severity="high", evidence={"source": "test"}, category=category))
    engine.dispose()
    return event_id


def test_memory_path_closes_on_regime_shift(client: TestClient, headers: dict[str, str],
                                            created_space: str,
                                            sample_score_input: dict[str, Any]) -> None:
    scores = [score_case(client, created_space, headers, sample_score_input) for _ in range(20)]
    for score in scores:
        verify_case(client, created_space, headers, sample_score_input, score)
    app = cast(FastAPI, client.app)
    before = app.state.spaces[("tenant-a", UUID(created_space))].revision
    app.state.regime_closed.add(("tenant-a", UUID(created_space), "routine"))
    score = score_case(client, created_space, headers, sample_score_input)
    _, result = verify_case(client, created_space, headers, sample_score_input, score)
    assert result["gate"]["status"] == "CLOSED" and not result["learned"]
    assert result["revision"] == before


def test_db_path_closes_on_persisted_regime_shift(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, tenant_id = _db_setup(db_client)
    scores = [db_score(db_client, headers, space_id, .5) for _ in range(20)]
    for score in scores:
        result = _db_verify(db_client, space_id, headers, score)
    assert result["gate"]["status"] == "OPEN" and result["learned"]
    _insert_regime(migrated_url, tenant_id, space_id)
    blocked = _db_verify(db_client, space_id, headers, db_score(db_client, headers, space_id, .5))
    assert blocked["gate"]["status"] == "CLOSED" and not blocked["learned"]


def test_memory_path_rejects_learning_while_closed(client: TestClient, created_space: str,
                                                    sample_score_input: dict[str, Any]) -> None:
    memory_scores = [score_case(client, created_space, HEADERS, sample_score_input) for _ in range(20)]
    for score in memory_scores:
        verify_case(client, created_space, HEADERS, sample_score_input, score)
    cast(FastAPI, client.app).state.regime_closed.add(("tenant-a", UUID(created_space), "routine"))
    _, memory_result = verify_case(client, created_space, HEADERS, sample_score_input,
                                   score_case(client, created_space, HEADERS, sample_score_input))
    assert not memory_result["learned"]


def test_db_path_returns_closed_gate_response(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, tenant_id = _db_setup(db_client)
    _insert_regime(migrated_url, tenant_id, space_id)
    db_result = _db_verify(db_client, space_id, headers, db_score(db_client, headers, space_id, .5))
    assert db_result["gate"]["status"] == "CLOSED"


def test_restart_preserves_db_closure(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, tenant_id = _db_setup(db_client)
    event_id = _insert_regime(migrated_url, tenant_id, space_id)
    first = _db_verify(db_client, space_id, headers, db_score(db_client, headers, space_id, .5))
    with TestClient(create_app()) as restarted:
        score = db_score(restarted, headers, space_id, .5)
        second = _db_verify(restarted, space_id, headers, score)
    assert event_id and first["gate"]["status"] == second["gate"]["status"] == "CLOSED"
    assert not first["learned"] and not second["learned"]


def test_requalification_and_regime_resolution_reopen_db_gate(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, tenant_id = _db_setup(db_client)
    event_id = _insert_regime(migrated_url, tenant_id, space_id)
    engine = create_engine(migrated_url)
    with engine.begin() as connection:
        now = datetime.now(timezone.utc)
        connection.execute(insert(_qualification_records).values(
            id=str(uuid4()), tenant_id=tenant_id, space_id=space_id, qualification_type="post_regime",
            started_at=now, completed_at=now, status="passed", metrics={"routine": {"verified": 20, "accuracy": 1.0}}))
        connection.execute(update(_regime_meta).where(_regime_meta.c.id == str(event_id)).values(
            resolved_at=now, resolution="adapted"))
    engine.dispose()
    result: dict[str, Any] = {}
    for _ in range(20):
        result = _db_verify(db_client, space_id, headers, db_score(db_client, headers, space_id, .5))
    assert result["gate"]["status"] == "OPEN" and result["learned"]


def test_duplicate_receipt_creates_one_observation(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, tenant_id = _db_setup(db_client)
    score = db_score(db_client, headers, space_id, .5)
    _db_verify(db_client, space_id, headers, score, "duplicate")
    replay = db_client.post(f"/v1/spaces/{space_id}/verify", headers=headers, json={
        "receipt_id": score["receipt_id"], "evidence_id": "duplicate",
        "observed_at": datetime.now(timezone.utc).isoformat(), "executed_action": score["action"],
    })
    assert replay.status_code == 409
    engine = create_engine(migrated_url)
    with engine.connect() as connection:
        count = connection.scalar(select(func.count()).select_from(observations).where(
            observations.c.receipt_id == score["receipt_id"]))
    engine.dispose()
    assert count == 1

def test_admin_force_close_is_honored_in_db_path(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, tenant_id = _db_setup(db_client)
    cast(FastAPI, db_client.app).state.admin_gate_closed = {(tenant_id, UUID(space_id), "routine")}
    result = _db_verify(db_client, space_id, headers, db_score(db_client, headers, space_id, .5))
    assert result["gate"]["status"] == "CLOSED" and not result["learned"]


def test_concurrent_db_workers_agree_on_closure(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, tenant_id = _db_setup(db_client)
    _insert_regime(migrated_url, tenant_id, space_id)
    with TestClient(create_app()) as replica:
        first = _db_verify(db_client, space_id, headers, db_score(db_client, headers, space_id, .5))
        second = _db_verify(replica, space_id, headers, db_score(replica, headers, space_id, .5))
    assert first["gate"]["status"] == second["gate"]["status"] == "CLOSED"
    assert not first["learned"] and not second["learned"]


def test_checkpoint_revision_is_unchanged_on_rejected_db_verification(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, tenant_id = _db_setup(db_client)
    engine = create_engine(migrated_url)
    with engine.connect() as connection:
        before = connection.scalar(select(spaces.c.revision).where(spaces.c.id == space_id))
    engine.dispose()
    _insert_regime(migrated_url, tenant_id, space_id)
    result = _db_verify(db_client, space_id, headers, db_score(db_client, headers, space_id, .5))
    engine = create_engine(migrated_url)
    with engine.connect() as connection:
        after = connection.scalar(select(spaces.c.revision).where(spaces.c.id == space_id))
    engine.dispose()
    assert result["learned"] is False and after == before
