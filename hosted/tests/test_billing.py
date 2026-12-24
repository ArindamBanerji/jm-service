from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import insert, select, update

from jm_hosted.billing.tiers import next_month, tier
from jm_hosted.db.models import (audit_operations, billing_accounts, billing_batches, billing_events,
                                  meter_outbox, monthly_usage)
from tests.p3_helpers import tenant, space, score


def test_month_boundary() -> None:
    assert next_month(date(2026, 12, 31)) == date(2027, 1, 1)


def test_new_month_pending_checkout_keeps_free_entitlement(db_client) -> None:
    tid, headers = tenant(db_client)
    now = datetime.now(timezone.utc)
    previous = (now.date().replace(day=1) - timedelta(days=1)).replace(day=1)

    async def schedule() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid)
                                  .values(month=previous))
            await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tid)
                                  .values(pending_plan="pro", effective_at=now,
                                          account_status="pending_checkout"))

    asyncio.run(schedule())
    response = db_client.get("/v1/usage", headers=headers)
    assert response.status_code == 200
    assert response.json()["plan"] == "free"
    assert response.json()["quota"] == 10_000


@pytest.mark.parametrize("plan", ["starter", "pro", "business"])
def test_paid_checkout_selects_price_and_scores_without_metering(db_client, monkeypatch, plan) -> None:
    from jm_hosted.db.models import checkout_intents
    tid, headers = tenant(db_client)
    gateway = FakePaddle()
    _activate(db_client, monkeypatch, tid, headers, gateway, plan)
    assert gateway.calls[1] == ("checkout", "ctm_fixture", tid, plan)
    async def intent_price():
        async with db_client.app.state.store.sessions() as session:
            return (await session.execute(select(checkout_intents.c.price_id).where(
                checkout_intents.c.tenant_id == tid))).scalar_one()
    assert asyncio.run(intent_price()) == "pri_" + plan
    sid = space(db_client, headers)
    score(db_client, headers, sid)
    usage = db_client.get("/v1/usage", headers=headers).json()
    assert usage["plan"] == plan and usage["scored"] == 1
    assert Decimal(usage["accrued_usd"]) == 0
    async def rows():
        async with db_client.app.state.store.sessions() as session:
            meters = (await session.execute(select(meter_outbox).where(meter_outbox.c.tenant_id == tid))).all()
            batches = (await session.execute(select(billing_batches).where(billing_batches.c.tenant_id == tid))).all()
            return meters, batches
    assert asyncio.run(rows()) == ([], [])
    assert [call[0] for call in gateway.calls] == ["customer", "checkout"]


def test_free_space_cap_and_upgrade(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    first = space(db_client, headers)
    payload = {"name": "second", "categories": ["routine"], "actions": ["do", "wait"],
               "factors": ["age"], "oracle_policy": "fixture"}
    blocked = db_client.post("/v1/spaces", headers=headers, json=payload)
    assert blocked.status_code == 409, blocked.text
    score(db_client, headers, first)
    _activate(db_client, monkeypatch, tid, headers, FakePaddle())
    created = db_client.post("/v1/spaces", headers=headers, json=payload)
    assert created.status_code == 201, created.text
    score(db_client, headers, created.json()["id"])


@pytest.mark.parametrize("plan,cap", [("free", 10_000), ("starter", 50_000), ("pro", 200_000),
                                       ("business", 500_000)])
def test_tier_last_score_replay_and_rejected_score_rollback(db_client, monkeypatch, plan, cap) -> None:
    from jm_hosted.db.models import decisions
    tid, headers = tenant(db_client)
    if plan != "free":
        _activate(db_client, monkeypatch, tid, headers, FakePaddle(), plan)
    sid = space(db_client, headers)
    async def fill():
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(scored=cap - 1))
    asyncio.run(fill())
    key_headers = {**headers, "Idempotency-Key": str(uuid4())}
    payload = {"reference": {"reference_id": "cap_case"}, "category": "routine", "factors": {"age": 0.5}}
    first = db_client.post(f"/v1/spaces/{sid}/score", headers=key_headers, json=payload)
    assert first.status_code == 201, first.text
    replay = db_client.post(f"/v1/spaces/{sid}/score", headers=key_headers, json=payload)
    assert replay.status_code == 200 and replay.json()["receipt_id"] == first.json()["receipt_id"]
    blocked = db_client.post(f"/v1/spaces/{sid}/score", headers={**headers, "Idempotency-Key": str(uuid4())}, json=payload)
    assert blocked.status_code == 429, blocked.text
    retry = int(blocked.headers["Retry-After"])
    assert 0 < retry <= 31 * 86400
    assert blocked.json() == {"stage": "quota", "exempt": False, "retry_after": retry, "error": "decision_limit_reached", "plan": plan,
                              "limit": cap, "upgrade_url": "/jm/brain/#pricing", "decisions_used": cap,
                              "decisions_limit": cap, "resets_at": next_month(datetime.now(timezone.utc).date()).isoformat() + "T00:00:00Z"}
    assert db_client.get("/v1/usage", headers=headers).json()["scored"] == cap
    async def receipts():
        async with db_client.app.state.store.sessions() as session:
            return (await session.execute(select(decisions.c.receipt_id).where(decisions.c.tenant_id == tid))).scalars().all()
    assert list(asyncio.run(receipts())) == [first.json()["receipt_id"]]


