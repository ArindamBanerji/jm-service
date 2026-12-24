import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from jm_hosted.billing.tiers import tier
from jm_hosted.db.models import monthly_usage
from tests.test_concurrency import pg_schema, flow_keys, _setup, _score, _verification, _verify


@pytest.mark.asyncio
@pytest.mark.parametrize("plan,quota", [("free", 10_000), ("starter", 50_000), ("pro", 200_000),
                                        ("business", 500_000), ("enterprise", None)])
@pytest.mark.parametrize("overlap", [False, True])
async def test_first_monthly_verification(pg_schema, flow_keys, plan, quota, overlap):
    store = pg_schema.store()
    try:
        tenant, (space,) = await _setup(store)
        receipt = await _score(store, tenant, space)
        payload, request = await _verification(store, tenant, space, receipt.receipt_id)
        month = datetime.now(timezone.utc).date().replace(day=1)
        prior = (month - timedelta(days=1)).replace(day=1)
        async with store.sessions.begin() as session:
            await session.execute(monthly_usage.update().where(monthly_usage.c.tenant_id == tenant)
                                  .values(month=prior, plan=plan))
        if overlap:
            await asyncio.gather(_verify(store, tenant, space, payload, request), _score(store, tenant, space))
        else:
            await _verify(store, tenant, space, payload, request)
            before = await store.usage(tenant, month)
            assert (before["plan"], before["scored"], before["verified"]) == (plan, 0, 1)
            await _score(store, tenant, space)
        row = await store.usage(tenant, month)
        assert (row["plan"], tier(row["plan"]).decision_limit, row["scored"], row["verified"]) == (plan, quota, 1, 1)
        assert (await store.usage(tenant, prior))["scored"] == 1
    finally:
        await store.close()
