"""DLJ image-vector pipeline. The simulated encoder has no visual or semantic knowledge."""

from __future__ import annotations

import asyncio
import hashlib
import re
import sqlite3
from collections import OrderedDict
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from heapq import nsmallest
from pathlib import Path
from threading import Lock
from typing import TypedDict
from uuid import UUID

import numpy as np
from numpy.typing import NDArray

SIMULATED_EMBEDDING = True
DIMENSIONS = 768
MAX_IMAGE_BYTES = 2 * 1024 * 1024
CACHE_ENTRIES = 4096
Vector = NDArray[np.float32]


def vector(values: object) -> Vector:
    result = np.asarray(values, dtype="<f4")
    if result.shape != (DIMENSIONS,) or not np.isfinite(result).all():
        raise ValueError("Expected a finite 768-dimensional embedding")
    return result


@dataclass(frozen=True)
class Example:
    reference: str
    category: str
    label: str
    embedding: Vector
    receipt: UUID | None = None


class Measurement(TypedDict):
    mislabel_risk: float
    distance_to_prototype: float
    knn_agreement: float
    nearest_labels: list[str]


class EmbeddingStore:
    """Disk-backed content cache and request-local snapshots of verified examples."""

    def __init__(self, cache_dir: str = "/tmp/jm_embeddings"):
        self.directory = Path(cache_dir)
        self.samples: dict[str, tuple[Example, ...]] = {}
        self.prototypes: dict[tuple[str, str], Vector] = {}
        self._means: OrderedDict[bytes, Vector] = OrderedDict()
        self._lock = Lock()

    def _database(self) -> sqlite3.Connection:
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        db = sqlite3.connect(self.directory / "simulated-v1.sqlite3", timeout=15)
        try:
            db.execute(
                "CREATE TABLE IF NOT EXISTS vectors (model TEXT, digest TEXT, witness BLOB,"
                " value BLOB, UNIQUE(model,digest))"
            )
        except BaseException:
            db.close()
            raise
        return db

    @staticmethod
    def _model(model: str) -> str:
        if model not in {"dinov2", "clip", "i-jepa"}:
            raise ValueError("Unsupported simulated encoder")
        return model

    @staticmethod
    def _encode(image: bytes, model: str) -> Vector:
        """Encoder boundary. A real provider accepts the same bytes and needs its own cache version."""
        seed = hashlib.sha256(model.encode() + hashlib.sha256(image).digest()).digest()
        rng = np.random.Generator(np.random.PCG64(int.from_bytes(seed, "big")))
        result = rng.standard_normal(DIMENSIONS).astype("<f4")
        length = np.linalg.norm(result)
        if not length:
            raise ValueError("Encoder produced a zero-length vector")
        result /= length
        return result

    def _compute(self, image: bytes, model: str) -> Vector:
        if not 0 < len(image) <= MAX_IMAGE_BYTES:
            raise ValueError("Image is empty or exceeds the 2 MiB limit")
        model = self._model(model)
        digest = hashlib.sha256(image).hexdigest()
        witness = hashlib.sha512(image).digest()
        with closing(self._database()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT witness,value FROM vectors WHERE model=? AND digest=?", (model, digest)
            ).fetchone()
            if row is not None:
                if row[0] != witness:
                    raise ValueError("Conflicting image identity")
                try:
                    return vector(np.frombuffer(row[1], dtype="<f4"))
                except (ValueError, TypeError):
                    # The original bytes are available. Replace a damaged derived vector atomically.
                    db.execute("DELETE FROM vectors WHERE model=? AND digest=?", (model, digest))
            result = vector(self._encode(image, model))
            db.execute("INSERT INTO vectors VALUES(?,?,?,?)", (model, digest, witness, result.tobytes()))
            db.execute(
                "DELETE FROM vectors WHERE rowid IN (SELECT rowid FROM vectors "
                "ORDER BY rowid DESC LIMIT -1 OFFSET ?)",
                (CACHE_ENTRIES,),
            )
        return result

    async def compute(self, image_data: bytes, model: str = "dinov2") -> Vector:
        return await asyncio.to_thread(self._compute, image_data, model)

    async def get_cached(self, content_hash: str, model: str = "dinov2") -> Vector | None:
        if not re.fullmatch(r"[a-f0-9]{64}", content_hash):
            raise ValueError("Expected a SHA-256 content digest")
        self._model(model)

        def lookup() -> Vector | None:
            with closing(self._database()) as db:
                row = db.execute(
                    "SELECT value FROM vectors WHERE model=? AND digest=?", (model, content_hash)
                ).fetchone()
            if row is None:
                return None
            try:
                return vector(np.frombuffer(row[0], dtype="<f4"))
            except (ValueError, TypeError):
                return None

        return await asyncio.to_thread(lookup)

    def snapshot(self, space_id: str, examples: Iterable[Example]) -> EmbeddingStore:
        """Freeze a request's membership; reuse means only for exactly the same immutable receipts."""
        index = EmbeddingStore(str(self.directory))
        rows = []
        for row in examples:
            data = vector(row.embedding)
            if data.flags.writeable:
                data = data.copy()
                data.setflags(write=False)
            rows.append(Example(row.reference, row.category, row.label, data, row.receipt))
        groups: dict[str, list[Example]] = {}
        for row in rows:
            groups.setdefault(row.category, []).append(row)
        for category, group in groups.items():
            receipts = sorted(r.receipt.bytes for r in group if r.receipt is not None)
            key = None
            if len(receipts) == len(group):
                identity = hashlib.sha256(space_id.encode())
                identity.update(hashlib.sha256(category.encode()).digest())
                identity.update(b"".join(receipts))
                key = identity.digest()
            with self._lock:
                mean = self._means.get(key) if key is not None else None
                if mean is None:
                    mean = np.mean(
                        [vector(r.embedding) for r in group], axis=0, dtype=np.float64
                    ).astype("<f4")
                    mean.setflags(write=False)
                    if key is not None:
                        self._means[key] = mean
                        if len(self._means) > 128:
                            self._means.popitem(last=False)
                elif key is not None:
                    self._means.move_to_end(key)
            index.prototypes[space_id, category] = mean
        index.samples[space_id] = tuple(rows)
        return index

    def set_examples(self, space_id: str, examples: Iterable[Example]) -> None:
        index = self.snapshot(space_id, examples)
        with self._lock:
            self.samples[space_id] = index.samples[space_id]
            self.prototypes = {
                k: v for k, v in self.prototypes.items() if k[0] != space_id
            } | index.prototypes

    async def compute_prototype(self, space_id: str, category: str) -> Vector | None:
        return self.prototypes.get((space_id, category))

    async def distance_to_prototype(self, embedding: Vector, space_id: str, category: str) -> float:
        prototype = await self.compute_prototype(space_id, category)
        if prototype is None:
            raise ValueError("Category has no image prototype")
        return float(np.linalg.norm(vector(embedding).astype(np.float64) - prototype))

    def neighbors(self, embedding: Vector, space_id: str, k: int = 5) -> list[Example]:
        if k < 1:
            raise ValueError("k must be positive")
        query = vector(embedding).astype(np.float64)
        return nsmallest(
            k,
            self.samples.get(space_id, ()),
            key=lambda r: (float(np.linalg.norm(query - r.embedding)), r.reference, r.label),
        )

    async def knn_agreement(
        self, embedding: Vector, space_id: str, k: int = 5, *, label: str | None = None
    ) -> float:
        """Compare the proposed label, or report agreement with the closest exemplar."""
        rows = self.neighbors(embedding, space_id, k)
        if not rows:
            return 0.0
        target = rows[0].label if label is None else label
        return sum(row.label == target for row in rows) / len(rows)

    def measure(self, embedding: Vector, space_id: str, category: str, label: str) -> Measurement | None:
        prototype = self.prototypes.get((space_id, category))
        if prototype is None:
            return None
        center = prototype.astype(np.float64)
        labels = [row.label for row in self.neighbors(embedding, space_id)]
        radii = [
            np.linalg.norm(row.embedding - center)
            for row in self.samples[space_id]
            if row.category == category
        ]
        if not labels or not radii:
            return None
        agreement = labels.count(label) / len(labels)
        distance = float(np.linalg.norm(vector(embedding) - center))
        # Additional risk when the query falls outside the category's mean training radius.
        novelty = max(0.0, distance - float(np.mean(radii))) / max(distance, 1e-7)
        return Measurement(
            mislabel_risk=min(1.0, 1.0 - agreement * (1.0 - novelty)),
            distance_to_prototype=distance,
            knn_agreement=agreement,
            nearest_labels=labels,
        )
