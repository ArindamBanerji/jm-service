"""Entity-to-space factor bindings, shared by the config API and verified handoffs."""
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted._typing import Request
from jm_hosted.db.models import entity_config
from jm_hosted.entities.contracts import EntityConfigResponse


async def save_binding(request: Request, session: AsyncSession | None, entity_id: UUID, space_id: UUID,
                       mapping: dict[str, str], version: int, now: datetime, *, merge: bool = False) -> EntityConfigResponse:
    """The caller owns the entity row lock (or the fixture write lock)."""
    if session is None:
        old = request.app.state.entity_configs.get((entity_id, space_id))
    else:
        old = (await session.execute(select(entity_config).where(entity_config.c.entity_id == str(entity_id),
            entity_config.c.space_id == str(space_id)).with_for_update())).mappings().first()
    fields = {**old["factor_map"], **mapping} if old and merge else dict(mapping)
    result = EntityConfigResponse(id=old["id"] if old else uuid4(), entity_id=entity_id, space_id=space_id,
        factor_map=fields, extractor_version=version, created_at=old["created_at"] if old else now, updated_at=now)
    if session is None:
        request.app.state.entity_configs[entity_id, space_id] = result.model_dump()
    elif old:
        await session.execute(update(entity_config).where(entity_config.c.id == old["id"])
            .values(factor_map=fields, extractor_version=version, updated_at=now))
    else:
        await session.execute(insert(entity_config).values(id=str(result.id), entity_id=str(entity_id), space_id=str(space_id),
            factor_map=fields, extractor_version=version, created_at=now, updated_at=now))
    return result
