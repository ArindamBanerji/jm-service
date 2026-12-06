"""Paddle SDK boundary and signed event journal."""
from __future__ import annotations

import asyncio
import os
import logging
from datetime import datetime, timezone
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from paddle_billing.Client import Client
from paddle_billing.Environment import Environment
from paddle_billing.Options import Options
from dakshineshwari_common.billing.paddle import PaddleConfig, all_price_ids, ingest, verify_signature
from dakshineshwari_common.egress import no_egress
from fastapi import HTTPException
from paddle_billing.Entities.Shared.CustomData import CustomData
from paddle_billing.Entities.Shared.CollectionMode import CollectionMode
from paddle_billing.Exceptions.ApiError import ApiError as PaddleApiError
from paddle_billing.Resources.Customers.Operations.CreateCustomer import CreateCustomer
from paddle_billing.Resources.CustomerPortalSessions.Operations.CreateCustomerPortalSession import CreateCustomerPortalSession
from paddle_billing.Resources.Transactions.Operations.CreateTransaction import CreateTransaction
from paddle_billing.Resources.Transactions.Operations.Create.TransactionCreateItem import TransactionCreateItem
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import billing_accounts, billing_events, checkout_intents, monthly_usage, tenants
from jm_hosted.billing.tiers import TIERS, paddle_price_id
from jm_hosted.safety.audit import append as audit_append
from jm_hosted.storage.postgres import PostgresStore

_log = logging.getLogger("jm_hosted.billing")


def paddle_error_details(exc: PaddleApiError) -> dict[str, Any]:
    """Return Paddle's parsed validation diagnostics without logging request data."""
    try:
        body = exc.response.json()
    except ValueError:
        body = {}
    meta = body.get("meta", {}) if isinstance(body, dict) else {}
    return {"error_type": exc.error_type, "code": exc.error_code, "detail": exc.detail,
            "field_errors": [{"field": error.field, "message": error.error}
                             for error in exc.field_errors],
            "status_code": exc.response.status_code,
            "documentation_url": exc.docs_url,
            "request_id": meta.get("request_id") if isinstance(meta, dict) else None}


def belongs_to_jm(event: dict[str, Any]) -> bool:
    """An explicit foreign catalog identity is never a JM billing event."""
    data = event.get("data") or {}
    identities: set[str] = set()
    for item in data.get("items") or []:
        price = item.get("price") or {}
        product = price.get("product") or {}
        identities.update(str(value) for value in (item.get("price_id"), item.get("product_id"),
                                                     price.get("id"), price.get("product_id"),
                                                     product.get("id")) if value)
    known = all_price_ids(_catalog_config())
    return not identities or bool(identities & known)


def _catalog_config() -> PaddleConfig:
    prices = {plan: os.environ.get(policy.paddle_price_id_env, "")
              for plan, policy in TIERS.items()}
    return PaddleConfig("", "", "", free_price_id=prices["free"], pro_price_id=prices["pro"],
                        scale_price_id=prices["scale"])


def _price_map() -> dict[str, str]:
    return _catalog_config().price_map()


def _event_plan(data: dict[str, Any]) -> str | None:
    prices = {item.get("price_id") or (item.get("price") or {}).get("id")
              for item in data.get("items") or []}
    plans = [plan for plan, price in _price_map().items() if price in prices]
    return plans[0] if len(plans) == 1 else None


