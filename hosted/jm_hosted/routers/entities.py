"""Tenant-scoped entity, timeline, link and factor-map endpoints."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError

from jm_hosted.auth import require_role, tenant_id
from jm_hosted.db.models import entities, entity_config, entity_links, entity_timeline, spaces
from jm_hosted.entities.contracts import (
    EntityConfigCreate, EntityConfigResponse, EntityCreate, EntityLinkCreate,
    EntityLinkResponse, EntityListResponse, EntityResponse, EntityUpdate,
    TimelineEvent, TimelineResponse,
)

router = APIRouter()
PAGE_MAX = 100
ENTITY_TYPES = {"person", "project", "initiative", "system", "customer"}


def _page_limit(limit: int) -> int:
    if limit < 1 or limit > PAGE_MAX:
        raise HTTPException(422, "Invalid page limit")
    return limit


def _stamp(value: datetime | None = None) -> datetime:
    return value or datetime.now(timezone.utc)


def _entity_response(row: Any) -> EntityResponse:
    return EntityResponse(id=UUID(str(row["id"])), entity_type=row["entity_type"],
                          display_name=row["display_name"], external_key=row["external_key"],
                          metadata=dict(row["metadata"] or {}), created_at=_stamp(row["created_at"]),
                          updated_at=_stamp(row["updated_at"]))


def _link_response(row: Any) -> EntityLinkResponse:
    return EntityLinkResponse(id=UUID(str(row["id"])), source_entity_id=UUID(str(row["source_entity_id"])),
                              target_entity_id=UUID(str(row["target_entity_id"])), link_type=row["link_type"],
                              confidence=row["confidence"], metadata=dict(row["metadata"] or {}),
                              created_at=_stamp(row["created_at"]))


def _timeline_response(row: Any) -> TimelineEvent:
    return TimelineEvent(id=UUID(str(row["id"])), event_type=row["event_type"],
                         event_data=dict(row["event_data"] or {}), source=row["source"],
                         created_at=_stamp(row["created_at"]))


def _memory_entity(request: Request, tenant: str, entity_id: UUID) -> dict[str, Any] | None:
    return cast(dict[str, Any] | None, request.app.state.entities.get((tenant, entity_id)))


def _memory_timeline(request: Request, tenant: str, entity_id: UUID) -> list[dict[str, Any]]:
    return request.app.state.entity_timeline.setdefault((tenant, entity_id), [])


def _append_memory_event(request: Request, tenant: str, entity_id: UUID,
                         event_type: str, event_data: dict[str, Any], source: str) -> None:
    _memory_timeline(request, tenant, entity_id).append({
        "id": uuid4(), "event_type": event_type, "event_data": event_data,
        "source": source, "created_at": datetime.now(timezone.utc),
    })


async def _db_entity(session: Any, tenant: str, entity_id: UUID, *, lock: bool = False) -> Any:
    query = select(entities).where(entities.c.tenant_id == tenant, entities.c.id == str(entity_id))
    if lock:
        query = query.with_for_update()
    return (await session.execute(query)).mappings().first()


async def _db_space(session: Any, tenant: str, space_id: UUID) -> Any:
    return (await session.execute(select(spaces).where(
        spaces.c.tenant_id == tenant, spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None)
    ))).mappings().first()


def _validate_factor_map(factor_map: dict[str, str], space: Any) -> None:
    if not factor_map:
        raise HTTPException(422, "factor_map cannot be empty")
    factors = set(space["config"].get("factors", []))
    if any(value not in factors for value in factor_map.values()):
        raise HTTPException(422, "factor_map references an undeclared space factor")


@router.post("/entities", response_model=EntityResponse, status_code=201)
async def create_entity(payload: EntityCreate, request: Request,
                        tenant: str = Depends(tenant_id)) -> EntityResponse:
    require_role(request, {"owner"})
    entity_id = uuid4()
    now = datetime.now(timezone.utc)
    if request.app.state.store is None:
        with request.app.state.write_lock:
            if payload.external_key is not None and any(
                    row["entity_type"] == payload.entity_type and row["external_key"] == payload.external_key
                    for (owner, _), row in request.app.state.entities.items() if owner == tenant):
                raise HTTPException(409, "Entity external key already exists")
            row = {"id": entity_id, "tenant_id": tenant, "entity_type": payload.entity_type,
                   "display_name": payload.display_name, "external_key": payload.external_key,
                   "metadata": dict(payload.metadata), "created_at": now, "updated_at": now}
            request.app.state.entities[tenant, entity_id] = row
            _append_memory_event(request, tenant, entity_id, "created", {}, "api")
            return _entity_response(row)
    async with request.app.state.store.space_write(tenant) as session:
        values = {"id": str(entity_id), "tenant_id": tenant, "entity_type": payload.entity_type,
                  "display_name": payload.display_name, "external_key": payload.external_key,
                  "metadata": payload.metadata, "created_at": now, "updated_at": now}
        try:
            await session.execute(insert(entities).values(**values))
        except IntegrityError:
            raise HTTPException(409, "Entity external key already exists") from None
        await session.execute(insert(entity_timeline).values(
            id=str(uuid4()), entity_id=str(entity_id), event_type="created",
            event_data={}, source="api", created_at=now))
        row = (await session.execute(select(entities).where(entities.c.id == str(entity_id)))).mappings().one()
        return _entity_response(row)


@router.get("/entities", response_model=EntityListResponse)
async def list_entities(request: Request, tenant: str = Depends(tenant_id),
                        entity_type: str | None = Query(default=None),
                        limit: int = Query(default=50), cursor: UUID | None = Query(default=None)) -> EntityListResponse:
    require_role(request, {"owner"})
    size = _page_limit(limit)
    if entity_type is not None and entity_type not in ENTITY_TYPES:
        raise HTTPException(422, "Invalid entity type")
    if request.app.state.store is None:
        rows = [row for (owner, entity_id), row in request.app.state.entities.items()
                if owner == tenant and (entity_type is None or row["entity_type"] == entity_type)
                and (cursor is None or entity_id > cursor)]
        rows.sort(key=lambda row: row["id"])
    else:
        query = select(entities).where(entities.c.tenant_id == tenant)
        if entity_type is not None:
            query = query.where(entities.c.entity_type == entity_type)
        if cursor is not None:
            query = query.where(entities.c.id > str(cursor))
        async with request.app.state.store.sessions() as session:
            rows = list((await session.execute(query.order_by(entities.c.id).limit(size + 1))).mappings())
    page = rows[:size]
    return EntityListResponse(items=[_entity_response(row) for row in page],
                              next_cursor=str(page[-1]["id"]) if len(rows) > size else None)


@router.get("/entities/{entity_id}", response_model=EntityResponse)
async def get_entity(entity_id: UUID, request: Request,
                      tenant: str = Depends(tenant_id)) -> EntityResponse:
    require_role(request, {"owner"})
    if request.app.state.store is None:
        row = _memory_entity(request, tenant, entity_id)
    else:
        async with request.app.state.store.sessions() as session:
            row = await _db_entity(session, tenant, entity_id)
    if row is None:
        raise HTTPException(404, "Entity not found")
    return _entity_response(row)


@router.patch("/entities/{entity_id}", response_model=EntityResponse)
async def update_entity(entity_id: UUID, payload: EntityUpdate, request: Request,
                        tenant: str = Depends(tenant_id)) -> EntityResponse:
    require_role(request, {"owner"})
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return await get_entity(entity_id, request, tenant)
    if changes.get("metadata") is None:
        changes["metadata"] = {}
    now = datetime.now(timezone.utc)
    if request.app.state.store is None:
        with request.app.state.write_lock:
            row = _memory_entity(request, tenant, entity_id)
            if row is None:
                raise HTTPException(404, "Entity not found")
            row.update(changes)
            row["updated_at"] = now
            _append_memory_event(request, tenant, entity_id, "updated", {"fields": list(changes)}, "api")
            return _entity_response(row)
    async with request.app.state.store.space_write(tenant) as session:
        row = await _db_entity(session, tenant, entity_id, lock=True)
        if row is None:
            raise HTTPException(404, "Entity not found")
        await session.execute(update(entities).where(entities.c.id == str(entity_id)).values(**changes, updated_at=now))
        await session.execute(insert(entity_timeline).values(
            id=str(uuid4()), entity_id=str(entity_id), event_type="updated",
            event_data={"fields": list(changes)}, source="api", created_at=now))
        updated = (await session.execute(select(entities).where(entities.c.id == str(entity_id)))).mappings().one()
        return _entity_response(updated)


@router.delete("/entities/{entity_id}", status_code=204)
async def delete_entity(entity_id: UUID, request: Request,
                        tenant: str = Depends(tenant_id)) -> Response:
    require_role(request, {"owner"})
    if request.app.state.store is None:
        with request.app.state.write_lock:
            if _memory_entity(request, tenant, entity_id) is None:
                raise HTTPException(404, "Entity not found")
            request.app.state.entities.pop((tenant, entity_id), None)
            request.app.state.entity_timeline.pop((tenant, entity_id), None)
            for link_id, link in list(request.app.state.entity_links.items()):
                if link["source_entity_id"] == entity_id or link["target_entity_id"] == entity_id:
                    request.app.state.entity_links.pop(link_id, None)
            for key in list(request.app.state.entity_configs):
                if key[0] == entity_id:
                    request.app.state.entity_configs.pop(key, None)
            return Response(status_code=204)
    async with request.app.state.store.space_write(tenant) as session:
        row = await _db_entity(session, tenant, entity_id, lock=True)
        if row is None:
            raise HTTPException(404, "Entity not found")
        await session.execute(delete(entity_config).where(entity_config.c.entity_id == str(entity_id)))
        await session.execute(delete(entity_links).where(
            (entity_links.c.source_entity_id == str(entity_id)) |
            (entity_links.c.target_entity_id == str(entity_id))))
        await session.execute(delete(entity_timeline).where(entity_timeline.c.entity_id == str(entity_id)))
        await session.execute(delete(entities).where(entities.c.id == str(entity_id)))
    return Response(status_code=204)


@router.get("/entities/{entity_id}/timeline", response_model=TimelineResponse)
async def list_timeline(entity_id: UUID, request: Request, tenant: str = Depends(tenant_id),
                        limit: int = Query(default=50), cursor: UUID | None = Query(default=None)) -> TimelineResponse:
    require_role(request, {"owner"})
    size = _page_limit(limit)
    if request.app.state.store is None:
        if _memory_entity(request, tenant, entity_id) is None:
            raise HTTPException(404, "Entity not found")
        rows = list(reversed(_memory_timeline(request, tenant, entity_id)))
        if cursor is not None:
            rows = [row for row in rows if row["id"] < cursor]
    else:
        async with request.app.state.store.sessions() as session:
            if await _db_entity(session, tenant, entity_id) is None:
                raise HTTPException(404, "Entity not found")
            query = select(entity_timeline).where(entity_timeline.c.entity_id == str(entity_id))
            if cursor is not None:
                query = query.where(entity_timeline.c.id < str(cursor))
            rows = list((await session.execute(query.order_by(
                entity_timeline.c.created_at.desc(), entity_timeline.c.id.desc()).limit(size + 1))).mappings())
    page = rows[:size]
    return TimelineResponse(events=[_timeline_response(row) for row in page],
                            next_cursor=str(page[-1]["id"]) if len(rows) > size else None)


@router.post("/entities/{entity_id}/links", response_model=EntityLinkResponse, status_code=201)
async def create_link(entity_id: UUID, payload: EntityLinkCreate, request: Request,
                      tenant: str = Depends(tenant_id)) -> EntityLinkResponse:
    require_role(request, {"owner"})
    if entity_id == payload.target_entity_id:
        raise HTTPException(422, "An entity cannot link to itself")
    link_id = uuid4()
    now = datetime.now(timezone.utc)
    if request.app.state.store is None:
        with request.app.state.write_lock:
            source = _memory_entity(request, tenant, entity_id)
            target = _memory_entity(request, tenant, payload.target_entity_id)
            if source is None or target is None:
                raise HTTPException(404, "Entity not found")
            if any(link["source_entity_id"] == entity_id and link["target_entity_id"] == payload.target_entity_id
                   and link["link_type"] == payload.link_type and link["tenant_id"] == tenant
                   for link in request.app.state.entity_links.values()):
                raise HTTPException(409, "Entity link already exists")
            row = {"id": link_id, "tenant_id": tenant, "source_entity_id": entity_id,
                   "target_entity_id": payload.target_entity_id, "link_type": payload.link_type,
                   "confidence": payload.confidence, "metadata": dict(payload.metadata), "created_at": now}
            request.app.state.entity_links[link_id] = row
            _append_memory_event(request, tenant, entity_id, "linked", {"link_id": str(link_id)}, "api")
            return _link_response(row)
    async with request.app.state.store.space_write(tenant) as session:
        if await _db_entity(session, tenant, entity_id, lock=True) is None or await _db_entity(session, tenant, payload.target_entity_id) is None:
            raise HTTPException(404, "Entity not found")
        row = {"id": str(link_id), "tenant_id": tenant, "source_entity_id": str(entity_id),
               "target_entity_id": str(payload.target_entity_id), "link_type": payload.link_type,
               "confidence": payload.confidence, "metadata": payload.metadata, "created_at": now}
        try:
            await session.execute(insert(entity_links).values(**row))
        except IntegrityError:
            raise HTTPException(409, "Entity link already exists") from None
        await session.execute(insert(entity_timeline).values(
            id=str(uuid4()), entity_id=str(entity_id), event_type="linked",
            event_data={"link_id": str(link_id)}, source="api", created_at=now))
        return _link_response(row)


@router.get("/entities/{entity_id}/links", response_model=list[EntityLinkResponse])
async def list_links(entity_id: UUID, request: Request,
                     tenant: str = Depends(tenant_id)) -> list[EntityLinkResponse]:
    require_role(request, {"owner"})
    if request.app.state.store is None:
        if _memory_entity(request, tenant, entity_id) is None:
            raise HTTPException(404, "Entity not found")
        rows = [link for link in request.app.state.entity_links.values()
                if link["tenant_id"] == tenant and
                (link["source_entity_id"] == entity_id or link["target_entity_id"] == entity_id)]
    else:
        async with request.app.state.store.sessions() as session:
            if await _db_entity(session, tenant, entity_id) is None:
                raise HTTPException(404, "Entity not found")
            rows = list((await session.execute(select(entity_links).where(
                entity_links.c.tenant_id == tenant,
                (entity_links.c.source_entity_id == str(entity_id)) |
                (entity_links.c.target_entity_id == str(entity_id)),
            ).order_by(entity_links.c.id))).mappings())
    return [_link_response(row) for row in rows]


@router.delete("/entities/{entity_id}/links/{link_id}", status_code=204)
async def delete_link(entity_id: UUID, link_id: UUID, request: Request,
                      tenant: str = Depends(tenant_id)) -> Response:
    require_role(request, {"owner"})
    if request.app.state.store is None:
        with request.app.state.write_lock:
            link = request.app.state.entity_links.get(link_id)
            if link is None or link["source_entity_id"] != entity_id or link["tenant_id"] != tenant:
                raise HTTPException(404, "Entity link not found")
            request.app.state.entity_links.pop(link_id)
            _append_memory_event(request, tenant, entity_id, "unlinked", {"link_id": str(link_id)}, "api")
            return Response(status_code=204)
    async with request.app.state.store.space_write(tenant) as session:
        row = (await session.execute(select(entity_links).where(
            entity_links.c.id == str(link_id), entity_links.c.tenant_id == tenant,
            entity_links.c.source_entity_id == str(entity_id)))).mappings().first()
        if row is None:
            raise HTTPException(404, "Entity link not found")
        await session.execute(delete(entity_links).where(entity_links.c.id == str(link_id)))
        await session.execute(insert(entity_timeline).values(
            id=str(uuid4()), entity_id=str(entity_id), event_type="unlinked",
            event_data={"link_id": str(link_id)}, source="api", created_at=datetime.now(timezone.utc)))
    return Response(status_code=204)


@router.post("/entities/{entity_id}/config", response_model=EntityConfigResponse, status_code=201)
async def create_config(entity_id: UUID, payload: EntityConfigCreate, request: Request,
                        tenant: str = Depends(tenant_id)) -> EntityConfigResponse:
    require_role(request, {"owner"})
    config_id = uuid4()
    now = datetime.now(timezone.utc)
    if request.app.state.store is None:
        with request.app.state.write_lock:
            if _memory_entity(request, tenant, entity_id) is None:
                raise HTTPException(404, "Entity not found")
            space = request.app.state.spaces.get((tenant, payload.space_id))
            if space is None:
                raise HTTPException(404, "Space not found")
            _validate_factor_map(payload.factor_map, {"config": space.config.model_dump(mode="json")})
            key = (entity_id, payload.space_id)
            existing = request.app.state.entity_configs.get(key)
            if existing is not None:
                existing.update(factor_map=dict(payload.factor_map), extractor_version=payload.extractor_version, updated_at=now)
                return EntityConfigResponse(id=existing["id"], entity_id=existing["entity_id"],
                                            space_id=existing["space_id"], factor_map=existing["factor_map"],
                                            extractor_version=existing["extractor_version"],
                                            created_at=existing["created_at"], updated_at=existing["updated_at"])
            row = {"id": config_id, "entity_id": entity_id, "space_id": payload.space_id,
                   "factor_map": dict(payload.factor_map), "extractor_version": payload.extractor_version,
                   "created_at": now, "updated_at": now}
            request.app.state.entity_configs[key] = row
            return EntityConfigResponse(id=config_id, entity_id=entity_id, space_id=payload.space_id,
                                        factor_map=payload.factor_map, extractor_version=payload.extractor_version,
                                        created_at=now, updated_at=now)
    async with request.app.state.store.space_write(tenant) as session:
        entity = await _db_entity(session, tenant, entity_id, lock=True)
        space = await _db_space(session, tenant, payload.space_id)
        if entity is None:
            raise HTTPException(404, "Entity not found")
        if space is None:
            raise HTTPException(404, "Space not found")
        _validate_factor_map(payload.factor_map, space)
        existing = (await session.execute(select(entity_config).where(
            entity_config.c.entity_id == str(entity_id), entity_config.c.space_id == str(payload.space_id)
        ).with_for_update())).mappings().first()
        if existing is None:
            await session.execute(insert(entity_config).values(
                id=str(config_id), entity_id=str(entity_id), space_id=str(payload.space_id),
                factor_map=payload.factor_map, extractor_version=payload.extractor_version,
                created_at=now, updated_at=now))
            return EntityConfigResponse(id=config_id, entity_id=entity_id, space_id=payload.space_id,
                                        factor_map=payload.factor_map, extractor_version=payload.extractor_version,
                                        created_at=now, updated_at=now)
        await session.execute(update(entity_config).where(entity_config.c.id == existing["id"]).values(
            factor_map=payload.factor_map, extractor_version=payload.extractor_version, updated_at=now))
        return EntityConfigResponse(id=UUID(str(existing["id"])), entity_id=entity_id, space_id=payload.space_id,
                                    factor_map=payload.factor_map, extractor_version=payload.extractor_version,
                                    created_at=_stamp(existing["created_at"]), updated_at=now)


@router.get("/entities/{entity_id}/config", response_model=EntityConfigResponse)
async def get_config(entity_id: UUID, request: Request, space_id: UUID | None = None,
                     tenant: str = Depends(tenant_id)) -> EntityConfigResponse:
    require_role(request, {"owner"})
    if request.app.state.store is None:
        if _memory_entity(request, tenant, entity_id) is None:
            raise HTTPException(404, "Entity not found")
        matches = [row for (candidate, _), row in request.app.state.entity_configs.items()
                   if candidate == entity_id and (space_id is None or row["space_id"] == space_id)]
        row = matches[0] if len(matches) == 1 else None
    else:
        async with request.app.state.store.sessions() as session:
            if await _db_entity(session, tenant, entity_id) is None:
                raise HTTPException(404, "Entity not found")
            query = select(entity_config).join(entities).where(
                entities.c.tenant_id == tenant, entity_config.c.entity_id == str(entity_id),
            )
            if space_id is not None:
                query = query.where(entity_config.c.space_id == str(space_id))
            rows = list((await session.execute(query.order_by(entity_config.c.space_id))).mappings())
            row = rows[0] if len(rows) == 1 else None
    if row is None:
        raise HTTPException(404, "Entity config not found")
    return EntityConfigResponse(id=UUID(str(row["id"])), entity_id=UUID(str(row["entity_id"])),
                                space_id=UUID(str(row["space_id"])), factor_map=dict(row["factor_map"]),
                                extractor_version=row["extractor_version"], created_at=_stamp(row["created_at"]),
                                updated_at=_stamp(row["updated_at"]))
