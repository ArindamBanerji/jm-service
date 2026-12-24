from datetime import datetime, timedelta, timezone
from uuid import uuid4
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert, select, update

from jm_hosted.db.models import decisions, entity_memory, monthly_usage, observations
from jm_hosted.retention import next_run, purge_tenant_decisions
from jm_hosted import retention
from tests.p3_helpers import tenant, space, score


@pytest.mark.parametrize(("plan","age","expired"), [
    ("free",31,True), ("free",30,False), ("starter",364,False), ("starter",366,True),
    ("pro",1095,False), ("pro",1096,True), ("business",1096,True), ("enterprise",5000,False)])
def test_purge_boundary(db_client: TestClient, migrated_url: str, plan: str, age: int, expired: bool) -> None:
    tid, headers = tenant(db_client)
    sid = space(db_client, headers)
    receipt = score(db_client, headers, sid)["receipt_id"]
    other, other_headers = tenant(db_client)
    control = score(db_client, other_headers, space(db_client, other_headers))["receipt_id"]
    now = datetime.now(timezone.utc)
    engine = create_engine(migrated_url)
    with engine.begin() as conn:
        conn.execute(update(decisions).where(decisions.c.receipt_id.in_([receipt, control])).values(scored_at=now-timedelta(days=age)))
        conn.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(plan=plan))
        conn.execute(insert(observations).values(id=str(uuid4()), receipt_id=receipt,evidence_id="fixture",evidence_hash="abc",
            observed_at=now,verified_at=now,oracle_version="1",verdict="CONFIRM",executed_action="do",resolved_action="do",response={}))
        conn.execute(insert(entity_memory).values(space_id=sid,entity_id="subject",count=1,sum_quality=1,sum_quality_sq=1))
    status = db_client.get("/v1/account/retention", headers=headers).json()
    assert status["tier"] == plan and status["oldest_decision_date"] == (now-timedelta(days=age)).date().isoformat()
    assert status["decisions_at_risk"] == int(plan != "enterprise" and age >= status["retention_days"])
    assert db_client.portal is not None
    db_client.portal.call(purge_tenant_decisions, db_client.app.state.store, tid, now)  # type: ignore[attr-defined,arg-type]
    with engine.connect() as conn:
        assert bool(conn.scalar(select(decisions.c.receipt_id).where(decisions.c.receipt_id == receipt))) != expired
        assert bool(conn.scalar(select(observations.c.id).where(observations.c.receipt_id == receipt))) != expired
        assert conn.scalar(select(entity_memory.c.count).filter_by(space_id=sid)) == 1
        assert conn.scalar(select(decisions.c.tenant_id).where(decisions.c.receipt_id == control)) == other
    engine.dispose()


def test_empty_tenant(db_client: TestClient) -> None:
    tid, headers = tenant(db_client)
    assert db_client.portal is not None
    db_client.portal.call(purge_tenant_decisions, db_client.app.state.store, tid, datetime.now(timezone.utc))  # type: ignore[attr-defined,arg-type]
    status = db_client.get("/v1/account/retention", headers=headers).json()
    assert status["oldest_decision_date"] is None and status["decisions_at_risk"] == 0


@pytest.mark.parametrize(("hour","day"), [(2,1),(3,2),(23,2)])
def test_next_utc_run(hour: int, day: int) -> None:
    assert next_run(datetime(2026,1,1,hour,tzinfo=timezone.utc)) == datetime(2026,1,day,3,tzinfo=timezone.utc)


def test_daily_pass_continues_after_tenant_error(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = sorted([tenant(db_client)[0], tenant(db_client)[0]])
    delay = AsyncMock()
    purge = AsyncMock(side_effect=[RuntimeError("transient"), None])
    monkeypatch.setattr(retention, "purge_tenant_decisions", purge)
    # Replace the module binding so the event loop's own scheduling is unaffected.
    from types import SimpleNamespace
    monkeypatch.setattr(retention, "asyncio", SimpleNamespace(sleep=delay))
    assert db_client.portal is not None
    db_client.portal.call(retention.purge_expired_decisions, db_client.app.state.store)  # type: ignore[attr-defined,arg-type]
    assert [call.args[1] for call in purge.await_args_list] == ids
    delay.assert_awaited_once_with(1)
