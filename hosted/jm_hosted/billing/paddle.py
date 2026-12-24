"""Paddle SDK boundary and signed event journal."""
from __future__ import annotations

import asyncio
import os
import re
import logging
from jm_hosted.timing import parse_timestamp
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
from paddle_billing.Entities.Shared.CollectionMode import CollectionMode
from paddle_billing.Exceptions.ApiError import ApiError as PaddleApiError
from paddle_billing.Entities.Shared.TransactionStatus import TransactionStatus
from paddle_billing.Entities.Subscriptions.SubscriptionEffectiveFrom import SubscriptionEffectiveFrom
from paddle_billing.Entities.Subscriptions.SubscriptionScheduledChangeAction import SubscriptionScheduledChangeAction
from paddle_billing.Entities.Subscriptions.SubscriptionStatus import SubscriptionStatus
from paddle_billing.Resources.Subscriptions.Operations.CancelSubscription import CancelSubscription
from paddle_billing.Resources.Transactions.Operations.UpdateTransaction import UpdateTransaction
from paddle_billing.Resources.Customers.Operations.CreateCustomer import CreateCustomer
from paddle_billing.Resources.CustomerPortalSessions.Operations.CreateCustomerPortalSession import CreateCustomerPortalSession
from paddle_billing.Resources.Transactions.Operations.CreateTransaction import CreateTransaction
from paddle_billing.Resources.Transactions.Operations.ListTransactions import ListTransactions
from paddle_billing.Resources.Shared.Operations.List.DateComparison import DateComparison
from paddle_billing.Resources.Shared.Operations.List.Comparator import Comparator
from paddle_billing.Resources.Transactions.Operations.Create.TransactionCreateItem import TransactionCreateItem
from sqlalchemy import insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import billing_accounts, billing_events, checkout_intents, billing_watermarks, retired_subscriptions, tenants
from jm_hosted.billing.metering import initialize_month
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
    # Emit only catalogued diagnostics. Provider-controlled prose can echo customer input.
    fields = {"address_id", "customer_id", "items", "status", "price_id", "collection_mode"}
    request_id = meta.get("request_id") if isinstance(meta, dict) else None
    return {"code": exc.error_code if exc.error_code in {"validation_error", "not_found",
                "request_invalid", "forbidden", "too_many_requests"} else "provider_error",
            "status_code": exc.response.status_code,
            "request_id": request_id if isinstance(request_id, str) and re.fullmatch(
                r"(?:req_[A-Za-z0-9_-]{1,56}|[0-9a-fA-F-]{36})", request_id) else None,
            "field_errors": [{"field": error.field if error.field in fields else "field",
                "message": "address_id required" if error.error == "address_id required" else "Invalid field"}
                for error in exc.field_errors[:16]]}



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
    known = set(_price_map().values()) - {""}
    return not identities or bool(identities & known)


def _catalog_config() -> PaddleConfig:
    prices = {plan: os.environ.get(policy.paddle_price_id_env, "")
              for plan, policy in TIERS.items()}
    return PaddleConfig("", "", "", free_price_id=prices["free"],
                        starter_price_id=prices["starter"], pro_price_id=prices["pro"],
                        business_price_id=prices["business"], enterprise_price_id=prices["enterprise"])


def _price_map() -> dict[str, str]:
    return _catalog_config().price_map()


def _event_plan(data: dict[str, Any]) -> str | None:
    prices = {item.get("price_id") or (item.get("price") or {}).get("id")
              for item in data.get("items") or []}
    plans = [plan for plan, price in _price_map().items() if price and price in prices]
    return plans[0] if len(plans) == 1 else None


