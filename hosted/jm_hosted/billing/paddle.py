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
from dakshineshwari_common.billing.paddle import PaddleConfig, ingest, verify_signature
from dakshineshwari_common.egress import no_egress
from fastapi import HTTPException
from paddle_billing.Entities.Shared.CustomData import CustomData
from paddle_billing.Entities.Shared.Money import Money
from paddle_billing.Entities.Shared.CurrencyCode import CurrencyCode
from paddle_billing.Entities.Shared.CollectionMode import CollectionMode
from paddle_billing.Entities.Shared.TransactionStatus import TransactionStatus
from paddle_billing.Entities.Subscriptions.SubscriptionEffectiveFrom import SubscriptionEffectiveFrom
from paddle_billing.Resources.Customers.Operations.CreateCustomer import CreateCustomer
from paddle_billing.Resources.CustomerPortalSessions.Operations.CreateCustomerPortalSession import CreateCustomerPortalSession
from paddle_billing.Resources.Subscriptions.Operations.CreateOneTimeCharge import CreateOneTimeCharge
from paddle_billing.Resources.Subscriptions.Operations.Charge.SubscriptionChargeItemWithPrice import SubscriptionChargeItemWithPrice
from paddle_billing.Resources.Subscriptions.Operations.Price.SubscriptionNonCatalogPrice import SubscriptionNonCatalogPrice
from paddle_billing.Resources.Transactions.Operations.CreateTransaction import CreateTransaction
from paddle_billing.Resources.Transactions.Operations.Create.TransactionCreateItem import TransactionCreateItem
from sqlalchemy import select, update

from jm_hosted.db.models import billing_accounts, billing_batches, billing_events, checkout_intents, monthly_usage, tenants
from jm_hosted.safety.audit import append as audit_append
from jm_hosted.storage.postgres import PostgresStore

_log = logging.getLogger("jm_hosted.billing")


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
    known = {value for value in (os.environ.get("PADDLE_BASE_PRICE_ID"),
                                 os.environ.get("PADDLE_USAGE_PRODUCT_ID")) if value}
    return not identities or bool(identities & known)


async def _finalize_cancellation(store: PostgresStore, event_id: str,
                                 gateway: PaddleGateway | None) -> bool:
    """Freeze paid writes and settle every open batch before Explorer takes effect."""
    from jm_hosted.billing.metering import reconcile_quarantine, seal_month, submit_batch
    async with store.sessions.begin() as session:
        row = (await session.execute(select(billing_events).where(
            billing_events.c.provider_event_id == event_id).with_for_update())).mappings().first()
        if row is None or row["processed_at"] is not None:
            return False
        data = row["payload"].get("data") or {}
        subscription_id = data.get("id")
        if not subscription_id:
            await session.execute(update(billing_events).where(billing_events.c.provider_event_id == event_id)
                                  .values(processed_at=datetime.now(timezone.utc)))
            return False
        account = (await session.execute(select(billing_accounts).where(
            billing_accounts.c.paddle_subscription_id == subscription_id))).mappings().first()
        if account is None:
            return True
        tenant_id = account["tenant_id"]
        custom = data.get("custom_data") or {}
        if custom.get("tenant_id") not in (None, tenant_id):
            await session.execute(update(billing_events).where(billing_events.c.provider_event_id == event_id)
                                  .values(processed_at=datetime.now(timezone.utc)))
            return False
        tenant = (await session.execute(select(tenants).where(tenants.c.id == tenant_id).with_for_update())).mappings().one()
        if data.get("customer_id") and data["customer_id"] != tenant["paddle_customer_id"]:
            return False
        if account["account_status"] == "canceled":
            await session.execute(update(billing_events).where(billing_events.c.provider_event_id == event_id)
                                  .values(processed_at=datetime.now(timezone.utc)))
            return False
        occurred = datetime.fromisoformat(row["payload"]["occurred_at"].replace("Z", "+00:00"))
        previous = (await session.execute(select(billing_events.c.payload).where(
            billing_events.c.processed_at.is_not(None), billing_events.c.provider_event_id != event_id))).scalars().all()
        if any((older.get("event_type", "").startswith("subscription.") and
                (older.get("data") or {}).get("id") == subscription_id and
                datetime.fromisoformat(older["occurred_at"].replace("Z", "+00:00")) >= occurred)
               for older in previous):
            await session.execute(update(billing_events).where(billing_events.c.provider_event_id == event_id)
                                  .values(processed_at=datetime.now(timezone.utc)))
            return False
        await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                              .values(account_status="past_due"))
    now = datetime.now(timezone.utc)
    current_month = now.date().replace(day=1)
    async with store.sessions() as session:
        months = (await session.execute(select(monthly_usage.c.month).where(
            monthly_usage.c.tenant_id == tenant_id, monthly_usage.c.month <= current_month)
            .order_by(monthly_usage.c.month))).scalars().all()
    for month in months:
        batch = await seal_month(store, tenant_id, month, now=now, final=month == current_month)
        if batch is None:
            continue
        state = batch["state"]
        if state in {"sealed", "submitting", "quarantined", "written_off"}:
            if batch.get("cancellation_event_id") not in (None, event_id):
                return False
            async with store.sessions.begin() as session:
                await session.execute(select(tenants.c.id).where(tenants.c.id == tenant_id).with_for_update())
                await session.execute(update(billing_batches).where(billing_batches.c.id == batch["id"],
                    billing_batches.c.tenant_id == tenant_id, billing_batches.c.cancellation_event_id.is_(None))
                    .values(cancellation_event_id=event_id))
        if state == "submitting":
            async with store.sessions.begin() as session:
                await session.execute(update(billing_batches).where(billing_batches.c.id == batch["id"],
                    billing_batches.c.tenant_id == tenant_id, billing_batches.c.state == "submitting")
                    .values(state="quarantined"))
            state = "quarantined"
        if state == "quarantined":
            if gateway is None:
                gateway = PaddleGateway()
            if await reconcile_quarantine(store, tenant_id, batch["id"], gateway) != "submitted":
                return False
        elif state == "sealed":
            if gateway is None:
                gateway = PaddleGateway()
            product_id = os.environ.get("PADDLE_USAGE_PRODUCT_ID", "")
            if not product_id:
                raise ValueError("Paddle usage product unavailable")
            if await submit_batch(store, tenant_id, batch["id"], gateway, product_id) != "submitted":
                return False
    return True


