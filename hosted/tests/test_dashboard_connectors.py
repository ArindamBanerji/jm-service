from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from jm_hosted.connectors.resolution import ResolutionCandidate
from jm_hosted.feedback.contracts import FeedbackConfig
from jm_hosted.feedback.engine import ReceiptContext
from jm_hosted.main import create_app


HEADERS = {"X-API-Key": "demo-owner-a"}


def test_provider_credentials_are_bound_to_one_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JM_CONNECTOR_TENANT_ID", "tenant-a")
    monkeypatch.setenv("HUBSPOT_API_KEY", "fixture-token")
    monkeypatch.setenv("SLACK_BOT_TOKEN", "fixture-token")
    monkeypatch.setenv("GOOGLE_CALENDAR_CREDENTIALS", '{"access_token":"fixture-access"}')
    with TestClient(create_app(in_memory=True)) as client:
        for key, expected in [("demo-owner-b", "mock"), ("demo-owner-a", "live")]:
            result = client.get("/v1/dashboard/connectors", headers={"X-API-Key": key})
            assert result.status_code == 200
            modes = {item["name"]: item["mode"] for item in result.json()["items"]}
            assert modes["hubspot"] == modes["google_calendar"] == modes["slack"] == expected


def test_connector_status_returns_all_registered_connectors() -> None:
    with TestClient(create_app(in_memory=True)) as client:
        response = client.get("/v1/dashboard/connectors", headers=HEADERS)
    assert response.status_code == 200
    assert {item["name"] for item in response.json()["items"]} == {"hubspot", "google_calendar", "slack"}
    assert all({"mode", "last_sync", "event_count", "error_count", "syncing"} <= set(item)
               for item in response.json()["items"])


