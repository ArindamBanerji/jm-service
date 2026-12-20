"""V3 live registration and verify/worker callbacks."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, cast
from uuid import NAMESPACE_URL, uuid5
from fastapi import APIRouter, Depends, HTTPException
from jm_hosted._typing import Request
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from jm_hosted.config import Settings
from jm_hosted.db.models import entities, entity_dependencies
from jm_hosted.entities.entity_models import canonical_state
from jm_hosted.propagation import engine, worker
from jm_hosted.propagation.router import build_router
from jm_hosted.propagation.schema_027 import effects, rules, work
from jm_hosted.safety.entity_keys import open_sealed, seal
from . import api, budget
from .schema import policy


def grant(request: Request, tenant: str, space: str) -> dict[str, set[str]]:
    settings = request.app.state.settings
    if not settings.jm_v3_propagation:
        raise HTTPException(404, "Propagation is disabled")
    return cast(dict[str, set[str]], settings.jm_v3_propagation_fields.get(space, {}))


def routes() -> APIRouter:
    from .actor_api import router as agent_router

    router = APIRouter()
    router.include_router(api.router)
    router.include_router(agent_router)

    def enabled(request: Request) -> None:
        if not request.app.state.settings.jm_v3_propagation:
            raise HTTPException(404, "Propagation is disabled")

    router.include_router(build_router(grant), dependencies=[Depends(enabled)])
    return router


async def final(
    s: AsyncSession,
    settings: Settings,
    row: Any,
    obs: str,
    verdict: str,
    resolved: str | None,
) -> None:
    """Publish only actual verification-derived field changes before committing the receipt."""
    tenant, space, subject = row["tenant_id"], row["space_id"], row["entity_id"]
    if not settings.jm_v3_propagation or not subject or verdict == "NO_LABEL":
        return
    fields = settings.jm_v3_propagation_fields.get(space, {})
    if not fields or not await engine.admitted(s, tenant, space):
        return
    from jm_hosted.scoring.epochs import active_epoch

    epoch = await active_epoch(s, space)
    if row["epoch"] != (epoch["epoch"] if epoch else 0):
        return
    node = await engine.node(s, tenant, space, subject)
    if not node:
        return
    data = open_sealed(node["state"], tenant, "entity.state")
    granted = fields.get(node["entity_type"], set())
    facts = {
        "last_disposition": resolved,
        "resolved_action": resolved,
        "verdict": verdict,
    }
    changed = {
        k: node["revision"] + 1
        for k, v in facts.items()
        if k in granted and data.get(k) != v
    }
    if changed:
        data.update({k: facts[k] for k in changed})
        await s.execute(
            update(entities)
            .where(
                entities.c.id == subject,
                entities.c.space_id == space,
                entities.c.tenant_id == tenant,
            )
            .values(
                state=seal(canonical_state(data), tenant, "entity.state"),
                revision=node["revision"] + 1,
                updated_at=datetime.now(timezone.utc),  # TIMING-SAFE: server-owned UTC timestamp
            )
        )
        await engine.on_final(
            s,
            tenant,
            space,
            row["receipt_id"],
            obs,
            changed,
            fields,
            partition_agent=row["partition_agent_id"],
        )


def source_lineage(space: str, subjects: set[str]) -> Any:
    """Resolve the frozen rule versions that contributed to the scored entity or its linked inputs."""
    e = effects.c
    lineage = (
        select(e.event, e.source, e.parent, e.rule, e.version)
        .where(e.space_id == space, e.target.in_(subjects), e.status == "applied")
        .cte("lineage", recursive=True)
    )
    return lineage.union(
        select(e.event, e.source, e.parent, e.rule, e.version)
        .join(lineage, (e.event == lineage.c.event) & (e.seq == lineage.c.parent))
        .where(e.space_id == space)
    )


def contributors(tenant: str, space: str, lineage: Any) -> Any:
    upstream = (
        select(entity_dependencies.c.source_id)
        .join(work, work.c.receipt_id == entity_dependencies.c.receipt_id)
        .where(
            work.c.tenant_id == tenant,
            work.c.space_id == space,
            work.c.id.in_(select(lineage.c.event)),
        )
    )
    return select(lineage.c.source).union(upstream)


async def record_lineage(
    s: AsyncSession, tenant: str, space: str, ident: str, subjects: set[str]
) -> None:
    """Pin contributor identities for erasure of receipts and subsequent propagation."""
    ids = contributors(tenant, space, source_lineage(space, subjects))
    rows = (
        await s.execute(
            select(entities.c.id, entities.c.revision)
            .where(
                entities.c.tenant_id == tenant,
                entities.c.space_id == space,
                entities.c.id.in_(ids),
            )
            .limit(257)
        )
    ).all()
    if len(rows) > 256:
        raise HTTPException(409, "Entity provenance exceeds the issuance limit")
    if rows:
        await s.execute(
            insert(entity_dependencies),
            [
                dict(
                    tenant_id=tenant,
                    receipt_id=ident,
                    edge_id=str(
                        uuid5(NAMESPACE_URL, f"jm:contributor:{ident}:{row.id}")
                    ),
                    source_id=row.id,
                    source_revision=row.revision,
                    edge_revision=0,
                )
                for row in rows
            ],
        )


async def maintenance(
    store: Any, settings: Settings, worker_id: str, now: datetime
) -> int:
    minute = int(now.timestamp()) // 60
    async with store.sessions() as s:
        tenants = list(
            await s.scalars(
                select(policy.c.tenant_id)
                .where(
                    policy.c.enabled.is_(True),
                    policy.c.evaluated_minute.is_(None)
                    | (policy.c.evaluated_minute < minute),
                )
                .order_by(policy.c.evaluated_minute.nullsfirst(), policy.c.tenant_id)
                .limit(16)
            )
        )
    for tenant in tenants:
        async with store.space_write(tenant) as s:
            await budget.evaluate(s, tenant, now)
    if not settings.jm_v3_propagation:
        return 0
    async with store.space_write() as s:
        lease = await worker.claim(s, worker_id)
    if lease is None:
        return 0
    async with store.space_write() as s:
        space = await s.scalar(select(work.c.space_id).where(work.c.id == lease[0]))
        await worker.process(
            s, *lease, settings.jm_v3_propagation_fields.get(str(space), {})
        )
    return 1
