"""B3: simulated Paddle billing through an isolated local PostgreSQL schema."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import partial
from typing import Any, cast
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from dakshineshwari_common.auth import hash_key
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, insert, select, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from jm_hosted.billing.metering import seal_month, submit_batch
from jm_hosted.billing.paddle import PaddleGateway
from jm_hosted.db.models import billing_accounts, billing_batches, billing_events, meter_outbox, monthly_usage
from jm_hosted.main import create_app
from jm_hosted.storage.postgres import PostgresStore
from tests.p3_helpers import score, space, tenant


class FakePaddle:
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.status_at_charge: list[str] = []
        self.store: PostgresStore | None = None
        self.tenant_id: str | None = None

    async def create_customer(self, email: str) -> str:
        self.calls.append(("customer", email))
        return "ctm_b3"

    async def create_checkout(self, customer_id: str, tenant_id: str, base_price_id: str) -> tuple[str, str]:
        self.calls.append(("checkout", customer_id, tenant_id, base_price_id))
        return "txn_b3", "https://checkout.paddle.test/b3"

    async def charge(self, subscription_id: str, batch_id: str, cents: int, product_id: str) -> None:
        self.calls.append(("charge", subscription_id, batch_id, str(cents), product_id))
        if self.store is not None and self.tenant_id is not None:
            async with self.store.sessions() as session:
                status = (await session.execute(select(billing_accounts.c.account_status).where(
                    billing_accounts.c.tenant_id == self.tenant_id))).scalar_one()
            self.status_at_charge.append(status)


def _store(client: TestClient) -> PostgresStore:
    return cast(PostgresStore, cast(Any, client.app).state.store)


def _portal(client: TestClient) -> Any:
    assert client.portal is not None
    return cast(Any, client.portal)


@pytest.fixture
def billing_client(monkeypatch: pytest.MonkeyPatch, recovery_postgres_url: str) -> Iterator[TestClient]:
    base = make_url(recovery_postgres_url)
    assert base.host in {"localhost", "127.0.0.1"} and base.port == 5433 and base.database == "jm_test"
    schema = "jm_b3_" + uuid4().hex
    admin = create_engine(base.set(drivername="postgresql+psycopg2"))
    with admin.begin() as connection:
        connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
    scoped = admin.url.update_query_dict({"options": f"-csearch_path={schema}"})
    monkeypatch.setenv("DATABASE_URL", scoped.render_as_string(hide_password=False))
    monkeypatch.setenv("KEY_PEPPER", "test-pepper")
    monkeypatch.setenv("OPERATOR_TOKEN", "test-operator")
    monkeypatch.setenv("ZDR_MASTER_KEY", "x" * 32)
    monkeypatch.setenv("PADDLE_BASE_PRICE_ID", "pri_base")
    monkeypatch.setenv("PADDLE_USAGE_PRODUCT_ID", "prod_usage")
    monkeypatch.setenv("PADDLE_WEBHOOK_SECRET", "test-secret")
    monkeypatch.setenv("MIN_CHARGE_CENTS", "1000")
    try:
        command.upgrade(Config("alembic.ini"), "head")
        app_url = base.set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
        monkeypatch.setenv("DATABASE_URL", app_url)
        app = create_app()
        app.state.store = PostgresStore(app_url, engine=create_async_engine(
            app_url, connect_args={"server_settings": {"search_path": schema}}))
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
    response = client.post(f"/v1/tenants/{tid}/plan", headers=headers, json={"plan": "builder"})
    assert response.status_code == 200, response.text
    response = client.post(f"/v1/tenants/{tid}/checkout", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["transaction_id"] == "txn_b3"
    common: dict[str, object] = {"id": "sub_b3", "customer_id": "ctm_b3",
        "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": "pri_base"}}]}
    _event(client, "subscription.created", {**common, "transaction_id": "txn_b3"})
    _event(client, "subscription.activated", {**common, "status": "active"})
    return tid, headers, fake


def _prior_months() -> tuple[date, date]:
    second = (datetime.now(timezone.utc).date().replace(day=1) - timedelta(days=1)).replace(day=1)
    first = (second - timedelta(days=1)).replace(day=1)
    return first, second


def _score_many(client: TestClient, headers: dict[str, str], sid: str, count: int) -> list[str]:
    return [score(client, headers, sid)["receipt_id"] for _ in range(count)]


def _scorer_keys(client: TestClient, tid: str, count: int) -> list[dict[str, str]]:
    async def create(token: str) -> None:
        await _store(client).create_key(tid, hash_key(token, "test-pepper"), "scorer")
    headers = []
    for _ in range(count):
        token = "b3_" + uuid4().hex
        _portal(client).call(create, token)
        headers.append({"Authorization": "Bearer " + token})
    return headers


def _score_rotating(client: TestClient, keys: list[dict[str, str]], sid: str, count: int) -> list[str]:
    return [score(client, keys[index % len(keys)], sid)["receipt_id"] for index in range(count)]


def _meter_prior(client: TestClient, tid: str, receipts: list[str], month: date) -> None:
    async def write() -> None:
        async with _store(client).sessions.begin() as session:
            await session.execute(insert(monthly_usage).values(tenant_id=tid, month=month,
                plan="builder", scored=len(receipts), verified=0, unit_usd=Decimal("0.005")))
            await session.execute(update(meter_outbox).where(meter_outbox.c.receipt_id.in_(receipts)).values(
                month=month))
            current = datetime.now(timezone.utc).date().replace(day=1)
            await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid,
                monthly_usage.c.month == current).values(scored=monthly_usage.c.scored - len(receipts)))
    _portal(client).call(write)


def _meter_totals(client: TestClient, tid: str, month: date) -> tuple[int, Decimal]:
    async def read() -> tuple[int, Decimal]:
        async with _store(client).sessions() as session:
            count, amount = (await session.execute(select(func.count(),
                func.sum(meter_outbox.c.quantity * meter_outbox.c.unit_usd)).where(
                meter_outbox.c.tenant_id == tid, meter_outbox.c.month == month))).one()
            return count, Decimal(amount or 0)
    return cast(tuple[int, Decimal], _portal(client).call(read))


def _batch(client: TestClient, tid: str, month: date) -> dict[str, object]:
    async def read() -> dict[str, object]:
        async with _store(client).sessions() as session:
            row = (await session.execute(select(billing_batches).where(
                billing_batches.c.tenant_id == tid, billing_batches.c.month == month))).mappings().one()
            return dict(row)
    return cast(dict[str, object], _portal(client).call(read))


def test_b1_explorer_to_builder_via_checkout_webhooks(billing_client: TestClient) -> None:
    tid, headers = tenant(billing_client)
    assert billing_client.get("/v1/usage", headers=headers).json()["plan"] == "explorer"
    sid = space(billing_client, headers)
    keys = _scorer_keys(billing_client, tid, 2)
    _score_rotating(billing_client, keys, sid, 100)
    month = datetime.now(timezone.utc).date().replace(day=1)
    assert _meter_totals(billing_client, tid, month) == (0, Decimal("0"))
    fake = FakePaddle()
    cast(Any, billing_client.app).state.paddle_gateway = fake
    assert billing_client.post(f"/v1/tenants/{tid}/plan", headers=headers,
        json={"plan": "builder"}).status_code == 200
    assert billing_client.get("/v1/usage", headers=headers).json()["plan"] == "explorer"
    checkout = billing_client.post(f"/v1/tenants/{tid}/checkout", headers=headers)
    assert checkout.status_code == 200 and checkout.json()["transaction_id"] == "txn_b3"
    common: dict[str, object] = {"id": "sub_b3", "customer_id": "ctm_b3",
        "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": "pri_base"}}]}
    _event(billing_client, "subscription.created", {**common, "transaction_id": "txn_b3"})
    _event(billing_client, "subscription.activated", {**common, "status": "active"})
    assert billing_client.get("/v1/usage", headers=headers).json()["plan"] == "builder"
    _score_rotating(billing_client, keys, sid, 10)
    assert _meter_totals(billing_client, tid, month) == (10, Decimal("0.05000000"))
    assert billing_client.get("/v1/usage", headers=headers).json()["scored"] == 110
    assert [call[0] for call in fake.calls] == ["customer", "checkout"]


def test_b2_month_close_one_dollar(billing_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    tid, headers, fake = _activate(billing_client)
    month, _ = _prior_months()
    receipts = _score_many(billing_client, headers, space(billing_client, headers), 200)
    _meter_prior(billing_client, tid, receipts, month)
    assert _meter_totals(billing_client, tid, month) == (200, Decimal("1.00000000"))
    batch = _portal(billing_client).call(seal_month, _store(billing_client), tid, month)
    assert batch is not None and batch["state"] == "deferred" and batch["amount_cents"] == 100
    assert _batch(billing_client, tid, month)["state"] == "deferred"
    assert not any(call[0] == "charge" for call in fake.calls)

    class Subscriptions:
        operation: Any = None

        def create_one_time_charge(self, subscription_id: str, operation: Any) -> None:
            assert subscription_id == "sub_b3"
            self.operation = operation

    class SDK:
        def __init__(self) -> None:
            self.subscriptions = Subscriptions()

    sdk = SDK()
    gateway = object.__new__(PaddleGateway)
    gateway._client = cast(Any, sdk)
    monkeypatch.setattr(PaddleGateway, "_require_egress", staticmethod(lambda: None))
    _portal(billing_client).call(gateway.charge, "sub_b3", batch["id"], 100, "prod_usage")
    price = sdk.subscriptions.operation.items[0].price
    assert str(price.unit_price.amount) == "100"
    assert price.product_id == "prod_usage"
    assert price.custom_data.data["batch_id"] == batch["id"]


def test_b3_half_cent_carries_to_next_month(billing_client: TestClient) -> None:
    tid, headers, fake = _activate(billing_client)
    sid = space(billing_client, headers)
    first, second = _prior_months()
    _meter_prior(billing_client, tid, _score_many(billing_client, headers, sid, 1), first)
    _meter_prior(billing_client, tid, _score_many(billing_client, headers, sid, 1), second)
    assert _meter_totals(billing_client, tid, first) == (1, Decimal("0.00500000"))
    assert _meter_totals(billing_client, tid, second) == (1, Decimal("0.00500000"))
    one = _portal(billing_client).call(partial(seal_month, _store(billing_client), tid, first, minimum_cents=1))
    two = _portal(billing_client).call(partial(seal_month, _store(billing_client), tid, second, minimum_cents=1))
    assert one is not None and one["state"] == "deferred" and one["carry_out_usd"] == Decimal("0.005")
    assert two is not None and two["state"] == "sealed" and two["amount_cents"] == 1
    assert two["carry_out_usd"] == Decimal("0")
    assert not any(call[0] == "charge" for call in fake.calls)


def test_b4_ten_dollar_threshold_carries_across_months(billing_client: TestClient) -> None:
    tid, headers, fake = _activate(billing_client)
    sid = space(billing_client, headers)
    first, second = _prior_months()
    keys = _scorer_keys(billing_client, tid, 4)
    _meter_prior(billing_client, tid, _score_rotating(billing_client, keys, sid, 100), first)
    assert _meter_totals(billing_client, tid, first) == (100, Decimal("0.50000000"))
    one = _portal(billing_client).call(seal_month, _store(billing_client), tid, first)
    _meter_prior(billing_client, tid, _score_rotating(billing_client, keys, sid, 1900), second)
    assert _meter_totals(billing_client, tid, second) == (1900, Decimal("9.50000000"))
    two = _portal(billing_client).call(seal_month, _store(billing_client), tid, second)
    assert one is not None and one["state"] == "deferred" and one["amount_cents"] == 50
    assert two is not None and two["state"] == "sealed" and two["amount_cents"] == 1000
    assert _portal(billing_client).call(submit_batch, _store(billing_client), tid, two["id"],
        cast(PaddleGateway, fake), "prod_usage") == "submitted"
    assert fake.calls[-1][3] == "1000"


def test_b5_cancellation_bills_before_explorer(billing_client: TestClient) -> None:
    tid, headers, fake = _activate(billing_client)
    fake.store = _store(billing_client)
    fake.tenant_id = tid
    sid = space(billing_client, headers)
    _score_many(billing_client, headers, sid, 50)
    event_id = _event(billing_client, "subscription.canceled", {"id": "sub_b3",
        "customer_id": "ctm_b3", "custom_data": {"tenant_id": tid}})
    month = datetime.now(timezone.utc).date().replace(day=1)
    batch = _batch(billing_client, tid, month)
    assert _meter_totals(billing_client, tid, month) == (50, Decimal("0.25000000"))
    assert batch["amount_cents"] == 25 and batch["state"] == "submitted"
    assert batch["cancellation_event_id"] == event_id
    assert fake.status_at_charge == ["past_due"]
    assert fake.calls[-1] == ("charge", "sub_b3", batch["id"], "25", "prod_usage")
    assert billing_client.get("/v1/usage", headers=headers).json()["plan"] == "explorer"
    async def state() -> tuple[str, bool]:
        async with _store(billing_client).sessions() as session:
            account = (await session.execute(select(billing_accounts.c.account_status).where(
                billing_accounts.c.tenant_id == tid))).scalar_one()
            processed = (await session.execute(select(billing_events.c.processed_at).where(
                billing_events.c.provider_event_id == event_id))).scalar_one()
            return account, processed is not None
    assert _portal(billing_client).call(state) == ("canceled", True)