def test_connector_sync_trigger_processes_mock_events() -> None:
    with TestClient(create_app(in_memory=True)) as client:
        response = client.post("/v1/dashboard/connectors/google_calendar/sync", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["processed"] == 10
    assert response.json()["connector"]["event_count"] == 10


def test_connector_sync_rejects_duplicate_in_progress(monkeypatch) -> None:
    app = create_app(in_memory=True)
    app.state.dashboard_connector_syncing = {"tenant-a:slack"}
    with TestClient(app) as client:
        response = client.post("/v1/dashboard/connectors/slack/sync", headers=HEADERS)
    assert response.status_code == 409


def test_connector_sync_unknown_provider_returns_not_found() -> None:
    with TestClient(create_app(in_memory=True)) as client:
        response = client.post("/v1/dashboard/connectors/not-a-connector/sync", headers=HEADERS)
    assert response.status_code == 404


def test_dream_status_returns_scheduler_state() -> None:
    with TestClient(create_app(in_memory=True)) as client:
        response = client.get("/v1/dashboard/dream", headers=HEADERS)
    assert response.status_code == 200
    assert {"last_run", "queue_depth", "events_processed", "patterns_found"} <= set(response.json())


def test_dream_trigger_invokes_enrichment_cycle() -> None:
    with TestClient(create_app(in_memory=True)) as client:
        client.post("/v1/dashboard/connectors/google_calendar/sync", headers=HEADERS)
        response = client.post("/v1/dashboard/dream/trigger", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["last_run"] is not None
    assert response.json()["events_processed"] == 10


def test_feedback_queue_returns_pending_items() -> None:
    app = create_app(in_memory=True)
    space_id = uuid4()
    receipt = ReceiptContext(receipt_id=uuid4(), tenant_id="tenant-a", space_id=space_id,
                             category="routine", category_index=0, scored_action="approve",
                             factors=(0.2,), actions=("approve", "reject"))
    app.state.feedback_engine.set_config("tenant-a", space_id,
                                         FeedbackConfig(enabled=True, min_feedback_before_update=100))
    app.state.feedback_engine.process_explicit_correction(receipt.receipt_id, "reject", receipt=receipt,
                                                          tenant_id="tenant-a", space_id=space_id,
                                                          gate_status="CLOSED")
    with TestClient(app) as client:
        response = client.get("/v1/dashboard/feedback-queue", headers=HEADERS)
    assert response.status_code == 200
    assert len(response.json()["items"]) == 1
    assert response.json()["items"][0]["category"] == "routine"


def test_feedback_resolve_removes_item_from_queue() -> None:
    app = create_app(in_memory=True)
    space_id = uuid4()
    receipt = ReceiptContext(receipt_id=uuid4(), tenant_id="tenant-a", space_id=space_id,
                             category="routine", category_index=0, scored_action="approve",
                             factors=(0.2,), actions=("approve", "reject"))
    app.state.feedback_engine.set_config("tenant-a", space_id, FeedbackConfig(enabled=True, min_feedback_before_update=100))
    app.state.feedback_engine.process_explicit_correction(receipt.receipt_id, "reject", receipt=receipt,
                                                          tenant_id="tenant-a", space_id=space_id,
                                                          gate_status="CLOSED")
    with TestClient(app) as client:
        item_id = client.get("/v1/dashboard/feedback-queue", headers=HEADERS).json()["items"][0]["id"]
        response = client.post(f"/v1/dashboard/feedback/{item_id}/resolve", headers=HEADERS,
                               json={"action": "override"})
        remaining = client.get("/v1/dashboard/feedback-queue", headers=HEADERS)
    assert response.status_code == 200 and response.json()["status"] == "override"
    assert remaining.json()["items"] == []


def test_merge_candidates_returns_pending_entity_pairs() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        client.get("/v1/dashboard/connectors", headers=HEADERS)
        worker = app.state.connector_workers["tenant-a:google_calendar"]
        worker.resolver.entities = {
            "source": {"id": "source", "display_name": "Acme Ltd", "entity_type": "customer"},
            "target": {"id": "target", "display_name": "Acme Limited", "entity_type": "customer"},
        }
        candidate = ResolutionCandidate("calendar-event", "target", 0.86, "name", new_entity_id="source")
        worker.resolver.candidates = [candidate]
        response = client.get("/v1/dashboard/merge-candidates", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["items"][0]["entity_a"]["name"] == "Acme Ltd"
    assert response.json()["items"][0]["entity_b"]["name"] == "Acme Limited"


def test_merge_resolve_creates_resolution_link() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        client.get("/v1/dashboard/connectors", headers=HEADERS)
        worker = app.state.connector_workers["tenant-a:google_calendar"]
        worker.resolver.entities = {
            "source": {"id": "source", "display_name": "Acme Ltd", "entity_type": "customer"},
            "target": {"id": "target", "display_name": "Acme Limited", "entity_type": "customer"},
        }
        candidate = ResolutionCandidate("calendar-event", "target", 0.86, "name", new_entity_id="source")
        worker.resolver.candidates = [candidate]
        response = client.post(f"/v1/dashboard/merge/{candidate.candidate_id}/resolve", headers=HEADERS,
                               json={"action": "merge"})
    assert response.status_code == 200 and response.json()["status"] == "merged"
    assert any(row["link_type"] == "resolution_merge" for row in app.state.entity_links.values())


def test_merge_defer_keeps_candidate_out_of_active_queue() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        client.get("/v1/dashboard/connectors", headers=HEADERS)
        worker = app.state.connector_workers["tenant-a:google_calendar"]
        worker.resolver.entities = {"source": {"id": "source", "display_name": "A", "entity_type": "customer"},
                                    "target": {"id": "target", "display_name": "B", "entity_type": "customer"}}
        candidate = ResolutionCandidate("event", "target", 0.81, "name", new_entity_id="source")
        worker.resolver.candidates = [candidate]
        response = client.post(f"/v1/dashboard/merge/{candidate.candidate_id}/resolve", headers=HEADERS,
                               json={"action": "defer"})
        queue = client.get("/v1/dashboard/merge-candidates", headers=HEADERS)
    assert response.status_code == 200 and response.json()["status"] == "deferred"
    assert queue.json()["items"] == []


def test_empty_queues_return_empty_lists() -> None:
    with TestClient(create_app(in_memory=True)) as client:
        feedback = client.get("/v1/dashboard/feedback-queue", headers=HEADERS)
        merges = client.get("/v1/dashboard/merge-candidates", headers=HEADERS)
    assert feedback.status_code == merges.status_code == 200
    assert feedback.json()["items"] == [] and merges.json()["items"] == []


def test_dashboard_connector_endpoints_require_authentication() -> None:
    with TestClient(create_app(in_memory=True)) as client:
        assert client.get("/v1/dashboard/connectors").status_code == 401
        assert client.get("/v1/dashboard/feedback-queue").status_code == 401
        assert client.post("/v1/dashboard/dream/trigger").status_code == 401
