"""Scoped demand inventory over primary operational evidence."""

from __future__ import annotations

import json
from hashlib import sha256
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted import expertise as ex
from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import gated
from jm_hosted.auth import tenant_id
from jm_hosted.db.models import (
    audit_operations,
    decisions,
    entities,
    ledger_events,
    observations,
)
from jm_hosted.models import Score, Space, Wire
from jm_hosted.routers.entities import _cursor, _next_cursor
from jm_hosted.routers.expertise_policy import access
from jm_hosted.routers.transfer import lookup, snapshot
from jm_hosted.scoring.expertise_geometry import boundary
from jm_hosted.timing import normalize_timestamp, server_now

router = APIRouter(dependencies=[Depends(gated("scavenging"))], prefix="/spaces/{space_id}/expertise", tags=["Expertise"])
SAMPLE = 100
Kind = Literal[
    "cold_entities", "sparse_categories", "inactive_agents", "boundary_zones"
]
KINDS: tuple[Kind, ...] = (
    "cold_entities",
    "sparse_categories",
    "inactive_agents",
    "boundary_zones",
)


class Cold(Wire):
    kind: Literal["cold_entities"] = "cold_entities"
    entity_id: UUID
    qualifying_count: int
    uncertainty: float | None
    sample_count: int


class Sparse(Wire):
    kind: Literal["sparse_categories"] = "sparse_categories"
    category: str
    verified_count: int
    sample_count: int
    available_count: int


class Inactive(Wire):
    kind: Literal["inactive_agents"] = "inactive_agents"
    agent_id: UUID
    last_verified_at: datetime | None
    inactive_since: datetime


class Boundary(Wire):
    kind: Literal["boundary_zones"] = "boundary_zones"
    category: str
    actions: tuple[str, str]
    sample_count: int
    available_count: int
    scorer_type: Literal["glvq"] = "glvq"
    near_tie_fraction: float
    near_tie_count: int


Record = Annotated[Cold | Sparse | Inactive | Boundary, Field(discriminator="kind")]


class Page(Wire):
    items: list[Record]
    next_cursor: str | None
    as_of: datetime
    policy_version: int
    graduation_threshold: int
    scorer_revision: int
    sample_limit_per_category: int = SAMPLE


def statements(tenant: str, sid: UUID) -> tuple[Any, Any, Any]:
    d, o = decisions.c, observations.c
    scope = and_(
        d.tenant_id == tenant, d.space_id == str(sid), d.expertise_source != "untrusted"
    )
    joined = decisions.outerjoin(
        observations,
        and_(o.receipt_id == d.receipt_id, o.verdict.in_(("CONFIRM", "OVERRIDE"))),
    )
    rank = func.row_number().over(
        partition_by=d.category, order_by=(d.scored_at.desc(), d.receipt_id.desc())
    )
    sampled = (
        select(d.entity_id, d.score_response, d.category, d.revision, rank.label("pos"))
        .where(scope, d.partition_agent_id.is_(None))
        .subquery()
    )
    return (
        scope,
        joined,
        select(sampled).where(sampled.c.pos <= SAMPLE).subquery(),
    )


def category_records(
    space: Space, totals: dict[str, tuple[int, int]], samples: list[Score]
) -> list[Record]:
    items: list[Record] = []
    if not totals:
        return items
    support = Counter(s.category for s in samples)
    for cat in sorted(space.config.categories):
        available, verified = totals.get(cat, (0, 0))
        if verified < 20:
            items.append(
                Sparse(
                    category=cat,
                    verified_count=verified,
                    sample_count=support[cat],
                    available_count=available,
                )
            )
    if space.config.scorer_type == "glvq":
        current = [s for s in samples if s.revision == space.revision]
        counts = Counter(s.category for s in current)
        ties = Counter(
            (s.category, pair)
            for s in current
            if (pair := boundary(s.ranked)) is not None
        )
        for (cat, pair), n in sorted(ties.items()):
            items.append(
                Boundary(
                    category=cat,
                    actions=pair,
                    sample_count=counts[cat],
                    available_count=totals[cat][0],
                    near_tie_count=n,
                    near_tie_fraction=n / counts[cat],
                )
            )
    return items


