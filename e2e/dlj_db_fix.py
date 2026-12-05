"""Set one demo API key to Starter. Run explicitly with its UUID and DATABASE_URL."""
import argparse
import os
from uuid import UUID

from sqlalchemy import update

from db.models import ApiKey


async def set_starter(url: str, key_id: UUID) -> bool:
    from sqlalchemy.ext.asyncio import create_async_engine
    from db.connection import normalize_database_url

    normalized, args = normalize_database_url(url)
    engine = create_async_engine(normalized, connect_args=args, hide_parameters=True)
    try:
        async with engine.begin() as connection:
            changed = await connection.execute(
                update(ApiKey).where(ApiKey.id == key_id, ~ApiKey.tenant_name.contains("ops-test"))
                .values(tier="starter").returning(ApiKey.id)
            )
            return changed.scalar_one_or_none() is not None
    finally:
        await engine.dispose()


if __name__ == "__main__":
    import asyncio

    parser = argparse.ArgumentParser(description=__doc__, usage="python -m e2e.dlj_db_fix KEY_UUID")
    parser.add_argument("key_id", type=UUID)
    key_id = parser.parse_args().key_id
    url = os.environ.get("DATABASE_URL") or os.environ.get("DLJ_DATABASE_URL")
    if not url:
        parser.error("Set DATABASE_URL or DLJ_DATABASE_URL")
    if not asyncio.run(set_starter(url, key_id)):
        parser.error("No eligible key matched")
    print("Updated one key to Starter")
