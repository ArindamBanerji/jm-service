"""Log drain ingestion, retention, and operator query policy."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import insert, select
from jm_hosted.db.models import log_entries
from tests.p3_helpers import tenant


def _batch():
    return [{"timestamp": "2026-12-07T00:00:00Z", "message": message,
             "severity": severity, "attrs": {"service": "api", "deployment_id": "dep-1"}}
            for message, severity in [("startup complete", "INFO"),
                                      ("startup failed", "ERROR"), ("request done", "INFO")]]


def test_log_drain_accepts_batch(db_client) -> None:
    response = db_client.post("/v1/admin/log-drain", json=_batch())
    assert response.status_code == 200, response.text
    rows = db_client.get("/v1/admin/logs", headers={"Authorization": "Bearer test-operator"}).json()
    assert len(rows) == 3
    assert rows[0]["service"] == "api" and rows[0]["deployment_id"] == "dep-1"
    assert rows[0]["raw"]["timestamp"] == "2026-12-07T00:00:00Z"


def test_log_drain_no_auth(db_client) -> None:
    assert db_client.post("/v1/admin/log-drain", json=_batch()).status_code == 200


@pytest.mark.asyncio
async def test_log_drain_cleanup(db_client) -> None:
    store = db_client.app.state.store
    async with store.sessions.begin() as session:
        await session.execute(insert(log_entries).values(
            received_at=datetime.now(timezone.utc) - timedelta(days=31), message="old"))
    assert db_client.post("/v1/admin/log-drain", json=_batch()).status_code == 200
    async with store.sessions() as session:
        messages = (await session.execute(select(log_entries.c.message))).scalars().all()
    assert "old" not in messages and len(messages) == 3


def test_logs_query_operator_only(db_client) -> None:
    tid, owner = tenant(db_client)
    scorer = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner,
                            json={"role": "scorer"}).json()["api_key"]
    assert db_client.get("/v1/admin/logs", headers={"Authorization": "Bearer " + scorer}).status_code == 403


def test_logs_query_filters(db_client) -> None:
    db_client.post("/v1/admin/log-drain", json=_batch())
    rows = db_client.get("/v1/admin/logs?severity=ERROR",
                         headers={"Authorization": "Bearer test-operator"}).json()
    assert [row["message"] for row in rows] == ["startup failed"]


def test_logs_query_search(db_client) -> None:
    db_client.post("/v1/admin/log-drain", json=_batch())
    rows = db_client.get("/v1/admin/logs?search=startup",
                         headers={"Authorization": "Bearer test-operator"}).json()
    assert {row["message"] for row in rows} == {"startup complete", "startup failed"}
