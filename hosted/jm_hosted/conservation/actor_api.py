"""Durable management of 028 actors for the DB-backed pilot."""

from __future__ import annotations
from jm_hosted.scoring.scorer_wrapper import tensor
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4
import numpy as np
from fastapi import APIRouter, HTTPException
from jm_hosted._typing import Request
from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from jm_hosted.agents.router import AgentBody, AgentPatchBody, CredentialBody
from jm_hosted.db.models import api_keys, decisions, entity_epochs, spaces, tenants
from jm_hosted.routers.admin import _store
from jm_hosted.auth import require_role
from . import partitions as db
from .schema import members

router = APIRouter()
PATH = "/spaces/{space_id}/agents"


def context(request: Request) -> str:
    if not request.app.state.settings.jm_v3_agents or not getattr(
        request.state, "tenant_id", None
    ):
        raise HTTPException(404, "Agent service unavailable")
    return str(request.state.tenant_id)


async def owned(s: AsyncSession, tenant: str, space: str) -> Any:
    value = (
        (
            await s.execute(
                select(spaces)
                .filter_by(id=space, tenant_id=tenant, deleted_at=None)
                .with_for_update()
            )
        )
        .mappings()
        .first()
    )
    if not value:
        raise HTTPException(404, "Space unavailable")
    return value


def validate(data: dict[str, Any], config: dict[str, Any]) -> None:
    if (
        set(data["allowed_categories"]) - set(config["categories"])
        or set(data["allowed_entity_types"])
        - {"raw", "project", "customer", "person", "system", "initiative"}
        or set(data["gate_overrides"]) - set(data["allowed_categories"])
        or any(v < 0 for v in data["gate_overrides"].values())
        or len(data["read_fields"]) > 256
    ):
        raise HTTPException(422, "Invalid agent scope")


@router.post(PATH, status_code=201)
async def register(space_id: UUID, body: AgentBody, request: Request) -> dict[str, Any]:
    tenant = context(request)
    require_role(request, {"owner"})
    async with _store(request).space_write(tenant) as s:
        space = await owned(s, tenant, str(space_id))
        if (
            await s.scalar(
                select(func.count())
                .select_from(db.registry)
                .where(
                    db.registry.c.space_id == str(space_id),
                    db.registry.c.status != "retired",
                )
            )
            or 0
        ) >= 64:
            raise HTTPException(409, "Agent limit reached")
        if await s.scalar(
            select(db.registry.c.agent_id).where(
                db.registry.c.space_id == str(space_id),
                db.registry.c.status != "retired",
                db.registry.c.name == body.name,
            )
        ):
            raise HTTPException(409, "Duplicate name")
        if await s.scalar(select(tenants.c.zdr).where(tenants.c.id == tenant)):
            raise HTTPException(403, "Agent storage unavailable for ZDR")
        data = body.model_dump(mode="json")
        validate(data, space["config"])
        row = (
            (
                await s.execute(
                    insert(db.registry)
                    .values(
                        **data,
                        tenant_id=tenant,
                        space_id=str(space_id),
                        agent_id=str(uuid4()),
                    )
                    .returning(*db.registry.c)
                )
            )
            .mappings()
            .one()
        )
        return dict(row)


@router.get(PATH)
async def listing(space_id: UUID, request: Request) -> dict[str, Any]:
    tenant = context(request)
    require_role(request, {"owner"})
    async with _store(request).sessions() as s:
        rows = (
            await s.execute(
                select(db.registry)
                .where(
                    db.registry.c.tenant_id == tenant,
                    db.registry.c.space_id == str(space_id),
                    db.registry.c.status != "retired",
                )
                .order_by(db.registry.c.agent_id)
                .limit(64)
            )
        ).mappings()
        return {"items": [dict(r) for r in rows]}


