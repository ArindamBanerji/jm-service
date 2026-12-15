from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi.testclient import TestClient

from jm_hosted.connectors.google_calendar import GoogleCalendarConnector
from jm_hosted.connectors.slack import SlackConnector
from jm_hosted.dream import DreamEnrichmentWorker, DreamScheduler
from jm_hosted.main import create_app


def _event(event_id: str, *, entity_ids: list[str] | None = None,
           hints: list[dict[str, Any]] | None = None, event_type: str = "status_update",
           occurred_at: str = "2026-01-01T10:00:00+00:00",
           factors: dict[str, float] | None = None) -> dict[str, Any]:
    return {
        "event_id": event_id, "source": "test", "source_id": event_id,
        "entity_type": "person", "display_name": event_id,
        "entity_ids": entity_ids or [], "entity_hints": hints or [],
        "event_type": event_type, "occurred_at": occurred_at,
        "factors": factors or {"activity": 1.0},
        "timeline": {"event_type": event_type, "created_at": occurred_at},
    }


def test_dream_processes_calendar_and_slack_events() -> None:
    worker = DreamEnrichmentWorker([GoogleCalendarConnector(), SlackConnector()])
    result = worker.run_cycle()
    assert result["events_processed"] == 25
    assert result["errors"] == 0


def test_entity_resolution_matches_existing_entity_by_email() -> None:
    entities: dict[str, dict[str, Any]] = {"person-1": {"id": "person-1", "email": "ada@example.com", "display_name": "Ada"}}
    worker = DreamEnrichmentWorker(entities=entities)
    result = worker.run_cycle([_event("email-1", hints=[{"email": "ADA@example.com"}])])
    assert result["entities_enriched"] == 1
    assert entities["person-1"]["factor_timeline"][0]["event_id"] == "email-1"


def test_entity_creation_adds_pending_candidate_when_no_match() -> None:
    worker = DreamEnrichmentWorker()
    result = worker.run_cycle([_event("new-1", hints=[{"email": "new@example.com"}])])
    assert result["candidates_created"] == 1
    assert worker.pending_candidates[0]["status"] == "pending"
    assert worker.pending_candidates[0]["confidence"] > 0.8


def test_factor_timeline_records_event_factors() -> None:
    entities: dict[str, dict[str, Any]] = {"person-1": {"id": "person-1", "email": "a@example.com", "display_name": "A"}}
    worker = DreamEnrichmentWorker(entities=entities)
    worker.run_cycle([_event("factor-1", hints=[{"email": "a@example.com"}], factors={"duration": 30.0})])
    assert entities["person-1"]["factor_timeline"][0]["factors"] == {"duration": 30.0}


def test_approval_given_creates_implicit_outcome() -> None:
    worker = DreamEnrichmentWorker(entities={"p": {"id": "p", "display_name": "P"}})
    result = worker.run_cycle([_event("approval-1", entity_ids=["p"], event_type="approval_given")])
    assert result["implicit_outcomes"] == 1
    assert worker.implicit_outcomes[0]["verified"] is False


def test_meeting_completed_creates_implicit_outcome() -> None:
    worker = DreamEnrichmentWorker(entities={"p": {"id": "p", "display_name": "P"}})
    result = worker.run_cycle([_event("meeting-1", entity_ids=["p"], event_type="meeting_completed")])
    assert result["implicit_outcomes"] == 1
    assert worker.implicit_outcomes[0]["outcome"] == "completed"


def test_cooccurrence_detection_links_entities_after_three_shared_events() -> None:
    worker = DreamEnrichmentWorker(entities={"a": {"id": "a"}, "b": {"id": "b"}})
    result = worker.run_cycle([_event(f"shared-{index}", entity_ids=["a", "b"]) for index in range(3)])
    assert result["patterns_found"] == 1
    assert worker.patterns[0]["link_type"] == "co_occurrence"
    assert worker.patterns[0]["evidence_count"] == 3


