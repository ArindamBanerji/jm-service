from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from jm_hosted.main import create_app
from jm_hosted.middleware.request_log import RequestLogBuffer, RequestLogEntry
from jm_hosted.scoring.oracle import Decision


HEADERS = {"X-API-Key": "demo-owner-a"}


def _seed(app: object, count: int = 3) -> list[UUID]:
    state = app.state  # type: ignore[attr-defined]
    now = datetime.now(timezone.utc)
    ids: list[UUID] = []
    for index in range(count):
        entity_id = uuid4()
        ids.append(entity_id)
        state.entities["tenant-a", entity_id] = {
            "id": entity_id, "tenant_id": "tenant-a", "entity_type": "customer" if index else "project",
            "display_name": f"Entity {index}", "space_id": None, "revision": index + 1,
            "created_at": now - timedelta(days=count - index), "updated_at": now - timedelta(hours=index),
            "factor_timeline": [{"event_id": f"factor-{index}", "occurred_at": now.isoformat(),
                                 "factors": {"risk": (index + 1) / 10}}],
        }
        receipt = uuid4()
        state.decisions[receipt] = Decision(
            tenant="tenant-a", space_id=uuid4(), receipt_id=receipt, reference_id=f"case-{index}",
            scored_at=now - timedelta(hours=count - index), category="triage", factors=(0.4,),
            recommended_action="approve", cold_action="escalate", confidence=0.8,
            entity_id=entity_id)
        state.finals[receipt] = "CONFIRM" if index % 2 == 0 else "OVERRIDE"
        state.entity_timeline["tenant-a", entity_id] = [
            {"id": uuid4(), "event_type": "created", "event_data": {}, "source": "api",
             "created_at": now - timedelta(days=count - index)},
            {"id": uuid4(), "event_type": "scored", "event_data": {"receipt_id": str(receipt)},
             "receipt_id": receipt, "source": "api", "created_at": now - timedelta(hours=count - index)},
        ]
    if len(ids) >= 2:
        state.entity_links[uuid4()] = {
            "id": uuid4(), "tenant_id": "tenant-a", "source_entity_id": ids[0],
            "target_entity_id": ids[1], "link_type": "related_to", "confidence": 0.9,
            "metadata": {}, "created_at": now,
        }
    if len(ids) >= 3:
        state.dream_patterns["tenant-a"] = [{
            "source_entity_id": str(ids[0]), "target_entity_id": str(ids[2]),
            "link_type": "temporal_correlation", "strength": 0.4, "evidence_count": 4,
        }]
    return ids


def test_entity_list_returns_paginated_results_with_stats() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        _seed(app, 3)
        response = client.get("/v1/dashboard/entities", headers=HEADERS, params={"limit": 2})
    body = response.json()
    assert response.status_code == 200
    assert len(body["items"]) == 2 and body["next_cursor"] is not None
    assert {"decisions", "accuracy", "last_activity"} <= set(body["items"][0])


def test_entity_list_search_filters_by_name() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        _seed(app, 3)
        response = client.get("/v1/dashboard/entities", headers=HEADERS, params={"search": "Entity 1"})
    assert response.status_code == 200
    assert [item["name"] for item in response.json()["items"]] == ["Entity 1"]


def test_entity_list_sort_orders_by_decisions() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        _seed(app, 3)
        response = client.get("/v1/dashboard/entities", headers=HEADERS,
                              params={"sort_by": "decisions", "order": "desc"})
    assert response.status_code == 200
    assert response.json()["items"][0]["decisions"] == 1


def test_entity_detail_includes_factor_importance_and_links() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        ids = _seed(app, 3)
        response = client.get(f"/v1/dashboard/entities/{ids[0]}/detail", headers=HEADERS)
    body = response.json()
    assert response.status_code == 200
    assert body["factor_importance"][0]["factor"] == "risk"
    assert {link["link_type"] for link in body["links"]} == {"related_to", "temporal_correlation"}


def test_entity_timeline_returns_ordered_temporal_events() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        ids = _seed(app, 1)
        response = client.get(f"/v1/dashboard/entities/{ids[0]}/timeline", headers=HEADERS)
    items = response.json()["items"]
    assert response.status_code == 200
    assert [item["timestamp"] for item in items] == sorted(item["timestamp"] for item in items)
    assert {"valid_from", "valid_to", "event_type"} <= set(items[0])


def test_entity_detail_is_tenant_scoped() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        ids = _seed(app, 1)
        response = client.get(f"/v1/dashboard/entities/{ids[0]}/detail",
                              headers={"X-API-Key": "demo-owner-b"})
    assert response.status_code == 404


def test_empty_state_returns_empty_list_without_error() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        response = client.get("/v1/dashboard/entities", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["items"] == [] and response.json()["total"] == 0


def test_request_log_returns_recent_entries_with_latency() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        _seed(app, 1)
        client.get("/v1/dashboard/entities", headers=HEADERS)
        response = client.get("/v1/dashboard/request-log", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["items"]
    assert {"method", "path", "status", "latency_ms", "timestamp"} <= set(response.json()["items"][0])


def test_request_log_respects_limit_and_filter() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        _seed(app, 1)
        for path in ("/v1/dashboard/entities", "/v1/entities", "/v1/dashboard/entities"):
            client.get(path, headers=HEADERS)
        response = client.get("/v1/dashboard/request-log", headers=HEADERS,
                              params={"limit": 1, "filter": "entity"})
    body = response.json()
    assert response.status_code == 200 and len(body["items"]) == 1
    assert all("entity" in item["path"] or "entities" in item["path"] for item in body["items"])


def test_request_log_excludes_health_and_static_requests() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        client.get("/v1/health")
        client.get("/jm/dashboard/")
        response = client.get("/v1/dashboard/request-log", headers=HEADERS)
    paths = [item["path"] for item in response.json()["items"]]
    assert "/v1/health" not in paths
    assert not any(path.startswith("/jm/dashboard") for path in paths)


def test_request_log_ring_buffer_is_bounded() -> None:
    buffer = RequestLogBuffer(maxlen=500)
    entry = RequestLogEntry(datetime.now(timezone.utc), "GET", "/v1/test", 200, 1.0, "tenant-a")
    for _ in range(501):
        buffer.append(entry)
    assert len(buffer.recent("tenant-a")) == 500


def test_dashboard_entity_endpoints_require_authentication() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        assert client.get("/v1/dashboard/entities").status_code == 401
        assert client.get("/v1/dashboard/request-log").status_code == 401