def memory_records(
    request: Request, tenant: str, space: Space, policy: ex.Policy, cutoff: datetime
) -> list[Record]:
    state = request.app.state
    rows = [
        d
        for d in state.decisions.values()
        if d.tenant == tenant
        and d.space_id == space.id
        and d.expertise_source not in (None, "untrusted")
    ]
    scores = {s["response"].receipt_id: s["response"] for s in state.scores.values()}
    finals = {
        rid: item["at"]
        for (rid, _), item in state.observations.items()
        if item["response"].verdict in ("CONFIRM", "OVERRIDE")
    }
    totals: dict[str, tuple[int, int]] = {}
    samples: list[Score] = []
    ranks: dict[UUID, list[float]] = defaultdict(list)
    agents: dict[UUID, tuple[datetime, datetime | None]] = {}
    for d in sorted(rows, key=lambda d: (d.scored_at, d.receipt_id), reverse=True):
        available, verified = totals.get(d.category, (0, 0))
        at = finals.get(d.receipt_id)
        totals[d.category] = available + 1, verified + int(at is not None)
        if available < SAMPLE:
            s = scores[d.receipt_id]
            samples.append(s)
            if d.entity_id:
                ranks[d.entity_id].append(s.uncertainty_score)
        if d.agent_id:
            first, last = agents.get(d.agent_id, (d.scored_at, None))
            agents[d.agent_id] = (
                min(first, d.scored_at),
                max(last, at) if last and at else last or at,
            )
    cold = [
        Cold(
            entity_id=e.entity_id,
            qualifying_count=e.qualifying_count,
            uncertainty=max(ranks[e.entity_id], default=None),
            sample_count=len(ranks[e.entity_id]),
        )
        for e in ex.memory_eligibility(request, tenant, space.id, policy)
        if e.is_cold
    ]
    cold.sort(
        key=lambda c: (
            -(c.uncertainty if c.uncertainty is not None else -1),
            c.entity_id,
        )
    )
    items: list[Record] = list(cold)
    items.extend(category_records(space, totals, samples))
    items.extend(
        Inactive(agent_id=aid, last_verified_at=last, inactive_since=last or first)
        for aid, (first, last) in sorted(agents.items())
        if (last or first) <= cutoff
    )
    return sorted(items, key=lambda item: KINDS.index(item.kind))


async def sql_group(
    session: AsyncSession,
    tenant: str,
    space: Space,
    policy: ex.Policy,
    kind: str,
    cutoff: datetime,
    offset: int,
    limit: int,
) -> list[Record]:
    d, o = decisions.c, observations.c
    scope, joined, sample = statements(tenant, space.id)
    if kind == "cold_entities":
        e = ex.eligibility_query(tenant, space.id).subquery().c
        rank = (
            select(
                sample.c.entity_id,
                func.max(sample.c.score_response["uncertainty_score"].as_float()).label(
                    "u"
                ),
                func.count().label("support"),
            )
            .group_by(sample.c.entity_id)
            .subquery()
        )
        query = (
            select(e.entity_id, e.n, rank.c.u, rank.c.support)
            .outerjoin(rank, rank.c.entity_id == e.entity_id)
            .where(
                e.latched.is_(False), e.n < policy.graduation_threshold, e.unknown == 0
            )
            .order_by(rank.c.u.desc().nulls_last(), e.entity_id)
            .offset(offset)
            .limit(limit)
        )
        return [
            Cold(
                entity_id=eid,
                qualifying_count=n,
                uncertainty=u,
                sample_count=count or 0,
            )
            for eid, n, u, count in (await session.execute(query)).all()
        ]
    if kind == "inactive_agents":
        last = func.max(o.verified_at)
        since = func.coalesce(last, func.min(d.scored_at))
        query = (
            select(d.agent_id, last, since)
            .select_from(joined)
            .where(scope, d.agent_id.is_not(None))
            .group_by(d.agent_id)
            .having(since <= cutoff)
            .order_by(d.agent_id)
            .offset(offset)
            .limit(limit)
        )
        # SQLite discards the offset when aggregating UTC database timestamps.
        return [
            Inactive(
                agent_id=aid,
                last_verified_at=utc(at) if at else None,
                inactive_since=utc(start),
            )
            for aid, at, start in (await session.execute(query)).all()
        ]
    raise ValueError(f"Unsupported demand kind {kind}")


async def sql_categories(
    session: AsyncSession, tenant: str, space: Space
) -> list[Record]:
    d, o = decisions.c, observations.c
    scope, joined, sample = statements(tenant, space.id)
    totals = {
        cat: (n, v)
        for cat, n, v in (
            await session.execute(
                select(d.category, func.count(), func.count(o.id))
                .select_from(joined)
                .where(scope)
                .group_by(d.category)
            )
        ).all()
    }
    scores = [
        Score.model_validate(s)
        for s in (await session.scalars(select(sample.c.score_response))).all()
    ]
    return category_records(space, totals, scores)