class PaddleGateway:
    """The only class that performs Paddle network calls; inject a fake in tests."""
    def __init__(self, config: PaddleConfig | None = None) -> None:
        self._require_egress()
        provided_config = config is not None
        config = config or PaddleConfig(os.environ.get("PADDLE_API_KEY", ""),
            os.environ.get("PADDLE_WEBHOOK_SECRET", ""), os.environ.get("PADDLE_ENVIRONMENT") or ("sandbox" if os.getenv("PADDLE_SANDBOX", "").lower() in {"1", "true", "yes"} else "production"),
            free_price_id=os.environ.get("PADDLE_FREE_PRICE_ID", ""),
            starter_price_id=os.environ.get("PADDLE_STARTER_PRICE_ID", ""),
            pro_price_id=os.environ.get("PADDLE_PRO_PRICE_ID", ""),
            business_price_id=os.environ.get("PADDLE_BUSINESS_PRICE_ID", ""),
            enterprise_price_id=os.environ.get("PADDLE_ENTERPRISE_PRICE_ID", ""))
        self._prices = config.price_map() if provided_config else _price_map()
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

    async def create_checkout(self, customer_id: str, tenant_id: str, plan: str,
                              operation_id: str | None = None) -> tuple[str, str]:
        price_id = self._prices.get(plan)
        if not price_id:
            raise ValueError("Unknown or unconfigured Paddle plan")
        claims = {"tenant_id": tenant_id, "plan": plan}
        if operation_id is not None:
            claims["checkout_operation_id"] = operation_id
        try:
            transaction = await asyncio.to_thread(self.client.transactions.create, CreateTransaction(
                items=[TransactionCreateItem(price_id=price_id, quantity=1)], customer_id=customer_id,
                collection_mode=CollectionMode.Automatic,
                custom_data=CustomData(claims)))
        except PaddleApiError as exc:
            _log.error("Paddle transactions.create failed: %s", paddle_error_details(exc))
            raise
        url = transaction.checkout.url if transaction.checkout is not None else None
        if not url:
            raise ValueError("Paddle checkout URL missing")
        return str(transaction.id), url

    async def cancel_checkout(self, transaction_id: str) -> None:
        try:
            await asyncio.to_thread(self.client.transactions.update, transaction_id,
                                    UpdateTransaction(status=TransactionStatus.Canceled))
        except PaddleApiError as exc:
            if exc.response.status_code not in {400, 409, 422}:
                raise
            # A prior cancellation can succeed even if the client loses its reply.
            current = await asyncio.to_thread(self.client.transactions.get, transaction_id)
            if current.status != TransactionStatus.Canceled:
                raise

    async def cancel_subscription(self, subscription_id: str) -> datetime:
        try:
            current = await asyncio.to_thread(self.client.subscriptions.cancel, subscription_id,
                CancelSubscription(effective_from=SubscriptionEffectiveFrom.NextBillingPeriod))
        except PaddleApiError as exc:
            if exc.response.status_code not in {400, 409, 422}:
                raise
            current = await asyncio.to_thread(self.client.subscriptions.get, subscription_id)
            pending = current.scheduled_change
            if current.status != SubscriptionStatus.Canceled and (
                    pending is None or pending.action != SubscriptionScheduledChangeAction.Cancel):
                raise
        if current.scheduled_change and current.scheduled_change.action == SubscriptionScheduledChangeAction.Cancel:
            return current.scheduled_change.effective_at
        if current.status == SubscriptionStatus.Canceled and current.canceled_at:
            return current.canceled_at
        raise ValueError("Provider did not confirm a cancellation date")

    async def subscription_summary(self, subscription_id: str) -> tuple[datetime, datetime, datetime | None, float | None]:
        subscription = await asyncio.to_thread(self.client.subscriptions.get, subscription_id)
        period = subscription.current_billing_period
        if period is None:
            raise ValueError("No current billing period")
        recurring = [item for item in subscription.items if item.recurring]
        monthly_usd = None
        if (subscription.billing_cycle.interval.value == "month" and subscription.billing_cycle.frequency == 1
                and subscription.currency_code.value == "USD" and recurring
                and all(i.price.unit_price.currency_code is not None and i.price.unit_price.currency_code.value == "USD"
                        and not i.price.unit_price_overrides
                        for i in recurring)):
            monthly_usd = sum(int(i.price.unit_price.amount) * i.quantity for i in recurring) / 100
        return period.starts_at, period.ends_at, subscription.next_billed_at, monthly_usd

    async def invoices(self, customer: str, subscriptions: set[str], transactions_owned: set[str],
                       since: datetime) -> list[dict[str, Any]]:
        def fetch() -> list[dict[str, Any]]:
            rows = []
            transactions = self.client.transactions.list(ListTransactions(customer_ids=[customer],
                billed_at=DateComparison(since, Comparator.GTE)))
            for transaction in transactions:
                if (transaction.customer_id != customer
                        or (transaction.subscription_id not in subscriptions and transaction.id not in transactions_owned)
                        or not transaction.invoice_number or not transaction.billed_at or transaction.billed_at < since):
                    continue
                url = None
                if transaction.status in (TransactionStatus.Completed, TransactionStatus.Billed):
                    try:
                        url = self.client.transactions.get_invoice_pdf(transaction.id).url
                    except PaddleApiError:
                        # Some invoices have no downloadable copy. Keep the financial record visible.
                        pass
                rows.append({"date": transaction.billed_at, "amount": int(transaction.details.totals.total),
                             "currency": transaction.currency_code.value, "status": transaction.status.value,
                             "paddle_invoice_url": url})
            return sorted(rows, key=lambda row: row["date"], reverse=True)
        return await asyncio.to_thread(fetch)

    async def portal(self, customer_id: str, subscription_id: str) -> str:
        session = await asyncio.to_thread(self.client.customer_portal_sessions.create, customer_id,
                                          CreateCustomerPortalSession(subscription_ids=[subscription_id]))
        return str(session.urls.general.overview)



