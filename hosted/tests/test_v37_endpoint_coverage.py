"""Business outcomes for public routes whose registration aliases obscured coverage."""
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from tests.p3_helpers import score, space, tenant
from tests.test_expertise_policy import Desk, expertise_desk as expertise_desk
from tests.test_ledger import _plan, engine as engine
from tests.test_webhooks import create, public_dns


def test_published_entity_map_and_revision(desk: Desk) -> None:
    url = desk.base + "/entity-config"
    assert desk.client.get(url, headers=desk.headers).status_code == 404
    mapping = dict(fields={"v": [dict(path="state.value", kind="number", minimum=0, maximum=1)]},
                   mappings=[dict(entity_type="person", category="claims", factors={"risk": "v"})])
    written = desk.client.put(url, headers=desk.headers, json=mapping)
    assert written.status_code == 200
    read = desk.client.get(url, headers=desk.headers)
    assert read.status_code == 200 and read.json() == written.json()
    assert read.json()["revision"] > 0


def test_epoch_index_contains_new_epoch(client: TestClient, created_space: str, headers: dict[str, str]) -> None:
    path = f"/v1/spaces/{created_space}/epochs"
    assert client.get(path, headers=headers).json()["items"] == []
    payload = dict(categories=["routine"], actions=["allow", "deny"], factors=["f"],
                   expressions={"f": {"type": "identity", "field": "f"}}, prior=[0.5])
    created = client.post(path, headers=headers, json=payload)
    assert created.status_code == 201
    listed = client.get(path, headers=headers)
    assert listed.status_code == 200 and [epoch["id"] for epoch in listed.json()["items"]] == [created.json()["id"]]


def test_dream_lists_return_written_rule_and_run(client: TestClient, created_space: str, headers: dict[str, str]) -> None:
    base = f"/v1/spaces/{created_space}/dream"
    rule = client.post(base + "/rules", headers=headers,
                       json={"name": "recompute", "rule_type": "recompute", "definition": {"fields": ["state.x"]}})
    assert rule.status_code == 201
    job = client.post(base + "/runs", headers=headers, json={"rule_id": rule.json()["id"]})
    assert job.status_code == 202
    for endpoint, created in (("rules", rule), ("runs", job)):
        listed = client.get(base + "/" + endpoint, headers=headers)
        assert listed.status_code == 200 and [item["id"] for item in listed.json()["items"]] == [created.json()["id"]]


