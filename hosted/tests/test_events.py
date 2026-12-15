"""Contract tests for generic tenant-scoped event ingestion."""
from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from typing import Any, cast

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
