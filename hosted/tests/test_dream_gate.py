from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from jm_hosted.dream import DreamEnrichmentWorker, DreamScheduler


def _event(event_id: str, category: str, entity_id: str = "entity-1") -> dict[str, Any]:
    return {
        "event_id": event_id, "source": "test", "source_id": event_id,
        "entity_type": "person", "entity_id": entity_id, "entity_ids": [entity_id],
        "category": category, "event_type": "status_update",
        "occurred_at": "2026-01-01T10:00:00+00:00", "factors": {"activity": 1.0},
        "timeline": {"event_type": "status_update", "created_at": "2026-01-01T10:00:00+00:00"},
    }


def _gate(open_categories: set[str]):
    def check(category: str | None = None, _space_id: str | None = None) -> bool:
        return category is None or category in open_categories
    return check


def test_dream_open_category_applies_effect() -> None:
    entities = {"entity-1": {"id": "entity-1"}}
    worker = DreamEnrichmentWorker(entities=entities, conservation_gate=_gate({"routine"}))
    result = worker.run_cycle([_event("open-1", "routine")])
    assert result["events_processed"] == 1 and result["held_effects"] == []
    assert entities["entity-1"]["factor_timeline"]


def test_dream_closed_category_holds_effect() -> None:
    worker = DreamEnrichmentWorker(entities={"entity-1": {"id": "entity-1"}},
                                   conservation_gate=_gate(set()))
    worker.enqueue([_event("closed-1", "routine")])
    result = worker.run_cycle()
    assert result["events_processed"] == 0 and result["skipped_closed"] is True
    assert worker.queue_depth == 1 and result["held_effects"][0]["status"] == "pending"


def test_sibling_categories_are_checked_independently() -> None:
    entities = {"entity-1": {"id": "entity-1"}, "entity-2": {"id": "entity-2"}}
    worker = DreamEnrichmentWorker(entities=entities, conservation_gate=_gate({"routine"}))
    result = worker.run_cycle([_event("routine-1", "routine", "entity-1"),
                               _event("risk-1", "risk", "entity-2")])
    assert result["events_processed"] == 1 and result["held_effects"][0]["category"] == "risk"
    assert "factor_timeline" in entities["entity-1"] and "factor_timeline" not in entities["entity-2"]


def test_restart_rechecks_held_effect_against_current_gate() -> None:
    event = _event("restart-1", "routine")
    first = DreamEnrichmentWorker(entities={"entity-1": {"id": "entity-1"}}, conservation_gate=False)
    first.enqueue([event])
    assert first.run_cycle()["events_processed"] == 0
    entities = {"entity-1": {"id": "entity-1"}}
    restarted = DreamEnrichmentWorker(entities=entities, conservation_gate=True)
    restarted.enqueue([event])
    assert restarted.run_cycle()["events_processed"] == 1
    assert entities["entity-1"]["factor_timeline"]


def test_reopened_gate_applies_held_effect() -> None:
    state = {"open": False}
    gate = lambda *_args: state["open"]
    entities = {"entity-1": {"id": "entity-1"}}
    worker = DreamEnrichmentWorker(entities=entities, conservation_gate=gate)
    event = _event("reopen-1", "routine")
    worker.enqueue([event])
    worker.run_cycle()
    assert worker.queue_depth == 1
    state["open"] = True
    result = worker.run_cycle()
    assert result["events_processed"] == 1 and worker.queue_depth == 0


def test_manual_trigger_respects_category_gate() -> None:
    worker = DreamEnrichmentWorker(conservation_gate=_gate(set()))
    scheduler = DreamScheduler(worker, clock=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))
    scheduler.enqueue([_event("manual-1", "routine")])
    result = scheduler.trigger()
    assert result["skipped_closed"] is True and result["events_processed"] == 0
