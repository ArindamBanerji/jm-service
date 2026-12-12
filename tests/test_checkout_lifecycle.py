"""Checkout operation, signed-time and purchase occurrence regression tests."""
import asyncio
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

import billing
from db.models import ApiKey, CheckoutIntent, TransitionLog
from tests.harness.conftest import asyncpg_backend as anyio_backend, db_engine, factory, wire

pytestmark = pytest.mark.anyio
CHECKOUT = "/v1/billing/checkout-url"


def provider(monkeypatch, handler):
    monkeypatch.setenv("PADDLE_PRICE_MAP", "starter=pri_standard,professional=pri_pro")
    monkeypatch.setenv("PADDLE_API_KEY", "local-test")
    monkeypatch.setattr(billing, "httpx", SimpleNamespace(HTTPError=httpx.HTTPError,
        AsyncClient=lambda **kw: httpx.AsyncClient(transport=httpx.MockTransport(handler), **kw)))


async def test_concurrent_purchase_has_one_payable_transaction(wire, monkeypatch):
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []
    url = "https://example.test/checkout"
    async def transact(request):
        calls.append(request)
        entered.set()
        await release.wait()
        return httpx.Response(201, json={"data": {"id": "txn_checkout", "checkout": {"url": url}}})
    provider(monkeypatch, transact)
    headers = {"Idempotency-Key": "same-order"}
    await wire.request("GET", CHECKOUT, headers=headers, status=404)
    task = asyncio.create_task(wire.request("POST", CHECKOUT, headers=headers))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        await wire.request("POST", CHECKOUT, headers=headers, status=409)
    finally:
        release.set()
    assert (await task).json()["checkout_url"] == url
    assert (await wire.request("POST", CHECKOUT, headers=headers)).json()["checkout_url"] == url
    assert (await wire.request("GET", CHECKOUT, headers=headers)).json()["checkout_url"] == url
    await wire.request("POST", CHECKOUT + "?tier=professional", headers=headers, status=409)
    assert len(calls) == 1


async def test_lost_provider_reply_recovers_via_signed_transaction(wire, monkeypatch):
    captured = []
    def timeout(request):
        captured.append(json.loads(request.content)["custom_data"])
        raise httpx.ReadTimeout("response lost")
    provider(monkeypatch, timeout)
    headers = {"Idempotency-Key": "lost-reply"}
    await wire.request("POST", CHECKOUT, headers=headers, status=502)
    await wire.request("POST", CHECKOUT, headers=headers, status=409)
    assert len(captured) == 1
    event = {"event_id": "recover", "occurred_at": datetime.now(timezone.utc).isoformat(),
             "event_type": "transaction.created", "data": {"id": "txn_lost", "origin": "api",
             "custom_data": captured[0], "items": [{"price": {"id": "pri_standard"}}],
             "checkout": {"url": "https://example.test/checkout"}}}
    await wire.request("POST", "/v1/billing/webhook", json=event)
    result = await wire.request("POST", CHECKOUT, headers=headers)
    assert result.json()["checkout_url"] == "https://example.test/checkout" and len(captured) == 1
    async with wire.factory.sessions() as session:
        intent = (await session.scalars(select(CheckoutIntent))).one()
        assert intent.transaction_id == "txn_lost" and intent.consumed_at is None


@pytest.mark.parametrize("minutes", [-1, 10, 40])
async def test_delayed_purchase_uses_authenticated_occurrence_time(wire, minutes):
    custom = await wire.paddle_intent("professional", "txn_delayed")
    start = datetime.now(timezone.utc) - timedelta(hours=3)
    async with wire.factory.sessions.begin() as session:
        intent = await session.get(CheckoutIntent, UUID(custom["checkout_intent_id"]))
        intent.created_at, intent.expires_at = start, start + timedelta(minutes=30)
    payload = {"event_type": "subscription.created", "event_id": "delayed", "occurred_at":
               (start + timedelta(minutes=minutes)).isoformat(), "data": {"id": "sub-delayed",
               "customer_id": "ctm-delayed", "transaction_id": "txn_delayed", "custom_data": custom,
               "items": [{"product": {"name": "DLJ Professional"}}]}}
    for _ in range(2):
        await wire.request("POST", "/v1/billing/webhook", json=payload, status=200 if minutes == 10 else 409)
    async with wire.factory.sessions() as session:
        applied = await session.scalar(select(func.count()).select_from(TransitionLog).where(
            TransitionLog.event_id == "delayed", TransitionLog.disposition == "applied"))
        assert applied == int(minutes == 10)


async def test_stale_signature_rejected_before_audit(wire, monkeypatch):
    monkeypatch.setenv("PADDLE_SIGNATURE_TOLERANCE_SECONDS", "45")
    now = int(datetime.now(timezone.utc).timestamp())
    payload = json.dumps({"event_type": "historical.test", "event_id": "audit-window",
                          "occurred_at": "2025-01-01T00:00:00Z", "data": {}}).encode()
    for dt in (-50, 50, -40, 40):
        stamp = str(now + dt)
        signature = hmac.new(b"harness-secret", stamp.encode() + b":" + payload, hashlib.sha256).hexdigest()
        await wire.request("POST", "/v1/billing/webhook", content=payload, status=401 if abs(dt)>45 else 200,
                           headers={"Paddle-Signature": f"ts={stamp};h1={signature}"})
    async with wire.factory.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(TransitionLog).where(
            TransitionLog.actor_ref == "audit-window")) == 2


async def test_price_identity_precedes_display_name_or_item_position(monkeypatch):
    monkeypatch.setenv("PADDLE_PRICE_MAP", "starter=pri_standard,professional=pri_pro")
    addon = {"price": {"id": "pri_addon"}, "product": {"name": "DLJ Starter"}}
    plan = {"price": {"id": "pri_pro"}, "product": {"name": "Renamed plan"}}
    assert billing._product_tier({"items": [addon, plan]}, "subscription.updated") == "professional"
    assert billing._product_tier({}, "subscription.updated") is None
    with pytest.raises(HTTPException):
        billing._product_tier({"items": [plan, {"price_id": "pri_standard"}]}, "subscription.created")
    with pytest.raises(HTTPException):
        billing._product_tier({"items": [addon]}, "subscription.created")


async def test_expired_local_intent_waits_for_provider_cancellation(wire, monkeypatch):
    requests = []
    def transact(request):
        requests.append(json.loads(request.content))
        return httpx.Response(201, json={"data": {"id": f"txn_open{len(requests)}",
                              "checkout": {"url": "https://example.test/pay"}}})
    provider(monkeypatch, transact)
    await wire.request("POST", CHECKOUT, headers={"Idempotency-Key": "first"})
    now = datetime.now(timezone.utc)
    async with wire.factory.sessions.begin() as session:
        intent = (await session.scalars(select(CheckoutIntent))).one()
        intent.created_at = now - timedelta(hours=1)
        intent.expires_at = now - timedelta(minutes=30)
    await wire.request("POST", CHECKOUT, headers={"Idempotency-Key": "second"}, status=409)
    assert len(requests) == 1
    canceled = {"event_id": "closed-checkout", "event_type": "transaction.canceled",
                "occurred_at": now.isoformat(), "data": {"origin": "api", "status": "canceled",
                "id": "txn_open1", "custom_data": requests[0]["custom_data"]}}
    await wire.request("POST", "/v1/billing/webhook", json=canceled)
    await wire.request("POST", CHECKOUT, headers={"Idempotency-Key": "first"}, status=409)
    await wire.request("POST", CHECKOUT, headers={"Idempotency-Key": "second"})
    assert len(requests) == 2
