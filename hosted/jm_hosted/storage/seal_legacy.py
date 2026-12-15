"""Seal historical entity vectors and feedback contexts before restoring traffic."""
from __future__ import annotations

import asyncio
import os

from sqlalchemy import select, update

from jm_hosted.config import Settings
from jm_hosted.db.models import decisions
from jm_hosted.routers.feedback import feedback_events
from jm_hosted.safety.entity_keys import open_sealed, seal
from jm_hosted.storage.entity_snapshot import receipt_factors, seal_receipt_factors
from jm_hosted.storage.postgres import PostgresStore


async def seal_legacy(store: PostgresStore) -> tuple[int, int]:
    if not os.environ.get("ZDR_MASTER_KEY", "").strip():
        raise ValueError("Configure ZDR_MASTER_KEY before sealing stored records")
    counts = [0, 0]
    for index, (table, key, data) in enumerate((
        (decisions, decisions.c.receipt_id, decisions.c.factors),
        (feedback_events, feedback_events.c.id, feedback_events.c.context),
    )):
        after = None
        while True:
            async with store.sessions.begin() as session:
                query = select(key, table.c.tenant_id, data).order_by(key).limit(128).with_for_update()
                if index == 0:
                    query = query.where(decisions.c.entity_id.is_not(None), decisions.c.tenant_zdr.is_(False))
                if after is not None:
                    query = query.where(key > after)
                rows = (await session.execute(query)).all()
                for row_id, tenant, value in rows:
                    replacement: list[dict[str, str]] | dict[str, str]
                    context = f"feedback.context:{row_id}"
                    if index == 0:
                        vector = receipt_factors(value, tenant, str(row_id))
                        if vector is None:
                            raise ValueError("Entity receipt lacks factors")
                        if value and isinstance(value[0], dict):
                            continue
                        replacement = seal_receipt_factors(vector, tenant, str(row_id))
                    else:
                        if isinstance(value, dict) and "alg" in value:
                            open_sealed(value, tenant, context)
                            continue
                        replacement = seal(value, tenant, context)
                    await session.execute(update(table).where(key == row_id, table.c.tenant_id == tenant)
                                          .values({data: replacement}))
                    counts[index] += 1
                if len(rows) < 128:
                    break
                after = rows[-1][0]
    return counts[0], counts[1]


async def main() -> None:
    settings = Settings()
    store = PostgresStore(settings.database_url, settings=settings)
    try:
        factors, contexts = await seal_legacy(store)
        print(f"Sealed {factors} entity receipt vectors and {contexts} feedback contexts")
    finally:
        await store.engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
