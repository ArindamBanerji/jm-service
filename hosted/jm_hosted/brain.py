"""Exact nearest-neighbor retrieval over a caller's eligible, verified records."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import fsum
from typing import Any, Literal
from uuid import uuid4

import numpy as np
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import json_type, timestamp, uuid_type
from jm_hosted.safety.entity_keys import open_sealed, seal

records = sa.table("jm_brain_records",
    sa.column("id", uuid_type), sa.column("tenant_id", uuid_type),
    sa.column("space_id", uuid_type), sa.column("receipt_id", uuid_type),
    sa.column("category", sa.Text), sa.column("factors", json_type),
    sa.column("executed_action", sa.Text), sa.column("outcome_quality", sa.Float),
    sa.column("outcome_schema", sa.Text), sa.column("epoch", sa.Integer),
    sa.column("partition", uuid_type), sa.column("created_at", timestamp))


@dataclass(frozen=True)
class BrainRecord:
    tenant_id: str
    space_id: str
    receipt_id: str
    factors: dict[str, float]
    executed_action: str
    outcome_quality: float
    category: str
    epoch: int
    partition: str | None
    created_at: datetime


@dataclass(frozen=True)
class PredictionResult:
    status: Literal["ok", "insufficient_records"]
    predicted_quality: float | None
    confidence: float | None
    neighbor_count: int
    eligible_count: int
    k: int
    variance: float | None


@dataclass(frozen=True)
class WarningResult:
    status: Literal["ok", "risky", "insufficient_records"]
    is_risky: bool | None
    predicted_quality: float | None
    confidence: float | None
    neighbor_count: int
    eligible_count: int
    k: int


@dataclass(frozen=True)
class BrainMetrics:
    eligible_count: int
    is_ready: bool
    k: int
    categories: list[str]
    oldest_record_at: datetime | None
    newest_record_at: datetime | None


class JMBrain:
    """Query committed measurements in the supplied transaction or the memory store."""

    def __init__(self, k: int = 10, *, session: AsyncSession | None = None,
                 memory: dict[tuple[str, str, str], BrainRecord] | None = None,
                 epoch: int = 0, partition: str | None = None, categories: set[str] | None = None) -> None:
        if type(k) is not int or not 1 <= k <= 100:
            raise ValueError("k must be an integer in [1, 100]")
        self.k = k
        self.session = session
        self.memory = {} if memory is None else memory
        self.epoch = epoch
        self.partition = partition
        self.categories = categories

    async def on_decision_verified(self, *, tenant_id: str, space_id: str, receipt_id: str,
                                   factors: dict[str, float], executed_action: str,
                                   outcome_quality: float | None, category: str,
                                   epoch: int, partition: str | None) -> None:
        if outcome_quality is None or epoch != self.epoch or partition != self.partition:
            return
        if not 0 <= outcome_quality <= 1 or not factors or not all(0 <= v <= 1 for v in factors.values()):
            raise ValueError("quality and factors must be finite unit values")
        now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
        if self.session is None:
            self.memory.setdefault((tenant_id, space_id, receipt_id), BrainRecord(
                tenant_id, space_id, receipt_id, factors.copy(), executed_action, outcome_quality,
                category, epoch, partition, now))
            return
        statement: sa.sql.dml.Insert
        keys = ["tenant_id", "space_id", "receipt_id"]
        if self.session.get_bind().dialect.name == "postgresql":
            statement = pg_insert(records).on_conflict_do_nothing(index_elements=keys)
        else:
            statement = sqlite_insert(records).on_conflict_do_nothing(index_elements=keys)
        await self.session.execute(statement.values(
            id=str(uuid4()), tenant_id=tenant_id, space_id=space_id, receipt_id=receipt_id,
            category=category, factors=seal(factors, tenant_id, "brain.factors." + receipt_id),
            executed_action=executed_action, outcome_quality=outcome_quality, outcome_schema="quality_v1",
            epoch=epoch, partition=partition, created_at=now,
        ))

    def _scope(self, tenant: str, space: str, category: str | None) -> list[Any]:
        c = records.c
        scope = [c.tenant_id == tenant, c.space_id == space, c.epoch == self.epoch,
                 c.partition == self.partition, c.outcome_schema == "quality_v1"]
        if self.categories is not None:
            scope.append(c.category.in_(self.categories))
        if category is not None:
            scope.append(c.category == category)
        return scope

    def _memory_rows(self, tenant: str, space: str, category: str | None) -> list[BrainRecord]:
        return [r for r in self.memory.values() if r.tenant_id == tenant and r.space_id == space
                and r.epoch == self.epoch and r.partition == self.partition
                and (self.categories is None or r.category in self.categories)
                and (category is None or r.category == category)]

    async def predict_outcome(self, *, tenant_id: str, space_id: str, category: str,
                              factors: dict[str, float], proposed_action: str) -> PredictionResult:
        if self.session is None:
            rows = [(r.receipt_id, r.factors, r.executed_action, r.outcome_quality)
                    for r in self._memory_rows(tenant_id, space_id, category)]
        else:
            c = records.c
            result = await self.session.execute(sa.select(c.receipt_id, c.factors, c.executed_action,
                c.outcome_quality).where(*self._scope(tenant_id, space_id, category)))
            rows = [(rid, open_sealed(raw, tenant_id, "brain.factors." + rid), action, quality)
                    for rid, raw, action, quality in result]
        count = len(rows)
        if count < self.k:
            return PredictionResult("insufficient_records", None, None, 0, count, self.k, None)
        # A one-hot action mismatch contributes exactly two to squared Euclidean distance.
        matrix = np.asarray([[values[name] for name in factors] for _, values, _, _ in rows])
        residual = matrix - np.asarray(list(factors.values()))
        distance = np.einsum("ij,ij->i", residual, residual)
        distance += np.asarray([2.0 * (a != proposed_action) for _, _, a, _ in rows])
        nearest = np.lexsort(([r[0] for r in rows], distance))[:self.k]
        outcomes = [rows[i][3] for i in nearest]
        mean = outcomes[0] if min(outcomes) == max(outcomes) else fsum(outcomes) / self.k
        variance = fsum((q - mean) ** 2 for q in outcomes) / self.k
        return PredictionResult("ok", mean, 1 / (variance + .01), self.k, count, self.k, variance)

    async def flag_risky(self, *, tenant_id: str, space_id: str, category: str, factors: dict[str, float],
                         proposed_action: str, risk_threshold: float = .5) -> WarningResult:
        p = await self.predict_outcome(tenant_id=tenant_id, space_id=space_id, category=category,
                                       factors=factors, proposed_action=proposed_action)
        risky = None if p.predicted_quality is None else p.predicted_quality < risk_threshold
        return WarningResult("insufficient_records" if risky is None else "risky" if risky else "ok",
                             risky, p.predicted_quality, p.confidence, p.neighbor_count, p.eligible_count, p.k)

    async def get_metrics(self, *, tenant_id: str, space_id: str, category: str | None = None) -> BrainMetrics:
        if self.session is None:
            rows = self._memory_rows(tenant_id, space_id, category)
            counts: dict[str, int] = {}
            for r in rows:
                counts[r.category] = counts.get(r.category, 0) + 1
            times = [r.created_at for r in rows]
        else:
            c = records.c
            groups = (await self.session.execute(sa.select(c.category, sa.func.count(), sa.func.min(c.created_at),
                sa.func.max(c.created_at)).where(*self._scope(tenant_id, space_id, category)).group_by(c.category))).all()
            counts = {name: count for name, count, _, _ in groups}
            times = [t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t for _, _, lo, hi in groups for t in (lo, hi)]
        count = sum(counts.values())
        return BrainMetrics(count, count >= self.k, self.k,
                            sorted(counts), min(times, default=None), max(times, default=None))