@pytest.mark.parametrize("plan", ["explorer", "builder", "volume", "volume_full", "enterprise"])
def test_obsolete_and_unknown_plans_rejected(db_client, plan) -> None:
    tid, headers = tenant(db_client)
    response = db_client.post(f"/v1/tenants/{tid}/plan", headers=headers, json={"plan": plan})
    assert response.status_code == 422


def test_checkout_requires_approved_plan(db_client) -> None:
    tid, headers = tenant(db_client)
    assert db_client.post(f"/v1/tenants/{tid}/checkout", headers=headers).status_code == 409


@pytest.mark.parametrize("plan,limit", [("free", 1), ("starter", 5), ("pro", 15), ("business", 25)])
def test_tier_space_creation_boundary(db_client, monkeypatch, plan, limit) -> None:
    from jm_hosted.db.models import spaces
    tid, headers = tenant(db_client)
    if plan != "free":
        _activate(db_client, monkeypatch, tid, headers, FakePaddle(), plan)
    payload = {"name": "boundary", "categories": ["routine"], "actions": ["do", "wait"],
               "factors": ["age"], "oracle_policy": "fixture"}
    for i in range(limit):
        accepted = db_client.post("/v1/spaces", headers=headers, json={**payload, "name": f"space_{i}"})
        assert accepted.status_code == 201, accepted.text
    blocked = db_client.post("/v1/spaces", headers=headers, json={**payload, "name": "over_limit"})
    assert blocked.status_code == 409, blocked.text
    assert "quota" in blocked.json()["detail"].lower()
    async def count():
        async with db_client.app.state.store.sessions() as session:
            return len((await session.execute(select(spaces.c.id).where(spaces.c.tenant_id == tid))).all())
    assert asyncio.run(count()) == limit


@pytest.mark.parametrize("plan,cap,spaces", [("free", 10_000, 1), ("starter", 50_000, 5),
                                              ("pro", 200_000, 15), ("business", 500_000, 25)])
def test_admin_usage_exposes_flat_entitlements(db_client, monkeypatch, plan, cap, spaces) -> None:
    tid, headers = tenant(db_client)
    if plan != "free":
        _activate(db_client, monkeypatch, tid, headers, FakePaddle(), plan)
    sid = space(db_client, headers)
    score(db_client, headers, sid)
    response = db_client.get(f"/v1/tenants/{tid}/usage", headers=headers)
    assert response.status_code == 200, response.text
    usage = response.json()
    assert usage["decisions_used"] == 1 and usage["decision_limit"] == cap
    assert usage["spaces_used"] == 1 and usage["max_spaces"] == spaces
    reset = datetime.fromisoformat(usage["resets_at"].replace("Z", "+00:00"))
    assert reset.date() == next_month(datetime.now(timezone.utc).date())
    assert (reset.hour, reset.minute, reset.second) == (0, 0, 0)