def utc(at: datetime) -> datetime:
    return normalize_timestamp(at if at.tzinfo else at.replace(tzinfo=timezone.utc))


async def version(
    session: AsyncSession | None,
    request: Request,
    tenant: str,
    space: Space,
    policy: ex.Policy,
) -> str:
    if session is None:
        st = request.app.state
        ids = {
            r
            for r, d in st.decisions.items()
            if d.tenant == tenant and d.space_id == space.id
        }
        registry = sorted(
            str(eid)
            for (t, eid), row in st.entities.items()
            if t == tenant and str(row.get("space_id")) == str(space.id)
        )
        marker: Any = (
            registry,
            sorted(map(str, ids)),
            sum(r in ids for r, _ in st.observations),
        )
    else:
        e = entities.c
        inventory = select(func.count(e.id), func.max(e.created_at)).where(
            e.tenant_id == tenant, e.space_id == str(space.id)
        )
        # Erasure audit identifiers are anonymized. Invalidate in-tenant cursors even
        # if a subject is replaced at the same timestamp and inventory size.
        erase = (
            select(func.max(audit_operations.c.seq))
            .where(
                audit_operations.c.tenant_id == tenant,
                audit_operations.c.operation == "ENTITY_ERASE",
            )
            .scalar_subquery()
        )
        watermark = select(
            func.max(ledger_events.c.seq), func.count(ledger_events.c.seq), erase
        ).where(ledger_events.c.space_id == str(space.id))
        marker = (
            *((await session.execute(inventory)).one()),
            *((await session.execute(watermark)).one()),
        )
    return sha256(
        str(
            (
                space.revision,
                policy.revision,
                request.app.state.settings.jm_cohort_stale_days,
                marker,
            )
        ).encode()
    ).hexdigest()


@router.get("/demand")
async def demand(
    space_id: UUID,
    request: Request,
    tenant: str = Depends(tenant_id),
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
    kind: Kind | None = None,
) -> Page:
    """Page cold subjects, sparse categories, inactive agents and GLVQ action boundaries."""
    access(request, tenant, read=True)
    scope = f"expertise-demand-v1/{space_id}/{kind or 'all'}"
    token = _cursor(request, cursor, tenant, scope)
    async with snapshot(request) as session:
        policy = (
            ex.memory_policy(request, tenant, space_id)
            if session is None
            else await ex.read_policy(session, tenant, space_id)
        )
        if not policy.enabled:
            raise HTTPException(404, "Expertise is not enabled")
        space = await lookup(session, request, tenant, space_id)
        if space is None:
            raise HTTPException(404, "Space not found")
        stamp = await version(session, request, tenant, space, policy)
        first, offset, at = 0, 0, server_now()
        if token:
            old, first, offset, instant = json.loads(token)
            if old != stamp:
                raise HTTPException(409, "Demand snapshot changed")
            at = normalize_timestamp(instant)
        cutoff = at - timedelta(days=request.app.state.settings.jm_cohort_stale_days)
        memory = (
            memory_records(request, tenant, space, policy, cutoff)
            if session is None
            else []
        )
        categories: list[Record] | None = None
        items: list[Record] = []
        next_token = None
        for index in range(first, len(KINDS)):
            if kind is not None and KINDS[index] != kind:
                continue
            start = offset if index == first else 0
            need = limit - len(items)
            if session is None:
                batch = [i for i in memory if i.kind == KINDS[index]][
                    start : start + need + 1
                ]
            elif KINDS[index] in {"sparse_categories", "boundary_zones"}:
                if categories is None:
                    categories = await sql_categories(session, tenant, space)
                batch = [i for i in categories if i.kind == KINDS[index]][
                    start : start + need + 1
                ]
            else:
                batch = await sql_group(
                    session,
                    tenant,
                    space,
                    policy,
                    KINDS[index],
                    cutoff,
                    start,
                    need + 1,
                )
            items.extend(batch[:need])
            if len(batch) > need:
                value = json.dumps([stamp, index, start + need, at.isoformat()])
                next_token = _next_cursor(request, tenant, scope, value)
                break
        return Page(
            items=items,
            next_cursor=next_token,
            as_of=at,
            policy_version=policy.revision,
            graduation_threshold=policy.graduation_threshold,
            scorer_revision=space.revision,
        )
