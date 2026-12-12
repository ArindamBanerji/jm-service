"""Subject erasure proof groups (offline in-memory API coverage)."""
from __future__ import annotations

from typing import Any, cast
from uuid import uuid4
from fastapi.testclient import TestClient


def _space(client: TestClient, headers: dict[str, str]) -> str:
    r = client.post("/v1/spaces", headers=headers, json={
        "name": "erase-proof", "categories": ["routine"], "actions": ["use", "skip"],
        "factors": ["x"], "oracle_policy": "reported"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _entity(client: TestClient, headers: dict[str, str], space: str) -> str:
    r = client.post("/v1/entities", headers=headers, json={
        "entity_type": "customer", "space_id": space, "external_id": str(uuid4()), "state": {"x": 0.5}})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_entity_erasure_deletes_subject_and_is_idempotent(client: TestClient, headers: dict[str, str]) -> None:
    sid = _space(client, headers); eid = _entity(client, headers, sid)
    assert client.delete(f"/v1/entities/{eid}", headers=headers).status_code == 204
    assert client.delete(f"/v1/entities/{eid}", headers=headers).status_code == 204
    assert client.get(f"/v1/entities/{eid}", headers=headers).status_code == 410


def test_neighbor_entity_survives(client: TestClient, headers: dict[str, str]) -> None:
    sid = _space(client, headers); erased = _entity(client, headers, sid); neighbor = _entity(client, headers, sid)
    assert client.delete(f"/v1/entities/{erased}", headers=headers).status_code == 204
    assert client.get(f"/v1/entities/{neighbor}", headers=headers).status_code == 200


def test_unattached_entity_requires_explicit_scope(client: TestClient, headers: dict[str, str]) -> None:
    r = client.post("/v1/entities", headers=headers, json={"entity_type": "customer", "state": {}})
    assert r.status_code == 201
    entity_id = r.json()["id"]
    assert client.delete(f"/v1/entities/{entity_id}", headers=headers).status_code == 204
    assert client.delete(f"/v1/entities/{entity_id}", headers=headers).status_code == 404


def test_score_reuse_is_fenced_after_erasure(client: TestClient, headers: dict[str, str]) -> None:
    sid = _space(client, headers); eid = _entity(client, headers, sid)
    payload = {"category": "routine", "entity_id": eid,
               "reference": {"reference_id": "erase-proof"}}
    scored = client.post(f"/v1/spaces/{sid}/score", headers=headers, json=payload)
    assert scored.status_code == 422  # no map/factors: entity admission rejects it
    assert client.delete(f"/v1/entities/{eid}", headers=headers).status_code == 204
    assert client.post(f"/v1/spaces/{sid}/score", headers=headers, json=payload).status_code == 410


def test_foreign_scope_is_not_deleted(client: TestClient, headers: dict[str, str]) -> None:
    sid = _space(client, headers); eid = _entity(client, headers, sid)
    foreign = {"X-API-Key": "demo-owner-b"}
    assert client.delete(f"/v1/entities/{eid}", headers=foreign).status_code in {401, 404}


def test_barrier_state_is_cleared_after_commit(client: TestClient, headers: dict[str, str]) -> None:
    sid = _space(client, headers); eid = _entity(client, headers, sid)
    assert client.delete(f"/v1/entities/{eid}", headers=headers).status_code == 204
    assert not getattr(cast(Any, client).app.state, "entity_erasure_barriers", {})


def test_unknown_entity_returns_404(client: TestClient, headers: dict[str, str]) -> None:
    assert client.delete(f"/v1/entities/{uuid4()}", headers=headers).status_code == 404


def test_timeline_is_removed(client: TestClient, headers: dict[str, str]) -> None:
    sid = _space(client, headers); eid = _entity(client, headers, sid)
    assert client.delete(f"/v1/entities/{eid}", headers=headers).status_code == 204
    assert client.get(f"/v1/entities/{eid}/timeline", headers=headers).status_code == 410


def test_links_are_removed_with_subject(client: TestClient, headers: dict[str, str]) -> None:
    sid = _space(client, headers); source = _entity(client, headers, sid); target = _entity(client, headers, sid)
    link = client.post(f"/v1/entities/{source}/links", headers=headers,
                       json={"target_entity_id": target, "link_type": "peer"})
    assert link.status_code == 201
    assert client.delete(f"/v1/entities/{source}", headers=headers).status_code == 204
    assert client.get(f"/v1/entities/{target}/links", headers=headers).json() == []


def test_deleted_entity_cannot_be_updated(client: TestClient, headers: dict[str, str]) -> None:
    sid = _space(client, headers); eid = _entity(client, headers, sid)
    assert client.delete(f"/v1/entities/{eid}", headers=headers).status_code == 204
    assert client.patch(f"/v1/entities/{eid}", headers=headers, json={"state": {"x": 1}}).status_code == 410