def test_temporal_correlation_links_nearby_activity() -> None:
    worker = DreamEnrichmentWorker(entities={"a": {"id": "a"}, "b": {"id": "b"}})
    first = _event("time-1", entity_ids=["a"], occurred_at="2026-01-01T10:00:00+00:00")
    second = _event("time-2", entity_ids=["b"], occurred_at="2026-01-01T11:00:00+00:00")
    third = _event("time-3", entity_ids=["a"], occurred_at="2026-01-02T10:00:00+00:00")
    fourth = _event("time-4", entity_ids=["b"], occurred_at="2026-01-02T11:00:00+00:00")
    result = worker.run_cycle([first, second, third, fourth])
    assert result["patterns_found"] == 1
    assert worker.patterns[0]["link_type"] == "temporal_correlation"


def test_idempotency_does_not_duplicate_enrichment() -> None:
    entities = {"p": {"id": "p", "display_name": "P"}}
    worker = DreamEnrichmentWorker(entities=entities)
    event = _event("same-event", entity_ids=["p"])
    first = worker.run_cycle([event])
    second = worker.run_cycle([event])
    assert first["events_processed"] == 1
    assert second["skipped_duplicates"] == 1
    assert len(entities["p"]["factor_timeline"]) == 1


def test_conservation_gate_closed_skips_dream_without_consuming_queue() -> None:
    worker = DreamEnrichmentWorker(conservation_gate=False)
    worker.enqueue([_event("closed-1")])
    result = worker.run_cycle()
    assert result["skipped_closed"] is True
    assert result["events_processed"] == 0
    assert worker.queue_depth == 1


def test_bounded_cycle_stops_at_one_hundred_events() -> None:
    worker = DreamEnrichmentWorker()
    result = worker.run_cycle([_event(f"bounded-{index}") for index in range(105)])
    assert result["events_processed"] == 100
    assert len(worker.processed_event_ids) == 100


def test_scheduler_triggers_after_fifty_events() -> None:
    clock_time = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    worker = DreamEnrichmentWorker(now=lambda: clock_time[0])
    scheduler = DreamScheduler(worker, clock=lambda: clock_time[0])
    scheduler.enqueue([_event(f"threshold-{index}") for index in range(49)])
    assert scheduler.run_if_due() is None
    scheduler.enqueue([_event("threshold-49")])
    result = scheduler.run_if_due()
    assert result is not None
    assert result["events_processed"] == 50


def test_scheduler_triggers_after_one_hour() -> None:
    clock_time = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    worker = DreamEnrichmentWorker(now=lambda: clock_time[0])
    scheduler = DreamScheduler(worker, clock=lambda: clock_time[0])
    clock_time[0] += timedelta(hours=1)
    result = scheduler.run_if_due()
    assert result is not None
    assert result["last_run"] == clock_time[0].isoformat()


def test_scheduler_is_tenant_scoped() -> None:
    first = DreamScheduler(DreamEnrichmentWorker(tenant_id="tenant-a"), tenant_id="tenant-a")
    second = DreamScheduler(DreamEnrichmentWorker(tenant_id="tenant-b"), tenant_id="tenant-b")
    first.enqueue([_event("tenant-a-event")])
    assert first.status()["tenant_id"] == "tenant-a"
    assert second.status()["queue_depth"] == 0


def test_status_endpoint_returns_dream_counts() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        headers = {"X-API-Key": "demo-owner-a"}
        sync = client.post("/v1/connectors/google_calendar/sync", headers=headers)
        trigger = client.post("/v1/dream/trigger", headers=headers)
        status = client.get("/v1/dream/status", headers=headers)
    assert sync.status_code == 200
    assert trigger.status_code == 200
    assert trigger.json()["events_processed"] == 10
    assert status.status_code == 200
    assert status.json()["events_processed"] == 10


def test_patterns_endpoint_lists_discovered_patterns() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        headers = {"X-API-Key": "demo-owner-a"}
        status = client.get("/v1/dream/patterns", headers=headers)
    assert status.status_code == 200
    assert status.json()["items"] == []


def test_gate_status_can_close_manual_trigger() -> None:
    app = create_app(in_memory=True)
    app.state.dream_gate_status["tenant-a"] = "CLOSED"
    with TestClient(app) as client:
        headers = {"X-API-Key": "demo-owner-a"}
        client.post("/v1/connectors/google_calendar/sync", headers=headers)
        result = client.post("/v1/dream/trigger", headers=headers)
    assert result.status_code == 200
    assert result.json()["skipped_closed"] is True
    assert result.json()["events_processed"] == 0
