from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid4, uuid5

import pytest
from sqlalchemy import delete, insert, select, update

from jm_hosted.billing.metering import accrued, reconcile_quarantine, seal_month, split_cents, submit_batch
from jm_hosted.billing.tiers import next_month, tier, volume_qualified
from jm_hosted.db.models import (audit_operations, billing_accounts, billing_batches, billing_events,
                                  meter_outbox, monthly_usage, tenants)
from tests.p3_helpers import tenant, space, score


class FakePaddle:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.fail_charge = False
        self.found: str | None = None

    async def create_customer(self, email: str) -> str:
        self.calls.append(("customer", email))
        return "ctm_fixture"

    async def create_checkout(self, customer_id: str, tenant_id: str, base_price_id: str) -> tuple[str, str]:
        self.calls.append(("checkout", customer_id, tenant_id, base_price_id))
        return "txn_checkout", "https://checkout.paddle.test/fixture"

    async def portal(self, customer_id: str, subscription_id: str) -> str:
        self.calls.append(("portal", customer_id, subscription_id))
        return "https://portal.paddle.test/fixture"

    async def charge(self, subscription_id: str, batch_id: str, cents: int, product_id: str) -> None:
        self.calls.append(("charge", subscription_id, batch_id, cents, product_id))
        if self.fail_charge:
            raise TimeoutError("lost reply")

    async def find_charge(self, subscription_id: str, batch_id: str, cents: int) -> str | None:
        self.calls.append(("find", subscription_id, batch_id, cents))
        return self.found


def test_enterprise_checkout_with_provider_configuration(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    monkeypatch.setenv("ENTERPRISE_NO_EGRESS", "true")
    monkeypatch.setenv("PADDLE_API_KEY", "configured")
    import jm_hosted.billing.paddle as paddle
    monkeypatch.setattr(paddle, "Client", lambda *a, **kw: pytest.fail("unexpected Paddle SDK"))
    assert db_client.post(f"/v1/tenants/{tid}/plan", headers=headers, json={"plan": "builder"}).status_code == 200
    assert db_client.post(f"/v1/tenants/{tid}/checkout", headers=headers).status_code == 503


def _send_event(client, monkeypatch, event: dict, *, secret: str = "webhook-secret"):
    monkeypatch.setenv("PADDLE_WEBHOOK_SECRET", secret)
    raw = json.dumps(event, separators=(",", ":")).encode()
    stamp = int(time.time())
    signature = hmac.new(secret.encode(), f"{stamp}:".encode() + raw, hashlib.sha256).hexdigest()
    return client.post("/v1/billing/events", content=raw,
                       headers={"Paddle-Signature": f"ts={stamp};h1={signature}"})


def _activate(client, monkeypatch, tid: str, headers: dict[str, str], gateway: FakePaddle) -> None:
    monkeypatch.setenv("PADDLE_BASE_PRICE_ID", "pri_base")
    client.app.state.paddle_gateway = gateway
    requested = client.post(f"/v1/tenants/{tid}/plan", headers=headers, json={"plan": "builder"})
    assert requested.status_code == 200, requested.text
    checkout = client.post(f"/v1/tenants/{tid}/checkout", headers=headers)
    assert checkout.status_code == 200 and checkout.json()["transaction_id"] == "txn_checkout"
    created = {"event_id": str(uuid4()), "event_type": "subscription.created",
               "occurred_at": datetime.now(timezone.utc).isoformat(),
               "data": {"id": "sub_fixture", "transaction_id": "txn_checkout",
                        "customer_id": "ctm_fixture", "custom_data": {"tenant_id": tid},
                        "items": [{"price": {"id": "pri_base"}}]}}
    assert _send_event(client, monkeypatch, created).status_code == 200
    event = {"event_id": str(uuid4()), "event_type": "subscription.activated",
             "occurred_at": datetime.now(timezone.utc).isoformat(),
             "data": {"id": "sub_fixture", "customer_id": "ctm_fixture", "status": "active",
                      "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": "pri_base"}}]}}
    response = _send_event(client, monkeypatch, event)
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("name,amount,quota,full", [
    ("explorer", "0", 1000, False), ("builder", "0.005", None, True),
    ("volume", "0.001", None, False), ("volume_full", "0.004", None, True),
])
def test_tier_policy(name: str, amount: str, quota: int | None, full: bool) -> None:
    chosen = tier(name)
    assert chosen.price == Decimal(amount) and chosen.quota == quota and chosen.full_analytics is full


