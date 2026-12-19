from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select

from jm_hosted.db.models import spaces
from tests.p3_helpers import score, space


@pytest.fixture
def registered(db_client: TestClient):
    registration = db_client.post("/register", json={"email": f"{uuid4()}@example.test"})
    assert registration.status_code == 201
    headers = {"Authorization": "Bearer " + registration.json()["api_key"]}
    return headers, space(db_client, headers)


@pytest.fixture
def open_receipt(db_client, registered):
    headers, sid = registered
    receipts = [score(db_client, headers, sid, .3) for _ in range(20)]
    for receipt in receipts:
        verified = db_client.post(f"/v1/spaces/{sid}/verify", headers=headers, json={
            "receipt_id": receipt["receipt_id"], "evidence_id": "observed",
            "observed_at": datetime.now(timezone.utc).isoformat(), "executed_action": receipt["action"]})
        assert verified.status_code == 200, verified.text
    gate = db_client.get(f"/v1/spaces/{sid}/gate", headers=headers).json()["categories"][0]
    assert (gate["status"], gate["verified"]) == ("OPEN", 20)
    return receipts[-1]


def correct(client, registered, receipt):
    headers, sid = registered
    return client.post(f"/v1/spaces/{sid}/feedback", headers=headers, json={
        "receipt_id": receipt["receipt_id"], "correct_action": "wait" if receipt["action"] == "do" else "do"})


def test_registered_feedback_open(db_client, registered, open_receipt):
    result = correct(db_client, registered, open_receipt)
    assert result.status_code == 200, result.text
    assert result.json()["applied"] and result.json()["gate_status"] == "OPEN"


def test_feedback_changes_persisted_centroids_and_scores(db_client, registered, open_receipt, migrated_url):
    headers, sid = registered
    engine = create_engine(migrated_url)
    try:
        for _ in range(2):
            before = score(db_client, headers, sid, .3)
            with engine.connect() as conn:
                tensor = conn.scalar(select(spaces.c.tensor).where(spaces.c.id == sid))
            assert correct(db_client, registered, before).json()["applied"]
            after = score(db_client, headers, sid, .3)
            with engine.connect() as conn:
                assert conn.scalar(select(spaces.c.tensor).where(spaces.c.id == sid)) != tensor
            assert before["ranked"] != after["ranked"]
    finally:
        engine.dispose()


def test_feedback_stats_increment_once(db_client, registered, open_receipt):
    headers, sid = registered
    path = f"/v1/spaces/{sid}/feedback/stats"
    assert db_client.get(path, headers=headers).json()["total_events"] == 0
    assert correct(db_client, registered, open_receipt).status_code == 200
    assert correct(db_client, registered, open_receipt).status_code == 409
    stats = db_client.get(path, headers=headers).json()
    assert stats["total_events"] == stats["explicit_count"] == stats["preference_updates_applied"] == 1


def test_registered_feedback_closed_gate(db_client, registered):
    headers, sid = registered
    result = correct(db_client, registered, score(db_client, headers, sid))
    assert result.status_code == 409
    assert result.json()["detail"] == "Explicit feedback requires an OPEN category gate"


def test_registered_feedback_history(db_client, registered, open_receipt):
    headers, sid = registered
    result = correct(db_client, registered, open_receipt).json()
    item, = db_client.get(f"/v1/spaces/{sid}/feedback/history", headers=headers).json()["items"]
    assert item["event_id"] == result["event_id"] and item["receipt_id"] == open_receipt["receipt_id"]
    assert item["applied"] and item["feedback_type"] == "explicit_correction"
    assert item["rejected_action"] == open_receipt["action"] != item["preferred_action"]
