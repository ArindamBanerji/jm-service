"""Database adapter for the 028 registry and authenticated scorer partitions."""

from __future__ import annotations
from typing import Any
from uuid import uuid4
import numpy as np
import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from jm_hosted.agents.security import checkpoint_mac, state_hash, verify_checkpoint
from jm_hosted.config import Settings
from jm_hosted.db.models import (
    api_keys,
    decisions,
    entities,
    entity_maps,
    json_type,
    timestamp,
    uuid_type,
)
from jm_hosted.models import SpaceCreate
from jm_hosted.scoring.checkpoint import capture, mac, restore
from jm_hosted.scoring.scorer_wrapper import build_scorer


def projection(table_name: str, **spec: Any) -> Any:
    return sa.table(table_name, *(sa.column(k, t) for k, t in spec.items()))


registry = projection(
    "agent_registry",
    tenant_id=uuid_type,
    space_id=uuid_type,
    agent_id=uuid_type,
    name=sa.String,
    description=sa.String,
    allowed_entity_types=json_type,
    allowed_categories=json_type,
    read_fields=json_type,
    gate_overrides=json_type,
    status=sa.String,
    revision=sa.BigInteger,
    retired_at=timestamp,
)
credentials = projection(
    "agent_credentials",
    tenant_id=uuid_type,
    space_id=uuid_type,
    agent_id=uuid_type,
    key_id=uuid_type,
    role=sa.String,
    can_verify=sa.Boolean,
    active=sa.Boolean,
    retired_at=timestamp,
)
parts = projection(
    "agent_partitions",
    id=uuid_type,
    tenant_id=uuid_type,
    space_id=uuid_type,
    agent_id=uuid_type,
    epoch=sa.Integer,
    map_revision=sa.BigInteger,
    prior_identity=sa.String,
    cold_checkpoint=json_type,
    live_checkpoint=json_type,
    checkpoint_mac=sa.String,
    scorer_revision=sa.BigInteger,
    issued_count=sa.BigInteger,
    verified_count=sa.BigInteger,
    revision=sa.BigInteger,
)


async def actor(
    s: AsyncSession,
    tenant: str,
    space: str,
    key: str | None,
    claimed: str | None,
    category: str,
    *,
    enabled: bool,
    verify: bool = False,
    read: bool = False,
) -> Any:
    bound = None
    if key:
        bound = (
            (
                await s.execute(
                    sa.select(credentials)
                    .filter_by(tenant_id=tenant, key_id=key)
                    .order_by((credentials.c.space_id == space).desc())
                    .limit(1)
                )
            )
            .mappings()
            .first()
        )
    if not bound:
        if claimed and await s.scalar(
            sa.select(registry.c.agent_id).filter_by(space_id=space, agent_id=claimed)
        ):
            raise HTTPException(403, "Agent credential required")
        return None  # Unbound v2 attribution remains global.
    if (
        not enabled
        or not bound["active"]
        or bound["space_id"] != space
        or bound["agent_id"] != claimed
        or (not verify and not read and bound["role"] != "scorer")
        or (verify and not bound["can_verify"])
    ):
        raise HTTPException(403, "Credential outside authorized scope")
    row = (
        (
            await s.execute(
                sa.select(registry).filter_by(
                    tenant_id=tenant, space_id=space, agent_id=claimed, status="active"
                )
            )
        )
        .mappings()
        .first()
    )
    if not row or category not in row["allowed_categories"]:
        raise HTTPException(403, "Agent category unavailable")
    return row


async def check_inputs(
    s: AsyncSession, tenant: str, space: str, agent: Any, snapshot: Any, factors: Any
) -> None:
    if snapshot is None:
        if "raw" not in agent["allowed_entity_types"] or not set(factors or {}) <= set(
            agent["read_fields"]
        ):
            raise HTTPException(403, "Raw factors outside agent scope")
        return
    subjects = {str(snapshot.entity_id), *(str(p) for _, p, _ in snapshot.dependencies)}
    from .integration import source_lineage, contributors
    from jm_hosted.propagation.schema_027 import rules

    lineage = source_lineage(space, subjects)
    denied = (
        sa.select(rules.c.id)
        .join(
            lineage,
            (rules.c.id == lineage.c.rule) & (rules.c.version == lineage.c.version),
        )
        .where(
            rules.c.space_id == space,
            (~rules.c.source_type.in_(agent["allowed_entity_types"]))
            | (~rules.c.source_field.in_(agent["read_fields"])),
        )
        .limit(1)
    )
    if await s.scalar(denied):
        raise HTTPException(403, "Derived field outside agent scope")
    upstream = contributors(tenant, space, lineage)
    for kind, st in await s.execute(
        sa.select(entities.c.entity_type, entities.c.state).where(
            entities.c.tenant_id == tenant,
            entities.c.space_id == space,
            (entities.c.id.in_(subjects) | entities.c.id.in_(upstream)),
        )
    ):
        from jm_hosted.safety.entity_keys import open_sealed

        visible = open_sealed(st, tenant, "entity.state")
        if kind not in agent["allowed_entity_types"] or not set(visible) <= set(
            agent["read_fields"]
        ):
            raise HTTPException(403, "Entity fields outside agent scope")


