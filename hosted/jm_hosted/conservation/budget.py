"""Tenant commit-tail arithmetic and disjoint rolling evidence. Caller owns the transaction."""

from __future__ import annotations
from collections.abc import Mapping
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
from fastapi import HTTPException
from gae.calibration import compute_theta_min
from sqlalchemy import and_, case, delete, func, insert, literal_column, select, update
from sqlalchemy.dialects.postgresql import Insert as PgInsert, insert as pg_insert
from sqlalchemy.dialects.sqlite import Insert as SQLiteInsert, insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from jm_hosted.db.models import decisions, entity_epochs, observations, spaces, tenants
from jm_hosted.scoring.gate import wilson_lower
from .schema import days, members, policy, receipt, space_days, windows

SCALE = 1_000_000


def ppm(rate: Decimal) -> int:
    scaled = rate * SCALE
    if (
        not scaled.is_finite()
        or not 0 <= scaled <= SCALE
        or scaled != scaled.to_integral_value()
    ):
        raise ValueError("rate must be in [0,1] with at most six decimal places")
    return int(scaled)


def pooled(i: int, v: int, c: int, minimum: float) -> tuple[float, bool]:
    if not 0 <= c <= v <= i:
        raise ValueError("invalid pooled counts")
    if v == 0:
        return 0.0, False
    alpha = v / i
    signal = alpha * (c / v) * v
    return signal, v >= 20 and signal >= max(
        float(compute_theta_min(alpha, v)), minimum
    )


def fits(issued: int, authorized: int, rate: int) -> bool:
    return (authorized + 1) * SCALE <= (issued + 1) * rate


