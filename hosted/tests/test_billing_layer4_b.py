"""B3 local PostgreSQL billing checks B6-B10; no Paddle network calls."""
from __future__ import annotations

import logging
import secrets
import string
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from jm_hosted.db.models import billing_accounts, billing_batches, billing_events, decisions, meter_outbox, monthly_usage
from tests.p3_helpers import isolated_app
from jm_hosted.scoring.oracle import TrustedEvidence
from jm_hosted.storage.postgres import PostgresStore
from tests.p3_helpers import tenant
from tests.test_billing import FakePaddle, _activate, _send_event


def test_paid_scores_continue_above_free_cap_without_metering(b3_client: TestClient,
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    tid, headers, sid, gateway = _pro(b3_client, monkeypatch)
    async def fill():
        async with _store(b3_client).sessions.begin() as session:
            await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(scored=10000))
    assert b3_client.portal is not None
    cast(Any, b3_client.portal).call(fill)
    receipts = {_score(b3_client, headers, sid)["receipt_id"] for _ in range(10)}
    assert len(receipts) == 10
    usage = b3_client.get("/v1/usage", headers=headers).json()
    assert usage["scored"] == 10010 and Decimal(usage["accrued_usd"]) == 0
    async def counts():
        async with _store(b3_client).sessions() as session:
            result = []
            for table in (decisions, meter_outbox, billing_batches):
                result.append((await session.execute(select(func.count()).select_from(table).where(
                    table.c.tenant_id == tid))).scalar_one())
            return result
    assert cast(Any, b3_client.portal).call(counts) == [10, 0, 0]
    assert [call[0] for call in gateway.calls] == ["customer", "checkout"]


def test_free_concurrent_last_slot_is_atomic(b3_client: TestClient) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from tests.p3_helpers import space
    tid, headers = tenant(b3_client)
    sid = space(b3_client, headers)
    async def fill():
        async with _store(b3_client).sessions.begin() as session:
            await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(scored=9999))
    assert b3_client.portal is not None
    cast(Any, b3_client.portal).call(fill)
    def request(_):
        return b3_client.post(f"/v1/spaces/{sid}/score",
            headers={**headers, "Idempotency-Key": str(uuid4())},
            json={"reference": {"reference_id": _reference()}, "category": "routine", "factors": {"age": 0.5}})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(request, range(2)))
    assert sorted(response.status_code for response in results) == [201, 429]
    assert b3_client.get("/v1/usage", headers=headers).json()["scored"] == 10000
    async def receipts():
        async with _store(b3_client).sessions() as session:
            return (await session.execute(select(func.count()).select_from(decisions).where(
                decisions.c.tenant_id == tid))).scalar_one()
    assert cast(Any, b3_client.portal).call(receipts) == 1


def _store(client: TestClient) -> PostgresStore:
    return cast(PostgresStore, getattr(client.app, "state").store)


