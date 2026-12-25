from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from jm_hosted.main import create_app
from jm_hosted.scoring.oracle import Decision


HEADERS = {"X-API-Key": "demo-owner-a"}


def _space(client: TestClient) -> UUID:
    response = client.post("/v1/spaces", headers=HEADERS, json={
        "name": "Operations", "categories": ["triage", "followup"],
        "actions": ["approve", "escalate"], "factors": ["risk"], "oracle_policy": "oracle",
    })
    assert response.status_code == 201, response.text
    space = response.json()
    assert datetime.fromisoformat(space["created_at"]).tzinfo is not None
    listing = client.get("/v1/spaces", headers=HEADERS).json()["items"]
    assert next(row for row in listing if row["id"] == space["id"])["created_at"] == space["created_at"]
    return UUID(space["id"])


def _seed(app: object, space_id: UUID, count: int = 5) -> None:
    state = app.state  # type: ignore[attr-defined]
    now = datetime.now(timezone.utc)
    for index in range(count):
        receipt = uuid4()
        category = "triage" if index % 2 == 0 else "followup"
        decision = Decision(tenant="tenant-a", space_id=space_id, receipt_id=receipt,
                            reference_id=f"case-{index}", scored_at=now - timedelta(minutes=count - index),
                            category=category, factors=(0.5,), recommended_action="approve",
                            cold_action="escalate", confidence=0.7 + index / 100)
        state.decisions[receipt] = decision
        if index < count - 1:
            state.finals[receipt] = "CONFIRM" if index % 3 else "OVERRIDE"


def test_overview_returns_stat_cards_with_correct_shape() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        space_id = _space(client)
        _seed(app, space_id)
        response = client.get("/v1/dashboard/overview", headers=HEADERS)
    body = response.json()
    assert response.status_code == 200
    assert body["space"]["name"] == "Operations"
    assert body["total_decisions"] == 5
    assert {"accuracy", "conservation", "gate_status"} <= set(body["stats"])


def test_accuracy_by_category_returns_per_category_data() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        space_id = _space(client)
        _seed(app, space_id)
        response = client.get("/v1/dashboard/accuracy-by-category", headers=HEADERS,
                              params={"space_id": str(space_id)})
    assert response.status_code == 200
    assert {row["category"] for row in response.json()["items"]} == {"triage", "followup"}
    assert all("accuracy" in row and "gate_status" in row for row in response.json()["items"])


def test_gate_timeline_returns_ordered_decision_points() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        space_id = _space(client)
        _seed(app, space_id, count=6)
        response = client.get("/v1/dashboard/gate-timeline", headers=HEADERS,
                              params={"space_id": str(space_id)})
        scoped = client.get(f"/v1/spaces/{space_id}/dashboard/timeline", headers=HEADERS)
        assert scoped.json() == response.json()
        assert scoped.json()["points"] == scoped.json()["items"]
    points = response.json()["items"]
    assert response.status_code == 200
    assert len(points) == 6
    assert [point["timestamp"] for point in points] == sorted(point["timestamp"] for point in points)
    assert points[-1]["running_accuracy"] is not None


def test_recent_decisions_respects_limit_parameter() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        space_id = _space(client)
        _seed(app, space_id, count=8)
        response = client.get("/v1/dashboard/recent-decisions", headers=HEADERS,
                              params={"space_id": str(space_id), "limit": 3})
    assert response.status_code == 200
    assert len(response.json()["items"]) == 3
    assert response.json()["items"][0]["reference_id"] == "case-7"


def test_dashboard_endpoints_require_authentication() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        for path in ("overview", "accuracy-by-category", "gate-timeline", "recent-decisions"):
            assert client.get(f"/v1/dashboard/{path}").status_code == 401


def test_overview_defaults_to_first_tenant_space() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        space_id = _space(client)
        _seed(app, space_id, count=1)
        response = client.get("/v1/dashboard/overview", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["space"]["id"] == str(space_id)


def test_dashboard_is_tenant_scoped() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        space_id = _space(client)
        _seed(app, space_id)
        foreign = client.get("/v1/dashboard/overview", headers={"X-API-Key": "demo-owner-b"})
    assert foreign.status_code == 404


def test_empty_dashboard_has_null_accuracy_and_empty_lists() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        _space(client)
        overview = client.get("/v1/dashboard/overview", headers=HEADERS)
        recent = client.get("/v1/dashboard/recent-decisions", headers=HEADERS)
    assert overview.status_code == 200
    assert overview.json()["accuracy"] is None
    assert recent.json()["items"] == []


def test_unknown_space_returns_not_found() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        _space(client)
        response = client.get("/v1/dashboard/overview", headers=HEADERS,
                              params={"space_id": str(uuid4())})
    assert response.status_code == 404
