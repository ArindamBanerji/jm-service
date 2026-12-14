"""Request-state integration for regime and qualification safeguards."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from .detector import RegimeDetector
from .qualification import QualificationEngine


def _state(request: Any) -> tuple[RegimeDetector, QualificationEngine]:
    return request.app.state.regime_detector, request.app.state.qualification_engine


def record_verification(request: Any, tenant_id: str, space_id: UUID, decision: Any,
                       verdict: str, executed_action: str) -> list[dict[str, Any]]:
    detector, qualification = _state(request)
    category = str(decision.category)
    events = detector.record(tenant_id, space_id, category, correct=verdict == "CONFIRM",
                             action=executed_action, factors=tuple(decision.factors), at=decision.scored_at)
    for event in events:
        request.app.state.regime_closed.add((tenant_id, space_id, category))
        request.app.state.regime_notifications.append({"event_id": event["id"], "queued_at": event["detected_at"]})
    regime_ids = [event["id"] for event in detector.events(tenant_id, space_id, include_resolved=False)
                  if event.get("category") == category]
    qualification.record_verification(tenant_id, space_id, category, verdict == "CONFIRM", regime_ids=regime_ids)
    values = qualification.metrics(tenant_id, space_id)
    category_count = int(values.get(category, {}).get("verified", 0))
    if category_count >= qualification.min_initial_decisions and not qualification.status(tenant_id, space_id)["qualified"]:
        initial_record = qualification.initial_qualification(tenant_id, space_id)
        if initial_record["status"] == "passed":
            request.app.state.regime_closed.difference_update(
                (tenant_id, space_id, name) for name in values if name not in {
                    item.get("category") for item in detector.events(tenant_id, space_id, include_resolved=False)})
    periodic = qualification.periodic_requalification(tenant_id, space_id)
    if periodic is not None and periodic["status"] == "failed":
        for name in values:
            request.app.state.regime_closed.add((tenant_id, space_id, name))
    for event in detector.events(tenant_id, space_id, include_resolved=False):
        event_category = str(event.get("category") or category)
        post_record = qualification.post_regime_qualification(tenant_id, space_id, event["id"], category=event_category)
        if post_record is not None and post_record["status"] == "passed":
            detector.resolve(tenant_id, space_id, event["id"], "adapted")
            request.app.state.regime_closed.discard((tenant_id, space_id, event_category))
    return events
