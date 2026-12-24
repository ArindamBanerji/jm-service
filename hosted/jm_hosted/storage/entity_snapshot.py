"""Authoritative, revision-keyed entity snapshots for scoring and replay.

Slot 4 consumes this interface: callers may cache a snapshot only by
``(tenant, space, entity, revision, map_revision)``; erasure publishes an
invalidation after commit and authoritative reads must still consult its
fence.  This module deliberately has no cache and never reads mutable state
after the score issuance snapshot has been built.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import entities, entity_maps
from jm_hosted.entities.relationships import db_edges, endpoints
from jm_hosted.storage.entity_erasure import barrier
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
    dependencies: tuple[tuple[str, str, int], ...] = ()
    linked: bool = False
    raw_factor_vector: tuple[float, ...] | None = None

    def as_payload(self) -> dict[str, Any]:
        return {"entity_id": str(self.entity_id), "entity_revision": self.entity_revision,
                "map_revision": self.map_revision, "factor_vector": list(self.factor_vector),
                "state": self.state, "metadata": self.metadata, "dependencies": self.dependencies,
                "raw_factor_vector": list(self.raw_factor_vector) if self.raw_factor_vector is not None else None}


def _decode(value: Any, tenant: str, context: str) -> dict[str, Any]:
    if isinstance(value, dict) and value.get("alg"):
        return open_sealed(value, tenant, context)
    return dict(value or {})


def _map_extract(state: dict[str, Any], entity_type: str, category: str,
                 config: Any, definition: dict[str, Any] | None, linked: dict[str, list[dict[str, Any]]]) -> list[float] | None:
    if definition is None:
        return None
    compiled = compile_map(definition, list(config.categories), list(config.factors))
    aggregates = {name: spec["aggregate"] for name, spec in linked_specs(definition, entity_type, category).items()}
    values, _ = extract(state, entity_type, category, list(config.factors), compiled, linked, aggregates)
    return cast(list[float], vector(config, values).tolist())


def linked_specs(definition: Any, entity_type: str, category: str) -> dict[str, Any]:
    for mapping in (definition or {}).get("mappings", []):
        if mapping["entity_type"] == entity_type and mapping["category"] == category:
            return {name: spec for name in mapping["factors"].values()
                    if (spec := definition["fields"][name][0].get("linked_entity"))}
    return {}


def build_snapshot(*, tenant: str, space_id: UUID, entity_id: UUID, category: str,
                   config: Any, row: Any, provided_factors: dict[str, Any] | None,
                   peers: dict[str, list[tuple[Any, Any]]] | None = None,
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
    linked: dict[str, list[dict[str, Any]]] = {}
    deps = set()
    for name, spec in linked_specs(map_definition, row["entity_type"], category).items():
        candidates = (peers or {})[name]
        cap = 1 if spec["aggregate"] == "unique" else spec["limit"]
        if len(candidates) > cap:
            raise HTTPException(422, "Linked field exceeds declared bound")
        linked[name] = []
        for edge, peer in candidates:
            if peer is None or str(peer["space_id"]) != str(space_id) or str(peer["tenant_id"]) != tenant:
                raise HTTPException(409, "Linked entity unavailable")
            deps.add((str(edge["id"]), str(peer["id"]), int(peer["revision"])))
            linked[name].append(_decode(peer["state"], tenant, "entity.state"))
    mapped = _map_extract(state, str(row["entity_type"]), category, config, map_definition, linked)
    if mapped is None:
        if provided_factors is None:
            raise HTTPException(422, "Entity factor map is not configured")
        try:
            mapped = vector(config, provided_factors).tolist()
        except (TypeError, ValueError):
            raise HTTPException(422, "Invalid factor values") from None
    return EntitySnapshot(entity_id=entity_id, entity_revision=int(row.get("revision") or 1),
                          map_revision=map_revision, factor_vector=tuple(float(v) for v in mapped),
                          state=state, metadata=metadata, dependencies=tuple(sorted(deps)), linked=bool(linked))


def seal_receipt_factors(factors: list[float], tenant: str, receipt: str) -> list[dict[str, str]]:
    return [seal({"receipt": receipt, "factors": factors}, tenant, "decision.factors")]


def receipt_factors(value: Any, tenant: str, receipt: str) -> list[float] | None:
    """Read both legacy numeric arrays and authenticated entity-receipt envelopes."""
    if value is None:
        return None
    if isinstance(value, list) and len(value) == 1 and isinstance(value[0], dict):
        if not value[0].get("alg") or not value[0].get("ct"):
            raise ValueError("Invalid receipt envelope")
        payload = open_sealed(value[0], tenant, "decision.factors")
        if payload.get("receipt") != receipt or not isinstance(payload.get("factors"), list):
            raise ValueError("Invalid receipt factor binding")
        value = payload["factors"]
    return [float(item) for item in value]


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
        entities.c.id == str(entity_id), entities.c.tenant_id == tenant).with_for_update(read=True))).mappings().first()
    if row is None:
        raise HTTPException(404, "Entity not found")
    map_row = (await session.execute(select(entity_maps).where(
        entity_maps.c.space_id == str(space_id)).order_by(entity_maps.c.revision.desc()).limit(1))).mappings().first()
    definition = dict(map_row["definition"]) if map_row else None
    peers = {}
    specs = linked_specs(definition, row["entity_type"], category)
    if specs and await barrier(session, str(space_id)):
        raise HTTPException(409, "Erasure in progress")
    for name, spec in specs.items():
        edges = await db_edges(session, tenant, str(entity_id), spec["relationship"], spec["direction"], spec["limit"] + 1)
        _, end = endpoints(spec["direction"])
        targets = (await session.execute(select(entities).where(entities.c.id.in_([e[end] for e in edges]),
            entities.c.tenant_id == tenant, entities.c.space_id == str(space_id)).order_by(entities.c.id).with_for_update(read=True))).mappings()
        indexed = {str(r["id"]): r for r in targets}
        peers[name] = [(e, indexed.get(str(e[end]))) for e in edges]
    return build_snapshot(tenant=tenant, space_id=space_id, entity_id=entity_id, category=category, peers=peers,
                          config=config, row=row, provided_factors=provided_factors,
                          map_definition=dict(map_row["definition"]) if map_row else None,
                          map_revision=int(map_row["revision"]) if map_row else None)
