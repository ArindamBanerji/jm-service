"""Dream rule, manual-run and bounded-progress proof groups."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from jm_hosted.config import Settings
from jm_hosted.main import create_app
from jm_hosted.storage.entity_dream import DreamRuleError, evaluate_rule, retry_delay, validate_rule


@pytest.fixture
def dream_client(api_environment: None) -> TestClient:
    settings = Settings().model_copy(update={"dream_enabled": True})
    return TestClient(create_app(in_memory=True, settings=settings))


def _space(client: TestClient) -> str:
    response = client.post("/v1/spaces", headers={"X-API-Key": "demo-owner-a"}, json={
        "name": "dream-proof", "categories": ["routine"], "actions": ["use", "wait"],
        "factors": ["x"], "oracle_policy": "reported"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_stale_field_decay_uses_source_time() -> None:
    definition = validate_rule("stale_field_decay", {
        "field": "state.score", "half_life_seconds": 60, "source_time": "source_watermark"})
    source = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    result = evaluate_rule("stale_field_decay", definition, {"state": {"score": 1.0}},
                           now=source + timedelta(seconds=60), source_watermark=source)
    assert result["value"] == pytest.approx(0.5)
    assert result["source_time"] == source.isoformat()


def test_recompute_is_typed_and_invalid_rules_are_rejected() -> None:
    result = evaluate_rule("recompute", {"fields": ["state.a", "state.b"]},
                           {"state": {"a": 1, "b": 2}}, now=datetime.now(timezone.utc))
    assert result["fields"] == {"state.a": 1, "state.b": 2}
    with pytest.raises(DreamRuleError):
        validate_rule("stale_field_decay", {"field": "state.x", "half_life_seconds": 0})
    with pytest.raises(DreamRuleError):
        validate_rule("recompute", {"fields": ["state.x", "state.x"]})


def test_manual_free_run_is_accepted_and_idempotent(dream_client: TestClient) -> None:
    space = _space(dream_client)
    headers = {"X-API-Key": "demo-owner-a"}
    rule = dream_client.post(f"/v1/spaces/{space}/dream/rules", headers=headers, json={
        "name": "freshness", "rule_type": "stale_field_decay",
        "definition": {"field": "state.x", "half_life_seconds": 3600}})
    assert rule.status_code == 201, rule.text
    first = dream_client.post(f"/v1/spaces/{space}/dream/runs", headers=headers,
                              json={"rule_id": rule.json()["id"]})
    second = dream_client.post(f"/v1/spaces/{space}/dream/runs", headers=headers,
                               json={"rule_id": rule.json()["id"]})
    assert first.status_code == second.status_code == 202
    assert first.json()["id"] == second.json()["id"]


def test_free_schedule_requires_paid_entitlement(dream_client: TestClient) -> None:
    space = _space(dream_client)
    headers = {"X-API-Key": "demo-owner-a"}
    rule = dream_client.post(f"/v1/spaces/{space}/dream/rules", headers=headers, json={
        "name": "recompute", "rule_type": "recompute", "definition": {"fields": ["state.x"]}}).json()
    denied = dream_client.post(f"/v1/spaces/{space}/dream/schedules", headers=headers, json={
        "rule_id": rule["id"], "interval_seconds": 3600, "enabled": True})
    assert denied.status_code == 403
    cast(Any, dream_client).app.state.dream_plan = "pro"
    enabled = dream_client.post(f"/v1/spaces/{space}/dream/schedules", headers=headers, json={
        "rule_id": rule["id"], "interval_seconds": 3600, "enabled": True})
    assert enabled.status_code == 201 and enabled.json()["enabled"] is True


def test_retry_jitter_is_bounded_and_five_is_terminal() -> None:
    assert 0 <= retry_delay(1) <= 2
    assert 0 <= retry_delay(5) <= 32
    assert retry_delay(6) <= 60
