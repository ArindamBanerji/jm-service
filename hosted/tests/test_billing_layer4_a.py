"""B3: simulated Paddle billing through an isolated local PostgreSQL schema."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, cast
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from jm_hosted.db.models import billing_batches, meter_outbox, monthly_usage
from tests.p3_helpers import isolated_app
from jm_hosted.storage.postgres import PostgresStore
from tests.p3_helpers import score, space, tenant


class FakePaddle:
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    async def create_customer(self, email: str) -> str:
        self.calls.append(("customer", email))
        return "ctm_b3"

    async def create_checkout(self, customer_id: str, tenant_id: str, plan: str, operation_id=None) -> tuple[str, str]:
        self.calls.append(("checkout", customer_id, tenant_id, plan))
        return "txn_b3", "https://checkout.paddle.test/b3"


def _store(client: TestClient) -> PostgresStore:
    return cast(PostgresStore, cast(Any, client.app).state.store)


def _portal(client: TestClient) -> Any:
    assert client.portal is not None
    return cast(Any, client.portal)


@pytest.fixture
def billing_client(monkeypatch: pytest.MonkeyPatch, recovery_postgres_url: str, api_environment: None) -> Iterator[TestClient]:
    base = make_url(recovery_postgres_url)
    assert base.host in {"localhost", "127.0.0.1"} and base.port == 5433 and base.database == "jm_test"
    schema = "jm_b3_" + uuid4().hex
    admin = create_engine(base.set(drivername="postgresql+psycopg2"))
    with admin.begin() as connection:
        connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
    scoped = admin.url.update_query_dict({"options": f"-csearch_path={schema}"})
    monkeypatch.setenv("DATABASE_URL", scoped.render_as_string(hide_password=False))
    monkeypatch.setenv("KEY_PEPPER", "test-pepper-12345")
    monkeypatch.setenv("OPERATOR_TOKEN", "test-operator")
    monkeypatch.setenv("ZDR_MASTER_KEY", "x" * 32)
    monkeypatch.setenv("PADDLE_PRO_PRICE_ID", "pri_pro")
    monkeypatch.setenv("PADDLE_BUSINESS_PRICE_ID", "pri_business")
    monkeypatch.setenv("PADDLE_WEBHOOK_SECRET", "test-secret")
    try:
        command.upgrade(Config("alembic.ini"), "head")
        app_url = base.set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
        monkeypatch.setenv("DATABASE_URL", app_url)
        app = isolated_app(app_url, PostgresStore(app_url, engine=create_async_engine(
            app_url, connect_args={"server_settings": {"search_path": schema}})))
        with TestClient(app) as client:
            yield client
    finally:
        with admin.begin() as connection:
            connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()


def _event(client: TestClient, kind: str, data: dict[str, object]) -> str:
    event_id = str(uuid4())
    event = {
        "event_id": event_id, "event_type": kind,
        "occurred_at": datetime.now(timezone.utc).isoformat(), "data": data,
    }
    raw = json.dumps(event, separators=(",", ":")).encode()
    stamp = int(time.time())
    signature = hmac.new(b"test-secret", f"{stamp}:".encode() + raw, hashlib.sha256).hexdigest()
    response = client.post("/v1/billing/events", content=raw,
        headers={"Paddle-Signature": f"ts={stamp};h1={signature}"})
    assert response.status_code == 200, response.text
    return event_id


def _activate(client: TestClient) -> tuple[str, dict[str, str], FakePaddle]:
    tid, headers = tenant(client)
    fake = FakePaddle()
    cast(Any, client.app).state.paddle_gateway = fake
    response = client.post(f"/v1/tenants/{tid}/plan", headers=headers, json={"plan": "pro"})
    assert response.status_code == 200, response.text
    response = client.post(f"/v1/tenants/{tid}/checkout", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["transaction_id"] == "txn_b3"
    common: dict[str, object] = {"id": "sub_b3", "customer_id": "ctm_b3",
        "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": "pri_pro"}}]}
    _event(client, "subscription.created", {**common, "transaction_id": "txn_b3"})
    _event(client, "subscription.activated", {**common, "status": "active"})
    return tid, headers, fake


def test_checkout_redirect_does_not_activate_plan(billing_client: TestClient) -> None:
    tid, headers = tenant(billing_client)
    fake = FakePaddle()
    cast(Any, billing_client.app).state.paddle_gateway = fake
    assert billing_client.post(f"/v1/tenants/{tid}/plan", headers=headers,
                               json={"plan": "pro"}).status_code == 200
    checkout = billing_client.post(f"/v1/tenants/{tid}/checkout", headers=headers)
    assert checkout.status_code == 200, checkout.text
    assert billing_client.get("/v1/usage", headers=headers).json()["plan"] == "free"
    common = {"id": "sub_b3", "customer_id": "ctm_b3", "custom_data": {"tenant_id": tid},
              "items": [{"price": {"id": "pri_pro"}}]}
    _event(billing_client, "subscription.created", {**common, "transaction_id": "txn_b3"})
    assert billing_client.get("/v1/usage", headers=headers).json()["plan"] == "free"
    _event(billing_client, "subscription.activated", {**common, "status": "active"})
    assert billing_client.get("/v1/usage", headers=headers).json()["plan"] == "pro"
    assert fake.calls[1] == ("checkout", "ctm_b3", tid, "pro")


def test_paid_receipts_count_without_usage_charges(billing_client: TestClient) -> None:
    tid, headers, fake = _activate(billing_client)
    sid = space(billing_client, headers)
    receipts = {score(billing_client, headers, sid)["receipt_id"] for _ in range(20)}
    assert len(receipts) == 20
    usage = billing_client.get("/v1/usage", headers=headers).json()
    assert usage["scored"] == 20 and Decimal(usage["accrued_usd"]) == 0
    async def billing_rows():
        async with _store(billing_client).sessions() as session:
            meters = (await session.execute(select(func.count()).select_from(meter_outbox).where(
                meter_outbox.c.tenant_id == tid))).scalar_one()
            batches = (await session.execute(select(func.count()).select_from(billing_batches).where(
                billing_batches.c.tenant_id == tid))).scalar_one()
            return meters, batches
    assert _portal(billing_client).call(billing_rows) == (0, 0)
    assert [call[0] for call in fake.calls] == ["customer", "checkout"]


def test_new_month_inherits_paid_plan_with_zero_rate(billing_client: TestClient) -> None:
    tid, headers, _ = _activate(billing_client)
    current = datetime.now(timezone.utc).date().replace(day=1)
    previous = (current - timedelta(days=1)).replace(day=1)
    async def rollover():
        async with _store(billing_client).sessions.begin() as session:
            await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(
                month=previous, scored=123))
    _portal(billing_client).call(rollover)
    usage = billing_client.get("/v1/usage", headers=headers).json()
    assert usage["plan"] == "pro" and usage["scored"] == 0
    score(billing_client, headers, space(billing_client, headers))
    async def period():
        async with _store(billing_client).sessions() as session:
            return (await session.execute(select(monthly_usage.c.plan, monthly_usage.c.scored,
                monthly_usage.c.unit_usd).where(monthly_usage.c.tenant_id == tid,
                monthly_usage.c.month == current))).one()
    assert tuple(_portal(billing_client).call(period)) == ("pro", 1, Decimal("0"))