class PaddleGateway:
    """The only class that performs Paddle network calls; inject a fake in tests."""
    def __init__(self, config: PaddleConfig | None = None) -> None:
        self._require_egress()
        config = config or PaddleConfig(os.environ.get("PADDLE_API_KEY", ""),
            os.environ.get("PADDLE_WEBHOOK_SECRET", ""), os.environ.get("PADDLE_ENVIRONMENT", "production"),
            os.environ.get("PADDLE_BASE_PRICE_ID", ""), os.environ.get("PADDLE_USAGE_PRODUCT_ID", ""))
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

    async def create_checkout(self, customer_id: str, tenant_id: str, base_price_id: str) -> tuple[str, str]:
        transaction = await asyncio.to_thread(self.client.transactions.create, CreateTransaction(
            items=[TransactionCreateItem(price_id=base_price_id, quantity=1)], customer_id=customer_id,
            collection_mode=CollectionMode.Automatic, status=TransactionStatus.Ready,
            custom_data=CustomData({"tenant_id": tenant_id})))
        url = transaction.checkout.url if transaction.checkout is not None else None
        if not url:
            raise ValueError("Paddle checkout URL missing")
        return str(transaction.id), url

    async def portal(self, customer_id: str, subscription_id: str) -> str:
        session = await asyncio.to_thread(self.client.customer_portal_sessions.create, customer_id,
                                          CreateCustomerPortalSession(subscription_ids=[subscription_id]))
        return str(session.urls.general.overview)

    async def charge(self, subscription_id: str, batch_id: str, amount_cents: int, product_id: str) -> None:
        operation = CreateOneTimeCharge(effective_from=SubscriptionEffectiveFrom.Immediately,
            items=[SubscriptionChargeItemWithPrice(price=SubscriptionNonCatalogPrice(
                description=f"JM usage batch {batch_id}", unit_price=Money(str(amount_cents), CurrencyCode("USD")),
                product_id=product_id, custom_data=CustomData({"batch_id": batch_id})), quantity=1)])
        await asyncio.to_thread(self.client.subscriptions.create_one_time_charge, subscription_id, operation)

    async def find_charge(self, subscription_id: str, batch_id: str, amount_cents: int) -> str | None:
        collection = await asyncio.to_thread(self.client.transactions.list)
        for transaction in collection:
            custom = getattr(transaction, "custom_data", None)
            data = getattr(custom, "data", custom)
            items = getattr(transaction, "items", []) or []
            item_match = False
            for item in items:
                price = getattr(item, "price", None)
                nested = getattr(getattr(price, "custom_data", None), "data", None)
                if ((isinstance(nested, dict) and nested.get("batch_id") == batch_id)
                        or getattr(price, "description", None) == f"JM usage batch {batch_id}"):
                    item_match = True
                    break
            if ((isinstance(data, dict) and data.get("batch_id") == batch_id) or item_match) and getattr(transaction, "subscription_id", None) == subscription_id:
                subtotal = getattr(getattr(getattr(transaction, "details", None), "totals", None), "subtotal", None)
                if str(subtotal) == str(amount_cents):
                    return str(transaction.id)
        return None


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
    if event_row["payload"].get("event_type") == "subscription.canceled":
        if not await _finalize_cancellation(store, event_id, gateway):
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
            if (old_data.get("id") == data.get("id") or old_data.get("subscription_id") == subscription_id) and older.get("event_type", "").split(".")[0] == kind.split(".")[0]:
                if datetime.fromisoformat(older["occurred_at"].replace("Z", "+00:00")) >= occurred:
                    await session.execute(update(billing_events).where(billing_events.c.provider_event_id == event_id)
                                          .values(processed_at=datetime.now(timezone.utc)))
                    return
        if kind == "subscription.created":
            prices = {item.get("price", {}).get("id") for item in data.get("items", [])}
            intent = (await session.execute(select(checkout_intents).where(
                checkout_intents.c.transaction_id == data.get("transaction_id"),
                checkout_intents.c.tenant_id == tenant_id).with_for_update())).mappings().first()
            if (intent is not None and intent["customer_id"] == data.get("customer_id")
                    and intent["price_id"] in prices and account["pending_plan"] == "builder"):
                await session.execute(update(checkout_intents).where(
                    checkout_intents.c.transaction_id == intent["transaction_id"])
                    .values(subscription_id=data["id"]))
        elif kind in {"subscription.activated", "subscription.updated"}:
            prices = {item.get("price", {}).get("id") for item in data.get("items", [])}
            base = os.environ.get("PADDLE_BASE_PRICE_ID")
            if account["pending_plan"] == "builder" and base and base in prices and data.get("status") == "active":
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
                month = datetime.now(timezone.utc).date().replace(day=1)
                await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tenant_id,
                                                                monthly_usage.c.month == month).values(plan="builder", unit_usd="0.005"))
                await audit_append(session, tenant_id, "SUBSCRIPTION_ACTIVATED",
                                   object_id=str(uuid5(NAMESPACE_URL, event_id)))
            elif (account["account_status"] == "past_due" and account["pending_plan"] is None
                  and data.get("id") == account["paddle_subscription_id"]
                  and base and base in prices and data.get("status") == "active"):
                await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                                      .values(account_status="active"))
                await audit_append(session, tenant_id, "SUBSCRIPTION_REACTIVATED",
                                   object_id=str(uuid5(NAMESPACE_URL, event_id)))
        elif kind in {"subscription.past_due", "transaction.payment_failed", "transaction.past_due"}:
            if subscription_id == account["paddle_subscription_id"]:
                await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                                      .values(account_status="past_due"))
        elif kind == "subscription.canceled":
            if data.get("id") == account["paddle_subscription_id"]:
                final_batches = (await session.execute(select(billing_batches).where(
                    billing_batches.c.tenant_id == tenant_id,
                    billing_batches.c.cancellation_event_id == event_id))).mappings().all()
                await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                                      .values(account_status="canceled", pending_plan="explorer",
                                              effective_at=datetime.now(timezone.utc)))
                month = datetime.now(timezone.utc).date().replace(day=1)
                await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tenant_id,
                                                                monthly_usage.c.month == month)
                                      .values(plan="explorer", unit_usd=0))
                await audit_append(session, tenant_id, "SUBSCRIPTION_CANCELED",
                                   object_id=str(uuid5(NAMESPACE_URL, event_id)))
                amount = sum(int(batch["amount_cents"]) for batch in final_batches)
                writeoff = sum((batch["writeoff_usd"] or 0 for batch in final_batches), 0)
                batch_ids = ",".join(sorted(batch["id"] for batch in final_batches))
                commitment = f"{event_id}:{batch_ids}:{amount}:{writeoff}"
                await audit_append(session, tenant_id, "CANCELLATION_SETTLED",
                                   object_id=str(uuid5(NAMESPACE_URL, commitment)))
        elif kind == "transaction.completed":
            batch_id = custom.get("batch_id")
            if not batch_id:
                for item in data.get("items", []):
                    price = item.get("price") or {}
                    batch_id = (price.get("custom_data") or {}).get("batch_id")
                    if not batch_id and str(price.get("description", "")).startswith("JM usage batch "):
                        batch_id = price["description"].removeprefix("JM usage batch ")
                    if batch_id:
                        break
            batch = (await session.execute(select(billing_batches).where(billing_batches.c.id == batch_id,
                             billing_batches.c.tenant_id == tenant_id).with_for_update())).mappings().first()
            subtotal = ((data.get("details") or {}).get("totals") or {}).get("subtotal")
            if batch is not None and subscription_id == account["paddle_subscription_id"] and str(subtotal) == str(batch["amount_cents"]):
                await session.execute(update(billing_batches).where(billing_batches.c.id == batch_id)
                                      .values(state="settled", paddle_transaction_id=data["id"]))
                from jm_hosted.db.models import meter_outbox
                await session.execute(update(meter_outbox).where(meter_outbox.c.tenant_id == tenant_id,
                                                                 meter_outbox.c.month == batch["month"])
                                      .values(state="delivered"))
                await audit_append(session, tenant_id, "CHARGE_SETTLED",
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
