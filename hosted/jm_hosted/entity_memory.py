"""Per-entity quality memory with a conservative target-encoding offset."""
from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass, field
from jm_hosted.entity_step_change import HISTORY_LIMIT
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.sql.dml import Insert
from jm_hosted.db.models import entity_memory


def relative_offset(count: int, total: float, global_mean: float, kappa: float) -> float:
    """Posterior mean minus the supplied population mean."""
    return (total / count - global_mean) * (count / (count + kappa)) if count else 0.0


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
    qualities: list[float] = field(default_factory=list, repr=False)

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
                           row.get("last_updated"), list(row.get("qualities", [])))

    async def update(self, space_id: UUID | str, entity_id: str, quality: float) -> EntityStats:
        quality = _finite_quality(quality)
        sid, eid = self._sid(space_id), str(entity_id)
        if not eid:
            raise ValueError("entity_id must not be empty")
        if self.store is None or isinstance(self.store, dict):
            async with self._lock:
                row = self._memory.setdefault((sid, eid), {"entity_id": eid, "count": 0,
                    "sum_quality": 0.0, "sum_quality_sq": 0.0, "last_updated": None})
                self._accumulate(row, quality)
                return self._stats(row, await self._offset_memory(sid, eid))
        async with self.store.sessions.begin() as session:
            return await self.update_in_session(session, sid, eid, quality)

    async def update_in_session(self, session: Any, space_id: UUID | str, entity_id: str,
                                quality: float) -> EntityStats:
        """Lock the same entity row for verification and reset."""
        if self.store is None or isinstance(self.store, dict):
            return await self.update(space_id, entity_id, quality)
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert

        quality = _finite_quality(quality)
        sid = str(space_id)
        table = entity_memory
        statement: Insert
        columns = ["space_id", "entity_id"]
        if session.get_bind().dialect.name == "postgresql":
            statement = pg_insert(table).on_conflict_do_nothing(index_elements=columns)
        else:
            statement = sqlite_insert(table).on_conflict_do_nothing(index_elements=columns)
        await session.execute(statement.values(space_id=sid, entity_id=entity_id))
        key = (table.c.space_id == sid, table.c.entity_id == entity_id)
        row = dict((await session.execute(select(table).where(*key).with_for_update())).mappings().one())
        values = self._accumulate(row, quality)
        await session.execute(update(table).where(*key).values(**values))
        return self._relative(row, await self._global_mean_session(session, sid))

    @staticmethod
    def _accumulate(row: dict[str, Any], quality: float) -> dict[str, Any]:
        values = dict(count=row["count"] + 1, sum_quality=row["sum_quality"] + quality,
                      sum_quality_sq=row["sum_quality_sq"] + quality ** 2,
                      qualities=(row.get("qualities", []) + [quality])[-HISTORY_LIMIT:],
                      last_updated=datetime.now(timezone.utc))
        row.update(values)
        return values

    def _relative(self, row: dict[str, Any], global_mean: float) -> EntityStats:
        n = int(row["count"])
        offset = relative_offset(n, row["sum_quality"], global_mean, self.kappa)
        return self._stats(row, offset)

    async def reset(self, space_id: UUID | str, entity_id: str, actor: str) -> bool:
        sid = str(space_id)
        def reset_values(row: dict[str, Any]) -> dict[str, Any]:
            now = datetime.now(timezone.utc)
            audit = {"entity_id": entity_id, "reset_at": now.isoformat(), "reset_by": actor,
                     "old_stats": {k: row[k] for k in ("count", "sum_quality", "sum_quality_sq")}}
            return dict(count=0, sum_quality=0.0, sum_quality_sq=0.0, qualities=[],
                        resets=[*row.get("resets", []), audit], last_updated=now)
        if self.store is None or isinstance(self.store, dict):
            async with self._lock:
                row = self._memory.get((sid, entity_id))
                if row is None:
                    return False
                row.update(reset_values(row))
                return True
        key = (entity_memory.c.space_id == sid, entity_memory.c.entity_id == entity_id)
        async with self.store.sessions.begin() as session:
            # SQLite ignores FOR UPDATE. Take its write lock before reading the audit snapshot.
            if session.get_bind().dialect.name == "sqlite":
                await session.execute(update(entity_memory).where(*key).values(count=entity_memory.c.count))
            saved = (await session.execute(select(entity_memory).where(*key).with_for_update())).mappings().first()
            if saved is None:
                return False
            await session.execute(update(entity_memory).where(*key).values(**reset_values(dict(saved))))
            return True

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
        return relative_offset(int(row["count"]), float(row["sum_quality"]), global_mean, self.kappa)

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
            return self._relative(dict(row), global_mean)

    async def get_offset(self, space_id: UUID | str, entity_id: str) -> float:
        stats = await self.get_stats(space_id, entity_id)
        return stats.offset if stats else 0.0

    async def list_entities(self, space_id: UUID | str, limit: int | None = 50, offset: int = 0) -> list[EntityStats]:
        if (limit is not None and not 1 <= limit <= 500) or offset < 0:
            raise ValueError("invalid pagination")
        sid = self._sid(space_id)
        if self.store is None or isinstance(self.store, dict):
            async with self._lock:
                rows = sorted((r for (space, _), r in self._memory.items() if space == sid),
                    key=lambda r: (-int(r["count"]), str(r["entity_id"])))
                total = sum(r["count"] for r in rows)
                mean = sum(r["sum_quality"] for r in rows) / total if total else 0.0
                page = rows[offset:offset + limit] if limit is not None else rows[offset:]
                return [self._relative(r, mean) for r in page]
        async with self.store.sessions() as session:
            rows = (await session.execute(select(entity_memory).where(entity_memory.c.space_id == sid)
                .order_by(entity_memory.c.count.desc(), entity_memory.c.entity_id).offset(offset).limit(limit))).mappings().all()
            global_mean = await self._global_mean_session(session, sid)
            result = []
            for row in rows:
                result.append(self._relative(dict(row), global_mean))
            return result
