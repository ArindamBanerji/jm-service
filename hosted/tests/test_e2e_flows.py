from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI, Request

from jm_hosted.auth import tenant_id
from jm_hosted.main import create_app


SPACE = {
    "name": "journey",
    "categories": ["routine"],
    "actions": ["accept", "reject"],
    "factors": ["age"],
    "oracle_policy": "fixture",
}


async def _tenant_from_header(request: Request) -> str:
    value = request.headers.get("x-e2e-tenant")
    if not value:
        raise RuntimeError("missing x-e2e-tenant")
    request.state.plan = "pro"
    return value


@pytest_asyncio.fixture
async def api(api_environment: None) -> AsyncIterator[tuple[httpx.AsyncClient, FastAPI, str]]:
    tenant = f"tenant-{uuid4()}"
    app = create_app(in_memory=True)
    app.dependency_overrides[tenant_id] = _tenant_from_header
    # The development fixture normally limits free tenants to one space. E2E
    # journeys intentionally exercise source/target space behavior as well.
    from jm_hosted.routers import spaces

    original_limit = spaces.enforce_space_limit
    spaces.enforce_space_limit = lambda *_: None
    headers = {"X-E2E-Tenant": tenant, "X-API-Key": "e2e-owner"}
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            client.headers.update(headers)
            yield client, app, tenant
    finally:
        spaces.enforce_space_limit = original_limit
        app.dependency_overrides.clear()


def _headers(tenant: str) -> dict[str, str]:
    return {"X-E2E-Tenant": tenant, "X-API-Key": "e2e-owner"}