async def partition(
    s: AsyncSession,
    config: SpaceCreate,
    agent: Any,
    epoch: Any,
    map_revision: int | None,
    settings: Settings,
    *,
    create: bool,
) -> tuple[Any, Any, Any]:
    if not epoch:
        raise HTTPException(409, "An active epoch is required for partition scoring")
    space, tenant = agent["space_id"], agent["tenant_id"]
    if map_revision is None:
        map_revision = await s.scalar(
            sa.select(sa.func.max(entity_maps.c.revision)).where(
                entity_maps.c.space_id == space
            )
        )
    if map_revision is None:
        raise HTTPException(409, "A published map is required for partition scoring")
    key = dict(
        tenant_id=tenant,
        space_id=space,
        agent_id=agent["agent_id"],
        epoch=epoch["epoch"],
        map_revision=map_revision,
    )
    if any(
        list(epoch[k]) != list(getattr(config, k))
        for k in ("actions", "categories", "factors")
    ):
        raise HTTPException(409, "Partition axes differ from issued axes")
    prior = np.asarray(epoch["prior"], dtype=float).ravel().tolist()
    cold = build_scorer(config.model_copy(update={"prior": prior}))
    live = build_scorer(config.model_copy(update={"prior": prior}))
    identity = state_hash(prior)
    scope = dict(**key, prior_identity=identity)
    row = (
        (await s.execute(sa.select(parts).filter_by(**key).with_for_update()))
        .mappings()
        .first()
    )
    if row is None:
        if not create:
            raise HTTPException(503, "Issued partition is unavailable")
        state = capture(live, 0)
        state["key_version"] = settings.zdr_key_version
        sig = checkpoint_mac(
            state, **scope, secret=settings.master_secret(settings.zdr_key_version)
        )
        row = (
            (
                await s.execute(
                    sa.insert(parts)
                    .values(
                        id=str(uuid4()),
                        **scope,
                        cold_checkpoint=capture(cold, 0),
                        live_checkpoint=state,
                        checkpoint_mac=sig,
                    )
                    .returning(*parts.c)
                )
            )
            .mappings()
            .one()
        )
    state = row["live_checkpoint"]
    try:
        secret = settings.master_secret(state["key_version"])
        verify_checkpoint(state, row["checkpoint_mac"], **scope, secret=secret)
        if row["prior_identity"] != identity or row["cold_checkpoint"] != capture(
            cold, 0
        ):
            raise ValueError
        restore(
            live,
            state,
            mac(state, tenant, space, secret),
            tenant,
            space,
            row["scorer_revision"],
            secret,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(503, "Partition integrity check failed") from exc
    return row, cold, live


async def learn(s: AsyncSession, row: Any, scorer: Any, settings: Settings) -> int:
    rev = row["scorer_revision"] + 1
    state = capture(scorer, rev)
    state["key_version"] = settings.zdr_key_version
    scope = {
        k: row[k]
        for k in (
            "tenant_id",
            "space_id",
            "agent_id",
            "epoch",
            "map_revision",
            "prior_identity",
        )
    }
    sig = checkpoint_mac(
        state, **scope, secret=settings.master_secret(settings.zdr_key_version)
    )
    changed = await s.scalar(
        sa.update(parts)
        .where(parts.c.id == row["id"], parts.c.scorer_revision == rev - 1)
        .values(
            live_checkpoint=state,
            checkpoint_mac=sig,
            scorer_revision=rev,
            revision=parts.c.revision + 1,
        )
        .returning(parts.c.id)
    )
    if not changed:
        raise HTTPException(409, "Partition changed")
    return int(rev)
