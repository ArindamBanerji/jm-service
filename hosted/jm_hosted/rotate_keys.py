"""Re-sign existing scorer checkpoints and rewrap webhook secrets during rotation."""
from __future__ import annotations

import argparse
import asyncio
import hmac
from typing import Any
from sqlalchemy import select, update

from jm_hosted.config import Settings
from jm_hosted.db.models import spaces, webhook_configs
from jm_hosted.scoring.checkpoint import mac
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.safety.hook_keys import configured_keys, rewrap


async def rotate(store: PostgresStore, settings: Settings, *, hooks: bool) -> int:
    keys = configured_keys() if hooks else []
    table = webhook_configs if hooks else spaces
    fields = ([table.c.id, spaces.c.tenant_id, table.c.secret_ciphertext] if hooks else
              [table.c.id, table.c.tenant_id, table.c.scorer_runtime, table.c.checkpoint_mac])
    after = None
    changed = 0
    while True:
        async with store.space_write() as session:
            query = select(*fields).select_from(table).order_by(table.c.id).limit(64).with_for_update(of=table)
            if hooks:
                query = query.join(spaces, spaces.c.id == table.c.space_id)
            if after is not None:
                query = query.where(table.c.id > after)
            rows = (await session.execute(query)).mappings().all()
            if not rows:
                return changed
            for row in rows:
                if hooks:
                    ciphertext = rewrap(keys, str(row["tenant_id"]), bytes(row["secret_ciphertext"]))
                    if ciphertext == row["secret_ciphertext"]:
                        continue
                    values: dict[str, Any] = {"secret_ciphertext": ciphertext}
                else:
                    state = row["scorer_runtime"]
                    if state is None:
                        if row["checkpoint_mac"] is not None:
                            raise ValueError("Missing checkpoint")
                        continue
                    version = state.get("key_version", 1)
                    digest = mac(state, row["tenant_id"], row["id"], settings.master_secret(version))
                    if not hmac.compare_digest(digest, row["checkpoint_mac"]):
                        raise ValueError("Checkpoint integrity failure")
                    if version == settings.zdr_key_version:
                        continue
                    state = {**state, "key_version": settings.zdr_key_version}
                    values = {"scorer_runtime": state, "checkpoint_mac": mac(
                        state, row["tenant_id"], row["id"], settings.master_secret(settings.zdr_key_version))}
                await session.execute(update(table).where(table.c.id == row["id"]).values(**values))
                changed += 1
            after = rows[-1]["id"]


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=["checkpoints", "hooks"])
    args = parser.parse_args()
    settings = Settings()
    settings.validate_startup()
    store = PostgresStore(settings.database_url, settings=settings)
    try:
        print(await rotate(store, settings, hooks=args.kind == "hooks"))
    finally:
        await store.close()


if __name__ == "__main__":
    asyncio.run(main())