class FakePaddle:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def create_customer(self, email: str) -> str:
        self.calls.append(("customer", email))
        return "ctm_fixture"

    async def create_checkout(self, customer_id: str, tenant_id: str, plan: str, operation_id=None) -> tuple[str, str]:
        self.calls.append(("checkout", customer_id, tenant_id, plan))
        return "txn_checkout", "https://checkout.paddle.test/fixture"

    async def cancel_subscription(self, subscription_id: str) -> None:
        self.calls.append(("cancel", subscription_id))

    async def portal(self, customer_id: str, subscription_id: str) -> str:
        self.calls.append(("portal", customer_id, subscription_id))
        return "https://portal.paddle.test/fixture"




def _send_event(client, monkeypatch, event: dict, *, secret: str = "webhook-secret"):
    monkeypatch.setenv("PADDLE_WEBHOOK_SECRET", secret)
    raw = json.dumps(event, separators=(",", ":")).encode()
    stamp = int(time.time())
    signature = hmac.new(secret.encode(), f"{stamp}:".encode() + raw, hashlib.sha256).hexdigest()
    return client.post("/v1/billing/events", content=raw,
                       headers={"Paddle-Signature": f"ts={stamp};h1={signature}"})


def _activate(client, monkeypatch, tid: str, headers: dict[str, str], gateway: FakePaddle, plan: str = "pro") -> None:
    monkeypatch.setenv("PADDLE_PRO_PRICE_ID", "pri_pro")
    monkeypatch.setenv("PADDLE_STARTER_PRICE_ID", "pri_starter")
    monkeypatch.setenv("PADDLE_BUSINESS_PRICE_ID", "pri_business")
    price = "pri_" + plan
    client.app.state.paddle_gateway = gateway
    requested = client.post(f"/v1/tenants/{tid}/plan", headers=headers, json={"plan": plan})
    assert requested.status_code == 200, requested.text
    checkout = client.post(f"/v1/tenants/{tid}/checkout", headers=headers)
    assert checkout.status_code == 200 and checkout.json()["transaction_id"] == "txn_checkout"
    created = {"event_id": str(uuid4()), "event_type": "subscription.created",
               "occurred_at": datetime.now(timezone.utc).isoformat(),
               "data": {"id": "sub_fixture", "transaction_id": "txn_checkout",
                        "customer_id": "ctm_fixture", "custom_data": {"tenant_id": tid},
                        "items": [{"price": {"id": price}}]}}
    assert _send_event(client, monkeypatch, created).status_code == 200
    event = {"event_id": str(uuid4()), "event_type": "subscription.activated",
             "occurred_at": datetime.now(timezone.utc).isoformat(),
             "data": {"id": "sub_fixture", "customer_id": "ctm_fixture", "status": "active",
                      "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": price}}]}}
    response = _send_event(client, monkeypatch, event)
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("name,price,cap,spaces", [
    ("free", 0, 10_000, 1), ("starter", 4_900, 50_000, 5),
    ("pro", 14_900, 200_000, 15), ("business", 39_900, 500_000, 25),
    ("enterprise", None, None, None),
])
def test_tier_policy(name, price, cap, spaces) -> None:
    chosen = tier(name)
    assert (chosen.price_cents, chosen.decision_limit, chosen.max_spaces) == (price, cap, spaces)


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


def test_pro_activation_checkout_and_audit(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    fake = FakePaddle()
    _activate(db_client, monkeypatch, tid, headers, fake)
    row = asyncio.run(db_client.app.state.store.usage(tid, datetime.now(timezone.utc).date().replace(day=1)))
    assert row["plan"] == "pro"
    assert fake.calls[0][0] == "customer" and fake.calls[1][0] == "checkout"
    async def operations() -> list[str]:
        async with db_client.app.state.store.sessions() as session:
            return list((await session.execute(select(audit_operations.c.operation).where(
                audit_operations.c.tenant_id == tid))).scalars())
    assert "SUBSCRIPTION_ACTIVATED" in asyncio.run(operations())


def test_activation_requires_checkout_transaction_binding(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    monkeypatch.setenv("PADDLE_PRO_PRICE_ID", "pri_pro")
    db_client.app.state.paddle_gateway = FakePaddle()
    assert db_client.post(f"/v1/tenants/{tid}/plan", headers=headers, json={"plan": "pro"}).status_code == 200
    assert db_client.post(f"/v1/tenants/{tid}/checkout", headers=headers).status_code == 200
    wrong = {"event_id": str(uuid4()), "event_type": "subscription.created",
             "occurred_at": datetime.now(timezone.utc).isoformat(),
             "data": {"id": "sub_other", "transaction_id": "txn_other", "customer_id": "ctm_fixture",
                      "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": "pri_pro"}}]}}
    assert _send_event(db_client, monkeypatch, wrong).status_code == 200
    active = {"event_id": str(uuid4()), "event_type": "subscription.activated",
              "occurred_at": (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat(),
              "data": {"id": "sub_other", "customer_id": "ctm_fixture", "status": "active",
                       "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": "pri_pro"}}]}}
    assert _send_event(db_client, monkeypatch, active).status_code == 200
    assert db_client.get("/v1/usage", headers=headers).json()["plan"] == "free"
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
    assert db_client.get("/v1/usage", headers=headers).json()["plan"] == "free"
    assert db_client.post(f"/v1/spaces/{sid}/score", headers={**headers, "Idempotency-Key": str(uuid4())},
                          json=payload).status_code == 201