async def _record_plan(session: AsyncSession, tenant_id: str, plan: str) -> None:
    await initialize_month(session, tenant_id, datetime.now(timezone.utc), plan=plan)  # TIMING-SAFE: server-owned UTC timestamp


def watermark_keys(event: dict[str, Any]) -> list[tuple[str, str]]:
    family = str(event.get("event_type", "")).partition(".")[0]
    data = event.get("data") or {}
    keys = []
    if data.get("id"):
        keys.append((family, str(data["id"])))
    if family == "transaction" and data.get("subscription_id"):
        keys.append(("transaction.subscription", str(data["subscription_id"])))
    return keys


async def _advance_mark(session: AsyncSession, family: str, identifier: str,
                        occurred: datetime, event_id: str) -> bool:
    statement: Any = (pg_insert(billing_watermarks) if session.get_bind().dialect.name == "postgresql"
                      else sqlite_insert(billing_watermarks))
    values = dict(occurred_at=occurred, event_id=event_id)
    advanced = await session.scalar(statement.values(object_type=family, object_id=identifier,
        **values).on_conflict_do_update(index_elements=["object_type", "object_id"], set_=values,
        where=billing_watermarks.c.occurred_at < occurred).returning(billing_watermarks.c.event_id))
    return advanced is not None


async def _advance_watermarks(session: AsyncSession, event: dict[str, Any], occurred: datetime,
                              event_id: str) -> bool:
    # Processed stale events still contribute their timestamp to other matching streams.
    fresh = True
    for family, identifier in watermark_keys(event):
        if not await _advance_mark(session, family, identifier, occurred, event_id):
            fresh = False
    return fresh


