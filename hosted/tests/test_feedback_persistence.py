from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, cast
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select

from jm_hosted.main import create_app
from jm_hosted.db.models import entity_links, spaces
from jm_hosted.connectors.resolution import ResolutionCandidate
from jm_hosted.routers.connectors import _worker
from jm_hosted.routers.feedback import feedback_events
from tests.p3_helpers import score as db_score, tenant


CONFIG = {"name": "feedback-persistence", "categories": ["routine"],
          "actions": ["do", "wait"], "factors": ["age"], "oracle_policy": "fixture"}


def _setup(client: TestClient) -> tuple[str, dict[str, str], str]:
    tenant_id, headers = tenant(client)
    response = client.post("/v1/spaces", headers=headers, json=CONFIG)
    assert response.status_code == 201, response.text
    return response.json()["id"], headers, tenant_id


def _verify(client: TestClient, space_id: str, headers: dict[str, str], score: dict[str, Any]) -> dict[str, Any]:
    response = client.post(f"/v1/spaces/{space_id}/verify", headers=headers, json={
        "receipt_id": score["receipt_id"], "evidence_id": f"evidence_{uuid4()}",
        "observed_at": datetime.now(timezone.utc).isoformat(), "executed_action": score["action"],
    })
    assert response.status_code == 200, response.text
    return response.json()


def _open_space(client: TestClient) -> tuple[str, dict[str, str], str, dict[str, Any]]:
    space_id, headers, tenant_id = _setup(client)
    last: dict[str, Any] = {}
    for _ in range(20):
        last = db_score(client, headers, space_id, .5)
        _verify(client, space_id, headers, last)
    config = client.put(f"/v1/spaces/{space_id}/feedback/config", headers=headers,
                        json={"enabled": True, "min_feedback_before_update": 1})
    assert config.status_code == 200, config.text
    return space_id, headers, tenant_id, last


def _submit(client: TestClient, space_id: str, headers: dict[str, str], score: dict[str, Any],
            status: int = 200) -> Any:
    action = "wait" if score["action"] == "do" else "do"
    response = client.post(f"/v1/spaces/{space_id}/feedback", headers=headers,
                           json={"receipt_id": score["receipt_id"], "correct_action": action})
    assert response.status_code == status, response.text
    return response


