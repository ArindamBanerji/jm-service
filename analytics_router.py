"""Project analytics projections over existing labels and predictions."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import func, select, text
from db.agreement import overlap_counts
from db.analytics_schema import parent_id
from sqlalchemy.ext.asyncio import AsyncSession

from auth import ProjectTenant, selected_domain_id
from db import repository
from db.connection import get_db
from db.models import Domain, LabelLog, Prediction
from jm_core import DomainConfig

router = APIRouter(prefix="/v1/projects/{domain_id}/analytics", tags=["Project analytics"])
Session = Annotated[AsyncSession, Depends(get_db)]


class DistributionCategory(BaseModel):
    name: str
    count: int
    pct: float
    verified: int
    pending: int


class DistributionResponse(BaseModel):
    categories: list[DistributionCategory]
    total: int
    imbalance_warning: str | None


class DailyThroughput(BaseModel):
    date: str
    labels: int
    verified: int
    avg_time_sec: float | None


class AnnotatorThroughput(BaseModel):
    id: str
    name: str
    labels_total: int
    labels_today: int
    avg_time_sec: float | None


class ThroughputSummary(BaseModel):
    total_labels: int
    avg_per_day: float
    avg_time_sec: float | None


class ThroughputResponse(BaseModel):
    daily: list[DailyThroughput]
    annotators: list[AnnotatorThroughput]
    summary: ThroughputSummary


class ConfusionResponse(BaseModel):
    categories: list[str]
    matrix: list[list[int]]
    top_confusions: list[dict[str, str | int | float]]


class LowestAgreement(BaseModel):
    a: str
    b: str
    agreement: float
    worst_category: str | None


class AgreementResponse(BaseModel):
    annotators: list[str]
    matrix: list[list[float | None]]
    per_category: dict[str, list[list[float | None]]]
    lowest_pair: LowestAgreement | None
    note: str | None = None


async def _project(session: AsyncSession, tenant: str, public_id: str) -> Domain:
    project = await repository.get_domain(session, selected_domain_id(session, tenant, public_id))
    if project is None:
        raise HTTPException(404, "Project not found")
    return project


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _ordered_categories(project: Domain, observed: set[str]) -> list[str]:
    configured = DomainConfig.from_dict(project.config_json).categories
    return [*configured, *sorted(observed - set(configured))]


@router.get("/distribution", response_model=DistributionResponse)
async def distribution(request: Request, domain_id: str, tenant: ProjectTenant,
                       session: Session) -> DistributionResponse:
    project = await _project(session, tenant, domain_id)
    rows = await session.execute(select(LabelLog.category, func.count(), func.count(LabelLog.verified_at)).where(
        LabelLog.domain_id == project.domain_id, LabelLog.tenant_id == project.tenant_id,
        LabelLog.superseded_by.is_(None), LabelLog.category.is_not(None)).group_by(LabelLog.category))
    counts: Counter[str] = Counter()
    verified: Counter[str] = Counter()
    for category, count, reviewed in rows:
        if category is not None:
            counts[category] = count
            verified[category] = reviewed
    total = sum(counts.values())
    names = _ordered_categories(project, set(counts)) if total else []
    categories = [DistributionCategory(
        name=name, count=counts[name], pct=round(100 * counts[name] / total, 1),
        verified=verified[name], pending=counts[name] - verified[name],
    ) for name in sorted(names, key=lambda name: (-counts[name], name))]
    warning = None
    if categories:
        mean = total / len(categories)
        smallest = min(categories, key=lambda item: (item.count, item.name))
        if smallest.count < mean * .1:
            warning = (f"{smallest.name} has {smallest.pct:.1f}% of labels — "
                       "consider adding more examples")
    return DistributionResponse(categories=categories, total=total, imbalance_warning=warning)


@router.get("/throughput", response_model=ThroughputResponse)
async def throughput(request: Request, domain_id: str, tenant: ProjectTenant, session: Session,
                     days: int = Query(7, ge=1, le=90)) -> ThroughputResponse:
    project = await _project(session, tenant, domain_id)
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=days - 1)
    params = {"tenant": project.tenant_id, "domain": project.domain_id, "start": str(start), "end": str(today)}
    scope = "tenant_id=:tenant AND domain_id=:domain"
    totals = await session.execute(text(f"""SELECT day,sum(labels),
        sum(seconds-CASE WHEN day=:start THEN boundary_seconds ELSE 0 END),
        sum(gaps-CASE WHEN day=:start THEN boundary_gaps ELSE 0 END)
        FROM dlj_throughput WHERE {scope} AND day BETWEEN :start AND :end GROUP BY day"""), params)
    daily_totals = {day: (int(n), float(seconds), int(gaps)) for day, n, seconds, gaps in totals}
    day_expr = (func.date(func.timezone("UTC", LabelLog.verified_at))
                if session.get_bind().dialect.name == "postgresql" else func.date(LabelLog.verified_at))
    reviews = await session.execute(select(day_expr, func.count()).where(
        LabelLog.tenant_id == project.tenant_id, LabelLog.domain_id == project.domain_id,
        LabelLog.verified_at >= datetime.combine(start, datetime.min.time(), timezone.utc),
        LabelLog.verified_at < datetime.combine(today + timedelta(days=1), datetime.min.time(), timezone.utc)
    ).group_by(day_expr))
    reviewed = {str(day): count for day, count in reviews}
    daily = []
    for offset in range(days):
        day = str(start + timedelta(days=offset))
        n, seconds, gaps = daily_totals.get(day, (0, 0., 0))
        daily.append(DailyThroughput(date=day, labels=n, verified=reviewed.get(day, 0),
                                     avg_time_sec=round(seconds / gaps, 1) if gaps else None))
    lifetime = await session.execute(text("""SELECT l.scope,l.labels,coalesce(d.labels,0),l.seconds,l.gaps
        FROM dlj_throughput l LEFT JOIN dlj_throughput d ON d.tenant_id=l.tenant_id AND d.domain_id=l.domain_id
            AND d.scope=l.scope AND d.day=:end
        WHERE l.tenant_id=:tenant AND l.domain_id=:domain AND l.day='*' AND l.labels>0
        ORDER BY l.labels DESC,l.scope"""), params)
    annotators = [AnnotatorThroughput(id=scope[1:], name=scope[1:], labels_total=n, labels_today=recent,
                   avg_time_sec=round(seconds / gaps, 1) if gaps else None) for scope,n,recent,seconds,gaps in lifetime]
    count = sum(row.labels for row in daily)
    gaps = sum(value[2] for value in daily_totals.values())
    seconds = sum(value[1] for value in daily_totals.values())
    return ThroughputResponse(daily=daily, annotators=annotators, summary=ThroughputSummary(
        total_labels=count, avg_per_day=round(count / days, 1), avg_time_sec=round(seconds / gaps, 1) if gaps else None))


@router.get("/confusion", response_model=ConfusionResponse)
async def confusion(request: Request, domain_id: str, tenant: ProjectTenant, session: Session,
                    source: Literal["human", "prediction", "all"] = "all") -> ConfusionResponse:
    project = await _project(session, tenant, domain_id)
    params = {"tenant": project.tenant_id, "domain": project.domain_id, "project": project.id}
    counts: Counter[tuple[str, str]] = Counter()
    if source in {"prediction", "all"}:
        grouped = await session.execute(select(Prediction.original_category, LabelLog.category, func.count())
            .join(LabelLog, LabelLog.id == Prediction.current_label_log_id).where(
                Prediction.project_id == project.id, Prediction.human_reviewed_at.is_not(None),
                LabelLog.tenant_id == project.tenant_id, LabelLog.domain_id == project.domain_id,
                LabelLog.superseded_by.is_(None), LabelLog.category.is_not(None))
            .group_by(Prediction.original_category, LabelLog.category))
        counts.update({(original, final): n for original, final, n in grouped})
    if source in {"human", "all"}:
        pg = session.get_bind().dialect.name == "postgresql"
        params["project"] = str(project.id) if pg else project.id.hex
        parent = parent_id("h.prior_revision_id", pg)
        # Walk only the verified human heads, following scoped primary-key lookups.
        # UNION bounds corrupt cycles. A missing parent is the oldest surviving revision.
        grouped = await session.execute(text(f"""WITH RECURSIVE history(head,id,prior_revision_id,category,final) AS (
            SELECT l.id,l.id,l.prior_revision_id,l.category,l.category FROM label_log l
            WHERE l.tenant_id=:tenant AND l.domain_id=:domain AND l.superseded_by IS NULL
            AND l.verified_at IS NOT NULL AND l.category IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM prediction p WHERE p.project_id=:project AND p.current_label_log_id=l.id)
            UNION SELECT h.head,p.id,p.prior_revision_id,p.category,h.final FROM history h
            JOIN label_log p ON p.id={parent} AND p.tenant_id=:tenant AND p.domain_id=:domain)
            SELECT h.category,h.final,count(*) FROM history h WHERE h.category IS NOT NULL AND
            (h.prior_revision_id IS NULL OR NOT EXISTS (SELECT 1 FROM label_log p WHERE
             p.id={parent} AND p.tenant_id=:tenant AND p.domain_id=:domain))
            GROUP BY h.category,h.final"""), params)
        counts.update({(original, final): n for original, final, n in grouped})
    categories = _ordered_categories(project, {category for pair in counts for category in pair})
    matrix = [[counts[original, final] for final in categories] for original in categories]
    top: list[dict[str, str | int | float]] = []
    for row_index, original in enumerate(categories):
        row_total = sum(matrix[row_index])
        for column_index, final in enumerate(categories):
            count = matrix[row_index][column_index]
            if row_index != column_index and count:
                top.append({"from": original, "to": final, "count": count,
                            "pct": round(100 * count / row_total, 1) if row_total else 0})
    top.sort(key=lambda pair: (-int(pair["count"]), str(pair["from"]), str(pair["to"])))
    return ConfusionResponse(categories=categories, matrix=matrix, top_confusions=top[:3])


@router.get("/agreement", response_model=AgreementResponse)
async def agreement(request: Request, domain_id: str, tenant: ProjectTenant, session: Session,
                    limit: int = Query(24, ge=2, le=32), offset: int = Query(0, ge=0),
                    category: str | None = Query(None, max_length=200),
                    annotator: list[str] | None = Query(None, max_length=32)) -> AgreementResponse:
    project = await _project(session, tenant, domain_id)
    names, query, categories_query = await overlap_counts(session, project, limit, offset, selected=annotator)
    if len(names) < 2:
        return AgreementResponse(annotators=[], matrix=[], per_category={}, lowest_pair=None,
                                 note="Agreement requires at least 2 annotators with overlapping items.")
    categories = [category] if category is not None else list(await session.scalars(categories_query.limit(8)))
    details: dict[str, Counter[tuple[str, str]]] = {c: Counter() for c in categories}
    hits: dict[str, Counter[tuple[str, str]]] = {c: Counter() for c in categories}
    totals: Counter[tuple[str, str]] = Counter()
    correct: Counter[tuple[str, str]] = Counter()
    rows = await session.stream(query.execution_options(yield_per=256))
    async for left, right, a, b, n, matched in rows:
        pair = (left, right)
        totals[pair] += n
        correct[pair] += matched
        for c in {a, b} & details.keys():
            details[c][pair] += n
            hits[c][pair] += matched

    def matrix(counts: Counter, agreed: Counter) -> list[list[float | None]]:
        def cell(a: str, b: str) -> float | None:
            if a == b:
                return 1.0
            pair = tuple(sorted((a, b)))
            return round(agreed[pair] / counts[pair], 4) if counts[pair] else None
        return [[cell(a, b) for b in names] for a in names]

    lowest = None
    if totals:
        value, pair = min((round(correct[p] / n, 4), p) for p, n in totals.items())
        # Compute the worst category over all observations of this pair,
        # independently of which category matrices were requested.
        bins = query.subquery()
        cols = list(bins.c)
        filtered = select(cols[2].label("a"), cols[3].label("b"), cols[4].label("n"),
                          cols[5].label("hits")).where(cols[0] == pair[0], cols[1] == pair[1]).cte("pair_bins")
        separate = select(filtered.c.a.label("cat"), filtered.c.n, filtered.c.hits).union_all(
            select(filtered.c.b, filtered.c.n, filtered.c.hits).where(filtered.c.a != filtered.c.b)).subquery()
        worst = await session.scalar(select(separate.c.cat).group_by(separate.c.cat).order_by(
            func.sum(separate.c.hits) * 1.0 / func.sum(separate.c.n), separate.c.cat).limit(1))
        lowest = LowestAgreement(a=pair[0], b=pair[1], agreement=value, worst_category=worst)
    return AgreementResponse(annotators=names, matrix=matrix(totals, correct),
        per_category={c: matrix(details[c], hits[c]) for c in categories}, lowest_pair=lowest)
