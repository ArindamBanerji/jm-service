"""Subscription, usage and invoices for the authenticated workspace owner."""
from __future__ import annotations

import calendar
from datetime import datetime, timezone
import os
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from paddle_billing.Exceptions.ApiError import ApiError as PaddleApiError
from sqlalchemy import func, select

from jm_hosted._typing import Request
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.billing.tiers import tier
from jm_hosted.db.models import billing_accounts, checkout_intents, decisions, retired_subscriptions, tenants
from jm_hosted.routers import admin
from jm_hosted.routers.usage import usage
from jm_hosted.timing import parse_timestamp

router = APIRouter(prefix="/account")


@router.get("/billing")
async def billing(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner"})
    counts = await usage(request, tenant)
    charge = tier(counts.plan, tenant).price_cents
    report: dict[str, Any] = {
        "current_plan": counts.plan, "monthly_price": charge / 100 if charge is not None else None,
        "currency": "USD", "billing_period_start": counts.billing_period_start,
        "billing_period_end": counts.billing_period_end, "next_billing_date": None,
        "effective_until": None, "can_cancel": False,
        "usage_this_period": {"decisions": counts.scored, "spaces": counts.spaces_used, "entities": counts.entities_used},
        "limits": {"decisions": counts.decisions_limit, "spaces": counts.spaces_limit, "entities": counts.entities_limit},
        "invoices": [], "message": "Billing history unavailable",
    }
    store = request.app.state.store
    if store is None:
        return report
    async with store.sessions() as session:
        account = (await session.execute(select(billing_accounts, tenants.c.paddle_customer_id)
            .join(tenants, tenants.c.id == billing_accounts.c.tenant_id)
            .where(tenants.c.id == tenant))).mappings().one()
        subscription = account["paddle_subscription_id"]
        customer = account["paddle_customer_id"]
        subscriptions = set(await session.scalars(select(retired_subscriptions.c.subscription_id)
                             .where(retired_subscriptions.c.tenant_id == tenant)))
        transactions = set(await session.scalars(select(checkout_intents.c.transaction_id)
                           .where(checkout_intents.c.tenant_id == tenant)))
    if subscription:
        subscriptions.add(subscription)
        report["can_cancel"] = counts.plan != "free"
        # An unknown provider billing period must not be presented as a calendar month.
        report.update(billing_period_start=None, billing_period_end=None)
    if account["pending_plan"] == "free" or account["account_status"] == "canceled":
        stamp = account["paddle_cancel_at"]
        if stamp is not None:
            report["effective_until"] = parse_timestamp(stamp.isoformat(), assume_utc=True)
    if not os.getenv("PADDLE_API_KEY") and getattr(request.app.state, "paddle_gateway", None) is None:
        return report
    now = datetime.now(timezone.utc)
    since = now.replace(year=now.year - 1, day=min(now.day, calendar.monthrange(now.year - 1, now.month)[1]))
    try:
        gateway = admin._gateway(request)
    except HTTPException:
        return report
    if subscription:
        try:
            start, end, renewal, monthly_usd = await gateway.subscription_summary(subscription)
            report.update(billing_period_start=start, billing_period_end=end,
                          next_billing_date=None if report["effective_until"] else renewal)
            if monthly_usd is not None and counts.plan != "free":
                report["monthly_price"] = monthly_usd
            async with store.sessions() as session:
                report["usage_this_period"]["decisions"] = await session.scalar(select(func.count()).select_from(
                    decisions).where(decisions.c.tenant_id == tenant, decisions.c.scored_at >= start,
                                     decisions.c.scored_at < end))
        except (PaddleApiError, OSError, ValueError, HTTPException):
            pass
    try:
        if customer and (subscriptions or transactions):
            report["invoices"] = await gateway.invoices(customer, subscriptions, transactions, since)
        report["message"] = None
    except (PaddleApiError, OSError, ValueError, HTTPException):
        # Keep local account and quota data usable during a provider outage.
        pass
    return report


@router.post("/cancel")
async def cancel(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner"})
    store = request.app.state.store
    if store is None:
        raise HTTPException(409, "No Paddle subscription")
    async with store.sessions() as session:
        account = (await session.execute(select(billing_accounts).where(
            billing_accounts.c.tenant_id == tenant))).mappings().one()
    if (account["pending_plan"] == "free" or account["account_status"] == "canceled") and account["paddle_cancel_at"] is not None:
        return {"effective_until": parse_timestamp(account["paddle_cancel_at"].isoformat(), assume_utc=True)}
    if not account["paddle_subscription_id"]:
        raise HTTPException(409, "No Paddle subscription")
    result = await admin._change_plan(UUID(tenant), admin.PlanChange(plan="free"), request,
                                      expected_subscription=account["paddle_subscription_id"])
    if result["effective_at"] == "after_signed_cancellation":
        raise HTTPException(502, "Awaiting Paddle cancellation date")
    return {"effective_until": parse_timestamp(result["effective_at"], assume_utc=True)}