@pytest.fixture
def b3_client(recovery_postgres_url: str, api_environment: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Isolate each case in its own migrated schema on guarded local PostgreSQL."""
    base = make_url(recovery_postgres_url)
    schema = "jm_b3b_" + uuid4().hex
    admin = create_engine(base.set(drivername="postgresql+psycopg2"))
    with admin.begin() as connection:
        connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
    scoped = base.set(drivername="postgresql+psycopg2").update_query_dict(
        {"options": f"-csearch_path={schema}"})
    monkeypatch.setenv("DATABASE_URL", scoped.render_as_string(hide_password=False))
    command.upgrade(Config("alembic.ini"), "head")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("JM_ENV", "development")
    monkeypatch.setenv("KEY_PEPPER", secrets.token_urlsafe(32))
    monkeypatch.setenv("ZDR_MASTER_KEY", secrets.token_urlsafe(32))
    monkeypatch.setenv("OPERATOR_TOKEN", "test-operator")
    engine = create_async_engine(recovery_postgres_url,
                                 connect_args={"server_settings": {"search_path": schema}})
    app = isolated_app(recovery_postgres_url, PostgresStore(recovery_postgres_url, engine=engine))
    try:
        with TestClient(app) as client:
            yield client
    finally:
        with admin.begin() as connection:
            connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()


def _pro(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> tuple[str, dict[str, str], str, FakePaddle]:
    tid, headers = tenant(client)
    gateway = FakePaddle()
    _activate(client, monkeypatch, tid, headers, gateway)
    response = client.post("/v1/spaces", headers=headers, json={
        "name": "b3-billing", "categories": ["one", "two", "three"],
        "actions": ["first", "second", "third"],
        "factors": ["a", "b", "c", "d", "e"], "oracle_policy": "fixture"})
    assert response.status_code == 201, response.text
    return tid, headers, response.json()["id"], gateway


def _score(client: TestClient, headers: dict[str, str], sid: str, reference: str | None = None) -> dict[str, object]:
    response = client.post(f"/v1/spaces/{sid}/score", headers={**headers, "Idempotency-Key": str(uuid4())},
        json={"reference": {"reference_id": reference or _reference()},
              "category": "one", "factors": {name: 0.5 for name in "abcde"}})
    assert response.status_code == 201, response.text
    return response.json()


def _reference() -> str:
    return "case_" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(16))


def _event(kind: str, tid: str, *, status: str | None = None, seconds: int = 2,
           price_id: str = "pri_pro") -> dict[str, object]:
    data: dict[str, object] = {"id": "sub_fixture", "customer_id": "ctm_fixture",
        "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": price_id}}]}
    if status is not None:
        data["status"] = status
    return {"event_id": str(uuid4()), "event_type": kind,
            "occurred_at": (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(),
            "data": data}


def test_b7_past_due_reads_verify_and_resume(b3_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    tid, headers, sid, _ = _pro(b3_client, monkeypatch)
    reference = _reference()
    receipt = _score(b3_client, headers, sid, reference)
    past_due = _send_event(b3_client, monkeypatch, _event("subscription.past_due", tid, seconds=2))
    assert past_due.status_code == 200
    blocked = b3_client.post(f"/v1/spaces/{sid}/score", headers={**headers, "Idempotency-Key": str(uuid4())},
        json={"reference": {"reference_id": _reference()},
              "category": "one", "factors": {name: 0.5 for name in "abcde"}})
    assert blocked.status_code == 402
    assert b3_client.get(f"/v1/spaces/{sid}/gate", headers=headers).status_code == 200
    assert b3_client.get(f"/v1/spaces/{sid}/jev", headers=headers).status_code == 200
    assert b3_client.get("/v1/usage", headers=headers).status_code == 200
    eid = f"b3_{uuid4().hex}"
    observed = datetime.now(timezone.utc)
    getattr(b3_client.app, "state").evidence[(tid, UUID(str(receipt["receipt_id"])), eid)] = TrustedEvidence(
        tid, UUID(str(receipt["receipt_id"])), reference, eid, observed, "success", str(receipt["action"]))
    verified = b3_client.post(f"/v1/spaces/{sid}/verify", headers=headers, json={
        "receipt_id": receipt["receipt_id"], "evidence_id": eid,
        "observed_at": observed.isoformat(), "executed_action": receipt["action"]})
    assert verified.status_code == 200, verified.text
    update_event = _event("subscription.updated", tid, status="active", seconds=3)
    resumed = _send_event(b3_client, monkeypatch, update_event)
    assert resumed.status_code == 200
    async def account_state() -> tuple[str, str | None, str | None, bool]:
        async with _store(b3_client).sessions() as session:
            row = (await session.execute(select(billing_accounts.c.account_status,
                billing_accounts.c.pending_plan, billing_accounts.c.paddle_subscription_id).where(
                billing_accounts.c.tenant_id == tid))).one()
            processed = (await session.execute(select(billing_events.c.processed_at).where(
                billing_events.c.provider_event_id == update_event["event_id"]))).scalar_one()
            return row[0], row[1], row[2], processed is not None
    assert b3_client.portal is not None
    assert cast(Any, b3_client.portal).call(account_state) == ("active", None, "sub_fixture", True)
    assert _score(b3_client, headers, sid)["receipt_id"]


def test_b8_unknown_price_webhook_is_ignored(b3_client: TestClient,
                                             monkeypatch: pytest.MonkeyPatch,
                                             caplog: pytest.LogCaptureFixture) -> None:
    tid, headers, sid, _ = _pro(b3_client, monkeypatch)
    before = b3_client.get("/v1/usage", headers=headers).json()
    async def count_event() -> int:
        async with _store(b3_client).sessions() as session:
            return int((await session.execute(select(func.count()).select_from(billing_events))).scalar_one())
    assert b3_client.portal is not None
    before_events = cast(Any, b3_client.portal).call(count_event)
    with caplog.at_level(logging.ERROR):
        response = _send_event(b3_client, monkeypatch,
                               _event("subscription.activated", tid, seconds=5, price_id="pri_foreign"))
    assert response.status_code == 200
    after = b3_client.get("/v1/usage", headers=headers).json()
    assert after == before
    # Foreign price must not persist a new event or mutate the account.
    assert cast(Any, b3_client.portal).call(count_event) == before_events
    assert not [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert _score(b3_client, headers, sid)["receipt_id"]
