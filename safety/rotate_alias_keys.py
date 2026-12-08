"""Rewrap alias salts in bounded transactions before retiring an old master.

Deploy readers supporting wrapped salts on every replica. Configure the active
DLJ_ANNOTATOR_SALT_KEY and DLJ_ANNOTATOR_PREVIOUS_KEYS (a JSON array of former
alias or webhook masters). Run python -m safety.rotate_alias_keys. After a
successful run, remove previous masters from live service configuration. Keep
the restore keys for backups containing old references until those backups expire.
"""
import asyncio
import os

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.connection import AsyncSessionLocal
from db.models import AnnotatorAliasRegistry
from safety.preprocessor import rewrap_registry


async def rotate(sessions: async_sessionmaker[AsyncSession]) -> int:
    master = os.environ["DLJ_ANNOTATOR_SALT_KEY"]
    if not master:
        raise ValueError("Configure the active alias key")
    cursor = ""
    count = 0
    while True:
        async with sessions.begin() as session:
            registries = list(await session.scalars(select(AnnotatorAliasRegistry)
                .where(AnnotatorAliasRegistry.tenant_id > cursor)
                .order_by(AnnotatorAliasRegistry.tenant_id).limit(100).with_for_update()))
            if not registries:
                return count
            for registry in registries:
                rewrap_registry(registry, master)
            count += len(registries)
            cursor = registries[-1].tenant_id


if __name__ == "__main__":
    print(f"Rewrapped {asyncio.run(rotate(AsyncSessionLocal))} tenant registries")