async def _space(client: httpx.AsyncClient, *, name: str = "journey", tenant: str | None = None,
                 **overrides: Any) -> str:
    body = {**SPACE, "name": name, **overrides}
    response = await client.post(
        "/v1/spaces", headers=_headers(tenant or client.headers["X-E2E-Tenant"]),
        json=body,
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    assert set(payload) >= {"id", "config", "revision", "evidence_policy"}
    return str(payload["id"])


async def _score(client: httpx.AsyncClient, space_id: str, index: int, *, tenant: str | None = None,
                 factors: dict[str, float] | None = None, entity_id: str | None = None) -> dict[str, Any]:
    active_tenant = tenant or client.headers["X-E2E-Tenant"]
    body: dict[str, Any] = {
        "reference": {"reference_id": f"case-{index}"},
        "category": "routine",
        "factors": factors or {"age": .5 + (index % 2) * .1},
    }
    if entity_id is not None:
        body["entity_id"] = entity_id
    response = await client.post(
        f"/v1/spaces/{space_id}/score",
        headers={**_headers(active_tenant), "Idempotency-Key": str(uuid4())}, json=body,
    )
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["receipt_id"] and result["category"] == "routine"
    assert result["action"] in {"accept", "reject"}
    assert isinstance(result["ranked"], list) and len(result["ranked"]) == 2
    return result


async def _verify(client: httpx.AsyncClient, space_id: str, score: dict[str, Any], index: int,
                  *, tenant: str | None = None, executed_action: str | None = None) -> dict[str, Any]:
    active_tenant = tenant or client.headers["X-E2E-Tenant"]
    observed_at = datetime.now(timezone.utc).isoformat()
    action = executed_action or str(score["action"])
    response = await client.post(
        f"/v1/spaces/{space_id}/verify", headers=_headers(active_tenant), json={
                "receipt_id": score["receipt_id"], "evidence_id": f"evidence-{index}",
            "observed_at": observed_at, "executed_action": action,
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["receipt_id"] == score["receipt_id"]
    assert result["verdict"] in {"CONFIRM", "OVERRIDE", "NO_LABEL"}
    assert set(result["gate"]) >= {"category", "verified", "status"}
    return result


async def _score_verify_many(client: httpx.AsyncClient, space_id: str, count: int,
                             *, tenant: str | None = None, wrong: bool = False) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for index in range(count):
        scored = await _score(client, space_id, index, tenant=tenant)
        action = scored["action"]
        if wrong:
            action = "reject" if action == "accept" else "accept"
        results.append(await _verify(client, space_id, scored, index, tenant=tenant,
                                     executed_action=action))
    return results


async def _open_gate(client: httpx.AsyncClient, space_id: str, *, tenant: str | None = None) -> dict[str, Any]:
    await _score_verify_many(client, space_id, 20, tenant=tenant)
    response = await client.get(f"/v1/spaces/{space_id}/gate",
                                headers=_headers(tenant or client.headers["X-E2E-Tenant"]))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["categories"][0]["status"] == "OPEN"
    return result


@pytest.mark.asyncio
async def test_score_verify_gate_flow(api: tuple[httpx.AsyncClient, FastAPI, str]) -> None:
    client, _, tenant = api
    space_id = await _space(client)
    initial = await _score_verify_many(client, space_id, 3, tenant=tenant)
    assert len(initial) == 3
    gate = await client.get(f"/v1/spaces/{space_id}/gate", headers=_headers(tenant))
    assert gate.status_code == 200 and gate.json()["categories"][0]["status"] == "CLOSED"
    await _score_verify_many(client, space_id, 20, tenant=tenant)
    gate = await client.get(f"/v1/spaces/{space_id}/gate", headers=_headers(tenant))
    assert gate.json()["categories"][0]["verified"] == 23
    assert gate.json()["categories"][0]["status"] == "OPEN"


@pytest.mark.asyncio
async def test_feedback_correction_flow(api: tuple[httpx.AsyncClient, FastAPI, str]) -> None:
    client, _, tenant = api
    space_id = await _space(client)
    await _open_gate(client, space_id, tenant=tenant)
    config = await client.put(f"/v1/spaces/{space_id}/feedback/config", headers=_headers(tenant),
                              json={"enabled": True, "min_feedback_before_update": 1})
    assert config.status_code == 200 and config.json()["enabled"] is True
    scored = await _score(client, space_id, 21, tenant=tenant, factors={"age": .9})
    await _verify(client, space_id, scored, 21, tenant=tenant)
    alternate = "reject" if scored["action"] == "accept" else "accept"
    correction = await client.post(f"/v1/spaces/{space_id}/feedback", headers=_headers(tenant),
                                   json={"receipt_id": scored["receipt_id"], "correct_action": alternate})
    assert correction.status_code == 200 and correction.json()["applied"] is True
    stats = await client.get(f"/v1/spaces/{space_id}/feedback/stats", headers=_headers(tenant))
    assert stats.status_code == 200
    assert stats.json()["total_events"] == 1 and stats.json()["preference_updates_applied"] == 1
    next_score = await _score(client, space_id, 22, tenant=tenant, factors={"age": .9})
    assert next_score["ranked"][0]["action"] in {"accept", "reject"}
    assert next_score["revision"] >= scored["revision"]


@pytest.mark.asyncio
async def test_regime_graduation_flow(api: tuple[httpx.AsyncClient, FastAPI, str]) -> None:
    client, app, tenant = api
    space_id = await _space(client)
    app.state.regime_detector.accuracy_window = 2
    await _open_gate(client, space_id, tenant=tenant)
    scored = await _score(client, space_id, 21, tenant=tenant)
    wrong = "reject" if scored["action"] == "accept" else "accept"
    await _verify(client, space_id, scored, 21, tenant=tenant, executed_action=wrong)
    regimes = await client.get(f"/v1/spaces/{space_id}/regimes", headers=_headers(tenant))
    assert regimes.status_code == 200 and regimes.json()["items"]
    assert regimes.json()["items"][0]["regime_type"] == "accuracy_drop"
    gate = await client.get(f"/v1/spaces/{space_id}/gate", headers=_headers(tenant))
    assert gate.json()["categories"][0]["status"] == "CLOSED"
    graduation = await client.get(f"/v1/spaces/{space_id}/graduation", headers=_headers(tenant))
    assert graduation.status_code == 200
    assert any(item["trigger"] == "regime_shift" and item["new_level"] == "SHADOW"
               for item in graduation.json()["items"])


@pytest.mark.asyncio
async def test_transfer_and_revert_flow(api: tuple[httpx.AsyncClient, FastAPI, str]) -> None:
    client, _, tenant = api
    source = await _space(client, name="source")
    target = await _space(client, name="target")
    await _open_gate(client, source, tenant=tenant)
    transfer = await client.post(f"/v1/spaces/{target}/transfer/apply", headers=_headers(tenant),
                                 json={"donor_space_id": source})
    assert transfer.status_code == 200
    result = transfer.json()
    assert result["applied"] is True and result["donor_provenance"]["donor_space_id"] == source
    target_score = await _score(client, target, 0, tenant=tenant)
    assert target_score["action"] in {"accept", "reject"}
    reverted = await client.post(f"/v1/spaces/{target}/transfer/revert", headers=_headers(tenant), json={})
    assert reverted.status_code == 200 and reverted.json()["reverted"] is True
    history = await client.get(f"/v1/spaces/{target}/transfer/history", headers=_headers(tenant))
    assert history.status_code == 200 and history.json()["items"][0]["reverted_at"] is not None
    gate = await client.get(f"/v1/spaces/{target}/gate", headers=_headers(tenant))
    assert gate.json()["categories"][0]["status"] == "CLOSED"


@pytest.mark.asyncio
async def test_counterfactual_is_read_only(api: tuple[httpx.AsyncClient, FastAPI, str]) -> None:
    client, _, tenant = api
    space_id = await _space(client)
    await _open_gate(client, space_id, tenant=tenant)
    before = (await client.get(f"/v1/spaces/{space_id}/gate", headers=_headers(tenant))).json()
    trial = await client.post(f"/v1/spaces/{space_id}/counterfactual", headers=_headers(tenant), json={
        "policy_override": {"gate_min_verified": 0, "action_weights": {"accept": .1, "reject": 2.0}},
        "decision_window": 20,
    })
    assert trial.status_code == 200
    payload = trial.json()
    assert payload["decisions_replayed"] == 20
    assert payload["policy_override"]["gate_min_verified"] == 0
    after = (await client.get(f"/v1/spaces/{space_id}/gate", headers=_headers(tenant))).json()
    assert after["revision"] == before["revision"]
    assert after["categories"] == before["categories"]


@pytest.mark.asyncio
async def test_webhook_to_score_flow(api: tuple[httpx.AsyncClient, FastAPI, str]) -> None:
    client, _, tenant = api
    space_id = await _space(client, factors=["priority", "severity", "response_time_ms"])
    mapping = await client.put("/v1/events/mapping", headers=_headers(tenant), json={
        "event_type_field": "$.type", "entity_hint_fields": ["$.email"],
        "factor_fields": ["$.priority", "$.severity", "$.response_time_ms"],
        "timestamp_field": "$.created_at", "action_field": "$.action",
    })
    assert mapping.status_code == 200 and "event_type_field" in mapping.json()["validated_fields"]
    event = await client.post("/v1/events", headers={**_headers(tenant), "Idempotency-Key": str(uuid4())}, json={
        "type": "approval_given", "email": "events@example.com", "priority": .8,
        "severity": .3, "response_time_ms": .4, "created_at": datetime.now(timezone.utc).isoformat(),
        "action": "accept",
    })
    assert event.status_code == 202
    normalized = event.json()["normalized_shape"]
    assert normalized["event_type"] == "approval_given" and normalized["entity_hints"]
    stats = await client.get("/v1/events/stats", headers=_headers(tenant))
    assert stats.json()["total_received"] == 1
    dream = await client.get("/v1/dream/status", headers=_headers(tenant))
    assert dream.status_code == 200 and dream.json()["queue_depth"] == 1
    scored = await _score(client, space_id, 0, tenant=tenant,
                          factors={key: float(value) for key, value in normalized["factors"].items()})
    assert scored["receipt_id"]


@pytest.mark.asyncio
async def test_dream_enrichment_flow(api: tuple[httpx.AsyncClient, FastAPI, str]) -> None:
    client, app, tenant = api
    space_id = await _space(client)
    entity = await client.post("/v1/entities", headers=_headers(tenant), json={
        "entity_type": "person", "display_name": "Ada Lovelace", "space_id": space_id,
        "metadata": {"source": "e2e"},
    })
    assert entity.status_code == 201
    entity_id = entity.json()["id"]
    mapping = await client.put("/v1/events/mapping", headers=_headers(tenant), json={
        "event_type_field": "$.type", "entity_hint_fields": ["$.name"],
        "factor_fields": ["$.priority"], "timestamp_field": "$.created_at",
        "action_field": "$.action",
    })
    assert mapping.status_code == 200
    event = await client.post("/v1/events", headers={**_headers(tenant), "Idempotency-Key": str(uuid4())}, json={
        "type": "meeting_completed", "name": "Ada Lovelace", "priority": .9,
        "created_at": datetime.now(timezone.utc).isoformat(), "action": "accept",
    })
    assert event.status_code == 202
    trigger = await client.post("/v1/dream/trigger", headers=_headers(tenant))
    assert trigger.status_code == 200
    status = await client.get("/v1/dream/status", headers=_headers(tenant))
    payload = status.json()
    assert payload["events_processed"] == 1 and payload["entities_enriched"] == 1
    worker = app.state.dream_schedulers[tenant].worker
    enriched = worker.entities[str(entity_id)]
    assert enriched["factor_timeline"] and enriched["factor_timeline"][0]["factors"]["priority"] == .9
    assert str(space_id) == str(enriched.get("space_id") or space_id)


@pytest.mark.asyncio
async def test_connector_sync_flow(api: tuple[httpx.AsyncClient, FastAPI, str]) -> None:
    client, _, tenant = api
    sync = await client.post("/v1/connectors/hubspot/sync", headers=_headers(tenant))
    assert sync.status_code == 200
    payload = sync.json()
    assert payload["status"]["provider"] == "hubspot"
    assert payload["status"]["mode"] == "mock" and payload["processed"] == 5
    status = await client.get("/v1/connectors/hubspot/status", headers=_headers(tenant))
    assert status.status_code == 200 and status.json()["event_count"] == 5
    resolution = await client.get("/v1/connectors/resolution/stats", headers=_headers(tenant))
    assert resolution.status_code == 200 and resolution.json()["created"] >= 1


@pytest.mark.asyncio
async def test_multi_tenant_isolation_flow(api: tuple[httpx.AsyncClient, FastAPI, str]) -> None:
    client, _, _ = api
    tenants = [f"tenant-{uuid4()}" for _ in range(3)]
    spaces: dict[str, str] = {}
    for index, tenant in enumerate(tenants):
        spaces[tenant] = await _space(client, name=f"tenant-{index}", tenant=tenant)
        await _score(client, spaces[tenant], index, tenant=tenant)
    owner, foreign = tenants[0], tenants[1]
    headers = _headers(owner)
    checks = [
        f"/v1/spaces/{spaces[foreign]}/ledger",
        f"/v1/spaces/{spaces[foreign]}/gate",
        f"/v1/spaces/{spaces[foreign]}/graduation",
        f"/v1/spaces/{spaces[foreign]}/transfer/history",
    ]
    for path in checks:
        response = await client.get(path, headers=headers)
        assert response.status_code == 404, (path, response.text)
    assert (await client.get(f"/v1/spaces/{spaces[owner]}/gate", headers=headers)).status_code == 200


@pytest.mark.asyncio
async def test_full_lifecycle_flow(api: tuple[httpx.AsyncClient, FastAPI, str]) -> None:
    client, app, tenant = api
    source = await _space(client, name="lifecycle-source")
    mapping = await client.put("/v1/events/mapping", headers=_headers(tenant), json={
        "event_type_field": "$.type", "entity_hint_fields": ["$.email"],
        "factor_fields": ["$.priority"], "timestamp_field": "$.created_at", "action_field": "$.action",
    })
    assert mapping.status_code == 200
    event = await client.post("/v1/events", headers={**_headers(tenant), "Idempotency-Key": str(uuid4())}, json={
        "type": "approval_given", "email": "lifecycle@example.com", "priority": .7,
        "created_at": datetime.now(timezone.utc).isoformat(), "action": "accept",
    })
    assert event.status_code == 202
    await _open_gate(client, source, tenant=tenant)
    feedback_config = await client.put(f"/v1/spaces/{source}/feedback/config", headers=_headers(tenant),
                                       json={"enabled": True, "min_feedback_before_update": 1})
    assert feedback_config.status_code == 200
    scored = await _score(client, source, 21, tenant=tenant)
    await _verify(client, source, scored, 21, tenant=tenant)
    alternate = "reject" if scored["action"] == "accept" else "accept"
    correction = await client.post(f"/v1/spaces/{source}/feedback", headers=_headers(tenant),
                                   json={"receipt_id": scored["receipt_id"], "correct_action": alternate})
    assert correction.status_code == 200 and correction.json()["applied"] is True
    dream = await client.post("/v1/dream/trigger", headers=_headers(tenant))
    assert dream.status_code == 200 and dream.json()["events_processed"] == 1
    app.state.regime_detector.accuracy_window = 2
    bad = await _score(client, source, 22, tenant=tenant)
    wrong = "reject" if bad["action"] == "accept" else "accept"
    await _verify(client, source, bad, 22, tenant=tenant, executed_action=wrong)
    gate = await client.get(f"/v1/spaces/{source}/gate", headers=_headers(tenant))
    assert gate.json()["categories"][0]["status"] == "CLOSED"
    graduation = await client.get(f"/v1/spaces/{source}/graduation", headers=_headers(tenant))
    assert any(item["trigger"] == "regime_shift" for item in graduation.json()["items"])
    target = await _space(client, name="lifecycle-target")
    transfer = await client.post(f"/v1/spaces/{target}/transfer/apply", headers=_headers(tenant),
                                 json={"donor_space_id": source})
    assert transfer.status_code == 200 and transfer.json()["applied"] is True
    compare = await client.post(f"/v1/spaces/{source}/counterfactual/compare", headers=_headers(tenant), json={
        "policies": [{"name": "baseline", "overrides": {}},
                     {"name": "strict", "overrides": {"gate_min_verified": 0}}],
        "decision_window": 20,
    })
    assert compare.status_code == 200 and len(compare.json()) == 2
    final_stats = await client.get(f"/v1/spaces/{source}/feedback/stats", headers=_headers(tenant))
    final_gate = await client.get(f"/v1/spaces/{source}/gate", headers=_headers(tenant))
    assert final_stats.json()["preference_updates_applied"] == 1
    assert final_gate.json()["categories"][0]["status"] == "CLOSED"
