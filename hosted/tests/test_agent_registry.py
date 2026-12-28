"""Eval-agent lifecycle contracts against both hosted stores."""
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest

from tests.p3_helpers import tenant

BODY = dict(name="claims", version="1", owner="risk", categories=["routine"],
            actions=["do", "wait"], factors=["age"], prior=[0.2, 0.8])
ROOT = "/v1/eval-agents"


@pytest.fixture(params=["client", "db_client"])
def api(request):
    client = request.getfixturevalue(request.param)
    if request.param == "client":
        client.app.state.fixture_plans = {"tenant-a": "pro"}
        headers = {"X-API-Key": "demo-owner-a"}
    else:
        _, headers = tenant(client)
    return client, headers


def create(api):
    client, headers = api
    response = client.post(ROOT, headers=headers, json=BODY)
    assert response.status_code == 201, response.text
    return response.json()


def test_summary_and_filters(api):
    client, headers = api
    agent = create(api)
    assert agent["deployment_env"] == "staging" and agent["is_active"]
    path = f"{ROOT}/{agent['agent_id']}"
    detail = client.get(path, headers=headers).json()
    assert detail["created_at"] == agent["created_at"]
    assert detail["updated_at"] == agent["updated_at"]
    assert detail["stats"] == {"decisions": 0, "accuracy": None, "jev_delta": None}
    assert client.get(ROOT, params={"owner": "risk", "env": "staging"}, headers=headers).json() == [detail]
    for filters in [{"owner": "other"}, {"deployment_env": "production"}]:
        assert client.get(ROOT, params=filters, headers=headers).json() == []


def test_edit_metadata(api):
    client, headers = api
    agent = create(api)
    path = f"{ROOT}/{agent['agent_id']}"
    updated = client.patch(path, headers=headers, json={"deployment_env": "prod", "description": "release"}).json()
    assert updated["space_id"] == agent["space_id"] and updated["description"] == "release"
    assert client.patch(path, headers=headers, json={"description": None}).json()["description"] is None
    assert client.patch(path, headers=headers, json={"version": None}).status_code == 422


def test_retire_preserves_space(api):
    client, headers = api
    agent = create(api)
    path = f"{ROOT}/{agent['agent_id']}"
    assert client.delete(path, headers=headers).status_code == 204
    assert client.get(ROOT, headers=headers).json() == []
    assert client.get(path + "/space", headers=headers).status_code == 404
    assert agent["space_id"] in client.get("/v1/spaces", headers=headers).text


def test_invalid_create_does_not_allocate(api):
    client, headers = api
    assert client.post(ROOT, headers=headers, json={**BODY, "version": ""}).status_code == 422
    assert client.post(ROOT, headers=headers, json={**BODY, "name": " "}).status_code == 422
    assert client.get("/v1/spaces", headers=headers).json()["items"] == []


def test_removing_backing_space_retires_agent(api):
    client, headers = api
    agent = create(api)
    assert client.delete(f"/v1/spaces/{agent['space_id']}", headers=headers).status_code == 204
    assert client.get(ROOT, headers=headers).json() == []
    assert client.get(f"{ROOT}/{agent['agent_id']}/space", headers=headers).status_code == 404


def test_credential_registry_remains_independent(db_client, monkeypatch):
    state = db_client.app.state
    monkeypatch.setattr(state, "settings", state.settings.model_copy(update={"jm_v3_agents": True}))
    _, headers = tenant(db_client)
    agent = create((db_client, headers))
    legacy = db_client.post("/v1/agents", params={"space_id": agent["space_id"]}, headers=headers,
                            json={"name": "reviewer", "allowed_categories": ["routine"]})
    assert legacy.status_code == 201, legacy.text
    listing = db_client.get("/v1/agents", headers=headers).json()
    assert listing["next_cursor"] is None
    assert [item["agent_id"] for item in listing["items"]] == [legacy.json()["agent_id"]]
    assert [item["agent_id"] for item in db_client.get(ROOT, headers=headers).json()] == [agent["agent_id"]]


def test_durable_version_change_is_atomic(db_client):
    tid, headers = tenant(db_client)
    agent = create((db_client, headers))
    path = f"{ROOT}/{agent['agent_id']}"
    denied = db_client.patch(path, headers=headers, json={"version": "2"})
    assert denied.status_code == 409, denied.text
    assert db_client.get(path, headers=headers).json()["space_id"] == agent["space_id"]
    upgrade = db_client.post("/v1/admin/set-tier", headers={"Authorization": "Bearer test-operator"},
                             json={"tenant_id": tid, "plan": "pro"})
    assert upgrade.status_code == 200, upgrade.text
    result = db_client.patch(path, headers=headers, json={"version": "2"})
    assert result.status_code == 200, result.text
    updated = result.json()
    assert updated["space_id"] != agent["space_id"]
    assert db_client.get(path + "/space", headers=headers).json() == {"space_id": updated["space_id"]}
    spaces = db_client.get("/v1/spaces", headers=headers).json()["items"]
    assert len(spaces) == 2
    assert all(space["config"]["prior"] == BODY["prior"] for space in spaces)


def test_tenant_scope(db_client):
    _, first = tenant(db_client)
    _, other = tenant(db_client)
    agent = create((db_client, first))
    path = f"{ROOT}/{agent['agent_id']}"
    assert db_client.get(path, headers=other).status_code == 404
    assert db_client.delete(path, headers=other).status_code == 404


def test_warm_start_after_review(client, headers):
    client.app.state.fixture_plans = {"tenant-a": "pro"}
    agent = create((client, headers))
    path = f"{ROOT}/{agent['agent_id']}"
    for i in range(20):
        result = client.post(path + "/score", headers={**headers, "Idempotency-Key": str(uuid4())},
                             json={"reference": {"reference_id": f"r{i}"}, "category": "routine", "factors": {"age": 0.4}})
        assert result.status_code == 201, result.text
        scored = result.json()
        verified = client.post(path + "/verify", headers=headers, json={
            "receipt_id": scored["receipt_id"], "evidence_id": f"e{i}", "observed_at": datetime.now(timezone.utc).isoformat(),
            "executed_action": scored["action"], "factors": {"age": 0.4}})
        assert verified.status_code == 200, verified.text
    learned = client.app.state.scorers["tenant-a", UUID(agent["space_id"])].mu.flatten().tolist()
    assert learned != BODY["prior"]
    assert client.get(path + "/jev", headers=headers).json()["paired"] == 20
    assert client.get(path, headers=headers).json()["stats"]["decisions"] == 20
    upgraded = client.patch(path, headers=headers, json={"version": "2"}).json()
    spaces = {s["id"]: s for s in client.get("/v1/spaces", headers=headers).json()["items"]}
    assert upgraded["space_id"] != agent["space_id"]
    assert spaces[upgraded["space_id"]]["config"]["prior"] == learned
    assert spaces[agent["space_id"]]["config"]["prior"] == BODY["prior"]
