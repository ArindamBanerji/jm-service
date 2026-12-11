"""JM v2 entity state, admission and paging proof groups."""
from __future__ import annotations

from typing import Any, cast
from uuid import uuid4

from fastapi.testclient import TestClient


def _state_entity(client: TestClient, headers: dict[str, str], *, space_id: str | None = None) -> dict:
    body = {"entity_type": "customer", "external_id": str(uuid4()), "state": {"score": 1}}
    if space_id:
        body["space_id"] = space_id
    response = client.post("/v1/entities", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_last_slot_cas_race(client: TestClient, headers: dict[str, str]) -> None:
    entity = _state_entity(client, headers)
    entity_id = entity["id"]
    first = client.patch(f"/v1/entities/{entity_id}?if_revision=1", headers=headers,
                         json={"state": {"left": True}})
    assert first.status_code == 200
    stale = client.patch(f"/v1/entities/{entity_id}?if_revision=1", headers=headers,
                         json={"state": {"right": True}})
    assert stale.status_code == 409


def test_batch_is_atomic_on_conflict(client: TestClient, headers: dict[str, str]) -> None:
    first = _state_entity(client, headers)
    payload = {"items": [
        {"entity_type": "customer", "external_id": str(uuid4()), "if_revision": 0, "state": {"ok": 1}},
        {"entity_type": "customer", "external_id": first["external_id"], "if_revision": 99, "state": {"bad": 1}},
    ]}
    response = client.post("/v1/entities/batch", headers=headers, json=payload)
    assert response.status_code == 409
    listed = client.get("/v1/entities", headers=headers).json()["items"]
    assert all(item["external_id"] != payload["items"][0]["external_id"] for item in listed)


def test_batch_retry_and_unchanged_count(client: TestClient, headers: dict[str, str]) -> None:
    external = str(uuid4())
    body = {"items": [{"entity_type": "customer", "external_id": external, "if_revision": 0, "state": {"v": 1}}]}
    created = client.post("/v1/entities/batch", headers=headers, json=body)
    assert created.status_code == 200 and created.json()["created"] == 1
    again = client.post("/v1/entities/batch", headers=headers,
                       json={"items": [{**body["items"][0], "if_revision": 1}]})
    assert again.status_code == 200 and again.json()["unchanged"] == 1


def test_signed_keyset_cursor_and_forgery(client: TestClient, headers: dict[str, str]) -> None:
    for _ in range(3):
        _state_entity(client, headers)
    page = client.get("/v1/entities?limit=2", headers=headers).json()
    assert page["next_cursor"]
    forged = page["next_cursor"][:-1] + ("0" if page["next_cursor"][-1] != "0" else "1")
    assert client.get("/v1/entities", headers=headers, params={"cursor": forged}).status_code == 400
    assert client.get("/v1/entities", headers=headers,
                      params={"cursor": page["next_cursor"]}).status_code == 200


def test_zdr_denies_persistent_state(client: TestClient, headers: dict[str, str]) -> None:
    cast(Any, client.app).state.zdr_tenants.add("tenant-a")
    response = client.post("/v1/entities", headers=headers,
                           json={"entity_type": "customer", "state": {"secret": 1}})
    assert response.status_code == 403


def test_streamed_state_caps(client: TestClient, headers: dict[str, str]) -> None:
    oversized = {"entity_type": "customer", "state": {"blob": "x" * 70_000}}
    assert client.post("/v1/entities", headers=headers, json=oversized).status_code == 413


def test_legacy_entity_and_foreign_id_are_scoped(client: TestClient, headers: dict[str, str]) -> None:
    legacy = client.post("/v1/entities", headers=headers,
                         json={"entity_type": "project", "display_name": "legacy"})
    assert legacy.status_code == 201
    foreign = client.get(f"/v1/entities/{legacy.json()['id']}", headers={"X-API-Key": "demo-owner-b"})
    assert foreign.status_code in {401, 404}


def test_timeline_is_bounded_and_deduplicated(client: TestClient, headers: dict[str, str]) -> None:
    entity = _state_entity(client, headers)
    for _ in range(3):
        assert client.patch(f"/v1/entities/{entity['id']}", headers=headers,
                            json={"state": {"x": 1}}).status_code == 200
    timeline = client.get(f"/v1/entities/{entity['id']}/timeline?limit=2", headers=headers)
    assert timeline.status_code == 200 and len(timeline.json()["events"]) == 2


def test_entity_feature_flag_can_be_tenant_enabled(client: TestClient, headers: dict[str, str]) -> None:
    cast(Any, client.app).state.entity_feature_tenants.add("tenant-a")
    entity = _state_entity(client, headers)
    assert client.get(f"/v1/entities/{entity['id']}", headers=headers).status_code == 200