async def locked(s: AsyncSession, tenant: str) -> Any:
    # Writers already share this tenant tail with audit and quota. Never acquire a
    # space lock after taking it. SQLite callers use store.space_write/BEGIN IMMEDIATE.
    if not await s.scalar(
        select(tenants.c.id).where(tenants.c.id == tenant).with_for_update()
    ):
        raise HTTPException(404, "Tenant unavailable")
    row = (
        (
            await s.execute(
                select(policy).where(policy.c.tenant_id == tenant).with_for_update()
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        row = (
            (
                await s.execute(
                    insert(policy).values(tenant_id=tenant).returning(*policy.c)
                )
            )
            .mappings()
            .one()
        )
    return row


async def save(s: AsyncSession, table: Any, key: dict[str, Any], values: dict[str, Any]) -> None:
    stmt: PgInsert | SQLiteInsert = (
        pg_insert(table)
        if s.get_bind().dialect.name == "postgresql"
        else sqlite_insert(table)
    )
    await s.execute(
        stmt.values(**key, **values).on_conflict_do_update(
            index_elements=list(key), set_=values
        )
    )


async def refresh(
    s: AsyncSession,
    tenant: str,
    space: str,
    category: str,
    *,
    locked_policy: Any = None,
) -> None:
    """Replace one disjoint window under the tenant lock, reusing the issuance transaction when supplied."""
    p = locked_policy if locked_policy is not None else await locked(s, tenant)
    if not p["enabled"]:
        return
    key = dict(tenant_id=tenant, space_id=space, category=category)
    prior = (await s.execute(select(windows).filter_by(**key))).mappings().first()
    old_members = list((await s.execute(select(members).filter_by(**key))).mappings())
    active = (
        await s.execute(
            select(spaces.c.evidence_policy, entity_epochs.c.epoch)
            .outerjoin(
                entity_epochs,
                (entity_epochs.c.space_id == spaces.c.id)
                & (entity_epochs.c.state == "active"),
            )
            .where(
                spaces.c.id == space,
                spaces.c.tenant_id == tenant,
                spaces.c.deleted_at.is_(None),
            )
        )
    ).first()
    epoch = int(active.epoch or 0) if active else 0
    buckets: dict[str, list[int]] = {}
    if active:
        d, o = decisions.c, observations.c
        candidate = func.coalesce(
            literal_column("decisions.local_candidate_tier", type_=d.category.type),
            d.score_response["tier"].as_string(),
        )
        recent = (
            select(d.receipt_id, d.partition_agent_id, candidate.label("candidate"))
            .where(
                d.tenant_id == tenant,
                d.space_id == space,
                d.category == category,
                d.epoch == epoch,
            )
            .order_by(d.scored_at.desc(), d.receipt_id.desc())
            .limit(100)
            .subquery()
        )
        eligible = [
            o.receipt_id == recent.c.receipt_id,
            o.verdict != "NO_LABEL",
            o.epoch == epoch,
        ]
        if active.evidence_policy == "attested_only":
            eligible.append(o.evidence_source == "attested")
        grouped = (
            select(
                recent.c.partition_agent_id,
                func.count(),
                func.count(o.verdict),
                func.sum(case((o.verdict == "CONFIRM", 1), else_=0)),
                func.sum(case((recent.c.candidate == "ACT", 1), else_=0)),
            )
            .select_from(recent.outerjoin(observations, and_(*eligible)))
            .group_by(recent.c.partition_agent_id)
        )
        for agent, issued, verified, confirmed, demand in await s.execute(grouped):
            buckets[str(agent or "global")] = [issued, verified, confirmed, demand]
    totals = [sum(row[n] for row in buckets.values()) for n in range(3)]
    seq = (
        await s.execute(
            update(policy)
            .where(policy.c.tenant_id == tenant)
            .values(
                seq=policy.c.seq + 1,
                **{
                    name: policy.c[name] + total - (prior[old] if prior else 0)
                    for name, old, total in zip(
                        ("issued_window", "verified", "confirmed"),
                        ("issued", "verified", "confirmed"),
                        totals,
                    )
                },
            )
            .returning(policy.c.seq)
        )
    ).scalar_one()
    if active:
        await save(
            s,
            windows,
            key,
            dict(
                epoch=epoch, issued=totals[0], verified=totals[1], confirmed=totals[2]
            ),
        )
    else:
        await s.execute(delete(windows).filter_by(**key))
    survivors = {}
    for old in old_members:
        if old["epoch"] != epoch or old["partition"] not in buckets:
            await s.execute(
                delete(members).filter_by(
                    **key, epoch=old["epoch"], partition=old["partition"]
                )
            )
        else:
            survivors[old["partition"]] = old
    transitioned = len(survivors) < len(old_members)
    for part, (i, v, c, a) in buckets.items():
        previous = survivors.get(part)
        local = pooled(i, v, c, 0)[1] and v >= 80 and wilson_lower(c, v) >= 0.90
        transitioned |= local != bool(previous and previous["locally_open"])
        opened = (
            previous["opened_seq"]
            if previous and previous["locally_open"] and local
            else seq
            if local
            else 0
        )
        await save(
            s,
            members,
            dict(**key, partition=part, epoch=epoch),
            dict(
                issued=i,
                verified=v,
                confirmed=c,
                demand=a,
                locally_open=local,
                opened_seq=opened,
                policy_revision=p["revision"],
            ),
        )
    if transitioned:
        await evaluate(s, tenant, datetime.now(timezone.utc), force=True)  # TIMING-SAFE: server-owned UTC timestamp


async def refresh_space(s: AsyncSession, tenant: str, space: str) -> None:
    if not (await locked(s, tenant))["enabled"]:
        return
    categories = (
        select(windows.c.category)
        .where(windows.c.space_id == space, windows.c.tenant_id == tenant)
        .union(
            select(decisions.c.category).where(
                decisions.c.space_id == space, decisions.c.tenant_id == tenant
            )
        )
    )
    for category in await s.scalars(categories):
        await refresh(s, tenant, space, category)


def ranking(row: Mapping[Any, Any], mode: str) -> tuple[Any, ...]:
    stable = (
        -row["opened_seq"],
        row["space_id"],
        row["category"],
        row["partition"],
        row["epoch"],
    )
    if mode == "LIFO":
        return stable
    v, c = row["verified"], row["confirmed"]
    return (wilson_lower(c, v), c / v if v else 0, *stable)


async def evaluate(
    s: AsyncSession, tenant: str, now: datetime, *, force: bool = False
) -> None:
    p = await locked(s, tenant)
    minute = int(now.timestamp()) // 60
    if not p["enabled"] or (not force and p["evaluated_minute"] == minute):
        return
    new_minute = p["evaluated_minute"] != minute
    seq = int(p["seq"])
    rows = list(
        (
            await s.execute(select(members).where(members.c.tenant_id == tenant))
        ).mappings()
    )
    enough = pooled(
        p["issued_window"], p["verified"], p["confirmed"], p["theta_min_aggregate"]
    )[1]
    ordered = sorted(rows, key=lambda r: ranking(r, p["closure"]))
    demand = sum(r["demand"] for r in rows if r["locally_open"])
    desired = {}
    for row in ordered:
        reason = None
        if not row["locally_open"]:
            reason = "local_closed"
        elif not enough:
            reason = "pooled_evidence"
        elif demand * SCALE > p["issued_window"] * p["rate_ppm"] and row["demand"]:
            reason = "ranked_closure"
            demand -= row["demand"]
        desired[tuple(row[c.name] for c in members.primary_key)] = reason
    day = (
        (
            await s.execute(
                select(days).filter_by(
                    tenant_id=tenant, utc_day=now.astimezone(timezone.utc).date()
                )
            )
        )
        .mappings()
        .first()
    )
    daily_room = fits(
        day["issued"] if day else 0, day["act_authorized"] if day else 0, p["rate_ppm"]
    )
    # Assign closure sequence in rank order. Reopen in reverse suspension order.
    for row in sorted(ordered, key=lambda r: -r["closed_seq"]):
        pk = {c.name: row[c.name] for c in members.primary_key}
        reason = desired[tuple(pk.values())]
        headroom = 0
        closed = row["closed_seq"]
        if reason:
            if not closed:
                seq += 1
                closed = seq
        elif row["reason"] in ("ranked_closure", "pooled_evidence"):
            headroom = row["headroom"] + int(new_minute) if daily_room else 0
            if headroom < 2:
                reason = row["reason"]
        await s.execute(
            update(members)
            .filter_by(**pk)
            .values(
                reason=reason,
                headroom=headroom,
                closed_seq=closed if reason else 0,
                policy_revision=p["revision"],
            )
        )
    await s.execute(
        update(policy)
        .where(policy.c.tenant_id == tenant)
        .values(seq=seq + 1, evaluated_minute=minute)
    )


async def charge(
    s: AsyncSession, tenant: str, space: str, ident: str, now: datetime
) -> str:
    """Finalize an inserted receipt in its issuance transaction. Return its immutable effective tier."""
    p = await locked(s, tenant)
    d = decisions.c
    decision = (
        (
            await s.execute(
                select(
                    d.category,
                    d.partition_agent_id,
                    d.epoch,
                    d.score_response,
                    literal_column("decisions.authorization_tier").label("stamped"),
                ).where(
                    d.receipt_id == ident, d.space_id == space, d.tenant_id == tenant
                )
            )
        )
        .mappings()
        .one()
    )
    scope = [receipt.c.receipt_id == ident, receipt.c.tenant_id == tenant]
    old = decision["stamped"]
    if old is not None:
        return str(old)
    if now.tzinfo is None:
        raise ValueError("issuance requires UTC instant")
    day = now.astimezone(timezone.utc).date()
    key = dict(tenant_id=tenant, utc_day=day)
    current = (
        (await s.execute(select(days).filter_by(**key).with_for_update()))
        .mappings()
        .first()
    )
    n, a = (current["issued"], current["act_authorized"]) if current else (0, 0)
    response = dict(decision["score_response"])
    tier = response["tier"]
    if p["enabled"]:
        if p["evaluated_minute"] != int(now.timestamp()) // 60:
            await evaluate(s, tenant, now)
        if tier == "ACT":
            m = (
                (
                    await s.execute(
                        select(members).filter_by(
                            tenant_id=tenant,
                            space_id=space,
                            category=decision["category"],
                            partition=str(decision["partition_agent_id"] or "global"),
                            epoch=decision["epoch"],
                        )
                    )
                )
                .mappings()
                .first()
            )
            if (
                not m
                or (
                    p["first_complete_day"] is not None
                    and day < p["first_complete_day"]
                )
                or not m["locally_open"]
                or m["reason"]
                or not pooled(
                    p["issued_window"],
                    p["verified"],
                    p["confirmed"],
                    p["theta_min_aggregate"],
                )[1]
                or not fits(n, a, p["rate_ppm"])
            ):
                tier = "PROPOSE"
    local_candidate = response["tier"]
    response["tier"] = tier
    await s.execute(
        update(receipt)
        .where(*scope)
        .values(
            authorization_tier=tier,
            budget_day=day,
            tenant_policy_revision=p["revision"],
            local_candidate_tier=local_candidate,
            score_response=response,
        )
    )
    act = int(tier == "ACT")
    await save(
        s,
        days,
        key,
        dict(issued=n + 1, act_authorized=a + act, policy_revision=p["revision"]),
    )
    sk = dict(**key, space_id=space)
    stmt: PgInsert | SQLiteInsert = (
        pg_insert(space_days)
        if s.get_bind().dialect.name == "postgresql"
        else sqlite_insert(space_days)
    )
    await s.execute(
        stmt.values(**sk, issued=1, act_authorized=act).on_conflict_do_update(
            index_elements=list(sk),
            set_={
                "issued": space_days.c.issued + 1,
                "act_authorized": space_days.c.act_authorized + act,
            },
        )
    )
    if p["enabled"]:
        await refresh(s, tenant, space, decision["category"], locked_policy=p)
    else:
        await s.execute(
            update(policy)
            .where(policy.c.tenant_id == tenant)
            .values(seq=policy.c.seq + 1)
        )
    return str(tier)
