"""Tenant-scoped entity CRUD, batch updates and factor-map endpoints."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from jm_hosted.middleware.errors import RateLimited
from jm_hosted._typing import Request
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.auth import require_role, tenant_id
from jm_hosted.db.models import entity_config, entity_links, entity_maps, entity_timeline, entities, spaces
from jm_hosted.entities.contracts import (
    BatchIn, BatchOut, EntityConfigCreate, EntityConfigResponse, EntityCreate,
    EntityLinkCreate, EntityLinkResponse, EntityListResponse, EntityResponse,
    EntityUpdate, MapIn, MapView, TimelineEvent, TimelineResponse,
)
from jm_hosted.entities.entity_models import canonical_state, merge_patch
from jm_hosted.entities.relationships import Direction, admit, db_edges, memory_edges, lock_graph
from jm_hosted.safety.entity_keys import open_sealed, read_cursor, seal, sign_cursor
from jm_hosted.scoring.entity_factors import compile_map
from jm_hosted.storage.entity_erasure import erase_db, erase_memory

router = APIRouter()
PAGE_MAX = 100
ENTITY_TYPES = {"person", "project", "initiative", "system", "customer"}


def _now() -> datetime:
    return datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp


def _limit(value: int) -> int:
    if value < 1 or value > PAGE_MAX:
        raise HTTPException(422, "Invalid page limit")
    return value


def _settings(request: Request) -> Any:
    return request.app.state.settings


def _feature_enabled(request: Request, tenant: str) -> bool:
    return bool(getattr(_settings(request), "entity_features_enabled", False) or
                tenant in getattr(request.app.state, "entity_feature_tenants", set()))


def _zdr(request: Request, tenant: str) -> bool:
    return bool(getattr(request.state, "zdr", False)) or tenant in getattr(request.app.state, "zdr_tenants", set())


def _allow_persistent(request: Request, tenant: str) -> None:
    # Legacy Slot 1 callers remain available; the flag gates only the v2
    # state surface.  In-memory fixtures opt in explicitly via the state set.
    if not _feature_enabled(request, tenant) and request.app.state.store is not None:
        raise HTTPException(404, "Entity features are not enabled")
    if _zdr(request, tenant):
        raise HTTPException(403, "Persistent entities are unavailable for this tenant")


def _memory_entity(request: Request, tenant: str, entity_id: UUID) -> dict[str, Any] | None:
    return cast(dict[str, Any] | None, request.app.state.entities.get((tenant, entity_id)))


def _event_store(request: Request, tenant: str, entity_id: UUID) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], request.app.state.entity_timeline.setdefault((tenant, entity_id), []))


def _append_memory_event(request: Request, tenant: str, entity_id: UUID,
                         event_type: str, event_data: dict[str, Any], source: str) -> None:
    events = _event_store(request, tenant, entity_id)
    source_id = event_data.get("source_id")
    if source_id is not None and any(item.get("source_id") == source_id for item in events):
        return
    events.append({"id": uuid4(), "event_type": event_type, "event_data": event_data,
                   "source": source, "created_at": _now(), "event_seq": len(events) + 1})


def _sealed_state(request: Request, tenant: str, state: dict[str, Any]) -> dict[str, Any]:
    return open_sealed(state, tenant, "entity.state") if state.get("alg") else dict(state)


def _decoded(value: Any, tenant: str, context: str) -> dict[str, Any]:
    return open_sealed(value, tenant, context) if isinstance(value, dict) and value.get("alg") else dict(value or {})


def _entity_response(request: Request, tenant: str, row: Any) -> EntityResponse:
    state = row.get("state") if hasattr(row, "get") else row["state"]
    if not isinstance(state, dict):
        state = {}
    return EntityResponse(
        id=UUID(str(row["id"])), entity_type=row["entity_type"],
        display_name=row.get("display_name") or row["entity_type"],
        external_key=row.get("external_key"), metadata=_decoded(row.get("metadata"), tenant, "entity.metadata"),
        created_at=row.get("created_at") or _now(), updated_at=row.get("updated_at") or _now(),
        space_id=UUID(str(row["space_id"])) if row.get("space_id") else None,
        external_id=UUID(str(row["external_id"])) if row.get("external_id") else None,
        state=_sealed_state(request, tenant, state), revision=int(row.get("revision") or 1),
        last_seq=int(row.get("last_seq") or 0),
    )


def _link_response(row: Any) -> EntityLinkResponse:
    metadata = row.get("metadata") or {}
    if metadata.get("alg"):
        contents = open_sealed(metadata, str(row["tenant_id"]), f"edge.{row['id']}")
        if contents.get("edge_id") != str(row["id"]) or not isinstance(contents.get("metadata"), dict):
            raise ValueError("Invalid sealed link metadata")
        metadata = contents["metadata"]
    return EntityLinkResponse(
        id=UUID(str(row["id"])), source_entity_id=UUID(str(row["source_entity_id"])),
        target_entity_id=UUID(str(row["target_entity_id"])), link_type=row["link_type"],
        confidence=row.get("confidence"), metadata=metadata,
        created_at=row.get("created_at") or _now())


def _timeline_response(row: Any) -> TimelineEvent:
    return TimelineEvent(id=UUID(str(row["id"])), event_type=row["event_type"],
                         event_data=dict(row.get("event_data") or {}), source=row["source"],
                         created_at=row.get("created_at") or _now())


async def _db_entity(session: Any, tenant: str, entity_id: UUID, lock: bool = False) -> Any:
    query = select(entities).where(entities.c.tenant_id == tenant, entities.c.id == str(entity_id))
    if lock:
        query = query.with_for_update()
    return (await session.execute(query)).mappings().first()


async def _db_space(session: Any, tenant: str, space_id: UUID) -> Any:
    return (await session.execute(select(spaces).where(
        spaces.c.tenant_id == tenant, spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None)))).mappings().first()


def _space_factors(space: Any) -> list[str]:
    config = space["config"] if hasattr(space, "__getitem__") else space.config.model_dump(mode="json")
    return list(config.get("factors", []))


def _space_categories(space: Any) -> list[str]:
    config = space["config"] if hasattr(space, "__getitem__") else space.config.model_dump(mode="json")
    return list(config.get("categories", []))


def _validate_factor_map(factor_map: dict[str, str], space: Any) -> None:
    if not factor_map:
        raise HTTPException(422, "factor_map cannot be empty")
    if any(value not in set(_space_factors(space)) for value in factor_map.values()):
        raise HTTPException(422, "factor_map references an undeclared space factor")


def _cursor_secret(request: Request) -> str:
    return str(getattr(_settings(request), "cursor_signing_key", "") or "entity-cursor-secret")


def _cursor(request: Request, token: str | None, tenant: str, scope: str) -> str | None:
    if not token:
        return None
    try:
        payload = read_cursor(token, tenant=tenant, scope=scope, secret=_cursor_secret(request))
        return str(payload["last"])
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, "Invalid cursor") from None


def _next_cursor(request: Request, tenant: str, scope: str, last: Any) -> str:
    return sign_cursor({"tenant": tenant, "scope": scope, "last": str(last)}, secret=_cursor_secret(request))


def _reserve_memory_write(request: Request, tenant: str) -> None:
    if getattr(request.state, "rate_limit_exempt", False):
        return
    windows = request.app.state.entity_write_windows
    key = (tenant, _now().replace(second=0, microsecond=0))
    used = int(windows.get(key, 0))
    if used >= int(getattr(_settings(request), "entity_mutation_limit", 1000)):
        raise RateLimited("Entity mutation quota exceeded")
    windows[key] = used + 1


def _entity_values(payload: EntityCreate, tenant: str, entity_id: UUID, now: datetime) -> dict[str, Any]:
    return {"id": str(entity_id), "tenant_id": tenant,
            "space_id": str(payload.space_id) if payload.space_id else None,
            "entity_type": payload.entity_type, "display_name": payload.display_name or payload.entity_type,
            "external_key": payload.external_key,
            "external_id": str(payload.external_id) if payload.external_id else None,
            "metadata": seal(dict(payload.metadata), tenant, "entity.metadata"),
            "state": seal(canonical_state(payload.state or {}), tenant, "entity.state"),
            "revision": 1, "last_seq": 0, "created_at": now, "updated_at": now}


async def _require_spaces(session: AsyncSession, tenant: str, ids: set[str]) -> None:
    if ids:
        owned = await session.scalars(select(spaces.c.id).where(
            spaces.c.tenant_id == tenant, spaces.c.id.in_(ids), spaces.c.deleted_at.is_(None)).with_for_update(read=True))
        if set(owned) != ids:
            raise HTTPException(404, "Space not found")


@router.post("/entities/batch", response_model=BatchOut, status_code=200)
async def batch_entities(payload: BatchIn, request: Request,
                         tenant: str = Depends(tenant_id)) -> BatchOut:
    require_role(request, {"owner"}); _allow_persistent(request, tenant)
    if request.app.state.store is None:
        with request.app.state.write_lock:
            snapshot = {key: dict(value) for key, value in request.app.state.entities.items()}
            timeline_snapshot = {key: list(value) for key, value in request.app.state.entity_timeline.items()}
            counts = [0, 0, 0]
            try:
                for item in payload.items:
                    found = next((row for (owner, _), row in request.app.state.entities.items()
                                  if owner == tenant and str(row.get("space_id")) == str(item.space_id) and
                                  str(row.get("external_id")) == str(item.external_id) and row["entity_type"] == item.entity_type), None)
                    if found is None:
                        entity_id, now = uuid4(), _now()
                        row = {"id": entity_id, "tenant_id": tenant, "space_id": item.space_id,
                               "entity_type": item.entity_type, "display_name": item.entity_type,
                               "external_key": None, "external_id": item.external_id, "metadata": {},
                               "state": seal(canonical_state(item.state), tenant, "entity.state"), "revision": 1, "last_seq": 0,
                               "created_at": now, "updated_at": now}
                        request.app.state.entities[tenant, entity_id] = row
                        _append_memory_event(request, tenant, entity_id, "created", {"source_id": str(item.external_id)}, "api")
                        counts[0] += 1
                    elif int(found.get("revision", 1)) != item.if_revision:
                        raise HTTPException(409, "Entity revision conflict")
                    elif _decoded(found.get("state", {}), tenant, "entity.state") == canonical_state(item.state):
                        counts[2] += 1
                    else:
                        found["state"] = seal(canonical_state(item.state), tenant, "entity.state")
                        found["revision"] = int(found.get("revision", 1)) + 1
                        found["updated_at"] = _now(); counts[1] += 1
                return BatchOut(created=counts[0], updated=counts[1], unchanged=counts[2])
            except HTTPException:
                request.app.state.entities = snapshot
                request.app.state.entity_timeline = timeline_snapshot
                raise
    async with request.app.state.store.space_write(tenant) as session:
        await _require_spaces(session, tenant, {str(item.space_id) for item in payload.items if item.space_id})
        counts = [0, 0, 0]
        for item in payload.items:
            found = (await session.execute(select(entities).where(
                entities.c.tenant_id == tenant, entities.c.space_id == (str(item.space_id) if item.space_id else None),
                entities.c.entity_type == item.entity_type,
                entities.c.external_id == str(item.external_id)).with_for_update())).mappings().first()
            if found is None:
                entity_id, now = uuid4(), _now()
                await session.execute(insert(entities).values(
                    id=str(entity_id), tenant_id=tenant, space_id=str(item.space_id) if item.space_id else None,
                    entity_type=item.entity_type, display_name=item.entity_type, external_id=str(item.external_id),
                    metadata=seal({}, tenant, "entity.metadata"), state=seal(canonical_state(item.state), tenant, "entity.state"), revision=1, last_seq=0,
                    created_at=now, updated_at=now)); counts[0] += 1
            elif int(found["revision"] or 1) != item.if_revision:
                raise HTTPException(409, "Entity revision conflict")
            elif _decoded(found["state"], tenant, "entity.state") == canonical_state(item.state):
                counts[2] += 1
            else:
                await session.execute(update(entities).where(entities.c.id == found["id"]).values(
                    state=seal(canonical_state(item.state), tenant, "entity.state"), revision=int(found["revision"] or 1) + 1,
                    updated_at=_now())); counts[1] += 1
        return BatchOut(created=counts[0], updated=counts[1], unchanged=counts[2])


@router.post("/entities", response_model=EntityResponse, status_code=201)
async def create_entity(payload: EntityCreate, request: Request,
                        tenant: str = Depends(tenant_id)) -> EntityResponse:
    require_role(request, {"owner"}); _allow_persistent(request, tenant)
    if request.app.state.store is None:
        _reserve_memory_write(request, tenant)
    entity_id, now = uuid4(), _now(); values = _entity_values(payload, tenant, entity_id, now)
    if request.app.state.store is None:
        with request.app.state.write_lock:
            if payload.external_key is not None and any(owner == tenant and row.get("entity_type") == payload.entity_type and
                    row.get("external_key") == payload.external_key for (owner, _), row in request.app.state.entities.items()):
                raise HTTPException(409, "Entity external key already exists")
            request.app.state.entities[tenant, entity_id] = values
            _append_memory_event(request, tenant, entity_id, "created", {}, "api")
            return _entity_response(request, tenant, values)
    async with request.app.state.store.space_write(tenant) as session:
        if payload.space_id is not None:
            await _require_spaces(session, tenant, {str(payload.space_id)})
        try:
            await session.execute(insert(entities).values(**values))
            await session.execute(insert(entity_timeline).values(id=str(uuid4()), entity_id=str(entity_id),
                event_type="created", event_data={}, source="api", created_at=now))
        except IntegrityError:
            raise HTTPException(409, "Entity key already exists") from None
        row = (await session.execute(select(entities).where(entities.c.id == str(entity_id)))).mappings().one()
        return _entity_response(request, tenant, row)


@router.get("/spaces/{space_id}/entities", response_model=EntityListResponse)
@router.get("/entities", response_model=EntityListResponse)
async def list_entities(request: Request, tenant: str = Depends(tenant_id), entity_type: str | None = None,
                        limit: int = Query(default=50), cursor: str | None = None,
                        space_id: UUID | None = None) -> EntityListResponse:
    require_role(request, {"owner"}); _allow_persistent(request, tenant); size = _limit(limit)
    if entity_type is not None and entity_type not in ENTITY_TYPES:
        raise HTTPException(422, "Invalid entity type")
    scope = f"entities:{space_id}" if space_id else "entities"
    last = _cursor(request, cursor, tenant, scope)
    if request.app.state.store is None:
        rows = [row for (owner, _), row in request.app.state.entities.items() if owner == tenant and
                (space_id is None or str(row.get("space_id")) == str(space_id)) and
                (entity_type is None or row["entity_type"] == entity_type) and (last is None or str(row["id"]) > last)]
        rows.sort(key=lambda value: str(value["id"]))
    else:
        query = select(entities).where(entities.c.tenant_id == tenant)
        if space_id is not None:
            query = query.where(entities.c.space_id == str(space_id))
        if entity_type is not None: query = query.where(entities.c.entity_type == entity_type)
        if last is not None: query = query.where(entities.c.id > last)
        async with request.app.state.store.sessions() as session:
            rows = list((await session.execute(query.order_by(entities.c.id).limit(size + 1))).mappings())
    page = rows[:size]; token = _next_cursor(request, tenant, scope, page[-1]["id"]) if len(rows) > size else None
    return EntityListResponse(items=[_entity_response(request, tenant, row) for row in page], next_cursor=token)


@router.get("/entities/{entity_id}", response_model=EntityResponse)
async def get_entity(entity_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> EntityResponse:
    require_role(request, {"owner"}); _allow_persistent(request, tenant)
    if request.app.state.store is None:
        row = _memory_entity(request, tenant, entity_id)
    else:
        async with request.app.state.store.sessions() as session: row = await _db_entity(session, tenant, entity_id)
    if row is None: raise HTTPException(404, "Entity not found")
    return _entity_response(request, tenant, row)


@router.patch("/entities/{entity_id}", response_model=EntityResponse)
async def update_entity(entity_id: UUID, payload: EntityUpdate, request: Request,
                        if_revision: int | None = Query(default=None),
                        tenant: str = Depends(tenant_id)) -> EntityResponse:
    require_role(request, {"owner"}); _allow_persistent(request, tenant)
    changes = payload.model_dump(exclude_unset=True)
    if request.app.state.store is None:
        with request.app.state.write_lock:
            row = _memory_entity(request, tenant, entity_id)
            if row is None: raise HTTPException(404, "Entity not found")
            current = int(row.get("revision", 1))
            if if_revision is not None and if_revision != current: raise HTTPException(409, "Entity revision conflict")
            if "state" in changes:
                changes["state"] = seal(merge_patch(_decoded(row.get("state", {}), tenant, "entity.state"), changes["state"] or {}), tenant, "entity.state")
            if "metadata" in changes:
                changes["metadata"] = seal(dict(changes["metadata"] or {}), tenant, "entity.metadata")
            row.update(changes); row["revision"] = current + 1; row["updated_at"] = _now()
            _append_memory_event(request, tenant, entity_id, "updated", {"fields": list(changes)}, "api")
            return _entity_response(request, tenant, row)
    async with request.app.state.store.space_write(tenant) as session:
        row = await _db_entity(session, tenant, entity_id, lock=True)
        if row is None: raise HTTPException(404, "Entity not found")
        current = int(row["revision"] or 1)
        if if_revision is not None and if_revision != current: raise HTTPException(409, "Entity revision conflict")
        if "state" in changes:
            changes["state"] = seal(merge_patch(_decoded(row["state"], tenant, "entity.state"), changes["state"] or {}), tenant, "entity.state")
        if "metadata" in changes:
            changes["metadata"] = seal(dict(changes["metadata"] or {}), tenant, "entity.metadata")
        await session.execute(update(entities).where(entities.c.id == str(entity_id)).values(**changes, revision=current + 1, updated_at=_now()))
        await session.execute(insert(entity_timeline).values(id=str(uuid4()), entity_id=str(entity_id), event_type="updated", event_data={"fields": list(changes)}, source="api", created_at=_now()))
        updated = (await session.execute(select(entities).where(entities.c.id == str(entity_id)))).mappings().one()
        return _entity_response(request, tenant, updated)


@router.delete("/entities/{entity_id}", status_code=204)
async def delete_entity(entity_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> Response:
    require_role(request, {"owner"}); _allow_persistent(request, tenant)
    if request.app.state.store is None:
        with request.app.state.write_lock:
            erased = erase_memory(request, tenant, entity_id)
            if not erased:
                return Response(status_code=204)
        return Response(status_code=204)
    journal = request.app.state.store.deletion_journal()
    prior = await journal.entity_status_any(tenant, str(entity_id))
    if prior is not None and prior[1] == "completed":
        return Response(status_code=204)
    await erase_db(request.app.state.store, tenant, entity_id)
    return Response(status_code=204)


@router.get("/entities/{entity_id}/timeline", response_model=TimelineResponse)
async def list_timeline(entity_id: UUID, request: Request, tenant: str = Depends(tenant_id), limit: int = Query(default=50), cursor: str | None = None) -> TimelineResponse:
    require_role(request, {"owner"}); _allow_persistent(request, tenant); size = _limit(limit)
    last = _cursor(request, cursor, tenant, f"timeline:{entity_id}")
    if request.app.state.store is None:
        if _memory_entity(request, tenant, entity_id) is None: raise HTTPException(404, "Entity not found")
        rows = sorted(_event_store(request, tenant, entity_id), key=lambda value: (value["created_at"], str(value["id"])), reverse=True)
        if last: rows = [row for row in rows if str(row["id"]) < last]
    else:
        async with request.app.state.store.sessions() as session:
            if await _db_entity(session, tenant, entity_id) is None: raise HTTPException(404, "Entity not found")
            query = select(entity_timeline).where(entity_timeline.c.entity_id == str(entity_id))
            if last: query = query.where(entity_timeline.c.id < last)
            rows = list((await session.execute(query.order_by(entity_timeline.c.created_at.desc(), entity_timeline.c.id.desc()).limit(size + 1))).mappings())
    page = rows[:size]; token = _next_cursor(request, tenant, f"timeline:{entity_id}", page[-1]["id"]) if len(rows) > size else None
    return TimelineResponse(events=[_timeline_response(row) for row in page], next_cursor=token)


@router.post("/entities/{entity_id}/links", response_model=EntityLinkResponse, status_code=201)
async def create_link(entity_id: UUID, payload: EntityLinkCreate, request: Request, tenant: str = Depends(tenant_id)) -> EntityLinkResponse:
    require_role(request, {"owner"}); _allow_persistent(request, tenant)
    if entity_id == payload.target_entity_id: raise HTTPException(422, "An entity cannot link to itself")
    link_id, now = uuid4(), _now()
    metadata = seal({"edge_id": str(link_id), "metadata": canonical_state(payload.metadata)}, tenant, f"edge.{link_id}")
    if request.app.state.store is None:
        with request.app.state.write_lock:
            source, target = _memory_entity(request, tenant, entity_id), _memory_entity(request, tenant, payload.target_entity_id)
            if source is None or target is None: raise HTTPException(404, "Entity not found")
            async def neighbors(node: str, direction: Direction, limit: int) -> list[Any]:
                return memory_edges(request.app.state.entity_links.values(), tenant, node, payload.link_type, direction, limit)
            await admit(source, target, payload.link_type, neighbors)
            if any(row["tenant_id"] == tenant and row["source_entity_id"] == entity_id and row["target_entity_id"] == payload.target_entity_id and row["link_type"] == payload.link_type for row in request.app.state.entity_links.values()): raise HTTPException(409, "Entity link already exists")
            row = {"id": link_id, "tenant_id": tenant, "source_entity_id": entity_id, "target_entity_id": payload.target_entity_id, "link_type": payload.link_type, "confidence": payload.confidence, "metadata": metadata, "created_at": now}
            request.app.state.entity_links[link_id] = row
            for endpoint in (source, target):
                endpoint["revision"] += 1
            _append_memory_event(request, tenant, entity_id, "linked", {"link_id": str(link_id)}, "api")
            return _link_response(row)
    async with request.app.state.store.space_write(tenant) as session:
        ids = [str(entity_id), str(payload.target_entity_id)]
        await lock_graph(session, tenant)
        records = (await session.execute(select(entities).where(entities.c.id.in_(ids), entities.c.tenant_id == tenant)
                                         .order_by(entities.c.id).with_for_update())).mappings().all()
        if len(records) != 2:
            raise HTTPException(404, "Entity not found")
        by_id = {str(r["id"]): dict(r) for r in records}
        await admit(by_id[ids[0]], by_id[ids[1]], payload.link_type,
                    lambda node, direction, cap: db_edges(session, tenant, node, payload.link_type, direction, cap))
        row = {"id": str(link_id), "tenant_id": tenant, "source_entity_id": ids[0], "target_entity_id": ids[1], "link_type": payload.link_type, "confidence": payload.confidence, "metadata": metadata, "created_at": now}
        try: await session.execute(insert(entity_links).values(**row))
        except IntegrityError: raise HTTPException(409, "Entity link already exists") from None
        await session.execute(update(entities).where(entities.c.id.in_(ids)).values(revision=entities.c.revision + 1))
        return _link_response(row)


@router.get("/entities/{entity_id}/links", response_model=list[EntityLinkResponse])
async def list_links(entity_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> list[EntityLinkResponse]:
    require_role(request, {"owner"}); _allow_persistent(request, tenant)
    if request.app.state.store is None:
        if _memory_entity(request, tenant, entity_id) is None: raise HTTPException(404, "Entity not found")
        rows = [row for row in request.app.state.entity_links.values() if row["tenant_id"] == tenant and (row["source_entity_id"] == entity_id or row["target_entity_id"] == entity_id)]
    else:
        async with request.app.state.store.sessions() as session:
            if await _db_entity(session, tenant, entity_id) is None: raise HTTPException(404, "Entity not found")
            rows = list((await session.execute(select(entity_links).where(entity_links.c.tenant_id == tenant, (entity_links.c.source_entity_id == str(entity_id)) | (entity_links.c.target_entity_id == str(entity_id))).order_by(entity_links.c.id))).mappings())
    return [_link_response(row) for row in rows]


@router.get("/entities/{entity_id}/links/page")
async def page_links(entity_id: UUID, direction: Direction, relationship: str, request: Request,
                     limit: int = Query(50, ge=1, le=100), cursor: str | None = None,
                     tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner"})
    _allow_persistent(request, tenant)
    scope = f"links/{entity_id}/{direction}/{relationship}"
    try:
        after = str(UUID(read_cursor(cursor, tenant=tenant, scope=scope)["after"])) if cursor else None
    except (ValueError, KeyError):
        raise HTTPException(422, "Invalid link cursor") from None
    if request.app.state.store is None:
        if _memory_entity(request, tenant, entity_id) is None:
            raise HTTPException(404, "Entity not found")
        rows = memory_edges(request.app.state.entity_links.values(), tenant, str(entity_id), relationship,
                            direction, limit + 1, after)
    else:
        async with request.app.state.store.sessions() as session:
            if await _db_entity(session, tenant, entity_id) is None:
                raise HTTPException(404, "Entity not found")
            rows = await db_edges(session, tenant, str(entity_id), relationship, direction, limit + 1, after)
    token = sign_cursor({"scope": scope, "tenant": tenant, "after": str(rows[limit - 1]["id"])}) if len(rows) > limit else None
    return {"items": [_link_response(r) for r in rows[:limit]], "next_cursor": token}


@router.delete("/entities/{entity_id}/links/{link_id}", status_code=204)
async def delete_link(entity_id: UUID, link_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> Response:
    require_role(request, {"owner"}); _allow_persistent(request, tenant)
    if request.app.state.store is None:
        with request.app.state.write_lock:
            row = request.app.state.entity_links.get(link_id)
            if row is None or row["tenant_id"] != tenant or row["source_entity_id"] != entity_id: raise HTTPException(404, "Entity link not found")
            request.app.state.entity_links.pop(link_id); _append_memory_event(request, tenant, entity_id, "unlinked", {"link_id": str(link_id)}, "api")
            for endpoint_id in (entity_id, row["target_entity_id"]):
                request.app.state.entities[tenant, endpoint_id]["revision"] += 1
        return Response(status_code=204)
    async with request.app.state.store.space_write(tenant) as session:
        await lock_graph(session, tenant)
        row = (await session.execute(select(entity_links).where(entity_links.c.id == str(link_id), entity_links.c.tenant_id == tenant, entity_links.c.source_entity_id == str(entity_id)))).mappings().first()
        if row is None: raise HTTPException(404, "Entity link not found")
        await session.execute(delete(entity_links).where(entity_links.c.id == str(link_id)))
        await session.execute(update(entities).where(entities.c.id.in_([str(entity_id), row["target_entity_id"]]))
                              .values(revision=entities.c.revision + 1))
    return Response(status_code=204)


@router.post("/entities/{entity_id}/config", response_model=EntityConfigResponse, status_code=201)
async def create_config(entity_id: UUID, payload: EntityConfigCreate, request: Request, tenant: str = Depends(tenant_id)) -> EntityConfigResponse:
    require_role(request, {"owner"}); _allow_persistent(request, tenant); config_id, now = uuid4(), _now()
    if request.app.state.store is None:
        with request.app.state.write_lock:
            if _memory_entity(request, tenant, entity_id) is None: raise HTTPException(404, "Entity not found")
            space = request.app.state.spaces.get((tenant, payload.space_id))
            if space is None: raise HTTPException(404, "Space not found")
            _validate_factor_map(payload.factor_map, space); key = (entity_id, payload.space_id); existing = request.app.state.entity_configs.get(key)
            if existing is not None:
                existing.update(factor_map=dict(payload.factor_map), extractor_version=payload.extractor_version, updated_at=now)
                return EntityConfigResponse(id=existing["id"], entity_id=existing["entity_id"], space_id=existing["space_id"], factor_map=existing["factor_map"], extractor_version=existing["extractor_version"], created_at=existing["created_at"], updated_at=existing["updated_at"])
            row = {"id": config_id, "entity_id": entity_id, "space_id": payload.space_id, "factor_map": dict(payload.factor_map), "extractor_version": payload.extractor_version, "created_at": now, "updated_at": now}; request.app.state.entity_configs[key] = row
            return EntityConfigResponse(id=config_id, entity_id=entity_id, space_id=payload.space_id, factor_map=payload.factor_map, extractor_version=payload.extractor_version, created_at=now, updated_at=now)
    async with request.app.state.store.space_write(tenant) as session:
        entity, space = await _db_entity(session, tenant, entity_id, lock=True), await _db_space(session, tenant, payload.space_id)
        if entity is None: raise HTTPException(404, "Entity not found")
        if space is None: raise HTTPException(404, "Space not found")
        _validate_factor_map(payload.factor_map, space)
        existing = (await session.execute(select(entity_config).where(entity_config.c.entity_id == str(entity_id), entity_config.c.space_id == str(payload.space_id)).with_for_update())).mappings().first()
        if existing is None:
            await session.execute(insert(entity_config).values(id=str(config_id), entity_id=str(entity_id), space_id=str(payload.space_id), factor_map=payload.factor_map, extractor_version=payload.extractor_version, created_at=now, updated_at=now)); return EntityConfigResponse(id=config_id, entity_id=entity_id, space_id=payload.space_id, factor_map=payload.factor_map, extractor_version=payload.extractor_version, created_at=now, updated_at=now)
        await session.execute(update(entity_config).where(entity_config.c.id == existing["id"]).values(factor_map=payload.factor_map, extractor_version=payload.extractor_version, updated_at=now)); return EntityConfigResponse(id=UUID(str(existing["id"])), entity_id=entity_id, space_id=payload.space_id, factor_map=payload.factor_map, extractor_version=payload.extractor_version, created_at=existing["created_at"], updated_at=now)


@router.get("/entities/{entity_id}/config", response_model=EntityConfigResponse)
async def get_config(entity_id: UUID, request: Request, space_id: UUID | None = None, tenant: str = Depends(tenant_id)) -> EntityConfigResponse:
    require_role(request, {"owner"}); _allow_persistent(request, tenant)
    if request.app.state.store is None:
        if _memory_entity(request, tenant, entity_id) is None: raise HTTPException(404, "Entity not found")
        rows = [row for (candidate, _), row in request.app.state.entity_configs.items() if candidate == entity_id and (space_id is None or row["space_id"] == space_id)]
    else:
        async with request.app.state.store.sessions() as session:
            if await _db_entity(session, tenant, entity_id) is None: raise HTTPException(404, "Entity not found")
            query = select(entity_config).join(entities).where(entities.c.tenant_id == tenant, entity_config.c.entity_id == str(entity_id))
            if space_id is not None: query = query.where(entity_config.c.space_id == str(space_id))
            rows = list((await session.execute(query.order_by(entity_config.c.space_id))).mappings())
    if len(rows) != 1: raise HTTPException(404, "Entity config not found")
    row = rows[0]; return EntityConfigResponse(id=UUID(str(row["id"])), entity_id=UUID(str(row["entity_id"])), space_id=UUID(str(row["space_id"])), factor_map=dict(row["factor_map"]), extractor_version=row["extractor_version"], created_at=row["created_at"], updated_at=row["updated_at"])


@router.put("/spaces/{space_id}/entity-config", response_model=MapView)
async def put_map(space_id: UUID, payload: MapIn, request: Request, tenant: str = Depends(tenant_id)) -> MapView:
    require_role(request, {"owner"}); _allow_persistent(request, tenant)
    if request.app.state.store is None:
        space = request.app.state.spaces.get((tenant, space_id))
        if space is None: raise HTTPException(404, "Space not found")
        definition = payload.model_dump(mode="json"); compile_map(definition, space.config.categories, space.config.factors)
        previous = request.app.state.entity_maps.get((tenant, space_id))
        if previous is not None and int(previous.get("revision", 0)) > 0:
            raise HTTPException(409, "The first factor map is immutable")
        revision = 1
        request.app.state.entity_maps[tenant, space_id] = {"revision": revision, "definition": definition}; return MapView(**definition, revision=revision)
    async with request.app.state.store.space_write(tenant) as session:
        space = await _db_space(session, tenant, space_id)
        if space is None: raise HTTPException(404, "Space not found")
        definition = payload.model_dump(mode="json"); compile_map(definition, _space_categories(space), _space_factors(space))
        current = await session.scalar(select(entity_maps.c.revision).where(entity_maps.c.space_id == str(space_id)).order_by(entity_maps.c.revision.desc())) or 0
        if int(current) > 0:
            raise HTTPException(409, "The first factor map is immutable")
        revision = 1; await session.execute(insert(entity_maps).values(space_id=str(space_id), revision=revision, definition=definition, created_at=_now())); return MapView(**definition, revision=revision)


@router.get("/spaces/{space_id}/entity-config", response_model=MapView)
async def get_map(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> MapView:
    require_role(request, {"owner"}); _allow_persistent(request, tenant)
    if request.app.state.store is None:
        row = request.app.state.entity_maps.get((tenant, space_id))
        if row is None: raise HTTPException(404, "Entity map not found")
        return MapView(**row["definition"], revision=row["revision"])
    async with request.app.state.store.sessions() as session:
        row = (await session.execute(select(entity_maps).join(spaces).where(spaces.c.tenant_id == tenant, entity_maps.c.space_id == str(space_id)).order_by(entity_maps.c.revision.desc()).limit(1))).mappings().first()
    if row is None: raise HTTPException(404, "Entity map not found")
    return MapView(**row["definition"], revision=row["revision"])
