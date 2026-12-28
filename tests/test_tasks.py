"""Task API contracts against both the in-memory service and migrated SQL storage."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

HOSTED = Path(__file__).resolve().parents[1] / "hosted"
sys.path.insert(0, str(HOSTED))
from hosted.tests.p3_helpers import api_environment, db_client, migrated_sqlite_template, migrated_url, tenant
from jm_hosted.main import create_app

CONFIG = {"name": "run", "owner": "quality", "version": "1", "actions": ["yes", "no"],
          "categories": ["check"], "factors": ["risk"], "oracle_policy": "reported"}


@pytest.fixture(params=["memory", "sql"])
def api(request, api_environment, monkeypatch):
    monkeypatch.chdir(HOSTED)
    if request.param == "sql":
        client = request.getfixturevalue("db_client")
        _, headers = tenant(client)
        client.headers.update(headers)
        key = headers["Authorization"].removeprefix("Bearer ")
        client.app.state.settings.jm_rate_limit_exempt_keys.add(key)
        yield client
    else:
        with TestClient(create_app(in_memory=True), headers={"X-API-Key": "demo-owner-a"}) as client:
            client.app.state.fixture_plans = {"tenant-a": "pro"}
            yield client


@pytest.fixture
def run(api):
    response = api.post("/v1/eval-agents", json=CONFIG)
    assert response.status_code == 201, response.text
    agent = response.json()
    return f"/v1/spaces/{agent['space_id']}", agent["agent_id"]


def create(api, run, **fields):
    response = api.post(run[0] + "/tasks", json={"name": "batch", **fields})
    assert response.status_code == 201, response.text
    return response.json()


def detail(api, run, task):
    response = api.get(f"{run[0]}/tasks/{task}")
    assert response.status_code == 200, response.text
    return response.json()


def score(api, run, task=None, key=None):
    data = {"reference": {"reference_id": "case"}, "category": "check", "factors": {"risk": .4}}
    if task:
        data["task_id"] = task
    return api.post(run[0] + "/score", json=data, headers={"Idempotency-Key": key or str(uuid4())})


def review(api, run, receipt, *, correct=True, task=None, at=None):
    action = receipt["action"] if correct else next(a for a in CONFIG["actions"] if a != receipt["action"])
    data = {"receipt_id": receipt["receipt_id"], "executed_action": action, "evidence_id": "review",
            "observed_at": at or datetime.now(timezone.utc).isoformat(), "factors": {"risk": .4}}
    if task:
        data["task_id"] = task
    return api.post(run[0] + "/verify", json=data)


def test_create(api, run):
    task = create(api, run, metadata={"source": ["ci"]})
    assert UUID(task["id"]) and task["status"] == "open"
    assert task["metadata"] == {"source": ["ci"]} and task["completed_at"] is None


def test_agent_and_filter(api, run):
    task = create(api, run, agent_id=run[1])
    create(api, run)
    assert task["agent_id"] == run[1]
    items = api.get(run[0] + "/tasks", params={"agent_id": run[1]}).json()["items"]
    assert [item["id"] for item in items] == [task["id"]]


def test_pagination(api, run):
    ids = {create(api, run)["id"] for _ in range(3)}
    url = run[0] + "/tasks"
    first = api.get(url, params={"limit": 2}).json()
    second = api.get(url, params={"limit": 2, "cursor": first["next_cursor"]}).json()
    assert len(first["items"]) == 2 and len(second["items"]) == 1
    assert {item["id"] for page in (first, second) for item in page["items"]} == ids
    assert second["next_cursor"] is None


def test_status_and_metadata(api, run):
    task = create(api, run)
    url = run[0] + "/tasks"
    changed = api.patch(f"{url}/{task['id']}", json={"metadata": {"exit": 42}, "status": "failed"})
    assert changed.json()["metadata"] == {"exit": 42} and changed.json()["completed_at"]
    assert api.get(url, params={"status": "open"}).json()["items"] == []
    assert api.get(url, params={"status": "failed"}).json()["items"][0]["id"] == task["id"]
    assert api.patch(f"{url}/{task['id']}", json={"status": "open"}).status_code == 409


def test_date_range(api, run):
    task = create(api, run)
    url = run[0] + "/tasks"
    assert len(api.get(url, params={"since": task["created_at"]}).json()["items"]) == 1
    assert api.get(url, params={"until": task["created_at"]}).json()["items"] == []
    instant = datetime.fromisoformat(task["created_at"]).astimezone(timezone(timedelta(hours=8))).isoformat()
    assert api.get(url, params={"until": instant}).json()["items"] == []


def test_receipts_and_summary(api, run):
    tid = create(api, run)["id"]
    receipt = score(api, run, tid).json()
    assert receipt["task_id"] == tid
    summary = detail(api, run, tid)
    assert summary["decision_count"] == 1 and summary["verified_count"] == 0
    assert summary["decisions"][0]["receipt_id"] == receipt["receipt_id"]
    assert summary["decisions"][0]["correct"] is None


def test_verify_can_attach(api, run):
    tid = create(api, run)["id"]
    receipt = score(api, run).json()
    verified = review(api, run, receipt, task=tid)
    assert verified.status_code == 200, verified.text
    summary = detail(api, run, tid)
    assert summary["decision_count"] == summary["verified_count"] == summary["verified_correct"] == 1


def test_complete_measured_accuracy(api, run):
    tid = create(api, run)["id"]
    for correct in (True, False):
        receipt = score(api, run, tid).json()
        assert review(api, run, receipt, correct=correct).status_code == 200
    score(api, run, tid)
    result = api.post(f"{run[0]}/tasks/{tid}/complete").json()
    assert result["status"] == "completed" and result["completed_at"]
    assert (result["decision_count"], result["verified_count"], result["accuracy"]) == (3, 2, .5)


def test_empty_completion_is_final(api, run):
    tid = create(api, run)["id"]
    path = f"{run[0]}/tasks/{tid}/complete"
    assert api.post(path).json()["accuracy"] is None
    assert api.post(path).status_code == 409
    assert score(api, run, tid).status_code == 409


def test_replays_do_not_count_twice(api, run):
    tid, key = create(api, run, expected_steps=1)["id"], str(uuid4())
    receipt = score(api, run, tid, key).json()
    stamp = datetime.now(timezone.utc).isoformat()
    assert review(api, run, receipt, at=stamp, task=tid).status_code == 200
    assert detail(api, run, tid)["status"] == "completed"
    assert score(api, run, tid, key).json()["receipt_id"] == receipt["receipt_id"]
    assert review(api, run, receipt, at=stamp, task=tid).status_code == 200
    assert detail(api, run, tid)["verified_count"] == detail(api, run, tid)["decision_count"] == 1


def test_verify_cannot_move_receipt(api, run):
    one, two = create(api, run)["id"], create(api, run)["id"]
    receipt = score(api, run, one).json()
    assert review(api, run, receipt, task=two).status_code == 409
    assert detail(api, run, one)["verified_count"] == detail(api, run, two)["decision_count"] == 0


def test_unknown_task(api, run):
    assert api.get(f"{run[0]}/tasks/{uuid4()}").status_code == 404


def test_space_isolation(api, run):
    tid = create(api, run)["id"]
    other = api.post("/v1/eval-agents", json={**CONFIG, "name": "another"}).json()
    other_run = (f"/v1/spaces/{other['space_id']}", other["agent_id"])
    assert api.get(f"{other_run[0]}/tasks/{tid}").status_code == 404
    assert score(api, other_run, tid).status_code == 404
    assert api.post(run[0] + "/tasks", json={"name": "bad", "agent_id": other["agent_id"]}).status_code == 404


def test_implicit_task_on_score(api, run):
    tid = str(uuid4())
    assert score(api, run, tid).status_code == 201
    assert detail(api, run, tid)["decision_count"] == 1


def test_untracked_decision(api, run):
    receipt = score(api, run).json()
    assert "task_id" not in receipt
    assert review(api, run, receipt).status_code == 200
    assert api.get(run[0] + "/tasks").json()["items"] == []


def test_partial_task_and_conflicting_score_replay(api, run):
    tid, key = create(api, run)["id"], str(uuid4())
    assert score(api, run, tid, key).status_code == 201
    assert score(api, run, key=key).status_code == 409
    closed = api.patch(f"{run[0]}/tasks/{tid}", json={"status": "partial"})
    assert closed.json()["status"] == "partial" and closed.json()["accuracy"] is None


def test_unlabeled_review_does_not_count(api, run, monkeypatch):
    from jm_hosted.scoring.oracle import TrustedEvidence

    def pending(request, decision, policy, payload, evidence_policy):
        return TrustedEvidence(decision.tenant, decision.receipt_id, decision.reference_id,
                               payload.evidence_id, payload.observed_at, "pending"), "reported"

    monkeypatch.setattr("jm_hosted.routers.verify.resolve_evidence", pending)
    monkeypatch.setattr("jm_hosted.storage.flows.resolve_evidence", pending)
    tid = create(api, run, expected_steps=1)["id"]
    receipt = score(api, run, tid).json()
    assert review(api, run, receipt).json()["verdict"] == "NO_LABEL"
    summary = detail(api, run, tid)
    assert (summary["status"], summary["verified_count"], summary["accuracy"]) == ("open", 0, None)