def test_connector_sync_status_and_scoped_resolution(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
    owner = {"X-API-Key": "demo-owner-a"}
    prefix = "/v1/connectors/"
    sync = client.post(prefix + "slack/sync", headers=owner)
    assert sync.status_code == 200 and sync.json()["errors"] == 0
    status = client.get(prefix + "slack/status", headers=owner)
    assert status.status_code == 200 and status.json()["tenant_id"] == sync.json()["tenant_id"]
    assert status.json()["last_sync"] and status.json()["message_count"] >= 0
    others = client.get(prefix + "resolution/candidates", headers={"X-API-Key": "demo-owner-b"})
    assert others.status_code == 200 and others.json()["items"] == []


def test_free_owner_upgrade_options_are_scoped(db_client: TestClient) -> None:
    tid, owner = tenant(db_client)
    path = f"/v1/tenants/{tid}/upgrade"
    result = db_client.get(path, headers=owner)
    assert result.status_code == 200 and result.json()["plan_url"].endswith(f"/{tid}/plan")
    plans = result.json()["plans"]
    assert plans["pro"]["max_spaces"] > plans["free"]["max_spaces"]
    _, other = tenant(db_client)
    assert db_client.get(path, headers=other).status_code in (403, 404)


def test_audit_alias_returns_issued_receipt(db_client: TestClient, engine: Engine) -> None:
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    path = f"/v1/spaces/{sid}/audit"
    assert db_client.get(path, headers=owner).status_code == 403
    _plan(engine, tid, "pro")
    receipt = score(db_client, owner, sid)
    page = db_client.get(path, headers=owner)
    assert page.status_code == 200 and page.json()["items"][0]["event_id"] == receipt["receipt_id"]


def test_qualification_alias_matches_and_hides_other_space(db_client: TestClient) -> None:
    _, owner = tenant(db_client)
    path = "/v1/spaces/" + space(db_client, owner) + "/qualification"
    result = db_client.get(path, headers=owner)
    alias = db_client.get(path + "/status", headers=owner)
    assert result.status_code == alias.status_code == 200 and result.json() == alias.json()
    _, other = tenant(db_client)
    assert db_client.get(path + "/status", headers=other).status_code == 404


def test_implicit_feedback_requires_known_receipt(desk: Desk) -> None:
    url = desk.base + "/feedback/implicit"
    signal: dict[str, Any] = {"receipt_id": str(uuid4()), "signal_type": "accepted"}
    assert desk.client.post(url, headers=desk.headers, json=signal).status_code == 404
    signal["receipt_id"] = desk.score()["receipt_id"]
    assert desk.client.post(url, headers=desk.headers, json=signal).status_code == 403
    enabled = desk.client.put(desk.base + "/feedback/config", headers=desk.headers, json={"enabled": True})
    assert enabled.status_code == 200
    result = desk.client.post(url, headers=desk.headers, json=signal)
    assert result.status_code == 200
    assert result.json()["applied"] is False


def test_hook_test_delivery_and_deactivation(db_client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    _plan(engine, tid, "pro")
    public_dns(monkeypatch)
    hook = create(db_client, owner, sid)
    path = f"/v1/spaces/{sid}/webhooks/{hook['id']}"
    send = AsyncMock(return_value=204)
    monkeypatch.setattr("jm_hosted.worker._send", send)
    sent = db_client.post(path + "/test", headers=owner)
    assert sent.status_code == 200 and sent.json() == {"status_code": 204}
    assert send.await_args and send.await_args.args[0]["payload"]["space_id"] == sid
    disabled = db_client.patch(path, headers=owner, json={"active": False})
    assert disabled.status_code == 200 and disabled.json()["active"] is False
    assert db_client.post(path + "/test", headers=owner).status_code == 404
    assert send.await_count == 1


def test_agent_reads_show_only_its_evidence(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    state = cast(Any, db_client.app).state
    monkeypatch.setattr(state, "settings", state.settings.model_copy(update={"jm_v3_agents": True}))
    _, owner = tenant(db_client)
    path = "/v1/spaces/" + space(db_client, owner) + "/agents"
    added = db_client.post(path, headers=owner, json={"name": "reader", "allowed_categories": ["routine"]})
    assert added.status_code == 201
    ident = added.json()["agent_id"]
    listing = db_client.get(path, headers=owner)
    assert listing.status_code == 200 and [row["agent_id"] for row in listing.json()["items"]] == [ident]
    _, other = tenant(db_client)
    for view in ("gate", "importance"):
        url = f"{path}/{ident}/{view}"
        result = db_client.get(url, headers=owner, params={"category": "routine"})
        assert result.status_code == 200 and result.json()["agent_id"] == ident
        if view == "gate":
            assert result.json()["verified"] == 0 and result.json()["status"] == "CLOSED"
        else:
            assert result.json()["decisions_analyzed"] == 0 and result.json()["factors"] == []
        assert db_client.get(url, headers=other, params={"category": "routine"}).status_code == 404


def test_public_openapi_advertises_preview_and_review(client: TestClient) -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "post" in paths["/v1/spaces/{space_id}/expertise/scan"]
    assert "get" in paths["/v1/spaces/{space_id}/expertise/hints"]


def test_versioned_health_refuses_stale_schema(client: TestClient) -> None:
    from tests.test_operations import _RevisionStore
    cast(Any, client.app).state.store = _RevisionStore("050_scan_envelopes")
    response = client.get("/v1/health")
    assert response.status_code == 503 and response.json()["status"] == "unavailable"
