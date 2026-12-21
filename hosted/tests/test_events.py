"""Contract tests for generic tenant-scoped event ingestion."""
from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from typing import Any, cast

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient


def _headers(key: str = "event-key") -> dict[str, str]:
    return {"X-API-Key": "demo-owner-a", "Idempotency-Key": key}


def test_default_mapping_normalizes_event(client: TestClient) -> None:
    response = client.post("/v1/events", headers=_headers(), json={
        "type": "ticket.created", "email": "owner@example.com", "priority": "0.7",
    })
    assert response.status_code == 202
    body = response.json()
    assert body["normalized_shape"]["event_type"] == "ticket.created"
    assert body["normalized_shape"]["factors"] == {"priority": 0.7}
    assert body["entity_hints_found"] == 1


def test_invalid_supplied_event_timestamp_is_rejected(client: TestClient) -> None:
    response = client.post("/v1/events", headers=_headers(), json={"created_at": "invalid"})
    assert response.status_code == 422
    assert "Invalid event timestamp" in response.json()["detail"]


def test_custom_mapping_extracts_nested_fields(client: TestClient) -> None:
    mapping = {
        "event_type_field": "$.kind", "entity_hint_fields": ["$.customer.email"],
        "factor_fields": ["$.metrics.latency"], "timestamp_field": "$.occurred",
        "action_field": "$.resolution",
    }
    stored = client.put("/v1/events/mapping", headers=_headers("mapping"), json={"mapping": mapping})
    assert stored.status_code == 200
    response = client.post("/v1/events", headers=_headers("custom"), json={
        "kind": "ticket.closed", "customer": {"email": "a@example.com"},
        "metrics": {"latency": "4.5"}, "occurred": "2026-01-01T00:00:00Z",
        "resolution": "resolved",
    })
    assert response.status_code == 202
    normalized = response.json()["normalized_shape"]
    assert normalized["event_type"] == "ticket.closed"
    assert normalized["factors"] == {"latency": 4.5}
    assert normalized["properties"]["action"] == "resolved"


def test_mapping_round_trip(client: TestClient) -> None:
    mapping = {"event_type_field": "$.event", "entity_hint_fields": [], "factor_fields": []}
    put = client.put("/v1/events/mapping", headers=_headers("put"), json=mapping)
    assert put.status_code == 200
    fetched = client.get("/v1/events/mapping", headers={"X-API-Key": "demo-owner-a"})
    assert fetched.status_code == 200
    assert fetched.json()["mapping_id"] == put.json()["mapping_id"]
    assert fetched.json()["mapping"]["event_type_field"] == "$.event"


def test_idempotency_returns_same_response_and_single_stat(client: TestClient) -> None:
    first = client.post("/v1/events", headers=_headers("same"), json={"type": "one"})
    second = client.post("/v1/events", headers=_headers("same"), json={"type": "one"})
    assert first.status_code == second.status_code == 202
    assert first.json() == second.json()
    conflict = client.post("/v1/events", headers=_headers("same"), json={"type": "two"})
    assert conflict.status_code == 409
    assert client.get("/v1/events/stats", headers={"X-API-Key": "demo-owner-a"}).json()["total_received"] == 1


def test_invalid_mapping_is_rejected_with_detail(client: TestClient) -> None:
    response = client.put("/v1/events/mapping", headers=_headers("invalid"), json={"event_type_field": "bad"})
    assert response.status_code == 422
    assert "JSONPath" in response.json()["detail"]


def test_event_is_queued_and_processed_by_dream(client: TestClient) -> None:
    response = client.post("/v1/events", headers=_headers("dream"), json={"type": "ticket.closed", "action": "approve", "email": "a@example.com"})
    assert response.status_code == 202
    scheduler = cast(Any, client.app).state.dream_schedulers["tenant-a"]
    assert scheduler.worker.queue_depth == 1
    result = scheduler.trigger()
    assert result["worker"]["events_processed"] == 1
    assert result["worker"]["implicit_outcomes"] == 1


def test_stats_are_tenant_scoped(client: TestClient) -> None:
    client.post("/v1/events", headers=_headers("tenant-a"), json={"type": "a"})
    other = client.post("/v1/events", headers={"X-API-Key": "demo-owner-b", "Idempotency-Key": "tenant-b"}, json={"type": "b"})
    assert other.status_code == 202
    stats_a = client.get("/v1/events/stats", headers={"X-API-Key": "demo-owner-a"}).json()
    stats_b = client.get("/v1/events/stats", headers={"X-API-Key": "demo-owner-b"}).json()
    assert stats_a["by_type_counts"] == {"a": 1}
    assert stats_b["by_type_counts"] == {"b": 1}