def test_volume_qualification_and_month_boundary() -> None:
    assert volume_qualified(10_000, 0) and volume_qualified(None, 300_000)
    assert not volume_qualified(9_999, 299_999)
    assert next_month(date(2026, 12, 31)) == date(2027, 1, 1)


def test_cent_carry_decimal() -> None:
    assert split_cents(Decimal("0.005") + Decimal("0.005")) == (1, Decimal("0.000"))
    assert split_cents(Decimal("0.001")) == (0, Decimal("0.001"))


def test_invalid_webhook_signature(db_client, monkeypatch) -> None:
    monkeypatch.setenv("PADDLE_WEBHOOK_SECRET", "webhook-secret")
    response = db_client.post("/v1/billing/events", content=b"{}", headers={"Paddle-Signature": "ts=1;h1=bad"})
    assert response.status_code == 400


def test_webhook_signature_covers_raw_bytes(db_client, monkeypatch) -> None:
    monkeypatch.setenv("PADDLE_WEBHOOK_SECRET", "webhook-secret")
    stamp = int(time.time())
    original = b'{"event_id":"x"}'
    modified = b'{ "event_id":"x" }'
    signature = hmac.new(b"webhook-secret", f"{stamp}:".encode() + original, hashlib.sha256).hexdigest()
    response = db_client.post("/v1/billing/events", content=modified,
        headers={"Paddle-Signature": f"ts={stamp};h1={signature}"})
    assert response.status_code == 400


def test_valid_webhook_deduplicates(db_client, monkeypatch) -> None:
    event = {"event_id": str(uuid4()), "event_type": "unknown", "occurred_at": datetime.now(timezone.utc).isoformat(), "data": {}}
    first = _send_event(db_client, monkeypatch, event)
    second = _send_event(db_client, monkeypatch, event)
    assert (first.status_code, second.status_code) == (200, 200)
    async def count() -> int:
        async with db_client.app.state.store.sessions() as session:
            return len((await session.execute(select(billing_events).where(billing_events.c.provider_event_id == event["event_id"]))).all())
    assert asyncio.run(count()) == 1


def test_builder_activation_checkout_and_audit(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    fake = FakePaddle()
    _activate(db_client, monkeypatch, tid, headers, fake)
    row = asyncio.run(db_client.app.state.store.usage(tid, datetime.now(timezone.utc).date().replace(day=1)))
    assert row["plan"] == "builder"
    assert fake.calls[0][0] == "customer" and fake.calls[1][0] == "checkout"
    async def operations() -> list[str]:
        async with db_client.app.state.store.sessions() as session:
            return list((await session.execute(select(audit_operations.c.operation).where(
                audit_operations.c.tenant_id == tid))).scalars())
    assert "SUBSCRIPTION_ACTIVATED" in asyncio.run(operations())


def test_activation_requires_checkout_transaction_binding(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    monkeypatch.setenv("PADDLE_BASE_PRICE_ID", "pri_base")
    db_client.app.state.paddle_gateway = FakePaddle()
    assert db_client.post(f"/v1/tenants/{tid}/plan", headers=headers, json={"plan": "builder"}).status_code == 200
    assert db_client.post(f"/v1/tenants/{tid}/checkout", headers=headers).status_code == 200
    wrong = {"event_id": str(uuid4()), "event_type": "subscription.created",
             "occurred_at": datetime.now(timezone.utc).isoformat(),
             "data": {"id": "sub_other", "transaction_id": "txn_other", "customer_id": "ctm_fixture",
                      "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": "pri_base"}}]}}
    assert _send_event(db_client, monkeypatch, wrong).status_code == 200
    active = {"event_id": str(uuid4()), "event_type": "subscription.activated",
              "occurred_at": (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat(),
              "data": {"id": "sub_other", "customer_id": "ctm_fixture", "status": "active",
                       "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": "pri_base"}}]}}
    assert _send_event(db_client, monkeypatch, active).status_code == 200
    assert db_client.get("/v1/usage", headers=headers).json()["plan"] == "explorer"
    async def pending() -> bool:
        async with db_client.app.state.store.sessions() as session:
            processed = (await session.execute(select(billing_events.c.processed_at).where(
                billing_events.c.provider_event_id == active["event_id"]))).scalar_one()
            return processed is None
    assert asyncio.run(pending())