class PaddleGateway:
    """The only class that performs Paddle network calls; inject a fake in tests."""
    def __init__(self, config: PaddleConfig | None = None) -> None:
        self._require_egress()
        config = config or PaddleConfig(os.environ.get("PADDLE_API_KEY", ""),
            os.environ.get("PADDLE_WEBHOOK_SECRET", ""), os.environ.get("PADDLE_ENVIRONMENT", "production"),
            free_price_id=os.environ.get("PADDLE_FREE_PRICE_ID", ""),
            pro_price_id=os.environ.get("PADDLE_PRO_PRICE_ID", ""),
            scale_price_id=os.environ.get("PADDLE_SCALE_PRICE_ID", ""))
        self._prices = config.price_map()
        key = config.api_key
        if not key:
            raise ValueError("Paddle API key unavailable")
        environment = Environment.SANDBOX if config.environment == "sandbox" else Environment.PRODUCTION
        self._client = Client(key, Options(environment=environment), timeout=5)

    @staticmethod
    def _require_egress() -> None:
        if no_egress():
            raise HTTPException(503, "Paddle billing disabled")

    @property
    def client(self) -> Client:
        self._require_egress()
        return self._client

    async def create_customer(self, email: str) -> str:
        customer = await asyncio.to_thread(self.client.customers.create, CreateCustomer(email=email))
        return str(customer.id)

    async def create_checkout(self, customer_id: str, tenant_id: str, plan: str) -> tuple[str, str]:
        price_id = self._prices.get(plan)
        if not price_id:
            raise ValueError("Unknown or unconfigured Paddle plan")
        try:
            transaction = await asyncio.to_thread(self.client.transactions.create, CreateTransaction(
                items=[TransactionCreateItem(price_id=price_id, quantity=1)], customer_id=customer_id,
                collection_mode=CollectionMode.Automatic,
                custom_data=CustomData({"tenant_id": tenant_id, "plan": plan})))
        except PaddleApiError as exc:
            _log.error("Paddle transactions.create failed: %s", paddle_error_details(exc))
            raise
        url = transaction.checkout.url if transaction.checkout is not None else None
        if not url:
            raise ValueError("Paddle checkout URL missing")
        return str(transaction.id), url

    async def portal(self, customer_id: str, subscription_id: str) -> str:
        session = await asyncio.to_thread(self.client.customer_portal_sessions.create, customer_id,
                                          CreateCustomerPortalSession(subscription_ids=[subscription_id]))
        return str(session.urls.general.overview)



async def _record_plan(session: AsyncSession, tenant_id: str, plan: str) -> None:
    """Apply the entitlement even before the first score of the UTC month.

    The caller holds the tenant lock and has updated its billing account.
    Updating only the plan and price preserves any current usage counters.
    """
    month = datetime.now(timezone.utc).date().replace(day=1)
    existing = await session.scalar(update(monthly_usage).where(
        monthly_usage.c.tenant_id == tenant_id, monthly_usage.c.month == month
    ).values(plan=plan, unit_usd=0).returning(monthly_usage.c.tenant_id))
    if existing is None:
        await session.execute(insert(monthly_usage).values(tenant_id=tenant_id, month=month,
                                                           plan=plan, unit_usd=0))