async def process_event(store: PostgresStore, event_id: str,
                        gateway: PaddleGateway | None = None, *, attempt: int | None = None) -> None:
    async with store.space_write() as session:
        row = (await session.execute(select(billing_events).where(
            billing_events.c.provider_event_id == event_id).with_for_update())).mappings().first()
        if (row is None or row["processed_at"] is not None or row["review_required"]
                or row["attempts"] != (attempt or 0)):
            return
        event = row["payload"]
        if not belongs_to_jm(event):
            await session.execute(update(billing_events).where(billing_events.c.provider_event_id == event_id)
                                  .values(processed_at=datetime.now(timezone.utc)))  # TIMING-SAFE: server-owned UTC timestamp
            return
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
            if kind in {"subscription.activated", "subscription.updated", "subscription.created"}:
                return
            if watermark_keys(event) and event.get("occurred_at"):
                occurred = parse_timestamp(event["occurred_at"]).astimezone(timezone.utc)
                await _advance_watermarks(session, event, occurred, event_id)
            await session.execute(update(billing_events).where(billing_events.c.provider_event_id == event_id)
                                  .values(processed_at=datetime.now(timezone.utc)))  # TIMING-SAFE: server-owned UTC timestamp
            return
        tenant = (await session.execute(select(tenants).where(tenants.c.id == tenant_id).with_for_update())).mappings().first()
        account = (await session.execute(select(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                                         .with_for_update())).mappings().first()
        if tenant is None or account is None or (data.get("customer_id") and data["customer_id"] != tenant["paddle_customer_id"]):
            return
        occurred = parse_timestamp(event["occurred_at"]).astimezone(timezone.utc)
        plan = _event_plan(data)
        # The provider transaction ID is immutable. Bind it even if a newer
        # event on this stream has already advanced the status watermark.
        if (kind.startswith("transaction.") and account["checkout_operation_id"]
                and custom.get("checkout_operation_id") == account["checkout_operation_id"]
                and plan is not None and plan in {"starter", "pro", "business"}
                and data.get("customer_id") and data.get("id") and account["checkout_transaction_id"] is None):
            await session.execute(insert(checkout_intents).values(transaction_id=data["id"],
                tenant_id=tenant_id, customer_id=data["customer_id"], price_id=paddle_price_id(plan),
                created_at=occurred))
            checkout = data.get("checkout") or {}
            await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                                  .values(checkout_transaction_id=data["id"], checkout_url=(checkout.get("url")
                                      if account["pending_plan"] == plan else None)))
        reservation = await session.begin_nested()
        if not await _advance_watermarks(session, event, occurred, event_id):
            await reservation.commit()
            await session.execute(update(billing_events).where(billing_events.c.provider_event_id == event_id)
                                  .values(processed_at=datetime.now(timezone.utc)))  # TIMING-SAFE: server-owned UTC timestamp
            return
        if kind == "subscription.created":
            prices = {item.get("price_id") or (item.get("price") or {}).get("id") for item in data.get("items", [])}
            intent = (await session.execute(select(checkout_intents).where(
                checkout_intents.c.transaction_id == data.get("transaction_id"),
                checkout_intents.c.tenant_id == tenant_id).with_for_update())).mappings().first()
            if intent is None and plan and account["pending_plan"] == plan:
                await reservation.rollback()
                return
            if (intent is not None and account["checkout_transaction_id"] == intent["transaction_id"] and intent["customer_id"] == data.get("customer_id")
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
                if intent is None or account["checkout_transaction_id"] != intent["transaction_id"]:
                    # A subscription.created callback may still be in flight.
                    await reservation.rollback()
                    return
                await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                    .values(account_status="active", paddle_subscription_id=data["id"], pending_plan=None, effective_at=None, paddle_cancel_at=None,
                            checkout_operation_id=None, checkout_transaction_id=None, checkout_url=None))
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
            if (kind == "subscription.updated" and "scheduled_change" in data and plan is not None
                    and account["paddle_subscription_id"] and data.get("id") == account["paddle_subscription_id"]
                    and data.get("customer_id") == tenant["paddle_customer_id"] and data.get("status") == "active"
                    and account["pending_plan"] in (None, "free")):
                seen = account["paddle_schedule_seen_at"]
                if seen is None or occurred > parse_timestamp(seen.isoformat(), assume_utc=True):
                    change = data["scheduled_change"]
                    if isinstance(change, dict) and change.get("action") == "cancel":
                        cutoff = parse_timestamp(change["effective_at"])
                        await session.execute(update(billing_accounts).filter_by(tenant_id=tenant_id).values(
                            pending_plan="free", effective_at=cutoff, paddle_cancel_at=cutoff,
                            paddle_schedule_seen_at=occurred))
                    elif change is None and account["paddle_cancel_at"] is not None:
                        await session.execute(update(billing_accounts).filter_by(tenant_id=tenant_id).values(
                            pending_plan=None, effective_at=None, paddle_cancel_at=None, paddle_schedule_seen_at=occurred))
                        await _record_plan(session, tenant_id, plan)
        elif kind in {"subscription.past_due", "transaction.payment_failed", "transaction.past_due"}:
            matched = subscription_id and subscription_id == account["paddle_subscription_id"]
            if matched and subscription_id is not None and kind.startswith("transaction."):
                # A late failed transaction cannot override a newer subscription lifecycle event.
                matched = await _advance_mark(session, "subscription", subscription_id, occurred, event_id)
            if matched:
                await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                                      .values(account_status="past_due"))
        elif kind == "subscription.canceled":
            if data.get("id") and data["id"] == account["paddle_subscription_id"]:
                await session.execute(insert(retired_subscriptions).values(tenant_id=tenant_id, subscription_id=data["id"]))
                await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                                      .values(account_status="canceled", paddle_subscription_id=None, pending_plan="free",
                                              checkout_operation_id=None, checkout_transaction_id=None, checkout_url=None,
                                              effective_at=occurred, paddle_cancel_at=occurred))
                await _record_plan(session, tenant_id, "free")
                await audit_append(session, tenant_id, "SUBSCRIPTION_CANCELED",
                                   object_id=str(uuid5(NAMESPACE_URL, event_id)))
        await reservation.commit()
        await session.execute(update(billing_events).where(billing_events.c.provider_event_id == event_id)
                              .values(processed_at=datetime.now(timezone.utc)))  # TIMING-SAFE: server-owned UTC timestamp


async def process_event_safely(store: PostgresStore, event_id: str,
                               gateway: PaddleGateway | None = None) -> None:
    """Leave failed events unprocessed for the worker; never fail the ACK."""
    try:
        await process_event(store, event_id, gateway)
    except Exception as exc:
        _log.warning("Paddle event deferred: event_id=%s error_type=%s", event_id, type(exc).__name__)
        return
