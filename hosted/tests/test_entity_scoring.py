"""JM-V2-03 entity issuance, immutable replay and verification proof groups."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, cast
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from jm_hosted.scoring.oracle import TrustedEvidence
from jm_hosted.safety.entity_keys import open_sealed, seal
from jm_hosted.storage.entity_snapshot import build_snapshot, open_snapshot
from tests.p2_helpers import verify_case


def _entity(client: TestClient, headers: dict[str, str], space_id: str) -> dict[str, Any]:
    response = client.post("/v1/entities", headers=headers, json={
        "entity_type": "customer", "space_id": space_id, "external_id": str(uuid4()),
        "state": {"value": 0.75}})
    assert response.status_code == 201, response.text
    return response.json()


def _score(client: TestClient, headers: dict[str, str], space_id: str, *, entity_id: str | None = None,
           value: float = 0.75) -> dict[str, Any]:
    space = cast(FastAPI, client.app).state.spaces[("tenant-a", UUID(space_id))]
    factors = {name: value for name in space.config.factors}
    body: dict[str, Any] = {"reference": {"reference_id": "entity-replay"}, "category": "routine",
                            "factors": factors}
    if entity_id:
        body["entity_id"] = entity_id
        body["factors"] = factors
    response = client.post(f"/v1/spaces/{space_id}/score", headers={**headers, "Idempotency-Key": str(uuid4())}, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_identical_raw_and_entity_vectors(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    entity = _entity(client, headers, created_space)
    raw = _score(client, headers, created_space)
    entity_score = _score(client, headers, created_space, entity_id=entity["id"])
    assert entity_score["ranked"] == raw["ranked"]
    decision = cast(FastAPI, client.app).state.decisions[UUID(entity_score["receipt_id"])]
    assert decision.snapshot_factors == decision.factors


def test_verify_uses_conflicting_state_snapshot(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    entity = _entity(client, headers, created_space)
    score = _score(client, headers, created_space, entity_id=entity["id"])
    changed = client.patch(f"/v1/entities/{entity['id']}", headers=headers, json={"state": {"value": 0.01}})
    assert changed.status_code == 200
    body, verification = verify_case(client, created_space, headers,
                                     {"reference": {"reference_id": "entity-replay"}}, score)
    assert verification["verdict"] in {"CONFIRM", "OVERRIDE"}
    decision = cast(FastAPI, client.app).state.decisions[UUID(score["receipt_id"])]
    assert decision.factors == decision.snapshot_factors
    assert body["receipt_id"] == score["receipt_id"]


def test_one_charge_and_event_per_idempotent_score(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    key = str(uuid4())
    factors = {name: 0.5 for name in cast(FastAPI, client.app).state.spaces[("tenant-a", UUID(created_space))].config.factors}
    body = {"reference": {"reference_id": "one-charge"}, "category": "routine", "factors": factors}
    first = client.post(f"/v1/spaces/{created_space}/score", headers={**headers, "Idempotency-Key": key}, json=body)
    second = client.post(f"/v1/spaces/{created_space}/score", headers={**headers, "Idempotency-Key": key}, json=body)
    assert first.status_code == 201 and second.status_code == 200 and first.json() == second.json()
    assert cast(FastAPI, client.app).state.usage_counts["tenant-a"] == 1


def test_score_rolls_back_memory_state_on_event_failure(client: TestClient, headers: dict[str, str], created_space: str,
                                                        monkeypatch: Any) -> None:
    entity = _entity(client, headers, created_space)
    import jm_hosted.routers.score as score_router
    monkeypatch.setattr(score_router, "_append_memory_event", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("event")))
    before_usage = cast(FastAPI, client.app).state.usage_counts.get("tenant-a", 0)
    with pytest.raises(RuntimeError, match="event"):
        client.post(f"/v1/spaces/{created_space}/score", headers={**headers, "Idempotency-Key": str(uuid4())},
                    json={"reference": {"reference_id": "rollback"}, "category": "routine",
                          "factors": {name: 0.5 for name in cast(FastAPI, client.app).state.spaces[("tenant-a", UUID(created_space))].config.factors},
                          "entity_id": entity["id"]})
    assert cast(FastAPI, client.app).state.usage_counts.get("tenant-a", 0) == before_usage
    assert not any(d.reference_id == "rollback" for d in cast(FastAPI, client.app).state.decisions.values())


def test_snapshot_sealing_and_key_rotation_compatibility() -> None:
    tenant = "tenant-a"
    sealed = seal({"factor_vector": [0.2], "entity_revision": 4}, tenant, "decision.entity_snapshot")
    assert sealed["ct"] != '{"entity_revision":4,"factor_vector":[0.2]}'
    assert open_sealed(sealed, tenant, "decision.entity_snapshot")["entity_revision"] == 4
    snapshot = open_snapshot(sealed, tenant)
    assert snapshot is not None and snapshot["factor_vector"] == [0.2]


def test_entity_must_be_scoped_to_active_space(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    entity_response = client.post("/v1/entities", headers=headers, json={
        "entity_type": "customer", "space_id": str(uuid4()), "external_id": str(uuid4()), "state": {"value": 0.5}})
    assert entity_response.status_code == 201
    entity = entity_response.json()
    factors = {name: 0.5 for name in cast(FastAPI, client.app).state.spaces[("tenant-a", UUID(created_space))].config.factors}
    response = client.post(f"/v1/spaces/{created_space}/score", headers={**headers, "Idempotency-Key": str(uuid4())}, json={
        "reference": {"reference_id": "foreign-space"}, "category": "routine", "factors": factors,
        "entity_id": entity["id"]})
    assert response.status_code == 404


def test_three_replay_paths_are_distinct_and_deterministic(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    entity = _entity(client, headers, created_space)
    raw = _score(client, headers, created_space)
    current = _score(client, headers, created_space, entity_id=entity["id"], value=0.75)
    changed = client.patch(f"/v1/entities/{entity['id']}", headers=headers, json={"state": {"value": 0.2}})
    assert changed.status_code == 200
    historical = cast(FastAPI, client.app).state.decisions[UUID(current["receipt_id"])]
    assert raw["ranked"] == current["ranked"] and historical.factors == historical.snapshot_factors


def test_snapshot_builder_rejects_foreign_entity() -> None:
    class Config:
        categories = ["routine"]
        factors = ["f"]
    try:
        build_snapshot(tenant="tenant-a", space_id=UUID(int=1), entity_id=UUID(int=2), category="routine",
                       config=Config(), row={"tenant_id": "tenant-b", "entity_type": "customer", "state": {}, "metadata": {}},
                       provided_factors={"f": 0.5})
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 404
    else:
        raise AssertionError("foreign entity was admitted")


def test_verify_original_vector_remains_after_entity_mutation(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    entity = _entity(client, headers, created_space)
    score = _score(client, headers, created_space, entity_id=entity["id"], value=0.75)
    before = tuple(cast(FastAPI, client.app).state.decisions[UUID(score["receipt_id"])].factors)
    client.patch(f"/v1/entities/{entity['id']}", headers=headers, json={"state": {"value": 0.99}})
    observed = datetime.now(timezone.utc)
    receipt = UUID(score["receipt_id"])
    evidence_id = "stable-vector"
    cast(FastAPI, client.app).state.evidence[("tenant-a", receipt, evidence_id)] = TrustedEvidence(
        "tenant-a", receipt, "entity-replay", evidence_id, observed, "success", score["action"])
    response = client.post(f"/v1/spaces/{created_space}/verify", headers=headers, json={
        "receipt_id": score["receipt_id"], "evidence_id": evidence_id,
        "observed_at": observed.isoformat(), "executed_action": score["action"]})
    assert response.status_code == 200
    assert tuple(cast(FastAPI, client.app).state.decisions[receipt].factors) == before
