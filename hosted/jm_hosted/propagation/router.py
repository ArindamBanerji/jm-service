"""Owner rule API factory. The join supplies the current space's field capability."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from jm_hosted._typing import Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Integer, func, insert, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.safety.entity_keys import read_cursor, seal, sign_cursor
from .engine import Fields, admitted, decode_rule
from .rules import Rule
from .schema_027 import effects, rules


class RuleWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    definition: Rule
    enabled: bool = True
    id: UUID | None = None
    prior_version: int = Field(default=0, ge=0)


async def install(
    s: AsyncSession, tenant: str, space: str, author: str, body: RuleWrite, fields: Fields
) -> dict[str, Any]:
    if not await admitted(s, tenant, space):
        raise HTTPException(404, "Unavailable space")
    rule = body.definition
    if not rule.permits(fields):
        raise HTTPException(403, "Rule exceeds field grant")
    # A reserved derived field retains its reduction semantics across rule versions.
    prior = (
        (
            await s.execute(
                select(rules)
                .where(
                    rules.c.space_id == space,
                    rules.c.target_type == rule.target_type,
                    rules.c.target_field == rule.target_field,
                )
                .limit(1)
            )
        )
        .mappings()
        .first()
    )
    if prior is not None:
        other = decode_rule(prior)
        if (other.rule_type, other.reducer, other.empty) != (rule.rule_type, rule.reducer, rule.empty):
            raise HTTPException(409, "Incompatible derived field definition")
    ident = str(body.id or uuid4())
    previous = await s.scalar(
        select(rules.c.version)
        .where(rules.c.space_id == space, rules.c.id == ident)
        .order_by(rules.c.version.desc())
        .limit(1)
    )
    if (previous or 0) != body.prior_version:
        raise HTTPException(409, "Stale rule version")
    version = body.prior_version + 1
    await s.execute(
        update(rules)
        .where(rules.c.space_id == space, rules.c.id == ident, rules.c.enabled.is_(True))
        .values(enabled=False, retired_at=datetime.now(timezone.utc))  # TIMING-SAFE: server-owned UTC timestamp
    )
    definition = rule.model_dump()
    await s.execute(
        insert(rules).values(
            space_id=space,
            id=ident,
            version=version,
            author=author,
            tenant_id=tenant,
            enabled=body.enabled,
            source_type=rule.trigger_entity_type,
            source_field=rule.trigger_field,
            target_type=rule.target_type,
            target_field=rule.target_field,
            definition=seal(definition, tenant, f"prop.rule.{ident}.{version}"),
        )
    )
    return dict(id=ident, version=version, enabled=body.enabled, definition=definition)


def build_router(grant: Callable[[Request, str, str], Fields]) -> APIRouter:
    router = APIRouter()
    path = "/spaces/{space_id}/propagation-rules"

    @router.post(path, status_code=201)
    async def create(
        space_id: UUID, body: RuleWrite, request: Request, tenant: str = Depends(tenant_id)
    ) -> dict[str, Any]:
        require_role(request, {"owner"})
        async with request.app.state.store.space_write(tenant) as s:
            return await install(
                s,
                tenant,
                str(space_id),
                str(request.state.key_id),
                body,
                grant(request, tenant, str(space_id)),
            )

    @router.get("/spaces/{space_id}/propagation")
    @router.get(path)
    async def listing(
        space_id: UUID,
        request: Request,
        tenant: str = Depends(tenant_id),
        enabled: bool | None = None,
        cursor: str | None = None,
        limit: int = Query(50, ge=1, le=100),
    ) -> dict[str, Any]:
        require_role(request, {"owner"})
        scope = f"propagation-rules:{space_id}:{enabled}"
        async with request.app.state.store.space_write(tenant) as s:
            if not await admitted(s, tenant, str(space_id)):
                raise HTTPException(404, "Unavailable space")
            q = select(rules).where(rules.c.space_id == str(space_id))
            if enabled is not None:
                q = q.where(rules.c.enabled == enabled)
            if cursor:
                try:
                    c = read_cursor(cursor, tenant=tenant, scope=scope)
                    q = q.where(
                        (rules.c.id > c["id"]) | ((rules.c.id == c["id"]) & (rules.c.version > c["v"]))
                    )
                except (ValueError, KeyError):
                    raise HTTPException(422, "Invalid cursor") from None
            rows = list(
                (await s.execute(q.order_by(rules.c.id, rules.c.version).limit(limit + 1))).mappings()
            )
            page = rows[:limit]
            # Count distinct source events. One event can have many effects of this rule.
            totals = {}
            if page:
                counts = (
                    select(
                        effects.c.rule,
                        effects.c.version,
                        effects.c.event,
                        func.max((effects.c.status == "pending").cast(Integer)).label("pending"),
                    )
                    .where(
                        effects.c.space_id == str(space_id),
                        tuple_(effects.c.rule, effects.c.version).in_(
                            [(r["id"], r["version"]) for r in page]
                        ),
                    )
                    .group_by(effects.c.rule, effects.c.version, effects.c.event)
                    .subquery()
                )
                totals = {
                    (row.rule, row.version): (row.total - row.pending, row.pending)
                    for row in await s.execute(
                        select(
                            counts.c.rule,
                            counts.c.version,
                            func.count().label("total"),
                            func.sum(counts.c.pending).label("pending"),
                        ).group_by(counts.c.rule, counts.c.version)
                    )
                }
            return dict(
                items=[
                    dict(
                        id=r["id"],
                        version=r["version"],
                        enabled=r["enabled"],
                        final_count=totals.get((r["id"], r["version"]), (0, 0))[0],
                        in_flight_count=totals.get((r["id"], r["version"]), (0, 0))[1],
                        definition=decode_rule(r).model_dump(),
                    )
                    for r in page
                ],
                next_cursor=sign_cursor(
                    dict(tenant=tenant, scope=scope, id=page[-1]["id"], v=page[-1]["version"])
                )
                if len(rows) > limit
                else None,
            )

    @router.delete(path + "/{rule_id}", status_code=204)
    async def retire(
        space_id: UUID, rule_id: UUID, request: Request, tenant: str = Depends(tenant_id)
    ) -> Response:
        require_role(request, {"owner"})
        async with request.app.state.store.space_write(tenant) as s:
            if not await admitted(s, tenant, str(space_id)):
                raise HTTPException(404, "Unavailable space")
            known = (rules.c.space_id == str(space_id), rules.c.id == str(rule_id))
            if await s.scalar(select(rules.c.id).where(*known).limit(1)) is None:
                raise HTTPException(404, "Unknown rule")
            await s.execute(
                update(rules)
                .where(*known, rules.c.enabled.is_(True))
                .values(enabled=False, retired_at=datetime.now(timezone.utc))  # TIMING-SAFE: server-owned UTC timestamp
            )
        return Response(status_code=204)

    return router
