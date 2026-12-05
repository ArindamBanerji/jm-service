"""Tenant monthly usage summary with all committed paid receipts."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from jm_hosted.auth import tenant_id
from jm_hosted.billing.metering import accrued
from jm_hosted.billing.tiers import tier
from jm_hosted.db.models import billing_accounts, monthly_usage
from jm_hosted.models import Usage

router = APIRouter()

@router.get("/usage", response_model=Usage)
async def usage(request: Request, tenant: str = Depends(tenant_id)) -> Usage:  # type: ignore[type-arg]
    month = datetime.now(timezone.utc).date().replace(day=1)
    store = request.app.state.store
    if store is None:
        count = request.app.state.usage_counts.get(tenant, 0)
        return Usage(month=month, plan="explorer", scored=count, verified=0,
                     quota=1000, accrued_usd="0.00000000")
    row = await store.usage(tenant, month)
    plan = row["plan"] if row is not None else "explorer"
    if row is None:
        async with store.sessions() as session:
            previous = (await session.execute(select(monthly_usage.c.plan).where(
                monthly_usage.c.tenant_id == tenant, monthly_usage.c.month < month)
                .order_by(monthly_usage.c.month.desc()).limit(1))).scalar_one_or_none()
            account = (await session.execute(select(billing_accounts.c.pending_plan,
                billing_accounts.c.effective_at).where(billing_accounts.c.tenant_id == tenant))).first()
        plan = previous or "explorer"
        if account is not None and account.effective_at is not None:
            effective = account.effective_at
            if effective.tzinfo is None:
                effective = effective.replace(tzinfo=timezone.utc)
            if effective <= datetime.now(timezone.utc) and account.pending_plan:
                plan = account.pending_plan
    amount = await accrued(store, tenant, month)
    return Usage(month=month, plan=plan, scored=row["scored"] if row else 0,
                 verified=row["verified"] if row else 0, quota=tier(plan).quota,
                 accrued_usd=f"{amount:.8f}")
