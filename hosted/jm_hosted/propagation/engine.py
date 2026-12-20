"""Branch hooks. Caller owns the verify/erasure transaction and the admission fence."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from enum import Enum
from math import isfinite
from typing import Any
from fastapi import HTTPException
from sqlalchemy import bindparam, tuple_, delete, insert, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import (
    decisions,
    entities,
    entity_dependencies,
    entity_links,
    observations,
    spaces,
    tenants,
)
from jm_hosted.entities.entity_models import canonical_state
from jm_hosted.entities.relationships import endpoints, lock_graph
from jm_hosted.safety.entity_keys import open_sealed, seal
from jm_hosted.scoring.epochs import active_epoch
from jm_hosted.storage.entity_erasure import barrier
from .rules import Rule
from .schema_027 import cells, effects, rules, work

Fields = Mapping[str, set[str]]


async def admitted(s: AsyncSession, tenant: str, space: str) -> bool:
    await lock_graph(s, tenant)
    space_row = await s.scalar(
        select(spaces.c.id)
        .join(tenants, tenants.c.id == spaces.c.tenant_id)
        .where(
            spaces.c.tenant_id == tenant,
            spaces.c.id == space,
            spaces.c.deleted_at.is_(None),
            tenants.c.zdr.is_(False),
        )
        .with_for_update()
    )
    return space_row is not None and not await barrier(s, space)


def decode_rule(row: Any) -> Rule:
    return Rule.model_validate(
        open_sealed(row["definition"], row["tenant_id"], f"prop.rule.{row['id']}.{row['version']}")
    )


async def node(s: AsyncSession, tenant: str, space: str, ident: str) -> Any:
    return (
        (
            await s.execute(
                select(entities)
                .where(entities.c.tenant_id == tenant, entities.c.space_id == space, entities.c.id == ident)
                .with_for_update()
            )
        )
        .mappings()
        .first()
    )


async def freeze(
    s: AsyncSession,
    tenant: str,
    space: str,
    event: str,
    source: Any,
    changed: Mapping[str, int],
    fields: Fields,
    cap: int,
) -> tuple[list[dict[str, Any]], bool]:
    """Freeze a bounded BFS. Parent sequence numbers encode the original path."""
    root = str(source["id"])
    state = open_sealed(source["state"], tenant, "entity.state")
    frontier: list[tuple[str, str, str, int | None, Any]] = [
        (root, source["entity_type"], f, None, state.get(f))
        for f in sorted(changed)
        if changed[f] == source["revision"] and f in fields.get(source["entity_type"], set())
    ]
    visited = {(root, f) for _, _, f, _, _ in frontier}
    ancestry: dict[int, set[tuple[str, str]]] = {}
    targets: set[str] = set()
    identities: set[tuple[str, str, str]] = set()
    matching: dict[tuple[str, str], list[Any]] = {}
    result: list[dict[str, Any]] = []
    overflow = False
    for depth in range(1, 4):
        following: list[tuple[str, str, str, int | None, Any]] = []
        probes = 0
        for subject, kind, field, parent, value in frontier:
            if (kind, field) not in matching:
                matching[kind, field] = list(
                    (
                        await s.execute(
                            select(rules)
                            .where(
                                rules.c.space_id == space,
                                rules.c.enabled.is_(True),
                                rules.c.source_type == kind,
                                rules.c.source_field == field,
                            )
                            .order_by(rules.c.id)
                            .limit(33)
                        )
                    ).mappings()
                )
            for row in matching[kind, field]:
                rule = decode_rule(row)
                if probes >= 32:
                    return ([], True) if rule.overflow == "reject_on_overflow" else (result, True)
                probes += 1
                if not rule.permits(fields) or (parent is None and rule.contribution(value) is None):
                    continue
                start, end = endpoints(rule.direction)
                edges = (
                    await s.execute(
                        select(entity_links)
                        .join(entities, entities.c.id == entity_links.c[end])
                        .where(
                            entity_links.c.tenant_id == tenant,
                            entities.c.tenant_id == tenant,
                            entities.c.space_id == space,
                            entities.c.entity_type == rule.target_type,
                            entity_links.c[start] == subject,
                            entity_links.c.link_type == rule.target_relationship,
                        )
                        .order_by(entity_links.c.id)
                        .limit(cap + 1)
                    )
                ).mappings()
                for edge in edges:
                    target = str(edge[end])
                    identity = (row["id"], target, rule.target_field)
                    if identity in identities:
                        continue
                    if len(result) == 100 or (target not in targets and len(targets) >= cap):
                        overflow = True
                        if rule.overflow == "reject_on_overflow":
                            return [], True
                        continue
                    identities.add(identity)
                    targets.add(target)
                    seq = len(result)
                    coordinate = (target, rule.target_field)
                    ancestors = ancestry[parent] if parent is not None else {(root, field)}
                    reason = "cycle_or_diamond" if coordinate in ancestors else "pending"
                    result.append(
                        dict(
                            space_id=space,
                            event=event,
                            seq=seq,
                            depth=depth,
                            parent=parent,
                            source=subject,
                            target=target,
                            field=rule.target_field,
                            rule=row["id"],
                            version=row["version"],
                            edge=edge["id"],
                            status=reason,
                            payload=seal({"value": value}, tenant, f"prop.{event}.{seq}"),
                        )
                    )
                    if reason == "pending" and coordinate not in visited:
                        ancestry[seq] = ancestors | {coordinate}
                        visited.add(coordinate)
                        following.append((target, rule.target_type, rule.target_field, seq, None))
        frontier = following
        if not frontier:
            break
    return result, overflow


def stamp(at: datetime, event: str, seq: int) -> list[Any]:
    # SQLite returns naive UTC, PostgreSQL returns aware timestamps.
    return [at.replace(tzinfo=timezone.utc).timestamp() if at.tzinfo is None else at.timestamp(), event, seq]


def accumulate(summary: dict[str, Any], rule: Rule, contribution: Any, watermark: list[Any]) -> Any:
    if rule.rule_type == "copy":
        if watermark >= summary.get("watermark", []):
            summary.update(value=contribution, watermark=watermark)
    else:
        total = summary.get("total", 0) + contribution
        if not isfinite(total) or abs(total) > 2**63 - 1:
            raise ValueError("propagation accumulator overflow")
        count = summary.get("count", 0) + 1
        summary.update(total=total, count=count, value=total / count if rule.reducer == "mean" else total)
    return summary["value"]


def cell_payload(tenant: str, key: tuple[str, str], value: dict[str, Any]) -> dict[str, str]:
    return seal(value, tenant, f"prop.cell.{key[0]}.{key[1]}")


async def materialize(s: AsyncSession, tenant: str, target: Any, field: str, rule: Rule) -> None:
    """Reverse-lineage repair streams surviving contributions only on erasure."""
    state = open_sealed(target["state"], tenant, "entity.state")
    space, ident = target["space_id"], target["id"]
    query = (
        select(effects.c.event, effects.c.seq, effects.c.payload, work.c.observed_at)
        .join(work, work.c.id == effects.c.event)
        .where(
            effects.c.space_id == space,
            effects.c.target == ident,
            effects.c.field == field,
            effects.c.status == "applied",
        )
        .order_by(work.c.observed_at.desc(), work.c.id.desc(), effects.c.seq.desc())
    )
    if rule.rule_type == "copy":
        query = query.limit(1)
    summary: dict[str, Any] = {}
    value: Any = rule.empty if rule.rule_type == "aggregate" else None
    async for row in await s.stream(query):
        contribution = open_sealed(row.payload, tenant, f"prop.{row.event}.{row.seq}")["contribution"]
        value = accumulate(summary, rule, contribution, stamp(row.observed_at, row.event, row.seq))
    where = (cells.c.space_id == space, cells.c.target == ident, cells.c.field == field)
    if summary:
        await s.execute(
            update(cells).where(*where).values(summary=cell_payload(tenant, (ident, field), summary))
        )
    else:
        await s.execute(delete(cells).where(*where))
    if value is None:
        state.pop(field, None)
    else:
        state[field] = value
    await s.execute(
        update(entities)
        .where(entities.c.id == ident, entities.c.space_id == space, entities.c.tenant_id == tenant)
        .values(
            state=seal(canonical_state(state), tenant, "entity.state"),
            revision=entities.c.revision + 1,
            updated_at=datetime.now(timezone.utc),  # TIMING-SAFE: server-owned UTC timestamp
        )
    )


async def apply_page(s: AsyncSession, chain: Any, fields: Fields) -> None:
    """Lock targets in stable order. Batch SQL by table, independently of page width."""
    event, tenant, space = chain["id"], chain["tenant_id"], chain["space_id"]
    # The manifest is immutable, limited to 100 records. Ancestors are needed
    # to revalidate the original edge path on retries at later depths.
    manifest = {
        r["seq"]: r
        for r in (
            await s.execute(select(effects).where(effects.c.event == event).order_by(effects.c.seq))
        ).mappings()
    }
    remaining = [i for i in manifest if i >= chain["cursor"]]
    page = [manifest[i] for i in remaining[:16] if manifest[i]["depth"] == manifest[remaining[0]]["depth"]]
    ids = sorted({p["target"] for p in page})
    nodes = {
        r["id"]: r
        for r in (
            await s.execute(
                select(entities)
                .where(entities.c.tenant_id == tenant, entities.c.space_id == space, entities.c.id.in_(ids))
                .order_by(entities.c.id)
                .with_for_update()
            )
        ).mappings()
    }
    rule_rows = {
        (r["id"], r["version"]): r
        for r in (
            await s.execute(
                select(rules).where(
                    rules.c.space_id == space,
                    tuple_(rules.c.id, rules.c.version).in_(
                        {(p["rule"], p["version"]) for p in manifest.values()}
                    ),
                )
            )
        ).mappings()
    }
    edges = {
        r["id"]: r
        for r in (
            await s.execute(
                select(entity_links).where(
                    entity_links.c.tenant_id == tenant,
                    entity_links.c.id.in_({p["edge"] for p in manifest.values()}),
                )
            )
        ).mappings()
    }
    keys = {(p["target"], p["field"]) for p in page}
    summaries = {
        (r["target"], r["field"]): open_sealed(r["summary"], tenant, f"prop.cell.{r['target']}.{r['field']}")
        for r in (
            await s.execute(
                select(cells).where(
                    cells.c.space_id == space, tuple_(cells.c.target, cells.c.field).in_(keys)
                )
            )
        ).mappings()
    }
    existing = set(summaries)
    changed: set[tuple[str, str]] = set()
    states: dict[str, dict[str, Any]] = {}
    writes = []
    for item in page:
        if item["status"] != "pending":
            continue
        target, field, seq = item["target"], item["field"], item["seq"]
        ctx = f"prop.{event}.{seq}"
        payload = open_sealed(item["payload"], tenant, ctx)
        value = payload["value"]
        ancestor = item
        status = "applied"
        rule = decode_rule(rule_rows[item["rule"], item["version"]])
        while True:
            row = rule_rows[ancestor["rule"], ancestor["version"]]
            definition = decode_rule(row)
            edge = edges.get(ancestor["edge"])
            start, end = endpoints(definition.direction)
            if not row["enabled"] or not definition.permits(fields):
                status = "revoked"
                break
            if edge is None or (edge[start], edge[end], edge["link_type"]) != (
                ancestor["source"],
                ancestor["target"],
                definition.target_relationship,
            ):
                status = "stale_edge"
                break
            if ancestor["parent"] is None:
                break
            ancestor = manifest[ancestor["parent"]]
            if ancestor["status"] != "applied":
                status = "ineligible"
                break
            if ancestor["seq"] == item["parent"]:
                value = open_sealed(ancestor["payload"], tenant, f"prop.{event}.{ancestor['seq']}").get(
                    "output"
                )
        contribution = rule.contribution(value)
        if target not in nodes or nodes[target]["entity_type"] != rule.target_type:
            status = "stale_edge"
        elif status == "applied" and contribution is None:
            status = "ineligible"
        if status == "applied":
            key = (target, field)
            summary = summaries.setdefault(key, {})
            output = accumulate(summary, rule, contribution, stamp(chain["observed_at"], event, seq))
            if target not in states:
                states[target] = open_sealed(nodes[target]["state"], tenant, "entity.state")
            states[target][field] = output
            changed.add(key)
            # Only this observation's contribution may flow to later hops.
            # Forwarding the folded cell would silently add other subjects
            # to the frozen manifest and make their erasure incomplete.
            payload.update(contribution=contribution, output=contribution)
        writes.append(dict(which=seq, new_status=status, envelope=seal(payload, tenant, ctx)))
    if writes:
        await s.execute(
            update(effects)
            .where(effects.c.event == event, effects.c.seq == bindparam("which"))
            .values(status=bindparam("new_status"), payload=bindparam("envelope")),
            writes,
        )
    fresh = [
        dict(space_id=space, target=t, field=f, summary=cell_payload(tenant, (t, f), summaries[t, f]))
        for t, f in sorted(changed - existing)
    ]
    if fresh:
        await s.execute(insert(cells), fresh)
    updates = [
        dict(which=t, path=f, envelope=cell_payload(tenant, (t, f), summaries[t, f]))
        for t, f in sorted(changed & existing)
    ]
    if updates:
        await s.execute(
            update(cells)
            .where(
                cells.c.space_id == space,
                cells.c.target == bindparam("which"),
                cells.c.field == bindparam("path"),
            )
            .values(summary=bindparam("envelope")),
            updates,
        )
    if states:
        await s.execute(
            update(entities)
            .where(
                entities.c.tenant_id == tenant,
                entities.c.space_id == space,
                entities.c.id == bindparam("which"),
            )
            .values(
                state=bindparam("envelope"),
                revision=entities.c.revision + 1,
                updated_at=datetime.now(timezone.utc),  # TIMING-SAFE: server-owned UTC timestamp
            ),
            [
                dict(which=t, envelope=seal(canonical_state(st), tenant, "entity.state"))
                for t, st in sorted(states.items())
            ],
        )
    cursor = page[-1]["seq"] + 1 if page else chain["cursor"]
    await s.execute(
        update(work)
        .where(work.c.id == event)
        .values(
            cursor=cursor,
            attempts=0,
            lease_token=None,
            status="completed" if len(remaining) == len(page) else "queued",
        )
    )


class _ReceiptScope(Enum):
    LEGACY = 0


async def on_final(
    s: AsyncSession,
    tenant: str,
    space: str,
    receipt: str,
    observation: str,
    changed_fields: Mapping[str, int],
    fields: Fields,
    *,
    target_cap: int = 10,
    partition_agent: str | None | _ReceiptScope = _ReceiptScope.LEGACY,
    estimated_ms: float | None = None,
) -> str:
    """Invoke inside verify after the new final is inserted. Caller supplies effective field grants."""
    if not 1 <= target_cap <= 100:
        raise ValueError("target_cap must be between 1 and 100")
    if not changed_fields or not await admitted(s, tenant, space):
        return "ineligible"
    row = (
        (
            await s.execute(
                select(decisions.c.entity_id, decisions.c.epoch, observations.c.observed_at)
                .join(observations, observations.c.receipt_id == decisions.c.receipt_id)
                .where(
                    decisions.c.tenant_id == tenant,
                    decisions.c.space_id == space,
                    decisions.c.receipt_id == receipt,
                    observations.c.id == observation,
                    observations.c.verdict != "NO_LABEL",
                    observations.c.epoch == decisions.c.epoch,
                    (decisions.c.agent_id.is_(None) if partition_agent is _ReceiptScope.LEGACY
                     else decisions.c.partition_agent_id == partition_agent),
                )
            )
        )
        .mappings()
        .first()
    )
    epoch = await active_epoch(s, space)
    if not row or not row["entity_id"] or row["epoch"] != (epoch["epoch"] if epoch else 0):
        return "ineligible"
    existing = await s.scalar(select(work.c.status).where(work.c.id == observation))
    if existing:
        return str(existing)
    source = await node(s, tenant, space, row["entity_id"])
    if source is None or not any(
        revision == source["revision"] and field in fields.get(source["entity_type"], set())
        for field, revision in changed_fields.items()
    ):
        return "ineligible"
    plan, overflow = await freeze(s, tenant, space, observation, source, changed_fields, fields, target_cap)
    chain = dict(
        id=observation,
        tenant_id=tenant,
        space_id=space,
        receipt_id=receipt,
        epoch=row["epoch"],
        root=row["entity_id"],
        source_revision=source["revision"],
        observed_at=row["observed_at"],
        cursor=0,
        overflow=overflow,
        status="queued" if plan else "completed",
        due_at=datetime.now(timezone.utc),  # TIMING-SAFE: server-owned UTC timestamp
    )
    await s.execute(insert(work).values(**chain))
    if not plan:
        return "completed"
    await s.execute(insert(effects), plan)
    if (
        len({p["target"] for p in plan}) < 5
        and len(plan) <= 8
        and plan[-1]["depth"] == 1
        and estimated_ms is not None
        and 0 <= estimated_ms < 25
    ):
        try:
            async with s.begin_nested():
                await apply_page(s, chain, fields)
            return "completed"
        except (OperationalError, HTTPException, ValueError) as exc:
            if isinstance(exc, OperationalError) and exc.connection_invalidated:
                raise
    return "queued"


async def retract(s: AsyncSession, tenant: str, space: str, subject: str) -> int:
    """Called under the subject barrier before receipt purge, including restore replay."""
    await lock_graph(s, tenant)
    if not await barrier(s, space, subject):
        raise ValueError("subject erasure barrier required")
    affected = select(effects.c.event).where(
        effects.c.space_id == space, (effects.c.source == subject) | (effects.c.target == subject)
    )
    linked_receipts = select(entity_dependencies.c.receipt_id).where(
        entity_dependencies.c.tenant_id == tenant, entity_dependencies.c.source_id == subject
    )
    count = 0
    while True:
        chain = (
            (
                await s.execute(
                    select(work)
                    .where(
                        work.c.tenant_id == tenant,
                        work.c.space_id == space,
                        (work.c.root == subject)
                        | work.c.id.in_(affected)
                        | work.c.receipt_id.in_(linked_receipts),
                    )
                    .order_by(work.c.id)
                    .limit(1)
                    .with_for_update()
                )
            )
            .mappings()
            .first()
        )
        if chain is None:
            # Purge the subject's own summary even during restore on a SQLite
            # connection with FK enforcement disabled. Scope the delete here,
            # since the barrier identifies a space and subject, not a tenant.
            await s.execute(
                delete(cells).where(
                    cells.c.space_id == space,
                    cells.c.target == subject,
                    cells.c.space_id.in_(select(spaces.c.id).where(spaces.c.tenant_id == tenant)),
                )
            )
            return count
        event = chain["id"]
        whole = (
            chain["root"] == subject
            or await s.scalar(
                select(entity_dependencies.c.source_id)
                .where(
                    entity_dependencies.c.receipt_id == chain["receipt_id"],
                    entity_dependencies.c.source_id == subject,
                )
                .limit(1)
            )
            is not None
        )
        touched = (
            (
                await s.execute(
                    select(
                        effects.c.target,
                        effects.c.field,
                        effects.c.seq,
                        effects.c.source,
                        effects.c.parent,
                        effects.c.status,
                        rules,
                    )
                    .join(
                        rules,
                        (rules.c.space_id == effects.c.space_id)
                        & (rules.c.id == effects.c.rule)
                        & (rules.c.version == effects.c.version),
                    )
                    .where(effects.c.event == event)
                    .order_by(effects.c.seq)
                )
            )
            .mappings()
            .all()
        )
        removed: set[int] = set()
        for item in touched:
            if whole or subject in (item["source"], item["target"]) or item["parent"] in removed:
                removed.add(item["seq"])
        if removed:
            await s.execute(delete(effects).where(effects.c.event == event, effects.c.seq.in_(removed)))
        if whole:
            await s.execute(delete(work).where(work.c.id == event))
        for item in touched:
            if item["seq"] not in removed or item["status"] != "applied":
                continue
            target = await node(s, tenant, space, item["target"])
            if target and item["target"] != subject:
                await materialize(s, tenant, target, item["field"], decode_rule(item))
        count += 1
