"""Per-entity quality memory with a conservative target-encoding offset."""
from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import insert, select, update
from jm_hosted.db.models import entity_memory


@dataclass(frozen=True)
class EntityStats:
    entity_id: str
    count: int
    sum: float
    sum_sq: float
    mean: float
    std: float
    offset: float
    last_updated: datetime | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"entity_id": self.entity_id, "count": self.count, "mean": self.mean,
                "std": self.std, "offset": self.offset, "last_updated": self.last_updated}


def _finite_quality(value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError("quality must be finite and between 0 and 1")
    return value


class EntityMemoryStore:
    """SQL-backed store; pass a dict (or ``None``) for the test backend."""

    def __init__(self, store: Any, kappa: float = 5.0):
        if not math.isfinite(kappa) or kappa < 0:
            raise ValueError("kappa must be finite and non-negative")
        self.store = store
        self.kappa = float(kappa)
        self._memory: dict[tuple[str, str], dict[str, Any]] = {}
        self._lock = asyncio.Lock()

    @staticmethod
    def _sid(space_id: UUID | str) -> str:
        return str(space_id)

    @staticmethod
    def _stats(row: dict[str, Any], offset: float = 0.0) -> EntityStats:
        count = int(row["count"])
        total = float(row["sum_quality"])
        total_sq = float(row["sum_quality_sq"])
        mean = total / count if count else 0.0
        variance = max(0.0, total_sq / count - mean * mean) if count else 0.0
        return EntityStats(str(row["entity_id"]), count, total, total_sq, mean, math.sqrt(variance), offset,
                           row.get("last_updated"))

    async def update(self, space_id: UUID | str, entity_id: str, quality: float) -> EntityStats:
        quality = _finite_quality(quality)
        sid, eid = self._sid(space_id), str(entity_id)
        if not eid:
            raise ValueError("entity_id must not be empty")
        if self.store is None or isinstance(self.store, dict):
            async with self._lock:
                row = self._memory.setdefault((sid, eid), {"entity_id": eid, "count": 0,
                    "sum_quality": 0.0, "sum_quality_sq": 0.0, "last_updated": None})
                row["count"] += 1; row["sum_quality"] += quality; row["sum_quality_sq"] += quality * quality
                row["last_updated"] = datetime.now(timezone.utc)
                return self._stats(row, await self._offset_memory(sid, eid))
        async with self.store.sessions.begin() as session:
            row = (await session.execute(select(entity_memory).where(entity_memory.c.space_id == sid,
                entity_memory.c.entity_id == eid).with_for_update())).mappings().first()
            now = datetime.now(timezone.utc)
            if row is None:
                await session.execute(insert(entity_memory).values(space_id=sid, entity_id=eid, count=1,
                    sum_quality=quality, sum_quality_sq=quality * quality, last_updated=now))
            else:
                await session.execute(update(entity_memory).where(entity_memory.c.space_id == sid,
                    entity_memory.c.entity_id == eid).values(count=int(row["count"]) + 1,
                    sum_quality=float(row["sum_quality"]) + quality,
                    sum_quality_sq=float(row["sum_quality_sq"]) + quality * quality, last_updated=now))
            fresh = (await session.execute(select(entity_memory).where(entity_memory.c.space_id == sid,
                entity_memory.c.entity_id == eid))).mappings().one()
            global_mean = await self._global_mean_session(session, sid)
            n = int(fresh["count"]); mean = float(fresh["sum_quality"]) / n
            return self._stats(dict(fresh), (n / (n + self.kappa)) * (mean - global_mean))

    async def update_in_session(self, session: Any, space_id: UUID | str, entity_id: str,
                                quality: float) -> EntityStats:
        """Update inside a caller-owned transaction for score/verify atomicity."""
        if self.store is None or isinstance(self.store, dict):
            return await self.update(space_id, entity_id, quality)
        quality = _finite_quality(quality); sid, eid = self._sid(space_id), str(entity_id)
        row = (await session.execute(select(entity_memory).where(entity_memory.c.space_id == sid,
            entity_memory.c.entity_id == eid).with_for_update())).mappings().first()
        now = datetime.now(timezone.utc)
        if row is None:
            await session.execute(insert(entity_memory).values(space_id=sid, entity_id=eid, count=1,
                sum_quality=quality, sum_quality_sq=quality * quality, last_updated=now))
        else:
            await session.execute(update(entity_memory).where(entity_memory.c.space_id == sid,
                entity_memory.c.entity_id == eid).values(count=int(row["count"]) + 1,
                sum_quality=float(row["sum_quality"]) + quality,
                sum_quality_sq=float(row["sum_quality_sq"]) + quality * quality, last_updated=now))
        fresh = (await session.execute(select(entity_memory).where(entity_memory.c.space_id == sid,
            entity_memory.c.entity_id == eid))).mappings().one()
        global_mean = await self._global_mean_session(session, sid); n = int(fresh["count"])
        return self._stats(dict(fresh), (n / (n + self.kappa)) * (float(fresh["sum_quality"]) / n - global_mean))

    async def _global_mean_session(self, session: Any, sid: str) -> float:
        rows = (await session.execute(select(entity_memory.c.count, entity_memory.c.sum_quality)
            .where(entity_memory.c.space_id == sid))).all()
        count = sum(int(r[0]) for r in rows)
        return sum(float(r[1]) for r in rows) / count if count else 0.0

    async def _offset_memory(self, sid: str, eid: str) -> float:
        rows = [r for (space, _), r in self._memory.items() if space == sid]
        total_count = sum(int(r["count"]) for r in rows)
        global_mean = sum(float(r["sum_quality"]) for r in rows) / total_count if total_count else 0.0
        row = self._memory.get((sid, eid))
        if not row or not row["count"]: return 0.0
        mean = float(row["sum_quality"]) / int(row["count"])
        n = int(row["count"])
        return (n / (n + self.kappa)) * (mean - global_mean)

    async def get_global_mean(self, space_id: UUID | str) -> float:
        sid = self._sid(space_id)
        if self.store is None or isinstance(self.store, dict):
            async with self._lock:
                rows = [r for (space, _), r in self._memory.items() if space == sid]
                count = sum(int(r["count"]) for r in rows)
                return sum(float(r["sum_quality"]) for r in rows) / count if count else 0.0
        async with self.store.sessions() as session:
            return await self._global_mean_session(session, sid)

    async def get_stats(self, space_id: UUID | str, entity_id: str) -> EntityStats | None:
        sid, eid = self._sid(space_id), str(entity_id)
        if self.store is None or isinstance(self.store, dict):
            async with self._lock:
                row = self._memory.get((sid, eid))
                if row is None: return None
                return self._stats(row, await self._offset_memory(sid, eid))
        async with self.store.sessions() as session:
            row = (await session.execute(select(entity_memory).where(entity_memory.c.space_id == sid,
                entity_memory.c.entity_id == eid))).mappings().first()
            if row is None: return None
            global_mean = await self._global_mean_session(session, sid)
            n = int(row["count"]); mean = float(row["sum_quality"]) / n
            return self._stats(dict(row), (n / (n + self.kappa)) * (mean - global_mean))

    async def get_offset(self, space_id: UUID | str, entity_id: str) -> float:
        stats = await self.get_stats(space_id, entity_id)
        return stats.offset if stats else 0.0

    async def list_entities(self, space_id: UUID | str, limit: int = 50, offset: int = 0) -> list[EntityStats]:
        if limit < 1 or limit > 500 or offset < 0: raise ValueError("invalid pagination")
        sid = self._sid(space_id)
        if self.store is None or isinstance(self.store, dict):
            async with self._lock:
                rows = sorted((r for (space, _), r in self._memory.items() if space == sid),
                    key=lambda r: (-int(r["count"]), str(r["entity_id"])))
                return [self._stats(r, await self._offset_memory(sid, str(r["entity_id"]))) for r in rows[offset:offset + limit]]
        async with self.store.sessions() as session:
            rows = (await session.execute(select(entity_memory).where(entity_memory.c.space_id == sid)
                .order_by(entity_memory.c.count.desc(), entity_memory.c.entity_id).offset(offset).limit(limit))).mappings().all()
            global_mean = await self._global_mean_session(session, sid)
            result = []
            for row in rows:
                n = int(row["count"]); mean = float(row["sum_quality"]) / n
                result.append(self._stats(dict(row), (n / (n + self.kappa)) * (mean - global_mean)))
            return result
