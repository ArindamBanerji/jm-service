"""Dream schedule activation, downgrade and catch-up contract tests."""
from __future__ import annotations

from typing import Any, cast

from fastapi.testclient import TestClient

from jm_hosted.main import create_app
from tests.test_entity_dream import _space


def _rule(client: TestClient, space: str) -> dict[str, Any]:
    response = client.post(f"/v1/spaces/{space}/dream/rules", headers={"X-API-Key": "demo-owner-a"}, json={
        "name": "daily", "rule_type": "recompute", "definition": {"fields": ["state.x"]}})
    assert response.status_code == 201, response.text
    return response.json()


def test_schedule_activation_and_deactivation(api_environment: None) -> None:
    client = TestClient(create_app(in_memory=True))
    space = _space(client); rule = _rule(client, space); headers = {"X-API-Key": "demo-owner-a"}
    cast(Any, client).app.state.dream_plan = "pro"
    schedule = client.post(f"/v1/spaces/{space}/dream/schedules", headers=headers, json={
        "rule_id": rule["id"], "interval_seconds": 3600, "enabled": True})
    assert schedule.status_code == 201
    disabled = client.patch(f"/v1/spaces/{space}/dream/schedules/{schedule.json()['id']}?enabled=false", headers=headers)
    assert disabled.status_code == 200 and disabled.json()["enabled"] is False
    client.close()


def test_downgrade_disables_new_schedule_activation(api_environment: None) -> None:
    client = TestClient(create_app(in_memory=True))
    space = _space(client); rule = _rule(client, space); headers = {"X-API-Key": "demo-owner-a"}
    cast(Any, client).app.state.dream_plan = "pro"
    schedule = client.post(f"/v1/spaces/{space}/dream/schedules", headers=headers, json={
        "rule_id": rule["id"], "interval_seconds": 3600, "enabled": False})
    assert schedule.status_code == 201
    cast(Any, client).app.state.dream_plan = "free"
    assert client.patch(f"/v1/spaces/{space}/dream/schedules/{schedule.json()['id']}?enabled=true", headers=headers).status_code == 403
    client.close()
