"""Adapter contract tests use a local replay and a controlled JM client."""

from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from experiments.trmeric import live_adapter as a


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("JM_API_KEY", raising=False)
    with TestClient(a.create_app()) as test:
        yield test


def test_health_endpoint(client, monkeypatch):
    health = client.get("/api/health").json()
    assert health == dict(
        status="ok",
        mode="replay",
        jm_available=False,
        space_id=None,
        enterprises_loaded=3,
    )
    monkeypatch.setenv("JM_API_KEY", "test")
    monkeypatch.delenv("TRMERIC_REPLAY", raising=False)
    monkeypatch.setattr(
        a, "make_client", MagicMock(side_effect=RuntimeError("unavailable"))
    )
    with TestClient(a.create_app()) as offline:
        assert offline.get("/api/health").json()["mode"] == "replay"


def test_enterprises_list(client):
    orgs = client.get("/api/enterprises").json()
    assert {x["name"]: x["count"] for x in orgs} == {
        "NovaTech": 120,
        "GreenScale": 115,
        "FieldForce": 115,
    }
    for e in orgs:
        assert len(e["gate_status"]) == 4
        assert (
            client.get("/api/conservation/" + e["name"]).json()["categories"]
            == e["gate_status"]
        )
        assert (
            client.get("/api/factor-importance/" + e["name"]).json()["ranking"][0][
                "factor"
            ]
            == e["top_factor"]
        )
    assert (
        client.get("/api/enterprises/NovaTech/initiatives?limit=1&offset=1").json()[
            "items"
        ][0]["id"]
        == "TRM-NT-0002"
    )


def test_score_replay_mode(client):
    row = client.get("/api/enterprises/NovaTech/initiatives").json()["items"][0]
    body = dict(enterprise="NovaTech", initiative_id=row["id"], factors=row["factors"])
    score = client.post("/api/score", json=body).json()
    assert score["mode"] == "replay" and sum(
        score["probabilities"].values()
    ) == pytest.approx(1)
    verify = dict(receipt_id=score["receipt_id"], executed_action=score["action"])
    assert (
        "receipt_id"
        not in client.get("/api/enterprises/NovaTech/initiatives?limit=1").json()[
            "items"
        ][0]
    )
    result = client.post("/api/verify", json=verify).json()
    assert result["verified"] and result["centroid_delta"] >= 0
    assert client.post("/api/verify", json=verify).json() == result
    assert (
        client.post("/api/score", json={**body, "enterprise": "FieldForce"}).status_code
        == 404
    )
    assert (
        client.post(
            "/api/score",
            json={**body, "factors": {**row["factors"], "technical_risk": 2}},
        ).status_code
        == 422
    )


def test_score_returns_action(monkeypatch):
    monkeypatch.setenv("JM_API_KEY", "test")
    monkeypatch.delenv("TRMERIC_REPLAY", raising=False)
    jm = MagicMock()
    jm.list_spaces.return_value.items = []
    jm.create_space.return_value.id = uuid4()
    jm.gate.return_value.categories = []
    jm.score.side_effect = lambda *args, **kw: SimpleNamespace(
        receipt_id=uuid4(),
        action=a.SLOTS[1],
        confidence=0.7,
        ranked=[
            SimpleNamespace(action=v, probability=p)
            for v, p in zip(a.SLOTS, [0.1, 0.7, 0.1, 0.1])
        ],
    )
    jm.verify.return_value = SimpleNamespace(
        gate=SimpleNamespace(status="CLOSED"), learned=False, revision=0
    )
    monkeypatch.setattr(a, "make_client", lambda: jm)
    with TestClient(a.create_app()) as api:
        assert jm.score.call_count == jm.verify.call_count == 20
        assert api.get("/api/health").json()["mode"] == "live"
        row = api.get("/api/enterprises/FieldForce/initiatives").json()["items"][0]
        body = dict(
            enterprise="FieldForce", initiative_id=row["id"], factors=row["factors"]
        )
        score = api.post("/api/score", json=body).json()
        assert (
            score["mode"] == "live"
            and score["action"] == a.h.ACTIONS[row["category"]][1]
        )
        receipt = dict(receipt_id=score["receipt_id"], executed_action=score["action"])
        assert api.post("/api/verify", json=receipt).json()["verified"]
        assert jm.verify.call_args.args[-1] == a.SLOTS[1]
        jm.score.side_effect = RuntimeError("offline")
        assert api.post("/api/score", json=body).json()["mode"] == "replay"
        assert not api.get("/api/health").json()["jm_available"]
    jm.close.assert_called_once()


def test_propagation_simulate(client):
    result = client.get(
        "/api/propagation/simulate?stalled_initiative_id=TRM-NT-0001"
    ).json()
    assert result["label"] == "Simulated — JM v3 Roadmap"
    assert len(result["graph"]["nodes"]) == 15 and len(result["graph"]["edges"]) == 8
    assert result["downstream_changed"] == sum(e["changed"] for e in result["effects"])
    assert result["closed_categories"] and result["direct_changed"] > 0
    assert (
        client.get(
            "/api/propagation/simulate?stalled_initiative_id=invalid"
        ).status_code
        == 422
    )


def test_experiments_summary(client):
    result = client.get("/api/experiments/summary").json()
    assert set(result) == {f"EX-{i}" for i in range(1, 6)}
    assert (
        result["EX-5"]["series"]
        == client.get("/api/transfer/comparison").json()["series"]
    )
    assert (
        len(result["EX-1"]["series"]) == 7
        and result["EX-3"]["pre"] > result["EX-3"]["post"]
    )


def test_static_portfolio_matches_adapter_inputs() -> None:
    from experiments.trmeric.build_static_data import snapshot
    from pathlib import Path
    import json

    path = Path(__file__).parent / "frontend/src/data/replay.json"
    assert json.loads(path.read_bytes()) == json.loads(json.dumps(snapshot()))
