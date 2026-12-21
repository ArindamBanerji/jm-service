from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from jm_hosted.feedback.contracts import FeedbackConfig
from jm_hosted.feedback.engine import (FeedbackDisabledError, FeedbackEngine, ReceiptContext)
from jm_hosted.main import create_app
from jm_hosted.routers import feedback as feedback_router


class FakeScorer:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def update_preference(self, *_args: Any, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {"skipped": False, "weight": 1.0}


def context(*, tenant: str = "tenant-a", space: UUID | None = None,
            receipt: UUID | None = None) -> ReceiptContext:
    return ReceiptContext(receipt_id=receipt or uuid4(), tenant_id=tenant, space_id=space or uuid4(),
                          category="routine", category_index=0, scored_action="approve",
                          factors=(0.2, 0.8), actions=("approve", "reject"),
                          ranked_actions=("approve", "reject"))


def enabled_engine(*, minimum: int = 1) -> tuple[FeedbackEngine, ReceiptContext, FakeScorer]:
    engine = FeedbackEngine()
    row = context()
    scorer = FakeScorer()
    engine.set_config(row.tenant_id, row.space_id, FeedbackConfig(enabled=True,
                      min_feedback_before_update=minimum))
    engine.register_scorer(row.tenant_id, row.space_id, scorer)
    return engine, row, scorer


def test_explicit_correction_applies_when_gate_open() -> None:
    engine, row, scorer = enabled_engine()
    result = engine.process_explicit_correction(row.receipt_id, "reject", receipt=row,
                                                tenant_id=row.tenant_id, space_id=row.space_id,
                                                gate_status="OPEN")
    assert result["applied"] is True and len(scorer.calls) == 1
    assert scorer.calls[0]["winner_action_index"] == 1


def test_explicit_correction_queues_when_gate_closed() -> None:
    engine, row, scorer = enabled_engine()
    result = engine.process_explicit_correction(row.receipt_id, "reject", receipt=row,
                                                tenant_id=row.tenant_id, space_id=row.space_id,
                                                gate_status="CLOSED")
    assert result["applied"] is False and not scorer.calls
    assert len(engine.pending_events(row.tenant_id, row.space_id)) == 1


def test_queued_feedback_applies_when_gate_opens() -> None:
    engine, row, scorer = enabled_engine()
    engine.process_explicit_correction(row.receipt_id, "reject", receipt=row,
                                       tenant_id=row.tenant_id, space_id=row.space_id,
                                       gate_status="CLOSED")
    assert engine.batch_apply_queued(tenant_id=row.tenant_id, space_id=row.space_id,
                                    gate_status="OPEN") == 1
    assert len(scorer.calls) == 1


def test_implicit_accept_uses_weak_weight() -> None:
    engine, row, scorer = enabled_engine()
    result = engine.process_implicit_signal(row.receipt_id, "accepted", receipt=row,
                                             tenant_id=row.tenant_id, space_id=row.space_id,
                                             gate_status="OPEN")
    assert result["feedback_type"] == "implicit_accept"
    assert engine.stats(row.tenant_id, row.space_id).implicit_accepted == 1
    assert scorer.calls[0]["eta_pref"] == pytest.approx(0.0015)


def test_implicit_override_creates_preference_pair() -> None:
    engine, row, scorer = enabled_engine()
    engine.process_implicit_signal(row.receipt_id, "overridden", chosen_action="reject", receipt=row,
                                   tenant_id=row.tenant_id, space_id=row.space_id, gate_status="OPEN")
    assert scorer.calls[0]["winner_action_index"] == 1


def test_feedback_disabled_by_default() -> None:
    engine = FeedbackEngine()
    row = context()
    with pytest.raises(FeedbackDisabledError):
        engine.process_explicit_correction(row.receipt_id, "reject", receipt=row,
                                            tenant_id=row.tenant_id, space_id=row.space_id,
                                            gate_status="OPEN")


def test_config_update_changes_weights() -> None:
    engine, row, _ = enabled_engine()
    config = engine.set_config(row.tenant_id, row.space_id,
                               FeedbackConfig(enabled=True, implicit_weight=0.2,
                                              explicit_weight=0.9, min_feedback_before_update=2))
    assert config.implicit_weight == pytest.approx(0.2) and config.min_feedback_before_update == 2


def test_min_feedback_threshold_is_enforced() -> None:
    engine, row, scorer = enabled_engine(minimum=2)
    first = engine.process_explicit_correction(row.receipt_id, "reject", receipt=row,
                                                tenant_id=row.tenant_id, space_id=row.space_id,
                                                gate_status="OPEN")
    assert first["applied"] is False and not scorer.calls
    second = engine.process_implicit_signal(row.receipt_id, "accepted", receipt=row,
                                            tenant_id=row.tenant_id, space_id=row.space_id,
                                            gate_status="OPEN")
    assert second["applied"] is True and len(scorer.calls) == 2


def test_stats_counts_explicit_implicit_and_updates() -> None:
    engine, row, _ = enabled_engine()
    engine.process_explicit_correction(row.receipt_id, "reject", receipt=row,
                                       tenant_id=row.tenant_id, space_id=row.space_id, gate_status="OPEN")
    engine.process_implicit_signal(row.receipt_id, "accepted", receipt=row,
                                   tenant_id=row.tenant_id, space_id=row.space_id, gate_status="OPEN")
    stats = engine.stats(row.tenant_id, row.space_id)
    assert stats.total_events == 2 and stats.explicit_count == 1 and stats.implicit_count == 1
    assert stats.preference_updates_applied == 2 and stats.last_feedback_at is not None


def test_feedback_respects_tenant_isolation() -> None:
    engine, row, _ = enabled_engine()
    with pytest.raises(LookupError):
        engine.process_explicit_correction(row.receipt_id, "reject", receipt=row,
                                            tenant_id="tenant-b", space_id=row.space_id,
                                            gate_status="OPEN")


def test_closed_gate_prevents_preference_update() -> None:
    engine, row, scorer = enabled_engine()
    engine.process_explicit_correction(row.receipt_id, "reject", receipt=row,
                                       tenant_id=row.tenant_id, space_id=row.space_id,
                                       gate_status="CLOSED")
    assert scorer.calls == []


def test_batch_apply_is_chronological() -> None:
    engine, row, scorer = enabled_engine(minimum=2)
    engine.process_explicit_correction(row.receipt_id, "reject", receipt=row,
                                       tenant_id=row.tenant_id, space_id=row.space_id, gate_status="CLOSED")
    engine.process_implicit_signal(row.receipt_id, "accepted", receipt=row,
                                   tenant_id=row.tenant_id, space_id=row.space_id, gate_status="CLOSED")
    assert engine.batch_apply_queued(tenant_id=row.tenant_id, space_id=row.space_id,
                                    gate_status="OPEN") == 2
    assert scorer.calls[0]["winner_action_index"] == 1


def test_receipt_not_found() -> None:
    engine, row, _ = enabled_engine()
    with pytest.raises(LookupError):
        engine.process_explicit_correction(uuid4(), "reject", tenant_id=row.tenant_id, space_id=row.space_id)


def test_invalid_signal_type() -> None:
    engine, row, _ = enabled_engine()
    with pytest.raises(ValueError, match="accepted or overridden"):
        engine.process_implicit_signal(row.receipt_id, "other", receipt=row,  # type: ignore[arg-type]
                                       tenant_id=row.tenant_id, space_id=row.space_id)


async def _open_gate(*_: Any, **__: Any) -> str:
    return "OPEN"


def test_feedback_router_config_stats_and_explicit_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    app = create_app(in_memory=True)
    monkeypatch.setattr(feedback_router, "_gate_status", _open_gate)
    with TestClient(app) as client:
        headers = {"X-API-Key": "demo-owner-a", "Idempotency-Key": str(uuid4())}
        space = client.post("/v1/spaces", headers=headers, json={
            "name": "feedback", "categories": ["routine"], "actions": ["approve", "reject"],
            "factors": ["risk"], "oracle_policy": "default"}).json()["id"]
        score = client.post(f"/v1/spaces/{space}/score", headers=headers,
                            json={"reference": {"reference_id": "r1"}, "category": "routine",
                                  "factors": {"risk": 0.2}}).json()
        config = client.put(f"/v1/spaces/{space}/feedback/config", headers=headers,
                            json={"enabled": True, "min_feedback_before_update": 1})
        response = client.post(f"/v1/spaces/{space}/feedback", headers=headers,
                               json={"receipt_id": score["receipt_id"], "correct_action": "reject"})
        duplicate = client.post(f"/v1/spaces/{space}/feedback", headers=headers,
                                json={"receipt_id": score["receipt_id"], "correct_action": "reject"})
        assert duplicate.status_code == 409
        stats = client.get(f"/v1/spaces/{space}/feedback/stats", headers=headers)
    assert config.status_code == 200 and response.status_code == 200
    assert response.json()["applied"] is True and stats.json()["total_events"] == 1


def test_feedback_disabled_endpoint_returns_403() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        headers = {"X-API-Key": "demo-owner-a", "Idempotency-Key": str(uuid4())}
        space = client.post("/v1/spaces", headers=headers, json={
            "name": "feedback-off", "categories": ["routine"], "actions": ["a", "b"],
            "factors": ["risk"], "oracle_policy": "default"}).json()["id"]
        score = client.post(f"/v1/spaces/{space}/score", headers=headers,
                            json={"reference": {"reference_id": "r2"}, "category": "routine",
                                  "factors": {"risk": 0.2}}).json()
        response = client.post(f"/v1/spaces/{space}/feedback", headers=headers,
                               json={"receipt_id": score["receipt_id"], "correct_action": "b"})
    assert response.status_code == 403


def test_feedback_router_requires_tenant_auth() -> None:
    with TestClient(create_app(in_memory=True)) as client:
        assert client.get(f"/v1/spaces/{uuid4()}/feedback/stats").status_code == 401


def test_sdk_feedback_methods_use_expected_routes() -> None:
    from jm_sdk.client import JMClient

    class FakeHTTP:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str, dict[str, Any]]] = []

        def request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
            self.calls.append((method, path, kwargs))
            return {"ok": True}

        def close(self) -> None:
            pass

    http = FakeHTTP()
    client = JMClient()
    client._http = http  # type: ignore[assignment]
    space, receipt = uuid4(), uuid4()
    client.feedback(space, receipt, "reject")
    client.implicit_feedback(space, receipt, "overridden", "reject")
    client.feedback_stats(space)
    client.feedback_config(space, enabled=True)
    assert [call[1] for call in http.calls] == [
        f"/v1/spaces/{space}/feedback", f"/v1/spaces/{space}/feedback/implicit",
        f"/v1/spaces/{space}/feedback/stats", f"/v1/spaces/{space}/feedback/config"]
    client.close()


def test_feedback_migration_defines_revision_and_tables() -> None:
    from pathlib import Path

    text = (Path(__file__).parents[1] / "migrations" / "versions" / "031_feedback.py").read_text()
    assert 'revision = "031_feedback"' in text and 'down_revision = "030_connectors"' in text
    assert "feedback_events" in text and "feedback_config" in text
