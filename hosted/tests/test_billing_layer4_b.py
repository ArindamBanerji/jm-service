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
from sqlalchemy import create_engine, func, insert, select, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from jm_hosted.billing.metering import seal_month
from jm_hosted.db.models import billing_accounts, billing_batches, billing_events, decisions, meter_outbox, monthly_usage
from jm_hosted.main import create_app
from jm_hosted.scoring.oracle import TrustedEvidence
from jm_hosted.storage.postgres import PostgresStore
from tests.p3_helpers import tenant
from tests.test_billing import FakePaddle, _activate, _send_event


def _store(client: TestClient) -> PostgresStore:
    return cast(PostgresStore, getattr(client.app, "state").store)


@pytest.fixture
def b3_client(recovery_postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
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
    app = create_app()
    app.state.store = PostgresStore(recovery_postgres_url, engine=engine)
    try:
        with TestClient(app) as client:
            yield client
    finally:
        with admin.begin() as connection:
            connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()


def _builder(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> tuple[str, dict[str, str], str, FakePaddle]:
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
           price_id: str = "pri_base") -> dict[str, object]:
    data: dict[str, object] = {"id": "sub_fixture", "customer_id": "ctm_fixture",
        "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": price_id}}]}
    if status is not None:
        data["status"] = status
    return {"event_id": str(uuid4()), "event_type": kind,
            "occurred_at": (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(),
            "data": data}


def test_b6_cancellation_subcent_writeoff(b3_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    tid, headers, sid, gateway = _builder(b3_client, monkeypatch)
    receipt = _score(b3_client, headers, sid)["receipt_id"]
    assert isinstance(receipt, str)
    canceled = _send_event(b3_client, monkeypatch, _event("subscription.canceled", tid))
    assert canceled.status_code == 200, canceled.text

    async def rows() -> tuple[dict[str, Any], dict[str, Any]]:
        async with _store(b3_client).sessions() as session:
            account = (await session.execute(select(billing_accounts).where(
                billing_accounts.c.tenant_id == tid))).mappings().one()
            batch = (await session.execute(select(billing_batches).where(
                billing_batches.c.tenant_id == tid))).mappings().one()
            return dict(account), dict(batch)

    assert b3_client.portal is not None
    account, batch = cast(Any, b3_client.portal).call(rows)
    assert account["account_status"] == "canceled"
    assert batch["state"] == "written_off"
    assert batch["writeoff_usd"] == Decimal("0.00500000")
    assert not any(call[0] == "charge" for call in gateway.calls)


def test_b7_past_due_reads_verify_and_resume(b3_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    tid, headers, sid, _ = _builder(b3_client, monkeypatch)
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
    tid, headers, sid, _ = _builder(b3_client, monkeypatch)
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


def test_b9_spend_cap_boundary_and_adjustment(b3_client: TestClient,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    tid, headers, sid, _ = _builder(b3_client, monkeypatch)
    changed = b3_client.patch(f"/v1/tenants/{tid}/spend-cap", headers=headers,
                              json={"spend_cap_usd": "0.05"})
    assert changed.status_code == 200, changed.text
    for _ in range(10):
        _score(b3_client, headers, sid)
    blocked = b3_client.post(f"/v1/spaces/{sid}/score", headers={**headers, "Idempotency-Key": str(uuid4())},
        json={"reference": {"reference_id": _reference()},
              "category": "one", "factors": {name: 0.5 for name in "abcde"}})
    assert blocked.status_code == 402
    assert "cap" in blocked.text.lower()
    assert b3_client.get("/v1/usage", headers=headers).json()["scored"] == 10
    raised = b3_client.patch(f"/v1/tenants/{tid}/spend-cap", headers=headers,
                             json={"spend_cap_usd": "0.10"})
    assert raised.status_code == 200
    _score(b3_client, headers, sid)
    assert b3_client.get("/v1/usage", headers=headers).json()["scored"] == 11


def test_b10_thousand_receipts_reconcile_exactly(b3_client: TestClient,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    tid, headers, sid, _ = _builder(b3_client, monkeypatch)
    keys = []
    for _ in range(2):
        issued = b3_client.post(f"/v1/tenants/{tid}/keys", headers=headers, json={"role": "scorer"})
        assert issued.status_code == 201, issued.text
        keys.append({"Authorization": "Bearer " + issued.json()["api_key"]})
    receipts: set[str] = set()
    for batch in range(10):
        for index in range(100):
            result = _score(b3_client, keys[(batch * 100 + index) % 2], sid)
            receipts.add(str(result["receipt_id"]))
        assert len(receipts) == (batch + 1) * 100
    assert b3_client.get("/v1/usage", headers=headers).json()["scored"] == 1000

    async def counts_and_batch() -> tuple[int, int, dict[str, Any] | None]:
        store = _store(b3_client)
        async with store.sessions.begin() as session:
            count_decisions = int((await session.execute(select(func.count()).select_from(decisions).where(
                decisions.c.tenant_id == tid))).scalar_one())
            count_meter = int((await session.execute(select(func.count()).select_from(meter_outbox).where(
                meter_outbox.c.tenant_id == tid))).scalar_one())
            current = datetime.now(timezone.utc).date().replace(day=1)
            previous = (current - timedelta(days=1)).replace(day=1)
            await session.execute(insert(monthly_usage).values(tenant_id=tid, month=previous,
                plan="builder", scored=1000, verified=0, unit_usd=Decimal("0.005")))
            await session.execute(update(meter_outbox).where(meter_outbox.c.tenant_id == tid).values(month=previous))
            await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid,
                monthly_usage.c.month == current).values(scored=0))
        batch = await seal_month(store, tid, previous)
        return count_decisions, count_meter, batch

    assert b3_client.portal is not None
    count_decisions, count_meter, bill = cast(Any, b3_client.portal).call(counts_and_batch)
    assert (count_decisions, count_meter) == (1000, 1000)
    assert bill is not None and bill["amount_cents"] == 500 and bill["state"] == "deferred"
