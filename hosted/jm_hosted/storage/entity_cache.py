"""Bounded, revision-checked entity snapshot cache.

The cache is an optimization only.  A caller must supply the authoritative
entity revision and scope epoch before reading it, and must revalidate those
values before committing a score.  The process-local invalidation bus fans a
post-commit event to every cache instance in this process; revision checks
remain the correctness boundary across processes.
"""
from __future__ import annotations

import json
from collections import OrderedDict
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from threading import RLock
from time import monotonic
from typing import ClassVar
from uuid import UUID
from weakref import WeakSet

from jm_hosted.storage.entity_snapshot import EntitySnapshot


Scope = tuple[str, UUID, UUID]


@dataclass(frozen=True)
class EntityCacheKey:
    tenant: str
    space_id: UUID
    entity_id: UUID
    revision: int
    map_revision: int | None

    @property
    def scope(self) -> Scope:
        return (self.tenant, self.space_id, self.entity_id)


@dataclass(frozen=True)
class _Entry:
    snapshot: EntitySnapshot
    scope_epoch: int
    inserted_at: float
    size: int


class EntityCache:
    """Thread-safe LRU with fixed entry, byte and age bounds."""

    DEFAULT_MAX_ENTRIES = 1_000
    DEFAULT_MAX_BYTES = 16 * 1024 * 1024
    DEFAULT_TTL_SECONDS = 30.0
    _instances: ClassVar[WeakSet[EntityCache]] = WeakSet()
    _instances_guard: ClassVar[RLock] = RLock()

    def __init__(self, *, enabled: bool = False, max_entries: int = DEFAULT_MAX_ENTRIES,
                 max_bytes: int = DEFAULT_MAX_BYTES, ttl_seconds: float = DEFAULT_TTL_SECONDS,
                 clock: Callable[[], float] = monotonic) -> None:
        if max_entries < 1 or max_bytes < 1 or ttl_seconds <= 0:
            raise ValueError("Entity cache bounds must be positive")
        self.enabled = enabled
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self.ttl_seconds = ttl_seconds
        self._clock = clock
        self._entries: OrderedDict[EntityCacheKey, _Entry] = OrderedDict()
        self._epochs: dict[Scope, int] = {}
        self._bytes = 0
        self._lock = RLock()
        with self._instances_guard:
            self._instances.add(self)

    @staticmethod
    def _entry_size(snapshot: EntitySnapshot) -> int:
        payload = json.dumps(snapshot.as_payload(), sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False)
        return len(payload.encode("utf-8")) + 128

    def epoch(self, tenant: str, space_id: UUID, entity_id: UUID) -> int:
        with self._lock:
            return self._epochs.get((tenant, space_id, entity_id), 0)

    def get(self, key: EntityCacheKey, *, scope_epoch: int = 0) -> EntitySnapshot | None:
        if not self.enabled:
            return None
        now = self._clock()
        with self._lock:
            if scope_epoch != self._epochs.get(key.scope, 0):
                return None
            entry = self._entries.get(key)
            if entry is None:
                return None
            if now - entry.inserted_at >= self.ttl_seconds or entry.scope_epoch != scope_epoch:
                self._remove_locked(key)
                return None
            self._entries.move_to_end(key)
            return deepcopy(entry.snapshot)

    def put(self, key: EntityCacheKey, snapshot: EntitySnapshot, *, scope_epoch: int = 0) -> bool:
        if not self.enabled:
            return False
        if (key.entity_id != snapshot.entity_id or key.revision != snapshot.entity_revision
                or key.map_revision != snapshot.map_revision):
            raise ValueError("Cache key does not match entity snapshot")
        size = self._entry_size(snapshot)
        if size > self.max_bytes:
            return False
        stored = deepcopy(snapshot)
        with self._lock:
            if scope_epoch != self._epochs.get(key.scope, 0):
                return False
            self._remove_locked(key)
            self._entries[key] = _Entry(stored, scope_epoch, self._clock(), size)
            self._bytes += size
            self._evict_locked()
        return True

    def _remove_locked(self, key: EntityCacheKey) -> None:
        old = self._entries.pop(key, None)
        if old is not None:
            self._bytes -= old.size

    def _evict_locked(self) -> None:
        while len(self._entries) > self.max_entries or self._bytes > self.max_bytes:
            _, entry = self._entries.popitem(last=False)
            self._bytes -= entry.size

    def _invalidate_local(self, scope: Scope, epoch: int | None) -> None:
        with self._lock:
            current = self._epochs.get(scope, 0)
            next_epoch = max(current + 1, epoch if epoch is not None else current + 1)
            self._epochs[scope] = next_epoch
            for key in tuple(self._entries):
                if key.scope == scope:
                    self._remove_locked(key)

    @classmethod
    def broadcast_invalidation(cls, tenant: str, space_id: UUID, entity_id: UUID,
                                *, epoch: int | None = None) -> None:
        """Publish a post-commit invalidation to all local cache instances."""
        scope = (tenant, space_id, entity_id)
        with cls._instances_guard:
            instances = tuple(cls._instances)
        for instance in instances:
            instance._invalidate_local(scope, epoch)

    def invalidate(self, tenant: str, space_id: UUID, entity_id: UUID, *, epoch: int | None = None) -> None:
        self.broadcast_invalidation(tenant, space_id, entity_id, epoch=epoch)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._bytes = 0

    def stats(self) -> dict[str, int | bool]:
        with self._lock:
            return {"enabled": self.enabled, "entries": len(self._entries), "bytes": self._bytes}


def publish_invalidation(tenant: str, space_id: UUID, entity_id: UUID, *, epoch: int | None = None) -> None:
    """Public erasure/mutation hook for the post-commit invalidation event."""
    EntityCache.broadcast_invalidation(tenant, space_id, entity_id, epoch=epoch)
