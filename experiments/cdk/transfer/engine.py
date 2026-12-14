"""Verified-count transfer between fixed-ops attendance scorers with canonical axes."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Sequence

import numpy as np

from ..fixed_ops.contracts import CATEGORIES, Scope, canonical, digest
from ..fixed_ops.engine import Arm


@dataclass(frozen=True)
class Contribution:
    store: str
    verified: int
    centroid_hash: str


@dataclass(frozen=True)
class Provenance:
    target: str
    transferred_at: str
    sources: tuple[Contribution, ...]
    prior_hash: str


def transfer(sources: Sequence[Arm], target: Scope, *, at: datetime | None = None) -> tuple[Arm, Provenance]:
    """Copy only geometry. The new arm owns its counters, gate and receipts."""
    if target.kind != "attendance":
        raise ValueError("Expected an attendance target")
    clock = at if at is not None else datetime.now(timezone.utc)
    if clock.utcoffset() is None:
        raise ValueError("Expected an aware transfer timestamp")
    vectors, weights, contributions = [], [], []
    seen = {target.store}
    for arm in sorted(sources, key=lambda s: s.scope.store):
        store = arm.scope.store
        if store in seen or arm.scope.kind != target.kind or arm.scope.scenario != target.scenario:
            raise ValueError("Duplicate, overlapping or incompatible source")
        seen.add(store)
        count = sum(arm.snapshot(c).verified for c in CATEGORIES)
        if count:
            vector = arm.centroids()
            vectors.append(vector)
            weights.append(count)
            contributions.append(Contribution(store, count, digest(canonical(vector))))
    if not weights:
        raise ValueError("No verified source evidence")
    prior = vectors[0] if len(vectors) == 1 else np.average(vectors, axis=0, weights=weights).tolist()
    new = Arm(target, prior)
    return new, Provenance(target.store, clock.astimezone(timezone.utc).isoformat(),
                           tuple(contributions), new.prior_hash)