def test_missing_factors_are_partial_not_errors(client: TestClient) -> None:
    response = client.post("/v1/events", headers=_headers("partial"), json={"type": "sparse", "priority": "not-a-number"})
    assert response.status_code == 202
    assert response.json()["factors_extracted"] == 0


def test_rate_limit_is_per_tenant(client: TestClient) -> None:
    now = datetime.now(timezone.utc)
    cast(Any, client.app).state.event_rate_windows["tenant-a"] = deque([now] * 60)
    response = client.post("/v1/events", headers=_headers("limited"), json={"type": "limited"})
    assert response.status_code == 429
    allowed = client.post("/v1/events", headers={"X-API-Key": "demo-owner-b", "Idempotency-Key": "allowed"}, json={"type": "allowed"})
    assert allowed.status_code == 202


def test_mapping_sample_reports_missing_fields(client: TestClient) -> None:
    response = client.put("/v1/events/mapping", headers=_headers("sample"), json={
        "mapping": {"event_type_field": "$.kind", "entity_hint_fields": ["$.email"], "factor_fields": ["$.priority"]},
        "sample": {"kind": "x"},
    })
    assert response.status_code == 200
    assert any("entity_hint_fields" in warning for warning in response.json()["warnings"])


def test_durable_inbox_survives_restart_and_deduplicates(db_client: TestClient) -> None:
    from jm_hosted.main import create_app
    from tests.p3_helpers import tenant

    _, owner = tenant(db_client)
    _, other = tenant(db_client)
    headers = {**owner, "Idempotency-Key": "case-17"}
    mapping = {"event_type_field": "$.kind"}
    assert db_client.put("/v1/events/mapping", headers=owner, json=mapping).status_code == 200
    def send() -> Any:
        return db_client.post("/v1/events", headers=headers, json={"kind": "done", "priority": 1})

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_send = pool.submit(send)
        second_send = pool.submit(send)
        original = first_send.result()
        assert second_send.result().json() == original.json()
    assert original.status_code == 202
    with TestClient(create_app()) as restarted:
        replay = restarted.post("/v1/events", headers=headers, json={"priority": 1, "kind": "done"})
        assert replay.json() == original.json()
        assert restarted.post("/v1/events", headers=headers, json={"kind": "different"}).status_code == 409
        assert restarted.get("/v1/events/mapping", headers=owner).json()["mapping"] == mapping
        assert restarted.get("/v1/events/stats", headers=owner).json()["by_type_counts"] == {"done": 1}
        assert restarted.get("/v1/events/stats", headers=other).json()["total_received"] == 0
        first = restarted.post("/v1/dream/trigger", headers=owner)
        assert first.status_code == 200 and first.json()["worker"]["events_processed"] == 1
    second = db_client.post("/v1/dream/trigger", headers=owner)
    assert second.status_code == 200 and second.json()["worker"]["events_processed"] == 0


def test_restricted_tenant_cannot_ingest(db_client: TestClient) -> None:
    from tests.p3_helpers import tenant
    _, headers = tenant(db_client, zdr=True)
    assert db_client.post("/v1/events", headers=headers, json={"type": "ticket"}).status_code == 403
    assert db_client.get("/v1/events/stats", headers=headers).json()["total_received"] == 0


def test_new_routes_reject_missing_tenant_credentials(client: TestClient) -> None:
    from uuid import uuid4
    base = f"/v1/spaces/{uuid4()}"
    calls: list[tuple[str, str, dict[str, Any] | None]] = [
        ("GET", "/v1/events/stats", None), ("GET", "/v1/events/mapping", None),
        ("POST", "/v1/events", {"type": "event"}), ("PUT", "/v1/events/mapping", {}),
        ("GET", f"{base}/judgment-capital", None), ("PUT", f"{base}/judgment-capital/config", {}),
        ("GET", f"{base}/graduation", None), ("GET", f"{base}/graduation/summary", None),
        ("GET", f"{base}/graduation/export", None), ("POST", f"{base}/counterfactual", {}),
        ("POST", f"{base}/counterfactual/compare", {"policies": [{"name": "base"}]}),
        ("POST", f"{base}/transfer/validate", {"donor_space_id": str(uuid4())}),
        ("POST", f"{base}/transfer/apply", {"donor_space_id": str(uuid4())}),
        ("GET", f"{base}/transfer/history", None), ("POST", f"{base}/transfer/revert", {}),
    ]
    for method, path, body in calls:
        assert client.request(method, path, json=body).status_code == 401, (method, path)