def test_apply_three_corrections_survives_restart(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, tenant_id, score = _open_space(db_client)
    summary = db_client.get(f"/v1/spaces/{space_id}/dashboard?summary_only=true", headers=headers)
    assert summary.json() == {"total_decisions": 20, "verified": 20, "accuracy": 1.0, "trend_7d": None}
    for _ in range(3):
        score = db_score(db_client, headers, space_id, .5)
        _verify(db_client, space_id, headers, score)
        assert _submit(db_client, space_id, headers, score).json()["applied"] is True
    with TestClient(create_app()) as restarted:
        stats = restarted.get(f"/v1/spaces/{space_id}/feedback/stats", headers=headers)
        history = restarted.get(f"/v1/spaces/{space_id}/feedback/history", headers=headers).json()["items"]
        mine = restarted.get(f"/v1/spaces/{space_id}/feedback/stats?mine=true", headers=headers).json()["expert"]
    assert mine["submitted"] == 3
    shifts = [event["score_after"] - event["score_before"] for event in history]
    assert mine["changed"] == sum(abs(shift) > 1e-12 for shift in shifts)
    assert mine["categories_influenced"] == int(bool(mine["changed"]))
    for action, value in mine["shifts"].items():
        selected = [shift for shift, event in zip(shifts, history) if event["preferred_action"] == action]
        assert abs(value - sum(selected) / len(selected)) < 1e-12
    assert len(history) == 3
    for event in history:
        assert 0 <= event["score_before"] <= 1 and 0 <= event["score_after"] <= 1
        assert "context" not in event
    assert stats.status_code == 200 and stats.json()["preference_updates_applied"] == 3


def test_duplicate_correction_is_applied_once(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, tenant_id, score = _open_space(db_client)
    first = _submit(db_client, space_id, headers, score).json()
    second = _submit(db_client, space_id, headers, score, status=409).json()
    assert second["detail"] == "Correction already recorded for this receipt"
    with create_engine(migrated_url).connect() as connection:
        rows = connection.execute(select(feedback_events.c.id).where(
            feedback_events.c.tenant_id == tenant_id, feedback_events.c.space_id == space_id)).all()
    assert [str(row.id) for row in rows] == [first["event_id"]]


def test_correction_on_closed_category_is_held(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, tenant_id, score = _open_space(db_client)
    cast(FastAPI, db_client.app).state.regime_closed.add((tenant_id, UUID(space_id), "routine"))
    result = _submit(db_client, space_id, headers, score).json()
    assert result["applied"] is False


def test_open_correction_increments_scorer_revision(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, _, score = _open_space(db_client)
    with create_engine(migrated_url).connect() as connection:
        before = connection.scalar(select(spaces.c.revision).where(spaces.c.id == space_id))
    assert _submit(db_client, space_id, headers, score).json()["applied"] is True
    with create_engine(migrated_url).connect() as connection:
        after = connection.scalar(select(spaces.c.revision).where(spaces.c.id == space_id))
    assert after is not None and before is not None and after == before + 1


def test_feedback_does_not_change_verified_count(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, _, score = _open_space(db_client)
    before = db_client.get(f"/v1/spaces/{space_id}/gate", headers=headers).json()
    _submit(db_client, space_id, headers, score)
    after = db_client.get(f"/v1/spaces/{space_id}/gate", headers=headers).json()
    assert before["categories"][0]["verified"] == after["categories"][0]["verified"]


def test_dashboard_confirm_survives_restart(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, _, score = _open_space(db_client)
    _submit(db_client, space_id, headers, score)
    queue = db_client.get("/v1/dashboard/feedback-queue", headers=headers).json()
    if queue["items"]:
        event_id = queue["items"][0]["id"]
        resolved = db_client.post(f"/v1/dashboard/feedback/{event_id}/resolve", headers=headers,
                                  json={"action": "confirm"})
        assert resolved.status_code == 200
        with TestClient(create_app()) as restarted:
            assert not restarted.get("/v1/dashboard/feedback-queue", headers=headers).json()["items"]


def test_restart_replays_active_feedback_after_another_space_was_deleted(
    db_client: TestClient, migrated_url: str,
) -> None:
    deleted, headers, _ = _setup(db_client)
    receipt = db_score(db_client, headers, deleted, .5)
    pending = db_client.post(f"/v1/spaces/{deleted}/feedback", headers=headers, json={
        "receipt_id": receipt["receipt_id"], "queue_review": True,
        "correct_action": "wait" if receipt["action"] == "do" else "do",
    })
    assert pending.status_code == 200
    assert pending.json()["applied"] is False
    assert db_client.delete(f"/v1/spaces/{deleted}", headers=headers).status_code == 204

    active, owner, tenant_id, score = _open_space(db_client)
    cast(FastAPI, db_client.app).state.regime_closed.add((tenant_id, UUID(active), "routine"))
    assert _submit(db_client, active, owner, score).json()["applied"] is False
    with TestClient(create_app()) as restarted:
        assert restarted.get("/health").status_code == 200
        stats = restarted.get(f"/v1/spaces/{active}/feedback/stats", headers=owner)
        assert stats.json()["preference_updates_applied"] == 1
    with create_engine(migrated_url).connect() as connection:
        assert connection.execute(select(feedback_events.c.applied).where(
            feedback_events.c.space_id == deleted)).scalar_one() is False


def test_dashboard_merge_persists_entity_link_after_restart(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, tenant_id, _ = _open_space(db_client)
    cast(FastAPI, db_client.app).state.entity_feature_tenants.add(tenant_id)
    source = db_client.post("/v1/entities", headers=headers,
                            json={"entity_type": "person", "display_name": "New person", "space_id": space_id}).json()["id"]
    target = db_client.post("/v1/entities", headers=headers,
                            json={"entity_type": "person", "display_name": "Existing person", "space_id": space_id}).json()["id"]
    worker = _worker(cast(Any, db_client), tenant_id, "google_calendar")
    worker.resolver.entities[source] = {"id": source, "display_name": "New person", "entity_type": "person"}
    worker.resolver.entities[target] = {"id": target, "display_name": "Existing person", "entity_type": "person"}
    candidate = ResolutionCandidate(source_id=source, new_entity_id=source, candidate_entity_id=target,
                                    confidence=.92, match_method="email")
    worker.resolver.candidates.append(candidate)
    queued = db_client.get("/v1/dashboard/merge-candidates", headers=headers)
    assert queued.status_code == 200 and queued.json()["items"][0]["candidate_id"] == candidate.candidate_id
    resolved = db_client.post(f"/v1/dashboard/merge/{candidate.candidate_id}/resolve", headers=headers,
                              json={"action": "merge"})
    assert resolved.status_code == 200, resolved.text
    with TestClient(create_app()) as restarted:
        with create_engine(migrated_url).connect() as connection:
            link = connection.execute(select(entity_links.c.link_type).where(
                entity_links.c.tenant_id == tenant_id,
                entity_links.c.source_entity_id == source,
                entity_links.c.target_entity_id == target)).scalar_one()
        assert link == "resolution_merge"
        assert restarted.get("/v1/dashboard/merge-candidates", headers=headers).status_code == 200


def test_concurrent_drain_is_idempotent(db_client: TestClient, migrated_url: str) -> None:
    space_id, headers, tenant_id, score = _open_space(db_client)
    _submit(db_client, space_id, headers, score)
    with TestClient(create_app()) as replica:
        _verify(replica, space_id, headers, db_score(replica, headers, space_id, .5))
    with create_engine(migrated_url).connect() as connection:
        applied = connection.execute(select(feedback_events.c.applied).where(
            feedback_events.c.tenant_id == tenant_id, feedback_events.c.space_id == space_id)).all()
    assert sum(bool(row[0]) for row in applied) == 1
