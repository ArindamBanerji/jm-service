"""Cancellation settlement, spend protection, and cross-product webhook tests."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import insert, select, update

from jm_hosted.billing.metering import min_charge_cents, seal_month, submit_batch
from jm_hosted.db.models import audit_operations, billing_accounts, billing_batches, billing_events, meter_outbox, monthly_usage
from tests.p3_helpers import score, space, tenant
from tests.test_billing import FakePaddle, _activate, _send_event


async def _account_and_batches(client, tid: str):
    async with client.app.state.store.sessions() as session:
        account = (await session.execute(select(billing_accounts).where(billing_accounts.c.tenant_id == tid))).mappings().one()
        batches = (await session.execute(select(billing_batches).where(billing_batches.c.tenant_id == tid))).mappings().all()
        audits = (await session.execute(select(audit_operations.c.operation).where(audit_operations.c.tenant_id == tid))).scalars().all()
    return account, batches, audits


def _cancel(client, monkeypatch, tid: str):
    event = {"event_id": str(uuid4()), "event_type": "subscription.canceled",
             "occurred_at": (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat(),
             "data": {"id": "sub_fixture", "customer_id": "ctm_fixture",
                      "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": "pri_base"}}]}}
    return _send_event(client, monkeypatch, event)


def test_cancel_charges_before_deactivation(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    class ObservingPaddle(FakePaddle):
        status_at_charge: str | None = None
        async def charge(self, subscription_id: str, batch_id: str, cents: int, product_id: str) -> None:
            self.status_at_charge = (await _account_and_batches(db_client, tid))[0]["account_status"]
            await super().charge(subscription_id, batch_id, cents, product_id)
    fake = ObservingPaddle()
    _activate(db_client, monkeypatch, tid, headers, fake)
    monkeypatch.setenv("PADDLE_USAGE_PRODUCT_ID", "prod_jm")
    receipt = score(db_client, headers, space(db_client, headers))["receipt_id"]
    async def set_accrual() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(meter_outbox).where(meter_outbox.c.receipt_id == receipt)
                                  .values(unit_usd=Decimal("5.003")))
    asyncio.run(set_accrual())
    assert _cancel(db_client, monkeypatch, tid).status_code == 200
    account, batches, audits = asyncio.run(_account_and_batches(db_client, tid))
    assert fake.status_at_charge == "past_due"
    assert [call[3] for call in fake.calls if call[0] == "charge"] == [500]
    assert account["account_status"] == "canceled" and batches[-1]["state"] == "submitted"
    assert batches[-1]["cancellation_event_id"] is not None
    assert batches[-1]["carry_out_usd"] == Decimal("0")
    assert batches[-1]["writeoff_usd"] == Decimal("0.00300000")
    assert "CANCELLATION_SETTLED" in audits
    async def settlement_object() -> str:
        async with db_client.app.state.store.sessions() as session:
            return (await session.execute(select(audit_operations.c.object_id).where(
                audit_operations.c.tenant_id == tid,
                audit_operations.c.operation == "CANCELLATION_SETTLED"))).scalar_one()
    commitment = f"{batches[-1]['cancellation_event_id']}:{batches[-1]['id']}:500:0.00300000"
    assert asyncio.run(settlement_object()) == str(uuid5(NAMESPACE_URL, commitment))


def test_cancel_subcent_writeoff(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    fake = FakePaddle()
    _activate(db_client, monkeypatch, tid, headers, fake)
    receipt = score(db_client, headers, space(db_client, headers))["receipt_id"]
    async def set_accrual() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(meter_outbox).where(meter_outbox.c.receipt_id == receipt)
                                  .values(unit_usd=Decimal("0.003")))
    asyncio.run(set_accrual())
    assert _cancel(db_client, monkeypatch, tid).status_code == 200
    account, batches, audits = asyncio.run(_account_and_batches(db_client, tid))
    assert account["account_status"] == "canceled"
    assert batches[-1]["state"] == "written_off" and batches[-1]["writeoff_reason"] == "cancellation"
    assert batches[-1]["cancellation_event_id"] is not None
    assert batches[-1]["carry_out_usd"] == Decimal("0")
    assert batches[-1]["writeoff_usd"] == Decimal("0.00300000")
    assert "CANCELLATION_SETTLED" in audits
    assert all(call[0] != "charge" for call in fake.calls)


def test_cancel_without_scores_and_replay(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    fake = FakePaddle()
    _activate(db_client, monkeypatch, tid, headers, fake)
    assert _cancel(db_client, monkeypatch, tid).status_code == 200
    account, batches, audits = asyncio.run(_account_and_batches(db_client, tid))
    assert account["account_status"] == "canceled" and batches == []
    assert audits.count("CANCELLATION_SETTLED") == 1
    assert _cancel(db_client, monkeypatch, tid).status_code == 200
    assert all(call[0] != "charge" for call in fake.calls)


def test_cancel_without_subscription_id_does_not_freeze_tenant(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    fake = FakePaddle()
    _activate(db_client, monkeypatch, tid, headers, fake)
    event = {"event_id": str(uuid4()), "event_type": "subscription.canceled",
             "occurred_at": (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat(),
             "data": {"customer_id": "ctm_fixture", "custom_data": {"tenant_id": tid}}}
    assert _send_event(db_client, monkeypatch, event).status_code == 200
    account, batches, audits = asyncio.run(_account_and_batches(db_client, tid))
    assert account["account_status"] == "active" and batches == []
    assert "CANCELLATION_SETTLED" not in audits


def test_cancel_lost_charge_reply_quarantines_then_reconciles(db_client, monkeypatch) -> None:
    from jm_hosted.worker import run_once
    tid, headers = tenant(db_client)
    fake = FakePaddle()
    _activate(db_client, monkeypatch, tid, headers, fake)
    monkeypatch.setenv("PADDLE_USAGE_PRODUCT_ID", "prod_jm")
    receipt = score(db_client, headers, space(db_client, headers))["receipt_id"]
    async def set_accrual() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(meter_outbox).where(meter_outbox.c.receipt_id == receipt)
                                  .values(unit_usd=Decimal("5.00")))
    asyncio.run(set_accrual())
    fake.fail_charge = True
    assert _cancel(db_client, monkeypatch, tid).status_code == 200
    account, batches, _ = asyncio.run(_account_and_batches(db_client, tid))
    assert account["account_status"] == "past_due" and batches[-1]["state"] == "quarantined"
    assert len([call for call in fake.calls if call[0] == "charge"]) == 1
    fake.fail_charge = False
    fake.found = "txn_found"
    asyncio.run(run_once(db_client.app.state.store, fake))
    account, batches, audits = asyncio.run(_account_and_batches(db_client, tid))
    assert account["account_status"] == "canceled" and batches[-1]["state"] == "submitted"
    assert len([call for call in fake.calls if call[0] == "charge"]) == 1
    assert "CANCELLATION_SETTLED" in audits


def test_spend_cap_boundary_and_admin_adjustment(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    _activate(db_client, monkeypatch, tid, headers, FakePaddle())
    sid = space(db_client, headers)
    receipt = score(db_client, headers, sid)["receipt_id"]
    async def near_cap() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(meter_outbox).where(meter_outbox.c.receipt_id == receipt)
                                  .values(unit_usd=Decimal("49.995")))
    asyncio.run(near_cap())
    assert score(db_client, headers, sid)["receipt_id"]
    usage_before = db_client.get("/v1/usage", headers=headers).json()["scored"]
    payload = {"reference": {"reference_id": "cap"}, "category": "routine", "factors": {"age": 0.5}}
    blocked = db_client.post(f"/v1/spaces/{sid}/score", headers={**headers, "Idempotency-Key": str(uuid4())}, json=payload)
    assert blocked.status_code == 402
    assert db_client.get("/v1/usage", headers=headers).json()["scored"] == usage_before
    changed = db_client.patch(f"/v1/tenants/{tid}/spend-cap", headers=headers,
                              json={"spend_cap_usd": "51.00", "spend_cap_alert_pct": "0.9"})
    assert changed.status_code == 200, changed.text
    assert score(db_client, headers, sid)["receipt_id"]


def test_null_spend_cap_allows_paid_score(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    _activate(db_client, monkeypatch, tid, headers, FakePaddle())
    sid = space(db_client, headers)
    receipt = score(db_client, headers, sid)["receipt_id"]
    async def large_accrual() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(meter_outbox).where(meter_outbox.c.receipt_id == receipt)
                                  .values(unit_usd=Decimal("100")))
    asyncio.run(large_accrual())
    assert db_client.patch(f"/v1/tenants/{tid}/spend-cap", headers=headers,
                           json={"spend_cap_usd": None}).status_code == 200
    assert score(db_client, headers, sid)["receipt_id"]


def test_min_charge_default_and_small_month_carry(db_client) -> None:
    assert min_charge_cents() == 1000
    tid, headers = tenant(db_client)
    prior = (datetime.now(timezone.utc).date().replace(day=1) - timedelta(days=1)).replace(day=1)
    receipt = score(db_client, headers, space(db_client, headers))["receipt_id"]
    async def setup() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(insert(monthly_usage).values(tenant_id=tid, month=prior, plan="builder",
                scored=1, verified=0, unit_usd=Decimal("0.005")))
            await session.execute(insert(meter_outbox).values(receipt_id=receipt, tenant_id=tid, month=prior,
                quantity=1, plan="builder", unit_usd=Decimal("0.50"), state="pending",
                due_at=datetime.now(timezone.utc)))
    asyncio.run(setup())
    batch = asyncio.run(seal_month(db_client.app.state.store, tid, prior))
    assert batch is not None and batch["state"] == "deferred" and batch["amount_cents"] == 50


def test_min_charge_large_month_seals(db_client) -> None:
    tid, headers = tenant(db_client)
    prior = (datetime.now(timezone.utc).date().replace(day=1) - timedelta(days=1)).replace(day=1)
    receipt = score(db_client, headers, space(db_client, headers))["receipt_id"]
    async def setup() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(insert(monthly_usage).values(tenant_id=tid, month=prior, plan="builder",
                scored=1, verified=0, unit_usd=Decimal("0.005")))
            await session.execute(insert(meter_outbox).values(receipt_id=receipt, tenant_id=tid, month=prior,
                quantity=1, plan="builder", unit_usd=Decimal("12.00"), state="pending",
                due_at=datetime.now(timezone.utc)))
    asyncio.run(setup())
    batch = asyncio.run(seal_month(db_client.app.state.store, tid, prior))
    assert batch is not None and batch["state"] == "sealed" and batch["amount_cents"] == 1200
    async def bind_subscription() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tid)
                                  .values(paddle_subscription_id="sub_fixture"))
    asyncio.run(bind_subscription())
    fake = FakePaddle()
    assert asyncio.run(submit_batch(db_client.app.state.store, tid, batch["id"], fake, "prod_jm")) == "submitted"
    assert [call[3] for call in fake.calls if call[0] == "charge"] == [1200]


def test_min_charge_carry_across_two_months(db_client) -> None:
    tid, headers = tenant(db_client)
    current = datetime.now(timezone.utc).date().replace(day=1)
    second = (current - timedelta(days=1)).replace(day=1)
    first = (second - timedelta(days=1)).replace(day=1)
    sid = space(db_client, headers)
    receipts = [score(db_client, headers, sid)["receipt_id"] for _ in range(2)]
    async def setup() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            for month, receipt, amount in zip((first, second), receipts,
                                              (Decimal("0.50"), Decimal("9.75"))):
                await session.execute(insert(monthly_usage).values(tenant_id=tid, month=month,
                    plan="builder", scored=1, verified=0, unit_usd=Decimal("0.005")))
                await session.execute(insert(meter_outbox).values(receipt_id=receipt, tenant_id=tid,
                    month=month, quantity=1, plan="builder", unit_usd=amount, state="pending",
                    due_at=datetime.now(timezone.utc)))
    asyncio.run(setup())
    first_batch = asyncio.run(seal_month(db_client.app.state.store, tid, first))
    second_batch = asyncio.run(seal_month(db_client.app.state.store, tid, second))
    assert first_batch is not None and first_batch["state"] == "deferred"
    assert second_batch is not None and second_batch["state"] == "sealed"
    assert second_batch["amount_cents"] == 1025


def test_unknown_product_signed_webhook_is_ignored(db_client, monkeypatch, caplog) -> None:
    tid, headers = tenant(db_client)
    monkeypatch.setenv("PADDLE_BASE_PRICE_ID", "pri_base")
    event = {"event_id": str(uuid4()), "event_type": "subscription.activated",
             "occurred_at": datetime.now(timezone.utc).isoformat(),
             "data": {"id": "sub_dlj", "custom_data": {"tenant_id": tid},
                      "items": [{"price": {"id": "pri_dlj"}}]}}
    assert _send_event(db_client, monkeypatch, event).status_code == 200
    account, batches, audits = asyncio.run(_account_and_batches(db_client, tid))
    assert account["paddle_subscription_id"] is None and batches == [] and audits == ["KEY_CREATE"]
    async def stored() -> int:
        async with db_client.app.state.store.sessions() as session:
            return len((await session.execute(select(billing_events).where(
                billing_events.c.provider_event_id == event["event_id"]))).all())
    assert asyncio.run(stored()) == 0
    assert not any("unknown product" in record.message for record in caplog.records if record.levelname == "INFO")


def test_jm_product_webhook_is_processed(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    fake = FakePaddle()
    _activate(db_client, monkeypatch, tid, headers, fake)
    account, _, audits = asyncio.run(_account_and_batches(db_client, tid))
    assert account["paddle_subscription_id"] == "sub_fixture"
    assert "SUBSCRIPTION_ACTIVATED" in audits
