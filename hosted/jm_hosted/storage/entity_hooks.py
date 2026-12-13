"""Final-observation derived hooks with provenance and retry deduplication."""
from __future__ import annotations

from datetime import datetime
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from jm_hosted.db.models import entity_hooks


async def create_final_hook(session: AsyncSession, *, tenant_id: str, space_id: str,
                            entity_id: str | None, epoch: int, hook_type: str,
                            receipt_id: str, observation_id: str | None,
                            source_watermark: datetime | None, payload: dict[str, Any],
                            applies_to_epoch: bool, final: bool = True) -> Any | None:
    """Insert one final hook; provisional observations never create rows."""
    if not final:
        return None
    values = {"id": str(uuid4()), "tenant_id": tenant_id, "space_id": space_id,
              "entity_id": entity_id, "epoch": epoch, "hook_type": hook_type,
              "source_receipt_id": receipt_id, "source_observation_id": observation_id,
              "source_watermark": source_watermark, "payload": payload,
              "applies_to_epoch": applies_to_epoch}
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        statement: Any = pg_insert(entity_hooks).values(**values).on_conflict_do_nothing(
            index_elements=["space_id", "source_receipt_id", "hook_type"])
    elif dialect == "sqlite":
        statement = sqlite_insert(entity_hooks).values(**values).on_conflict_do_nothing(
            index_elements=["space_id", "source_receipt_id", "hook_type"])
    else:
        statement = entity_hooks.insert().values(**values)
    try:
        result = await session.execute(statement)
    except IntegrityError:
        await session.rollback()
        return (await session.execute(select(entity_hooks).where(
            entity_hooks.c.space_id == space_id,
            entity_hooks.c.source_receipt_id == receipt_id,
            entity_hooks.c.hook_type == hook_type))).mappings().first()
    if cast(Any, result).rowcount == 0:
        return (await session.execute(select(entity_hooks).where(
            entity_hooks.c.space_id == space_id,
            entity_hooks.c.source_receipt_id == receipt_id,
            entity_hooks.c.hook_type == hook_type))).mappings().first()
    return values


def create_memory_hook(request: Any, *, tenant_id: str, space_id: UUID,
                       entity_id: UUID | None, epoch: int, hook_type: str,
                       receipt_id: UUID, observation_id: UUID | None,
                       source_watermark: datetime | None, payload: dict[str, Any],
                       applies_to_epoch: bool, final: bool = True) -> dict[str, Any] | None:
    if not final:
        return None
    hooks: dict[tuple[str, UUID, str], dict[str, Any]] = request.app.state.entity_hooks
    key = (str(space_id), receipt_id, hook_type)
    if key in hooks:
        return hooks[key]
    row = {"id": uuid4(), "tenant_id": tenant_id, "space_id": space_id,
           "entity_id": entity_id, "epoch": epoch, "hook_type": hook_type,
           "source_receipt_id": receipt_id, "source_observation_id": observation_id,
           "source_watermark": source_watermark, "payload": payload,
           "applies_to_epoch": applies_to_epoch}
    hooks[key] = row
    return row


__all__ = ["create_final_hook", "create_memory_hook"]
