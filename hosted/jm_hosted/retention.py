"""UTC decision retention for durable hosted accounts."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.billing.metering import current_plan
from jm_hosted.db.models import billing_accounts, decisions, deliveries, meter_outbox, observations, tenants
from jm_hosted.storage.postgres import PostgresStore

DAYS: dict[str, int | None] = {"free": 30, "starter": 365, "pro": 1095, "business": 1095, "enterprise": None}
log = logging.getLogger(__name__)


async def retention_status(session: AsyncSession, tenant: str, now: datetime) -> dict[str, Any]:
    plan = await current_plan(session, tenant, now)
    days = DAYS[plan]
    count = func.count(decisions.c.receipt_id)
    risk = count.filter(decisions.c.scored_at < now - timedelta(days=days)) if days is not None else literal(0)
    row = (await session.execute(select(func.min(decisions.c.scored_at), risk)
                                 .where(decisions.c.tenant_id == tenant))).one()
    return {"tier": plan, "retention_days": days, "oldest_decision_date": row[0].date() if row[0] else None,
            "decisions_at_risk": row[1] or 0}


async def purge_tenant_decisions(store: PostgresStore, tenant: str, now: datetime) -> None:
    async with store.space_write(tenant, exclusive=True) as session:
        await session.execute(select(billing_accounts.c.tenant_id).filter_by(tenant_id=tenant).with_for_update())
        days = DAYS[await current_plan(session, tenant, now)]
        purged = 0
        if days is not None:
            expired = (decisions.c.tenant_id == tenant, decisions.c.scored_at < now - timedelta(days=days))
            ids = select(decisions.c.receipt_id).where(*expired)
            outcomes = observations.c.receipt_id.in_(ids)
            await session.execute(delete(deliveries).where(deliveries.c.observation_id.in_(
                select(observations.c.id).where(outcomes))))
            await session.execute(delete(observations).where(outcomes))
            await session.execute(delete(meter_outbox).where(meter_outbox.c.tenant_id == tenant,
                                                              meter_outbox.c.receipt_id.in_(ids)))
            result = await session.execute(delete(decisions).where(*expired))
            purged = cast(CursorResult[Any], result).rowcount
        oldest = await session.scalar(select(func.min(decisions.c.scored_at)).where(decisions.c.tenant_id == tenant))
    log.info("tenant_id=%s decisions_purged=%s oldest_remaining=%s", tenant, purged, oldest)


async def purge_expired_decisions(store: PostgresStore) -> None:
    async with store.sessions() as session:
        ids = (await session.scalars(select(tenants.c.id).order_by(tenants.c.id))).all()
    for index, tenant in enumerate(ids):
        if index:
            await asyncio.sleep(1)
        try:
            await purge_tenant_decisions(store, str(tenant), datetime.now(timezone.utc))
        except Exception:
            log.exception("Retention failed for tenant_id=%s", tenant)


def next_run(now: datetime) -> datetime:
    target = now.astimezone(timezone.utc).replace(hour=3, minute=0, second=0, microsecond=0)
    return target if target > now else target + timedelta(days=1)


async def schedule(store: PostgresStore) -> None:
    while True:
        now = datetime.now(timezone.utc)
        await asyncio.sleep((next_run(now) - now).total_seconds())
        try:
            await purge_expired_decisions(store)
        except Exception:
            log.exception("Decision retention sweep failed")