def test_free_quota_before_receipt(db_client) -> None:
    tid, headers = tenant(db_client)
    sid = space(db_client, headers)
    async def fill() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(scored=10000))
    asyncio.run(fill())
    request_headers = {**headers, "Idempotency-Key": str(uuid4())}
    response = db_client.post(f"/v1/spaces/{sid}/score", headers=request_headers,
        json={"reference": {"reference_id": "case"}, "category": "routine", "factors": {"age": 0.5}})
    assert response.status_code == 429
    assert db_client.get("/v1/usage", headers=headers).json()["scored"] == 10000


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


def test_free_downgrade_is_scheduled(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    _activate(db_client, monkeypatch, tid, headers, FakePaddle())
    space(db_client, headers)
    response = db_client.post(f"/v1/tenants/{tid}/plan", headers=headers,
                              json={"plan": "free"})
    assert response.status_code == 200 and response.json()["pending_plan"] == "free"
    async def account():
        async with db_client.app.state.store.sessions() as session:
            return (await session.execute(select(billing_accounts).where(billing_accounts.c.tenant_id == tid))).mappings().one()
    assert asyncio.run(account())["pending_plan"] == "free"


def test_failed_paddle_event_is_logged_without_payload(db_client, monkeypatch, caplog) -> None:
    import jm_hosted.billing.paddle as paddle

    async def fail_processing(*args, **kwargs) -> None:
        raise RuntimeError("secret-event-payload")

    monkeypatch.setattr(paddle, "process_event", fail_processing)
    asyncio.run(paddle.process_event_safely(db_client.app.state.store, "evt_log_check"))
    assert "event_id=evt_log_check" in caplog.text
    assert "error_type=RuntimeError" in caplog.text
    assert "secret-event-payload" not in caplog.text


def test_subscription_updates_space_entitlement_before_first_monthly_score(db_client, monkeypatch):
    tid, owner = tenant(db_client)
    first = space(db_client, owner)
    month = datetime.now(timezone.utc).date().replace(day=1)
    previous = (month - timedelta(days=1)).replace(day=1)

    async def move_period():
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid)
                                  .values(month=previous))

    db_client.portal.call(move_period)
    _activate(db_client, monkeypatch, tid, owner, FakePaddle(), "pro")
    usage_url = f"/v1/tenants/{tid}/usage"
    assert db_client.get(usage_url, headers=owner).json()["max_spaces"] == 15
    score(db_client, owner, first)
    event = {"event_id": str(uuid4()), "event_type": "subscription.updated",
             "occurred_at": (datetime.now(timezone.utc) + timedelta(seconds=2)).isoformat(),
             "data": {"id": "sub_fixture", "customer_id": "ctm_fixture", "status": "active",
                      "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": "pri_business"}}]}}
    assert _send_event(db_client, monkeypatch, event).status_code == 200
    usage = db_client.get(usage_url, headers=owner).json()
    assert (usage["max_spaces"], usage["decisions_used"]) == (25, 1)
    payload = {"categories": ["routine"], "actions": ["do", "wait"], "factors": ["age"], "oracle_policy": "fixture"}
    for i in range(5):
        assert db_client.post("/v1/spaces", headers=owner, json={**payload, "name": f"extra_{i}"}).status_code == 201
