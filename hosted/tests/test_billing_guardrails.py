"""Flat subscription cancellation and cross-product webhook guardrails."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select

from jm_hosted.db.models import audit_operations, billing_accounts, billing_batches, billing_events
from tests.p3_helpers import score, space, tenant
from tests.test_billing import FakePaddle, _activate, _send_event


def test_cancellation_with_scores_never_creates_usage_charge(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    gateway = FakePaddle()
    _activate(db_client, monkeypatch, tid, headers, gateway)
    sid = space(db_client, headers)
    score(db_client, headers, sid)
    assert _cancel(db_client, monkeypatch, tid).status_code == 200
    account, batches, audits = asyncio.run(_account_and_batches(db_client, tid))
    assert account["account_status"] == "canceled" and batches == []
    assert audits.count("SUBSCRIPTION_CANCELED") == 1
    assert db_client.get("/v1/usage", headers=headers).json()["plan"] == "free"
    assert [call[0] for call in gateway.calls] == ["customer", "checkout"]
    assert score(db_client, headers, sid)["receipt_id"]


def test_cancellation_replay_is_idempotent(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    gateway = FakePaddle()
    _activate(db_client, monkeypatch, tid, headers, gateway)
    event = {"event_id": str(uuid4()), "event_type": "subscription.canceled",
             "occurred_at": (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat(),
             "data": {"id": "sub_fixture", "customer_id": "ctm_fixture",
                      "items": [{"price": {"id": "pri_pro"}}]}}
    for _ in range(2):
        assert _send_event(db_client, monkeypatch, event).status_code == 200
    account, batches, audits = asyncio.run(_account_and_batches(db_client, tid))
    assert account["account_status"] == "canceled" and batches == []
    assert audits.count("SUBSCRIPTION_CANCELED") == 1


def test_foreign_customer_cannot_activate_checkout(db_client, monkeypatch) -> None:
    tid, headers = tenant(db_client)
    monkeypatch.setenv("PADDLE_PRO_PRICE_ID", "pri_pro")
    db_client.app.state.paddle_gateway = FakePaddle()
    assert db_client.post(f"/v1/tenants/{tid}/plan", headers=headers, json={"plan": "pro"}).status_code == 200
    assert db_client.post(f"/v1/tenants/{tid}/checkout", headers=headers).status_code == 200
    common = {"id": "sub_foreign", "transaction_id": "txn_checkout", "customer_id": "ctm_foreign",
              "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": "pri_pro"}}]}
    for kind in ("subscription.created", "subscription.activated"):
        event = {"event_id": str(uuid4()), "event_type": kind,
                 "occurred_at": datetime.now(timezone.utc).isoformat(), "data": {**common, "status": "active"}}
        assert _send_event(db_client, monkeypatch, event).status_code == 200
    account, _, audits = asyncio.run(_account_and_batches(db_client, tid))
    assert account["paddle_subscription_id"] is None and "SUBSCRIPTION_ACTIVATED" not in audits
    assert db_client.get("/v1/usage", headers=headers).json()["plan"] == "free"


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
                      "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": "pri_pro"}}]}}
    return _send_event(client, monkeypatch, event)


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


def test_unknown_product_signed_webhook_is_ignored(db_client, monkeypatch, caplog) -> None:
    tid, headers = tenant(db_client)
    monkeypatch.setenv("PADDLE_PRO_PRICE_ID", "pri_pro")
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
