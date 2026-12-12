"""Revision-checked entity cache proof groups for JM-V2-04."""
from __future__ import annotations

from uuid import UUID

from jm_hosted.storage.entity_cache import EntityCache, EntityCacheKey, publish_invalidation
from jm_hosted.storage.entity_snapshot import EntitySnapshot


TENANT = "tenant-a"
SPACE = UUID(int=10)
ENTITY = UUID(int=11)


def _snapshot(revision: int = 1, map_revision: int | None = 2) -> EntitySnapshot:
    return EntitySnapshot(entity_id=ENTITY, entity_revision=revision, map_revision=map_revision,
                           factor_vector=(0.25, 0.75), state={"value": revision}, metadata={"source": "test"})


def _key(snapshot: EntitySnapshot) -> EntityCacheKey:
    return EntityCacheKey(TENANT, SPACE, ENTITY, snapshot.entity_revision, snapshot.map_revision)


def test_independent_caches_receive_mutation_invalidation() -> None:
    first, second = EntityCache(enabled=True), EntityCache(enabled=True)
    snapshot = _snapshot()
    first.put(_key(snapshot), snapshot)
    second.put(_key(snapshot), snapshot)
    assert second.get(_key(snapshot)) is not None

    first.invalidate(TENANT, SPACE, ENTITY, epoch=1)
    assert first.get(_key(snapshot), scope_epoch=0) is None
    assert second.get(_key(snapshot), scope_epoch=0) is None
    newer = _snapshot(revision=2)
    newer_key = _key(newer)
    assert second.put(newer_key, newer, scope_epoch=1)
    assert second.get(newer_key, scope_epoch=1) == newer


def test_deletion_invalidation_removes_all_revisions() -> None:
    cache = EntityCache(enabled=True)
    old = _snapshot(1)
    newer = _snapshot(2)
    cache.put(_key(old), old)
    cache.put(_key(newer), newer)
    publish_invalidation(TENANT, SPACE, ENTITY, epoch=7)
    assert cache.get(_key(old), scope_epoch=0) is None
    assert cache.get(_key(newer), scope_epoch=0) is None
    assert cache.epoch(TENANT, SPACE, ENTITY) == 7
    assert cache.stats()["entries"] == 0


def test_scope_and_epoch_mismatch_never_returns_a_snapshot() -> None:
    cache = EntityCache(enabled=True)
    snapshot = _snapshot()
    key = _key(snapshot)
    cache.put(key, snapshot)
    foreign = EntityCacheKey("tenant-b", SPACE, ENTITY, snapshot.entity_revision, snapshot.map_revision)
    assert cache.get(foreign) is None
    assert cache.get(key, scope_epoch=1) is None
    cache.invalidate(TENANT, SPACE, ENTITY, epoch=2)
    assert cache.get(key, scope_epoch=1) is None
    assert cache.get(key, scope_epoch=2) is None


def test_lru_ttl_size_eviction_and_cache_off_cold_miss() -> None:
    now = [100.0]
    cache = EntityCache(enabled=True, max_entries=1, max_bytes=10_000, ttl_seconds=30, clock=lambda: now[0])
    first = _snapshot(1)
    second = _snapshot(2)
    cache.put(_key(first), first)
    cache.put(_key(second), second)
    assert cache.get(_key(first)) is None
    assert cache.get(_key(second)) is not None
    now[0] += 30
    assert cache.get(_key(second)) is None

    tiny = EntityCache(enabled=True, max_entries=10, max_bytes=1, ttl_seconds=30)
    assert tiny.put(_key(first), first) is False
    assert tiny.get(_key(first)) is None
    disabled = EntityCache()
    assert disabled.put(_key(first), first) is False
    assert disabled.get(_key(first)) is None
    assert disabled.stats() == {"enabled": False, "entries": 0, "bytes": 0}
