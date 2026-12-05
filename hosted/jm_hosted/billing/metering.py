"""Exact-decimal usage accrual and month-close batch sealing."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import logging
import os
from typing import Any
from uuid import uuid4

from sqlalchemy import insert, select, update
from dakshineshwari_common.billing.paddle import money, split_cents

from jm_hosted.db.models import billing_accounts, billing_batches, meter_outbox, monthly_usage, tenants
from jm_hosted.safety.audit import append as audit_append
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.billing.paddle import PaddleGateway

CENT = Decimal("0.01")
_log = logging.getLogger("jm_hosted.billing")


def min_charge_cents() -> int:
    value = int(os.environ.get("MIN_CHARGE_CENTS", "1000"))
    if value < 1:
        raise ValueError("MIN_CHARGE_CENTS must be positive")
    return value

async def accrued(store: PostgresStore, tenant_id: str, month: date) -> Decimal:
    async with store.sessions() as session:
        rows = (await session.execute(select(meter_outbox.c.quantity, meter_outbox.c.unit_usd)
                                      .where(meter_outbox.c.tenant_id == tenant_id,
                                             meter_outbox.c.month == month))).all()
    return sum((money(row.unit_usd) * row.quantity for row in rows), Decimal("0"))

async def seal_month(store: PostgresStore, tenant_id: str, month: date,
                     *, minimum_cents: int | None = None, now: datetime | None = None,
                     final: bool = False) -> dict[str, Any] | None:
    now = now or datetime.now(timezone.utc)
    minimum_cents = 1 if final else (min_charge_cents() if minimum_cents is None else minimum_cents)
    if month >= now.date().replace(day=1) and not (final and month == now.date().replace(day=1)):
        raise ValueError("Only closed months may be sealed")
    async with store.sessions.begin() as session:
        tenant = (await session.execute(select(tenants.c.id).where(tenants.c.id == tenant_id).with_for_update())).scalar_one_or_none()
        if tenant is None:
            raise LookupError("Tenant not found")
        existing = (await session.execute(select(billing_batches).where(billing_batches.c.tenant_id == tenant_id,
                                                                        billing_batches.c.month == month))).mappings().first()
        if existing is not None:
            return dict(existing)
        prior = (await session.execute(select(billing_batches).where(billing_batches.c.tenant_id == tenant_id,
                                                                     billing_batches.c.month < month)
                                        .order_by(billing_batches.c.month.desc()).limit(1))).mappings().first()
        unsealed = (await session.execute(select(monthly_usage.c.month).where(monthly_usage.c.tenant_id == tenant_id,
                                                                           monthly_usage.c.month < month)
                                          .order_by(monthly_usage.c.month))).scalars().all()
        for earlier in unsealed:
            has_batch = (await session.execute(select(billing_batches.c.id).where(
                billing_batches.c.tenant_id == tenant_id, billing_batches.c.month == earlier))).scalar_one_or_none()
            has_meter = (await session.execute(select(meter_outbox.c.receipt_id).where(
                meter_outbox.c.tenant_id == tenant_id, meter_outbox.c.month == earlier).limit(1))).scalar_one_or_none()
            if has_meter is not None and has_batch is None:
                raise ValueError("Earlier billed month must be sealed first")
        rows = (await session.execute(select(meter_outbox.c.quantity, meter_outbox.c.unit_usd)
                                      .where(meter_outbox.c.tenant_id == tenant_id,
                                             meter_outbox.c.month == month))).all()
        if not rows and not (final and prior is not None and
                             (prior["state"] == "deferred" or money(prior["carry_out_usd"]) > 0)):
            return None
        total = sum((money(row.unit_usd) * row.quantity for row in rows), Decimal("0"))
        if prior is not None and prior["state"] != "written_off":
            total += money(prior["carry_out_usd"])
            if prior["state"] == "deferred":
                total += Decimal(prior["amount_cents"]) * CENT
        cents, carry = split_cents(total)
        batch_id = str(uuid4())
        status = ("written_off" if final and cents == 0 else
                  "deferred" if cents < minimum_cents else "sealed")
        writeoff = carry if final and carry > 0 else None
        reason = ("cancellation" if status == "written_off" else
                  "cancellation_fractional" if writeoff is not None else None)
        await session.execute(insert(billing_batches).values(id=batch_id, tenant_id=tenant_id, month=month,
            amount_cents=cents, carry_out_usd=Decimal("0") if writeoff is not None else carry,
            state=status, writeoff_usd=writeoff,
            writeoff_reason=reason))
        await session.execute(update(meter_outbox).where(meter_outbox.c.tenant_id == tenant_id,
                                                        meter_outbox.c.month == month).values(state="sealed"))
        return {"id": batch_id, "tenant_id": tenant_id, "month": month,
                "amount_cents": cents, "carry_out_usd": Decimal("0") if writeoff is not None else carry,
                "state": status, "writeoff_usd": writeoff,
                "writeoff_reason": reason}


async def submit_batch(store: PostgresStore, tenant_id: str, batch_id: str,
                       gateway: PaddleGateway, product_id: str) -> str:
    async with store.sessions.begin() as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == tenant_id).with_for_update())
        batch = (await session.execute(select(billing_batches).where(billing_batches.c.tenant_id == tenant_id,
                                                                      billing_batches.c.id == batch_id)
                                       .with_for_update())).mappings().one()
        account = (await session.execute(select(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id))).mappings().one()
        if batch["state"] != "sealed" or batch["amount_cents"] <= 0 or not account["paddle_subscription_id"]:
            raise ValueError("Batch is not collectible")
        subscription = account["paddle_subscription_id"]
        await session.execute(update(billing_batches).where(billing_batches.c.id == batch_id)
                              .values(state="submitting"))
        await audit_append(session, tenant_id, "CHARGE_SUBMITTED", object_id=batch_id)
    try:
        await gateway.charge(subscription, batch_id, batch["amount_cents"], product_id)
    except Exception as exc:
        _log.warning("Paddle charge quarantined: tenant_id=%s batch_id=%s error_type=%s",
                     tenant_id, batch_id, type(exc).__name__)
        async with store.sessions.begin() as session:
            await session.execute(update(billing_batches).where(billing_batches.c.id == batch_id,
                                                               billing_batches.c.state == "submitting")
                                  .values(state="quarantined"))
        return "quarantined"
    async with store.sessions.begin() as session:
        await session.execute(update(billing_batches).where(billing_batches.c.id == batch_id,
                                                           billing_batches.c.state == "submitting")
                              .values(state="submitted"))
    return "submitted"


async def reconcile_quarantine(store: PostgresStore, tenant_id: str, batch_id: str,
                               gateway: PaddleGateway) -> str:
    async with store.sessions() as session:
        batch = (await session.execute(select(billing_batches).where(billing_batches.c.tenant_id == tenant_id,
                                                                      billing_batches.c.id == batch_id))).mappings().one()
        account = (await session.execute(select(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id))).mappings().one()
    if batch["state"] != "quarantined" or not account["paddle_subscription_id"]:
        raise ValueError("Batch is not quarantined")
    found = await gateway.find_charge(account["paddle_subscription_id"], batch_id, batch["amount_cents"])
    if found is None:
        return "quarantined"
    async with store.sessions.begin() as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == tenant_id).with_for_update())
        await session.execute(update(billing_batches).where(billing_batches.c.tenant_id == tenant_id,
                                                           billing_batches.c.id == batch_id,
                                                           billing_batches.c.state == "quarantined")
                              .values(state="submitted", paddle_transaction_id=found))
    return "submitted"