@router.patch(PATH + "/{agent_id}")
async def patch(
    space_id: UUID, agent_id: UUID, body: AgentPatchBody, request: Request
) -> dict[str, Any]:
    tenant = context(request)
    require_role(request, {"owner"})
    async with _store(request).space_write(tenant) as s:
        space = await owned(s, tenant, str(space_id))
        key = dict(tenant_id=tenant, space_id=str(space_id), agent_id=str(agent_id))
        prior = (
            (await s.execute(select(db.registry).filter_by(**key))).mappings().first()
        )
        if not prior or prior["status"] == "retired":
            raise HTTPException(404, "Agent unavailable")
        if prior["revision"] != body.expected_revision:
            raise HTTPException(409, "Stale agent revision")
        data = body.model_dump(
            mode="json", exclude_none=True, exclude={"expected_revision"}
        )
        validate({**prior, **data}, space["config"])
        if data.get("status", "active") not in {"suspended", "active", "retired"}:
            raise HTTPException(422, "Invalid status")
        if data.get("status") == "retired":
            data["retired_at"] = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
            await s.execute(
                update(db.credentials).filter_by(**key).values(active=False)
            )
        row = (
            (
                await s.execute(
                    update(db.registry)
                    .filter_by(**key)
                    .values(**data, revision=prior["revision"] + 1)
                    .returning(*db.registry.c)
                )
            )
            .mappings()
            .one()
        )
        return dict(row)


@router.post(PATH + "/{agent_id}/credentials", status_code=201)
async def bind(
    space_id: UUID, agent_id: UUID, body: CredentialBody, request: Request
) -> dict[str, Any]:
    tenant = context(request)
    require_role(request, {"owner"})
    async with _store(request).space_write(tenant) as s:
        await owned(s, tenant, str(space_id))
        key = dict(tenant_id=tenant, space_id=str(space_id), agent_id=str(agent_id))
        if not await s.scalar(
            select(db.registry.c.agent_id).filter_by(**key, status="active")
        ):
            raise HTTPException(404, "Agent unavailable")
        try:
            kid = str(UUID(body.key_id))
        except ValueError:
            raise HTTPException(422, "Invalid key ID") from None
        role = await s.scalar(
            select(api_keys.c.role)
            .filter_by(id=kid, tenant_id=tenant, revoked_at=None)
            .with_for_update()
        )
        if (
            role not in {"scorer", "verifier"}
            or role != body.role
            or body.can_verify
            and role != "verifier"
        ):
            raise HTTPException(403, "Credential role or scope mismatch")
        if await s.scalar(
            select(db.credentials.c.agent_id).filter_by(tenant_id=tenant, key_id=kid)
        ):
            raise HTTPException(409, "Credential already bound")
        await s.execute(
            insert(db.credentials).values(
                **key, key_id=kid, role=role, can_verify=body.can_verify
            )
        )
        return dict(**key, key_id=kid, role=role, can_verify=body.can_verify)


async def readable(
    s: AsyncSession,
    request: Request,
    tenant: str,
    space: str,
    ident: str,
    category: str,
) -> Any:
    if request.state.key_role != "owner":
        await db.actor(
            s,
            tenant,
            space,
            request.state.key_id,
            ident,
            category,
            enabled=True,
            read=True,
        )
    row = (
        (
            await s.execute(
                select(db.registry).filter_by(
                    tenant_id=tenant, space_id=space, agent_id=ident
                )
            )
        )
        .mappings()
        .first()
    )
    if not row or category not in row["allowed_categories"]:
        raise HTTPException(404, "Category unavailable")
    return row


