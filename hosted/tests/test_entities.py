from __future__ import annotations

from pathlib import Path
from uuid import UUID
from typing import cast

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from fastapi import FastAPI
from sqlalchemy import create_engine, inspect, text

from tests.p2_helpers import score_case, verify_case
from tests.p3_helpers import tenant


@pytest.fixture
def migrated_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Run the hosted migration chain regardless of the caller's cwd."""
    url = "sqlite:///" + (tmp_path / "jm.db").as_posix()
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(_alembic_config(), "head")
    return url


def _alembic_config() -> Config:
    hosted_root = Path(__file__).resolve().parents[1]
    config = Config(str(hosted_root / "alembic.ini"))
    config.set_main_option("script_location", str(hosted_root / "migrations"))
    return config


def _create_entity(client: TestClient, headers: dict[str, str], name: str = "Acme") -> dict:
    response = client.post("/v1/entities", headers=headers,
                           json={"entity_type": "customer", "display_name": name,
                                 "external_key": name.lower()})
    assert response.status_code == 201, response.text
    return response.json()


def test_migration_020_up_down(migrated_url: str) -> None:
    tables = set(inspect(create_engine(migrated_url)).get_table_names())
    assert {"entities", "entity_timeline", "entity_links", "entity_config"} <= tables
    config = _alembic_config()
    command.downgrade(config, "019_hosted_operations")
    tables = set(inspect(create_engine(migrated_url)).get_table_names())
    assert not {"entities", "entity_timeline", "entity_links", "entity_config"} & tables
    command.upgrade(config, "head")


def test_migration_020_idempotent(migrated_url: str) -> None:
    config = _alembic_config()
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    tables = set(inspect(create_engine(migrated_url)).get_table_names())
    assert "entities" in tables


def test_migration_020_preserves_019(db_client: TestClient, migrated_url: str) -> None:
    tables = set(inspect(create_engine(migrated_url)).get_table_names())
    assert {"spaces", "decisions", "observations"} <= tables


def test_create_entity(client: TestClient, headers: dict[str, str]) -> None:
    entity = _create_entity(client, headers)
    assert entity["entity_type"] == "customer"
    assert entity["external_key"] == "acme"
    timeline = client.get(f"/v1/entities/{entity['id']}/timeline", headers=headers)
    assert timeline.status_code == 200 and timeline.json()["events"][0]["event_type"] == "created"


def test_list_entities_filtered(client: TestClient, headers: dict[str, str]) -> None:
    _create_entity(client, headers, "Customer")
    response = client.post("/v1/entities", headers=headers,
                           json={"entity_type": "project", "display_name": "Project"})
    assert response.status_code == 201
    listed = client.get("/v1/entities?entity_type=customer", headers=headers)
    assert listed.status_code == 200
    assert all(item["entity_type"] == "customer" for item in listed.json()["items"])


def test_update_entity(client: TestClient, headers: dict[str, str]) -> None:
    entity = _create_entity(client, headers)
    response = client.patch(f"/v1/entities/{entity['id']}", headers=headers,
                            json={"display_name": "Renamed"})
    assert response.status_code == 200 and response.json()["display_name"] == "Renamed"
    events = client.get(f"/v1/entities/{entity['id']}/timeline", headers=headers).json()["events"]
    assert [event["event_type"] for event in events[:2]] == ["updated", "created"]


def test_delete_entity_cascades(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    first = _create_entity(client, headers, "First")
    second = _create_entity(client, headers, "Second")
    link = client.post(f"/v1/entities/{first['id']}/links", headers=headers,
                       json={"target_entity_id": second["id"], "link_type": "related_to"})
    assert link.status_code == 201
    config = client.post(f"/v1/entities/{first['id']}/config", headers=headers,
                         json={"space_id": created_space, "factor_map": {"history": "history"}})
    assert config.status_code == 201
    assert client.delete(f"/v1/entities/{first['id']}", headers=headers).status_code == 204
    assert client.get(f"/v1/entities/{first['id']}", headers=headers).status_code == 404
    assert client.get(f"/v1/entities/{first['id']}/timeline", headers=headers).status_code == 404
    assert client.get(f"/v1/entities/{first['id']}/config?space_id={created_space}",
                      headers=headers).status_code == 404
    assert client.get(f"/v1/entities/{second['id']}/links", headers=headers).json() == []


def test_create_link(client: TestClient, headers: dict[str, str]) -> None:
    first = _create_entity(client, headers, "First")
    second = _create_entity(client, headers, "Second")
    response = client.post(f"/v1/entities/{first['id']}/links", headers=headers,
                           json={"target_entity_id": second["id"], "link_type": "related_to", "confidence": 0.8})
    assert response.status_code == 201
    assert len(client.get(f"/v1/entities/{second['id']}/links", headers=headers).json()) == 1


def test_duplicate_link_rejected(client: TestClient, headers: dict[str, str]) -> None:
    first = _create_entity(client, headers, "First")
    second = _create_entity(client, headers, "Second")
    body = {"target_entity_id": second["id"], "link_type": "related_to"}
    assert client.post(f"/v1/entities/{first['id']}/links", headers=headers, json=body).status_code == 201
    assert client.post(f"/v1/entities/{first['id']}/links", headers=headers, json=body).status_code == 409


def test_create_config_validates_space(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    entity = _create_entity(client, headers)
    response = client.post(f"/v1/entities/{entity['id']}/config", headers=headers,
                           json={"space_id": created_space, "factor_map": {"state": "missing_factor"}})
    assert response.status_code == 422


def test_config_unique_per_entity_space(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    entity = _create_entity(client, headers)
    body = {"space_id": created_space, "factor_map": {"state": "history"}}
    first = client.post(f"/v1/entities/{entity['id']}/config", headers=headers, json=body)
    second = client.post(f"/v1/entities/{entity['id']}/config", headers=headers,
                         json={**body, "extractor_version": 2})
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]


def test_score_without_entity_id(client: TestClient, headers: dict[str, str],
                                 created_space: str, sample_score_input: dict) -> None:
    response = client.post(f"/v1/spaces/{created_space}/score", headers=headers, json=sample_score_input)
    assert response.status_code == 201
    assert cast(FastAPI, client.app).state.entity_timeline == {}


def test_score_with_entity_id(client: TestClient, headers: dict[str, str],
                              created_space: str, sample_score_input: dict) -> None:
    entity = _create_entity(client, headers)
    response = client.post(f"/v1/spaces/{created_space}/score", headers=headers,
                           json={**sample_score_input, "entity_id": entity["id"]})
    assert response.status_code == 201, response.text
    events = client.get(f"/v1/entities/{entity['id']}/timeline", headers=headers).json()["events"]
    assert any(event["event_type"] == "scored" for event in events)


def test_verify_with_entity_adds_timeline(client: TestClient, headers: dict[str, str],
                                          created_space: str, sample_score_input: dict) -> None:
    entity = _create_entity(client, headers)
    payload = {**sample_score_input, "entity_id": entity["id"]}
    score = score_case(client, created_space, headers, payload)
    _, verification = verify_case(client, created_space, headers, payload, score)
    assert verification["verdict"] == "CONFIRM"
    events = client.get(f"/v1/entities/{entity['id']}/timeline", headers=headers).json()["events"]
    assert any(event["event_type"] == "verified" for event in events)
