"""Tenant-scoped quality reads over issued receipts and their unique final observations."""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, case, func, select

from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import gated, access_plan
from jm_hosted.auth import tenant_id
from jm_hosted.db.models import decisions, observations, spaces
from jm_hosted.scoring.cohort import (
    DAY,
    Alert,
    Group,
    Metric,
    Period,
    Quality,
    Sample,
    Window,
    active_alerts,
    compute_cohort_accuracy,
    compute_timeline_windows,
    groups,
    period_start,
    trend,
)
from jm_hosted.timing import server_now

router = APIRouter(dependencies=[Depends(gated("cohorts"))], prefix="/spaces/{space_id}/cohorts")


@dataclass(frozen=True)
class CohortRow(Quality):
    group_key: str
    trend_7d: float | None
    metric_value: float | int | None


@dataclass(frozen=True)
class CategoryRow(Quality):
    category: str


@dataclass(frozen=True)
class AgentDetail:
    agent_id: str
    decision_count: int
    verified_count: int
    per_category: list[CategoryRow]
    timeline: list[Window]
    trend_windows: int = 10


def history_query(
    tenant: str,
    space_id: UUID,
    now: datetime,
    since: datetime | None,
    agent: str | None,
    category: str | None,
    tags: bool,
    detailed: bool,
    baseline_days: int,
) -> Any:
    d, o = decisions.c, observations.c
    columns = [d.scored_at, d.agent_id, d.category, o.verdict]
    if tags:
        columns.append(d.reference_tags)
    bounds = sorted({1, 7, 14, 30, 1 + baseline_days})
    band = case(*[(d.scored_at >= now - days * DAY, i) for i, days in enumerate(bounds)], else_=len(bounds))
    query = (
        select(*columns)
        .select_from(
            decisions.outerjoin(observations, and_(d.receipt_id == o.receipt_id, o.verdict != "NO_LABEL"))
        )
        .where(d.tenant_id == tenant, d.space_id == str(space_id), d.scored_at <= now)
    )
    if since is not None:
        query = query.where(d.scored_at >= since)
    if agent:
        query = query.where(d.agent_id == agent)
    if category is not None:
        query = query.where(d.category == category)
    if detailed:
        return query
    # Exact rollups: every downstream time boundary is a band boundary. Avoid
    # shipping entire receipt histories to Python for listings and alert reads.
    b = query.add_columns(band.label("band")).subquery().c
    keys = [b.agent_id, b.category, b.verdict]
    if tags:
        keys.append(b.reference_tags)
    return select(*keys, func.max(b.scored_at).label("scored_at"), func.count().label("n")).group_by(
        *keys, b.band
    )


async def history(
    request: Request,
    tenant: str,
    space_id: UUID,
    now: datetime,
    *,
    since: datetime | None = None,
    agent: str | None = None,
    category: str | None = None,
    tags: bool = False,
    detailed: bool = False,
) -> list[Sample]:
    state = request.app.state
    if state.store is None:
        with state.write_lock:
            if (tenant, space_id) not in state.spaces:
                raise HTTPException(404, "Space not found")
            return [
                Sample(
                    d.scored_at,
                    str(d.agent_id) if d.agent_id else None,
                    d.category,
                    d.reference_tags,
                    state.finals.get(d.receipt_id),
                )
                for d in state.decisions.values()
                if d.tenant == tenant
                and d.space_id == space_id
                and d.scored_at <= now
                and (since is None or d.scored_at >= since)
                and (agent is None or str(d.agent_id) == agent)
                and (category is None or d.category == category)
            ]
    async with state.store.sessions() as session:
        if (
            await session.scalar(
                select(spaces.c.id).where(
                    spaces.c.tenant_id == tenant, spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None)
                )
            )
            is None
        ):
            raise HTTPException(404, "Space not found")
        query = history_query(
            tenant,
            space_id,
            now,
            since,
            agent,
            category,
            tags,
            detailed,
            state.settings.jm_cohort_baseline_days,
        )
        rows = (await session.execute(query)).mappings().all()
    return [
        Sample(
            r["scored_at"].replace(tzinfo=timezone.utc) if r["scored_at"].tzinfo is None else r["scored_at"],
            str(r["agent_id"]) if r["agent_id"] else None,
            r["category"],
            tuple(r.get("reference_tags") or ()),
            r["verdict"],
            r.get("n", 1),
        )
        for r in rows
    ]


@router.get("")
async def list_cohorts(
    space_id: UUID,
    request: Request,
    group_by: Group = "agent_id",
    metric: Metric = "accuracy",
    period: Period = "30d",
    category: str | None = None,
    tenant: str = Depends(tenant_id),
) -> dict[str, list[CohortRow]]:
    now = server_now()
    start = period_start(now, period)
    rows = await history(
        request,
        tenant,
        space_id,
        now,
        since=min(start, now - 14 * DAY) if start else None,
        category=category,
        tags=group_by == "tag",
    )
    result = []
    for key, cohort in groups(rows, group_by).items():
        quality = compute_cohort_accuracy(r for r in cohort if start is None or r.scored_at >= start)
        if quality.decision_count:
            values = asdict(quality)
            result.append(
                CohortRow(
                    group_key=key,
                    **values,
                    trend_7d=trend(cohort, now),
                    metric_value=values["decision_count" if metric == "count" else metric],
                )
            )
    result.sort(key=lambda r: (-r.decision_count, r.group_key))
    return {"cohorts": result}


@router.get("/alerts")
async def alerts(
    space_id: UUID, request: Request, category: str | None = None, tenant: str = Depends(tenant_id)
) -> dict[str, list[Alert]]:
    now = server_now()
    settings = request.app.state.settings
    rows = await history(request, tenant, space_id, now, category=category)
    alerts = active_alerts(rows, now, settings.jm_cohort_drop_pp, settings.jm_cohort_stale_days,
                          settings.jm_cohort_baseline_days)
    return {"alerts": alerts[:1] if access_plan(request) == "starter" else alerts}


@router.get("/{agent_id}")
async def agent_detail(
    space_id: UUID,
    agent_id: str,
    request: Request,
    period: Period = "all",
    category: str | None = None,
    tenant: str = Depends(tenant_id),
) -> AgentDetail:
    try:
        agent = str(UUID(agent_id))
    except ValueError:
        raise HTTPException(404, "Agent not found") from None
    now = server_now()
    rows = await history(
        request,
        tenant,
        space_id,
        now,
        since=period_start(now, period),
        agent=agent,
        category=category,
        detailed=True,
    )
    if not rows:
        raise HTTPException(404, "Agent not found")
    quality = compute_cohort_accuracy(rows)
    categories = [
        CategoryRow(category=name, **asdict(compute_cohort_accuracy(samples)))
        for name, samples in sorted(groups(rows, "category").items())
    ]
    return AgentDetail(
        agent, quality.decision_count, quality.verified_count, categories, compute_timeline_windows(rows)
    )
