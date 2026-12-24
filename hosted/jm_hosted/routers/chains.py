"""Owner-managed decision-space graph. Graph edits take the tenant lifecycle fence."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AwareDatetime, Field, field_validator
from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import gated
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.db.models import chain_propagation_log as log, decision_chains as chains, spaces
from jm_hosted.models import SpaceCreate, Wire

router = APIRouter(tags=["Decision chaining"])
OUTCOME_FIELDS = {"outcome_quality", "confirmed"}


class ChainIn(Wire):
    target_space_id: UUID
    factor_mapping: dict[str, str] = Field(min_length=1, max_length=64)
    propagation_mode: Literal["on_verify"] = "on_verify"


def utc(value: datetime | None) -> datetime | None:
    # SQLite returns naive values for UTC columns. Keep the API timezone-aware.
    return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


class Chain(Wire):
    chain_id: UUID
    source_space_id: UUID
    target_space_id: UUID
    factor_mapping: dict[str, str]
    propagation_mode: Literal["on_verify"]
    created_at: AwareDatetime

    _created_utc = field_validator("created_at", mode="before")(utc)


class MonitoredChain(Chain):
    target_name: str
    propagation_count: int
    last_propagated_at: AwareDatetime | None

    _last_utc = field_validator("last_propagated_at", mode="before")(utc)


class ChainList(Wire):
    chains: list[MonitoredChain]


class Event(Wire):
    chain_id: UUID
    target_space_id: UUID
    receipt_id: UUID
    propagated_at: AwareDatetime

    _propagated_utc = field_validator("propagated_at", mode="before")(utc)
    factors_written: dict[str, float]
    status: Literal["success", "failed"]
    error_detail: str | None


class History(Wire):
    events: list[Event]


@asynccontextmanager
async def connection(request: Request, tenant: str, *, edit: bool = False) -> AsyncIterator[AsyncSession | None]:
    require_role(request, {"owner"})
    store = request.app.state.store
    if store is None:
        with request.app.state.write_lock:
            yield None
    elif edit:
        async with store.space_write(tenant, exclusive=True) as session:
            yield session
    else:
        async with store.sessions() as session:
            yield session


async def config(request: Request, session: AsyncSession | None, tenant: str, space: UUID,
                 *, target: bool = False) -> SpaceCreate:
    if session is None:
        for (owner, key), value in request.app.state.spaces.items():
            if key == space and (owner == tenant or target):
                if owner != tenant:
                    raise HTTPException(403, "Target belongs to another tenant")
                return SpaceCreate.model_validate(value.config)
    else:
        row = (await session.execute(select(spaces.c.tenant_id, spaces.c.config).where(
            spaces.c.id == str(space), spaces.c.deleted_at.is_(None)))).first()
        if row and str(row.tenant_id) == tenant:
            return SpaceCreate.model_validate(row.config)
        if row and target:
            raise HTTPException(403, "Target belongs to another tenant")
    raise HTTPException(404, "Space not found")


def validate_edges(source: str, target: str, edges: Iterable[tuple[str, str]]) -> None:
    children: dict[str, set[str]] = defaultdict(set)
    for parent, child in edges:
        children[parent].add(child)
    if target in children[source]:
        raise HTTPException(409, "Chain already exists")
    pending = [target]
    seen: set[str] = set()
    while pending:
        node = pending.pop()
        if node == source:
            raise HTTPException(422, "Chain would create a cycle")
        if node not in seen:
            seen.add(node)
            pending.extend(children[node] - seen)


def public_chain(row: Any) -> dict[str, Any]:
    return {**{k: row[k] for k in ("source_space_id", "target_space_id", "factor_mapping",
                                    "propagation_mode", "created_at")}, "chain_id": row["id"]}


@router.post("/spaces/{space_id}/chain", response_model=Chain, status_code=201,
             dependencies=[Depends(gated("chaining"))])
async def create_chain(space_id: UUID, body: ChainIn, request: Request,
                       tenant: str = Depends(tenant_id)) -> Chain:
    async with connection(request, tenant, edit=True) as session:
        if getattr(request.state, "zdr", False) or tenant in request.app.state.zdr_tenants:
            raise HTTPException(403, "Persistent chaining is unavailable for this tenant")
        source = await config(request, session, tenant, space_id)
        target = await config(request, session, tenant, body.target_space_id, target=True)
        mapping = body.factor_mapping
        # Explicit factor: prefix disambiguates source factors named like outcomes.
        allowed = set(source.factors) | {"factor:" + name for name in source.factors} | OUTCOME_FIELDS
        allowed.update('action:' + action for action in source.actions)
        if set(mapping) - allowed or set(mapping.values()) - set(target.factors):
            raise HTTPException(422, "Mapping must use declared source fields and target factors")
        if len(set(mapping.values())) != len(mapping):
            raise HTTPException(422, "Map each target factor only once")
        src, dst = str(space_id), str(body.target_space_id)
        if session is None:
            edges = [(c["source_space_id"], c["target_space_id"]) for c in request.app.state.decision_chains.values()
                     if c["tenant_id"] == tenant]
        else:
            edges = [(a, b) for a, b in (await session.execute(select(
                chains.c.source_space_id, chains.c.target_space_id).where(chains.c.tenant_id == tenant))).all()]
        validate_edges(src, dst, edges)
        row = dict(id=str(uuid4()), tenant_id=tenant, source_space_id=src, target_space_id=dst,
                   factor_mapping=mapping, propagation_mode=body.propagation_mode, created_at=datetime.now(timezone.utc))
        if session is None:
            request.app.state.decision_chains[row["id"]] = row
        else:
            await session.execute(insert(chains).values(**row))
        return Chain(**public_chain(row))


@router.get("/spaces/{space_id}/chain", response_model=ChainList)
async def list_chains(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> ChainList:
    src = str(space_id)
    async with connection(request, tenant) as session:
        await config(request, session, tenant, space_id)
        items = []
        if session is None:
            for row in request.app.state.decision_chains.values():
                if row["source_space_id"] != src or row["tenant_id"] != tenant:
                    continue
                times = [e["propagated_at"] for e in request.app.state.chain_events.values()
                         if e["original_chain_id"] == row["id"] and e["status"] == "success"]
                name = request.app.state.spaces[tenant, UUID(row["target_space_id"])].config.name
                items.append(MonitoredChain(**public_chain(row), target_name=name,
                    propagation_count=len(times), last_propagated_at=max(times, default=None)))
        else:
            stats = select(log.c.chain_id, func.count().label("count"), func.max(log.c.propagated_at).label("last")).where(
                log.c.tenant_id == tenant, log.c.source_space_id == src, log.c.status == "success").group_by(log.c.chain_id).subquery()
            rows = await session.execute(select(chains, spaces.c.name, stats.c.count, stats.c.last)
                .join(spaces, spaces.c.id == chains.c.target_space_id).outerjoin(stats, stats.c.chain_id == chains.c.id)
                .where(chains.c.source_space_id == src, chains.c.tenant_id == tenant).order_by(chains.c.created_at, chains.c.id))
            for record in rows.mappings():
                items.append(MonitoredChain(**public_chain(record), target_name=record["name"],
                    propagation_count=record["count"] or 0, last_propagated_at=record["last"]))
        return ChainList(chains=items)


@router.get("/spaces/{space_id}/chain/history", response_model=History)
async def history(space_id: UUID, request: Request, limit: int = Query(20, ge=1, le=200),
                  tenant: str = Depends(tenant_id)) -> History:
    async with connection(request, tenant) as session:
        await config(request, session, tenant, space_id)
        rows: Iterable[Any]
        if session is None:
            rows = sorted((e for e in request.app.state.chain_events.values()
                           if e["source_space_id"] == str(space_id) and e["tenant_id"] == tenant),
                          key=lambda e: (e["propagated_at"], e["id"]), reverse=True)[:limit]
        else:
            rows = (await session.execute(select(log).where(log.c.tenant_id == tenant, log.c.source_space_id == str(space_id))
                    .order_by(log.c.propagated_at.desc(), log.c.id.desc()).limit(limit))).mappings().all()
        return History(events=[Event(chain_id=e["original_chain_id"], receipt_id=e["source_receipt_id"],
            **{k: e[k] for k in ("target_space_id", "propagated_at", "factors_written", "status", "error_detail")}) for e in rows])


@router.delete("/spaces/{space_id}/chain/{chain_id}", status_code=204,
               dependencies=[Depends(gated("chaining"))])
async def delete_chain(space_id: UUID, chain_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> Response:
    async with connection(request, tenant, edit=True) as session:
        await config(request, session, tenant, space_id)
        if session is None:
            row = request.app.state.decision_chains.get(str(chain_id))
            if row is None or row["source_space_id"] != str(space_id) or row["tenant_id"] != tenant:
                raise HTTPException(404, "Chain not found")
            del request.app.state.decision_chains[str(chain_id)]
        else:
            removed = await session.scalar(delete(chains).where(chains.c.id == str(chain_id),
                chains.c.source_space_id == str(space_id), chains.c.tenant_id == tenant).returning(chains.c.id))
            if removed is None:
                raise HTTPException(404, "Chain not found")
    return Response(status_code=204)