async def process_event(store: PostgresStore, event_id: str,
                        gateway: PaddleGateway | None = None) -> None:
    async with store.sessions() as session:
        event_row = (await session.execute(select(billing_events).where(
            billing_events.c.provider_event_id == event_id))).mappings().first()
    if event_row is None or event_row["processed_at"] is not None:
        return
    if not belongs_to_jm(event_row["payload"]):
        _log.debug("ignoring event for unknown product")
        async with store.sessions.begin() as session:
            await session.execute(update(billing_events).where(billing_events.c.provider_event_id == event_id)
                                  .values(processed_at=datetime.now(timezone.utc)))
        return
    async with store.sessions.begin() as session:
        row = (await session.execute(select(billing_events).where(
            billing_events.c.provider_event_id == event_id).with_for_update())).mappings().first()
        if row is None or row["processed_at"] is not None:
            return
        event = row["payload"]
        kind = event.get("event_type", "")
        data = event.get("data") or {}
        custom = data.get("custom_data") or {}
        tenant_id = custom.get("tenant_id")
        subscription_id = data.get("subscription_id") or (data.get("id") if kind.startswith("subscription.") else None)
        if tenant_id is None and kind == "subscription.created" and data.get("transaction_id"):
            tenant_id = (await session.execute(select(checkout_intents.c.tenant_id).where(
                checkout_intents.c.transaction_id == data["transaction_id"]))).scalar_one_or_none()
        if tenant_id is None and subscription_id:
            tenant_id = (await session.execute(select(checkout_intents.c.tenant_id).where(
                checkout_intents.c.subscription_id == subscription_id))).scalar_one_or_none()
        if tenant_id is None and subscription_id:
            tenant_id = (await session.execute(select(billing_accounts.c.tenant_id).where(
                billing_accounts.c.paddle_subscription_id == subscription_id))).scalar_one_or_none()
        if tenant_id is None:
            if kind in {"subscription.activated", "subscription.updated"}:
                return
            await session.execute(update(billing_events).where(billing_events.c.provider_event_id == event_id)
                                  .values(processed_at=datetime.now(timezone.utc)))
            return
        tenant = (await session.execute(select(tenants).where(tenants.c.id == tenant_id).with_for_update())).mappings().first()
        account = (await session.execute(select(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                                         .with_for_update())).mappings().first()
        if tenant is None or account is None or (data.get("customer_id") and data["customer_id"] != tenant["paddle_customer_id"]):
            return
        occurred = datetime.fromisoformat(event["occurred_at"].replace("Z", "+00:00"))
        previous = (await session.execute(select(billing_events.c.payload).where(
            billing_events.c.processed_at.is_not(None), billing_events.c.provider_event_id != event_id))).scalars().all()
        for older in previous:
            old_data = older.get("data") or {}
            if (old_data.get("id") == data.get("id") or (subscription_id is not None and old_data.get("subscription_id") == subscription_id)) and older.get("event_type", "").split(".")[0] == kind.split(".")[0]:
                if datetime.fromisoformat(older["occurred_at"].replace("Z", "+00:00")) >= occurred:
                    await session.execute(update(billing_events).where(billing_events.c.provider_event_id == event_id)
                                          .values(processed_at=datetime.now(timezone.utc)))
                    return
        plan = _event_plan(data)
        if kind == "subscription.created":
            prices = {item.get("price_id") or (item.get("price") or {}).get("id") for item in data.get("items", [])}
            intent = (await session.execute(select(checkout_intents).where(
                checkout_intents.c.transaction_id == data.get("transaction_id"),
                checkout_intents.c.tenant_id == tenant_id).with_for_update())).mappings().first()
            if (intent is not None and intent["customer_id"] == data.get("customer_id")
                    and intent["price_id"] in prices and plan is not None and account["pending_plan"] == plan):
                await session.execute(update(checkout_intents).where(
                    checkout_intents.c.transaction_id == intent["transaction_id"])
                    .values(subscription_id=data["id"]))
        elif kind in {"subscription.activated", "subscription.updated"}:
            prices = {item.get("price_id") or (item.get("price") or {}).get("id") for item in data.get("items", [])}
            base = _price_map().get(plan) if plan is not None else None
            if plan is not None and account["pending_plan"] == plan and base and base in prices and data.get("status") == "active":
                intent = (await session.execute(select(checkout_intents).where(
                    checkout_intents.c.tenant_id == tenant_id,
                    checkout_intents.c.subscription_id == data.get("id"),
                    checkout_intents.c.customer_id == data.get("customer_id"),
                    checkout_intents.c.price_id == base))).mappings().first()
                if intent is None:
                    # A subscription.created callback may still be in flight.
                    return
                await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                    .values(account_status="active", paddle_subscription_id=data["id"], pending_plan=None, effective_at=None))
                await _record_plan(session, tenant_id, plan)
                await audit_append(session, tenant_id, "SUBSCRIPTION_ACTIVATED",
                                   object_id=str(uuid5(NAMESPACE_URL, event_id)))
            elif (plan is not None and account["account_status"] in {"active", "past_due"} and account["pending_plan"] is None
                  and data.get("id") == account["paddle_subscription_id"]
                  and base and base in prices and data.get("status") == "active"):
                await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                                      .values(account_status="active"))
                await _record_plan(session, tenant_id, plan)
                await audit_append(session, tenant_id, "SUBSCRIPTION_REACTIVATED" if account["account_status"] == "past_due" else "SUBSCRIPTION_UPDATED",
                                   object_id=str(uuid5(NAMESPACE_URL, event_id)))
        elif kind in {"subscription.past_due", "transaction.payment_failed", "transaction.past_due"}:
            if subscription_id == account["paddle_subscription_id"]:
                await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                                      .values(account_status="past_due"))
        elif kind == "subscription.canceled":
            if data.get("id") == account["paddle_subscription_id"]:
                await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                                      .values(account_status="canceled", pending_plan="free",
                                              effective_at=datetime.now(timezone.utc)))
                await _record_plan(session, tenant_id, "free")
                await audit_append(session, tenant_id, "SUBSCRIPTION_CANCELED",
                                   object_id=str(uuid5(NAMESPACE_URL, event_id)))
        await session.execute(update(billing_events).where(billing_events.c.provider_event_id == event_id)
                              .values(processed_at=datetime.now(timezone.utc)))


async def process_event_safely(store: PostgresStore, event_id: str,
                               gateway: PaddleGateway | None = None) -> None:
    """Leave failed events unprocessed for the worker; never fail the ACK."""
    try:
        await process_event(store, event_id, gateway)
    except Exception as exc:
        _log.warning("Paddle event deferred: event_id=%s error_type=%s", event_id, type(exc).__name__)
        return