def test_portal_requires_active_subscription(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    fake = FakePaddle()
    assert db_client.post(f"/v1/tenants/{tid}/portal", headers=headers).status_code == 409
    _activate(db_client, monkeypatch, tid, headers, fake)
    response = db_client.post(f"/v1/tenants/{tid}/portal", headers=headers)
    assert response.status_code == 200 and response.json()["portal_url"].startswith("https://portal.")


def test_late_past_due_does_not_override_activation(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    _activate(db_client, monkeypatch, tid, headers, FakePaddle())
    old = {"event_id": str(uuid4()), "event_type": "subscription.past_due",
           "occurred_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
           "data": {"id": "sub_fixture", "customer_id": "ctm_fixture",
                    "custom_data": {"tenant_id": tid}}}
    assert _send_event(db_client, monkeypatch, old).status_code == 200
    sid = space(db_client, headers)
    assert score(db_client, headers, sid)["receipt_id"]


def test_signed_past_due_then_cancellation(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    _activate(db_client, monkeypatch, tid, headers, FakePaddle())
    sid = space(db_client, headers)
    past_due = {"event_id": str(uuid4()), "event_type": "subscription.past_due",
                "occurred_at": (datetime.now(timezone.utc) + timedelta(seconds=2)).isoformat(),
                "data": {"id": "sub_fixture", "customer_id": "ctm_fixture",
                         "custom_data": {"tenant_id": tid}}}
    assert _send_event(db_client, monkeypatch, past_due).status_code == 200
    request_headers = {**headers, "Idempotency-Key": str(uuid4())}
    payload = {"reference": {"reference_id": "case"}, "category": "routine", "factors": {"age": 0.5}}
    assert db_client.post(f"/v1/spaces/{sid}/score", headers=request_headers, json=payload).status_code == 402
    assert db_client.get(f"/v1/spaces/{sid}/gate", headers=headers).status_code == 200
    canceled = {"event_id": str(uuid4()), "event_type": "subscription.canceled",
                "occurred_at": (datetime.now(timezone.utc) + timedelta(seconds=3)).isoformat(),
                "data": {"id": "sub_fixture", "customer_id": "ctm_fixture",
                         "custom_data": {"tenant_id": tid}}}
    assert _send_event(db_client, monkeypatch, canceled).status_code == 200
    assert db_client.get("/v1/usage", headers=headers).json()["plan"] == "explorer"
    assert db_client.post(f"/v1/spaces/{sid}/score", headers={**headers, "Idempotency-Key": str(uuid4())},
                          json=payload).status_code == 201


def test_signed_charge_settlement_and_audit(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    _activate(db_client, monkeypatch, tid, headers, FakePaddle())
    month = datetime.now(timezone.utc).date().replace(day=1)
    batch_id = str(uuid4())
    async def add_batch() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(insert(billing_batches).values(id=batch_id, tenant_id=tid, month=month,
                amount_cents=1, carry_out_usd=Decimal("0"), state="submitted"))
    asyncio.run(add_batch())
    event = {"event_id": str(uuid4()), "event_type": "transaction.completed",
             "occurred_at": datetime.now(timezone.utc).isoformat(),
             "data": {"id": "txn_settled", "subscription_id": "sub_fixture",
                      "customer_id": "ctm_fixture", "custom_data": {"tenant_id": tid},
                      "items": [{"price": {"description": f"JM usage batch {batch_id}"}}],
                      "details": {"totals": {"subtotal": "1"}}}}
    assert _send_event(db_client, monkeypatch, event).status_code == 200
    async def state():
        async with db_client.app.state.store.sessions() as session:
            batch = (await session.execute(select(billing_batches).where(billing_batches.c.id == batch_id))).mappings().one()
            audits = (await session.execute(select(audit_operations.c.operation, audit_operations.c.object_id).where(
                audit_operations.c.tenant_id == tid))).all()
            return batch, audits
    batch, audits = asyncio.run(state())
    assert batch["state"] == "settled" and batch["paddle_transaction_id"] == "txn_settled"
    assert ("CHARGE_SETTLED", str(uuid5(NAMESPACE_URL, event["event_id"]))) in audits


def test_paid_score_outbox_and_usage(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    _activate(db_client, monkeypatch, tid, headers, FakePaddle())
    sid = space(db_client, headers)
    receipt = score(db_client, headers, sid)["receipt_id"]
    async def rows():
        async with db_client.app.state.store.sessions() as session:
            return (await session.execute(select(meter_outbox).where(meter_outbox.c.receipt_id == receipt))).mappings().one()
    row = asyncio.run(rows())
    assert row["plan"] == "builder" and Decimal(row["unit_usd"]) == Decimal("0.005")
    usage = db_client.get("/v1/usage", headers=headers)
    assert usage.status_code == 200 and usage.json()["accrued_usd"] == "0.00500000"


def test_new_month_inherits_paid_plan_before_first_score(db_client) -> None:
    tid, headers = tenant(db_client)
    sid = space(db_client, headers)
    current = datetime.now(timezone.utc).date().replace(day=1)
    prior = (current - timedelta(days=1)).replace(day=1)
    async def rollover() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(delete(monthly_usage).where(monthly_usage.c.tenant_id == tid))
            await session.execute(insert(monthly_usage).values(tenant_id=tid, month=prior,
                plan="builder", scored=2, verified=0, unit_usd=Decimal("0.005")))
    asyncio.run(rollover())
    assert db_client.get("/v1/usage", headers=headers).json()["plan"] == "builder"
    receipt = score(db_client, headers, sid)["receipt_id"]
    async def snapshot() -> tuple[str, Decimal]:
        async with db_client.app.state.store.sessions() as session:
            plan = (await session.execute(select(monthly_usage.c.plan).where(
                monthly_usage.c.tenant_id == tid, monthly_usage.c.month == current))).scalar_one()
            rate = (await session.execute(select(meter_outbox.c.unit_usd).where(
                meter_outbox.c.receipt_id == receipt))).scalar_one()
            return plan, Decimal(rate)
    assert asyncio.run(snapshot()) == ("builder", Decimal("0.005"))


@pytest.mark.parametrize("plan,price", [("volume", "0.001"), ("volume_full", "0.004")])
def test_volume_rate_frozen(db_client, plan: str, price: str) -> None:
    tid, headers = tenant(db_client)
    sid = space(db_client, headers)
    async def promote() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(plan=plan, unit_usd=price))
    asyncio.run(promote())
    receipt = score(db_client, headers, sid)["receipt_id"]
    async def rate() -> Decimal:
        async with db_client.app.state.store.sessions() as session:
            value = (await session.execute(select(meter_outbox.c.unit_usd).where(meter_outbox.c.receipt_id == receipt))).scalar_one()
            return Decimal(value)
    assert asyncio.run(rate()) == Decimal(price)


def test_explorer_quota_before_receipt(db_client) -> None:
    tid, headers = tenant(db_client)
    sid = space(db_client, headers)
    async def fill() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(scored=1000))
    asyncio.run(fill())
    request_headers = {**headers, "Idempotency-Key": str(uuid4())}
    response = db_client.post(f"/v1/spaces/{sid}/score", headers=request_headers,
        json={"reference": {"reference_id": "case"}, "category": "routine", "factors": {"age": 0.5}})
    assert response.status_code == 402
    assert db_client.get("/v1/usage", headers=headers).json()["scored"] == 1000


def test_past_due_blocks_score_but_not_reads(db_client) -> None:
    tid, headers = tenant(db_client)
    sid = space(db_client, headers)
    async def mark() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tid).values(account_status="past_due"))
    asyncio.run(mark())
    request_headers = {**headers, "Idempotency-Key": str(uuid4())}
    response = db_client.post(f"/v1/spaces/{sid}/score", headers=request_headers,
        json={"reference": {"reference_id": "case"}, "category": "routine", "factors": {"age": 0.5}})
    assert response.status_code == 402
    assert db_client.get(f"/v1/spaces/{sid}/gate", headers=headers).status_code == 200


def test_explorer_downgrade_designates_space(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    _activate(db_client, monkeypatch, tid, headers, FakePaddle())
    sid = space(db_client, headers)
    response = db_client.post(f"/v1/tenants/{tid}/plan", headers=headers,
                              json={"plan": "explorer", "writable_space": sid})
    assert response.status_code == 200 and response.json()["pending_plan"] == "explorer"
    async def account():
        async with db_client.app.state.store.sessions() as session:
            return (await session.execute(select(billing_accounts).where(billing_accounts.c.tenant_id == tid))).mappings().one()
    assert asyncio.run(account())["writable_space"] == sid


def test_builder_unlocks_second_writable_space(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    first = space(db_client, headers)
    second_response = db_client.post("/v1/spaces", headers=headers,
        json={"name": "second", "categories": ["routine"], "actions": ["do", "wait"],
              "factors": ["age"], "oracle_policy": "fixture"})
    assert second_response.status_code == 201
    second = second_response.json()["id"]
    score(db_client, headers, first)
    payload = {"reference": {"reference_id": "case_two"}, "category": "routine", "factors": {"age": 0.5}}
    request_headers = {**headers, "Idempotency-Key": str(uuid4())}
    assert db_client.post(f"/v1/spaces/{second}/score", headers=request_headers, json=payload).status_code == 402
    _activate(db_client, monkeypatch, tid, headers, FakePaddle())
    assert db_client.post(f"/v1/spaces/{second}/score", headers=request_headers, json=payload).status_code == 201


def test_seal_month_and_lost_charge_reconciliation(db_client, caplog) -> None:
    tid, headers = tenant(db_client)
    sid = space(db_client, headers)
    month2 = (datetime.now(timezone.utc).date().replace(day=1) - timedelta(days=1)).replace(day=1)
    month1 = (month2 - timedelta(days=1)).replace(day=1)
    async def setup() -> None:
        store = db_client.app.state.store
        async with store.sessions.begin() as session:
            for month in (month1, month2):
                await session.execute(insert(monthly_usage).values(tenant_id=tid, month=month, plan="builder",
                                                                   scored=0, verified=0, unit_usd=Decimal("0.005")))
            await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tid)
                                  .values(paddle_subscription_id="sub_fixture"))
    asyncio.run(setup())
    receipts = [score(db_client, headers, sid)["receipt_id"] for _ in range(2)]
    async def add_meters() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            for receipt, month in zip(receipts, (month1, month2)):
                await session.execute(insert(meter_outbox).values(receipt_id=receipt, tenant_id=tid, month=month,
                    quantity=1, plan="builder", unit_usd=Decimal("0.005"), state="pending",
                    due_at=datetime.now(timezone.utc)))
    asyncio.run(add_meters())
    first = asyncio.run(seal_month(db_client.app.state.store, tid, month1, minimum_cents=1))
    second = asyncio.run(seal_month(db_client.app.state.store, tid, month2, minimum_cents=1))
    assert first is not None and first["state"] == "deferred" and first["carry_out_usd"] == Decimal("0.005")
    assert second is not None and second["state"] == "sealed" and second["amount_cents"] == 1
    async def meter_states() -> list[str]:
        async with db_client.app.state.store.sessions() as session:
            return list((await session.execute(select(meter_outbox.c.state).where(
                meter_outbox.c.tenant_id == tid, meter_outbox.c.month.in_([month1, month2])))).scalars())
    assert asyncio.run(meter_states()) == ["sealed", "sealed"]
    fake = FakePaddle()
    fake.fail_charge = True
    assert asyncio.run(submit_batch(db_client.app.state.store, tid, second["id"], fake, "prod_fixture")) == "quarantined"
    assert f"batch_id={second['id']}" in caplog.text
    assert "error_type=TimeoutError" in caplog.text
    assert "lost reply" not in caplog.text
    fake.found = "txn_found"
    assert asyncio.run(reconcile_quarantine(db_client.app.state.store, tid, second["id"], fake)) == "submitted"
    assert len([call for call in fake.calls if call[0] == "charge"]) == 1


def test_failed_paddle_event_is_logged_without_payload(monkeypatch, caplog) -> None:
    import jm_hosted.billing.paddle as paddle

    async def fail_processing(*args, **kwargs) -> None:
        raise RuntimeError("secret-event-payload")

    monkeypatch.setattr(paddle, "process_event", fail_processing)
    asyncio.run(paddle.process_event_safely(None, "evt_log_check"))
    assert "event_id=evt_log_check" in caplog.text
    assert "error_type=RuntimeError" in caplog.text
    assert "secret-event-payload" not in caplog.text


def test_zero_usage_seals_no_batch(db_client) -> None:
    tid, headers = tenant(db_client)
    prior = (datetime.now(timezone.utc).date().replace(day=1) - timedelta(days=1)).replace(day=1)
    async def add_period() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(insert(monthly_usage).values(tenant_id=tid, month=prior,
                plan="builder", scored=0, verified=0, unit_usd=Decimal("0.005")))
    asyncio.run(add_period())
    assert asyncio.run(seal_month(db_client.app.state.store, tid, prior)) is None


def test_worker_recovers_uncertain_charge_without_retry(db_client) -> None:
    from jm_hosted.worker import run_once
    tid, headers = tenant(db_client)
    batch_id = str(uuid4())
    month = datetime.now(timezone.utc).date().replace(day=1)
    async def setup() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tid)
                                  .values(paddle_subscription_id="sub_fixture"))
            await session.execute(insert(billing_batches).values(id=batch_id, tenant_id=tid, month=month,
                amount_cents=100, carry_out_usd=Decimal("0"), state="submitting"))
    asyncio.run(setup())
    fake = FakePaddle()
    fake.found = "txn_found"
    asyncio.run(run_once(db_client.app.state.store, fake))
    async def state() -> str:
        async with db_client.app.state.store.sessions() as session:
            return (await session.execute(select(billing_batches.c.state).where(billing_batches.c.id == batch_id))).scalar_one()
    assert asyncio.run(state()) == "submitted"
    assert all(call[0] != "charge" for call in fake.calls)