@router.get(PATH + "/{agent_id}/gate")
async def agent_gate(
    space_id: UUID, agent_id: UUID, category: str, request: Request
) -> dict[str, Any]:
    tenant = context(request)
    async with _store(request).sessions() as s:
        a = await readable(s, request, tenant, str(space_id), str(agent_id), category)
        row = (
            (
                await s.execute(
                    select(members).filter_by(
                        tenant_id=tenant,
                        space_id=str(space_id),
                        partition=str(agent_id),
                        category=category,
                    )
                )
            )
            .mappings()
            .first()
        )
        from jm_hosted.storage.flows import _gate_window
        from jm_hosted.scoring.epochs import active_epoch
        from jm_hosted.scoring.gate import category_gate, autonomy
        from .schema import policy
        from .api import summary

        epoch = await active_epoch(s, str(space_id))
        number = epoch["epoch"] if epoch else 0
        issued, finals, basis = await _gate_window(
            s,
            tenant,
            space_id,
            category,
            number,
            partition=str(agent_id),
            isolated=True,
        )
        local_gate = category_gate(category, issued, finals, basis)
        local = local_gate.status == "OPEN" and local_gate.verified >= a[
            "gate_overrides"
        ].get(category, 20)
        space_window = await _gate_window(s, tenant, space_id, category, number)
        space_gate = category_gate(category, *space_window)
        act_enabled = str(space_id) in request.app.state.settings.jm_v3_act_spaces
        eligible = (
            local
            and a["status"] == "active"
            and autonomy(
                local_gate, sum(x == "CONFIRM" for x in finals.values()), act_enabled
            )
            == "ACT"
            and autonomy(
                space_gate,
                sum(x == "CONFIRM" for x in space_window[1].values()),
                act_enabled,
            )
            == "ACT"
        )
        p = (
            (await s.execute(select(policy).filter_by(tenant_id=tenant)))
            .mappings()
            .first()
        )
        reasons = [] if eligible else ["local_veto"]
        if p and p["enabled"]:
            totals = await summary(s, p, datetime.now(timezone.utc).date())  # TIMING-SAFE: server-owned UTC timestamp
            reasons.extend(totals["reason_codes"])
            if not row or not row["locally_open"]:
                reasons.append("member_closed")
            elif row["reason"]:
                reasons.append(row["reason"])
        return dict(
            agent_id=agent_id,
            category=category,
            minimum_verified=a["gate_overrides"].get(category, 20),
            status="OPEN" if local else "CLOSED",
            local=local,
            verified=local_gate.verified,
            effective=not reasons,
            reason_codes=reasons,
        )


@router.get(PATH + "/{agent_id}/importance")
async def importance(
    space_id: UUID, agent_id: UUID, category: str, request: Request
) -> dict[str, Any]:
    tenant = context(request)
    async with _store(request).sessions() as s:
        await readable(s, request, tenant, str(space_id), str(agent_id), category)
        row = (
            (
                await s.execute(
                    select(db.parts)
                    .join(
                        entity_epochs,
                        (entity_epochs.c.space_id == db.parts.c.space_id)
                        & (entity_epochs.c.epoch == db.parts.c.epoch),
                    )
                    .where(
                        entity_epochs.c.state == "active",
                        db.parts.c.tenant_id == tenant,
                        db.parts.c.space_id == str(space_id),
                        db.parts.c.agent_id == str(agent_id),
                    )
                    .order_by(db.parts.c.map_revision.desc())
                    .limit(1)
                )
            )
            .mappings()
            .first()
        )
        if not row:
            return dict(agent_id=agent_id, factors=[], decisions_analyzed=0)
        from jm_hosted.models import SpaceCreate

        config = SpaceCreate.model_validate(
            await s.scalar(
                select(spaces.c.config).filter_by(id=str(space_id), tenant_id=tenant)
            )
        )
        epoch = (
            (
                await s.execute(
                    select(entity_epochs).filter_by(
                        space_id=str(space_id), epoch=row["epoch"]
                    )
                )
            )
            .mappings()
            .one()
        )
        _, cold, live = await db.partition(
            s,
            config,
            row,
            epoch,
            row["map_revision"],
            request.app.state.settings,
            create=False,
        )
        weights = np.abs(tensor(live) - tensor(cold))[config.categories.index(category)].mean(
            axis=0
        )
        sample = (
            select(decisions.c.receipt_id)
            .filter_by(
                tenant_id=tenant,
                space_id=str(space_id),
                category=category,
                partition_agent_id=str(agent_id),
                epoch=row["epoch"],
            )
            .order_by(decisions.c.scored_at.desc(), decisions.c.receipt_id.desc())
            .limit(100)
        )
        count = await s.scalar(select(func.count()).select_from(sample.subquery()))
        return dict(
            agent_id=agent_id,
            epoch=row["epoch"],
            factor_map_revision=row["map_revision"],
            decisions_analyzed=count,
            method="centroid_displacement",
            factors=[
                dict(factor=f, displacement=float(v))
                for f, v in zip(config.factors, weights)
            ],
        )
