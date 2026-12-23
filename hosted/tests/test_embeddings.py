import hashlib
import sqlite3
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import asyncio
from uuid import uuid4

import numpy as np
import pytest

from jm_hosted.embeddings import DIMENSIONS, SIMULATED_EMBEDDING, EmbeddingStore, Example
from jm_hosted.routers.labels import recommendation


@pytest.fixture
def store(tmp_path):
    return EmbeddingStore(str(tmp_path))


@pytest.mark.asyncio
async def test_encoder_contract_and_cache_hit(store, monkeypatch):
    image = b"example image"
    result = await store.compute(image)
    assert SIMULATED_EMBEDDING and result.shape == (768,) and result.dtype == np.float32
    assert np.linalg.norm(result) == pytest.approx(1)
    monkeypatch.setattr(np.random, "PCG64", lambda *_: pytest.fail("Cache hit ran encoder"))
    assert np.array_equal(result, await store.compute(image))
    assert np.array_equal(result, await store.get_cached(hashlib.sha256(image).hexdigest()))


@pytest.mark.asyncio
async def test_cache_persists_and_namespaces_models(store):
    first = await store.compute(b"a")
    other = EmbeddingStore(str(store.directory))
    assert np.array_equal(first, await other.compute(b"a"))
    assert not np.array_equal(first, await other.compute(b"b"))
    assert not np.array_equal(first, await other.compute(b"a", "clip"))
    assert await other.get_cached("0" * 64) is None


@pytest.mark.asyncio
async def test_mean_distance_and_neighbors(store):
    a, b = await store.compute(b"a"), await store.compute(b"b")
    rows = [Example("a", "cat", "cat", a), Example("b", "cat", "dog", b)]
    store.set_examples("s", rows)
    np.testing.assert_allclose(await store.compute_prototype("s", "cat"), (a + b) / 2)
    assert await store.distance_to_prototype(a, "s", "cat") == pytest.approx(np.linalg.norm((a - b) / 2))
    assert await store.knn_agreement(a, "s", k=1, label="cat") == 1
    assert await store.knn_agreement(a, "s", k=5, label="cat") == 0.5
    assert [r.label for r in store.neighbors(a, "s")] == ["cat", "dog"]
    store.set_examples("s", [])
    assert await store.compute_prototype("s", "cat") is None
    assert await store.knn_agreement(a, "s") == 0
    with pytest.raises(ValueError):
        await store.distance_to_prototype(a, "s", "cat")


@pytest.mark.parametrize("bad", [[], [0] * 767, [np.nan] * DIMENSIONS, [np.inf] * DIMENSIONS])
def test_invalid_vectors(store, bad):
    with pytest.raises(ValueError):
        store.set_examples("s", [Example("ref", "cat", "cat", np.asarray(bad))])


@pytest.mark.asyncio
async def test_invalid_cache_inputs(store):
    with pytest.raises(ValueError):
        await store.compute(b"")
    with pytest.raises(ValueError):
        await store.compute(b"a", "unknown")
    with pytest.raises(ValueError):
        await store.get_cached("../outside")
    with pytest.raises(ValueError):
        store.neighbors(np.zeros(DIMENSIONS, dtype=np.float32), "s", 0)


def test_independent_writers_share_cache(store):
    def compute(_):
        return asyncio.run(EmbeddingStore(str(store.directory)).compute(b"shared"))

    with ThreadPoolExecutor(4) as pool:
        values = list(pool.map(compute, range(8)))
    assert all(np.array_equal(values[0], v) for v in values)


@pytest.mark.asyncio
async def test_bounded_disk_cache_and_recovery(store, monkeypatch):
    from jm_hosted import embeddings

    monkeypatch.setattr(embeddings, "CACHE_ENTRIES", 2)
    for value in (b"a", b"b", b"c"):
        await store.compute(value)
    assert await store.get_cached(hashlib.sha256(b"a").hexdigest()) is None
    digest = hashlib.sha256(b"c").hexdigest()
    expected = await store.get_cached(digest)
    for damaged in (b"bad", None):
        with closing(sqlite3.connect(store.directory / "simulated-v1.sqlite3")) as db, db:
            db.execute("UPDATE vectors SET value=? WHERE digest=?", (damaged, digest))
        assert await store.get_cached(digest) is None
        assert np.array_equal(await store.compute(b"c"), expected)


@pytest.mark.asyncio
async def test_snapshot_reuses_only_matching_membership(store):
    examples = [
        Example(name, "cat", "cat", await store.compute(name.encode()), uuid4()) for name in ("a", "b")
    ]
    first = await store.snapshot("space", examples).compute_prototype("space", "cat")
    same = await store.snapshot("space", reversed(examples)).compute_prototype("space", "cat")
    other = await store.snapshot("space", examples[:1]).compute_prototype("space", "cat")
    assert first is not None and first is same and not first.flags.writeable
    assert other is not None and not np.array_equal(first, other)


@pytest.mark.parametrize(
    ("risk", "expected"),
    [
        (0.5, "likely_correct"),
        (0.5001, "review_recommended"),
        (0.8, "review_recommended"),
        (0.8001, "likely_mislabel"),
    ],
)
def test_recommendation_boundaries(risk, expected):
    assert recommendation(risk) == expected
