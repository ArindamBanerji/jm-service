"""Authoritative, revision-keyed entity snapshots for scoring and replay.

Slot 4 consumes this interface: callers may cache a snapshot only by
``(tenant, space, entity, revision, map_revision)``; erasure publishes an
invalidation after commit and authoritative reads must still consult its
fence.  This module deliberately has no cache and never reads mutable state
after the score issuance snapshot has been built.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import entities, entity_maps
from jm_hosted.entities.entity_models import canonical_state
from jm_hosted.safety.entity_keys import open_sealed, seal
from jm_hosted.scoring.entity_factors import compile_map, extract
from jm_hosted.scoring.scorer_wrapper import vector


@dataclass(frozen=True)
class EntitySnapshot:
    entity_id: UUID
    entity_revision: int
    map_revision: int | None
    factor_vector: tuple[float, ...]
    state: dict[str, Any]
    metadata: dict[str, Any]

    def as_payload(self) -> dict[str, Any]:
        return {"entity_id": str(self.entity_id), "entity_revision": self.entity_revision,
                "map_revision": self.map_revision, "factor_vector": list(self.factor_vector),
                "state": self.state, "metadata": self.metadata}


def _decode(value: Any, tenant: str, context: str) -> dict[str, Any]:
    if isinstance(value, dict) and value.get("alg"):
        return open_sealed(value, tenant, context)
    return dict(value or {})


def _map_extract(state: dict[str, Any], entity_type: str, category: str,
                 config: Any, definition: dict[str, Any] | None) -> list[float] | None:
    if definition is None:
        return None
    compiled = compile_map(definition, list(config.categories), list(config.factors))
    values, _ = extract(state, entity_type, category, list(config.factors), compiled)
    return vector(config, values).tolist()


def build_snapshot(*, tenant: str, space_id: UUID, entity_id: UUID, category: str,
                   config: Any, row: Any, provided_factors: dict[str, Any] | None,
                   map_definition: dict[str, Any] | None = None,
                   map_revision: int | None = None) -> EntitySnapshot:
    owner = row.get("tenant_id")
    if owner is not None and str(owner) != tenant:
        raise HTTPException(404, "Entity not found")
    row_space = row.get("space_id")
    if row_space is not None and str(row_space) != str(space_id):
        raise HTTPException(404, "Entity not found")
    state = canonical_state(_decode(row.get("state"), tenant, "entity.state"))
    metadata = _decode(row.get("metadata"), tenant, "entity.metadata")
    mapped = _map_extract(state, str(row["entity_type"]), category, config, map_definition)
    if mapped is None:
        if provided_factors is None:
            raise HTTPException(422, "Entity factor map is not configured")
        try:
            mapped = vector(config, provided_factors).tolist()
        except (TypeError, ValueError):
            raise HTTPException(422, "Invalid factor values") from None
    return EntitySnapshot(entity_id=entity_id, entity_revision=int(row.get("revision") or 1),
                          map_revision=map_revision, factor_vector=tuple(float(v) for v in mapped),
                          state=state, metadata=metadata)


def seal_snapshot(snapshot: EntitySnapshot, tenant: str) -> dict[str, str]:
    return seal(snapshot.as_payload(), tenant, "decision.entity_snapshot")


def open_snapshot(value: Any, tenant: str) -> dict[str, Any] | None:
    if value is None:
        return None
    return open_sealed(value, tenant, "decision.entity_snapshot") if isinstance(value, dict) and value.get("alg") else dict(value)


async def load_db_snapshot(session: AsyncSession, *, tenant: str, space_id: UUID,
                           entity_id: UUID, category: str, config: Any,
                           provided_factors: dict[str, Any] | None) -> EntitySnapshot:
    row = (await session.execute(select(entities).where(
        entities.c.id == str(entity_id), entities.c.tenant_id == tenant))).mappings().first()
    if row is None:
        raise HTTPException(404, "Entity not found")
    map_row = (await session.execute(select(entity_maps).where(
        entity_maps.c.space_id == str(space_id)).order_by(entity_maps.c.revision.desc()).limit(1))).mappings().first()
    return build_snapshot(tenant=tenant, space_id=space_id, entity_id=entity_id, category=category,
                          config=config, row=row, provided_factors=provided_factors,
                          map_definition=dict(map_row["definition"]) if map_row else None,
                          map_revision=int(map_row["revision"]) if map_row else None)
