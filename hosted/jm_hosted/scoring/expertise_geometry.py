"""Read-only geometry of a space's global primary scorer. Partition receipts are excluded."""

from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import dataclass
from typing import Mapping
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted._typing import Request
from jm_hosted.db.models import spaces
from jm_hosted.models import Ranked, Space
from jm_hosted.scoring.scorer_wrapper import build_scorer, score_factors, vector
from jm_hosted.storage import flows


@dataclass(frozen=True)
class GeometryVersion:
    tenant: str
    space_id: UUID
    category: str
    scorer_type: str
    revision: int
    axes: tuple[tuple[str, ...], ...]
    engine: str
    prototypes_per_category: int


@dataclass(frozen=True)
class Calibration:
    geometry: GeometryVersion
    radius: float
    version: str


@dataclass(frozen=True)
class Probe:
    ranked: list[Ranked]
    distance: float
    admitted: bool | None


def boundary(ranked: list[Ranked]) -> tuple[str, str] | None:
    """Test the two closest distinct actions using native distance and relative margin."""
    minima: dict[str, float] = {}
    for row in ranked:
        minima[row.action] = min(row.distance, minima.get(row.action, math.inf))
    nearest = sorted(minima, key=lambda action: (minima[action], action))
    if len(nearest) < 2:
        return None
    a, b = nearest[:2]
    gap = minima[b] - minima[a]
    if gap < 2 and gap / max(minima[b], 1e-12) <= 0.1:
        return (a, b) if a < b else (b, a)
    return None


def geometry_version(space: Space, tenant: str, category: str) -> GeometryVersion:
    cfg = space.config
    return GeometryVersion(
        tenant,
        space.id,
        category,
        cfg.scorer_type,
        space.revision,
        (tuple(cfg.categories), tuple(cfg.actions), tuple(cfg.factors)),
        flows.engine_version(cfg.scorer_type),
        cfg.prototypes_per_category,
    )


async def probe(
    session: AsyncSession | None,
    request: Request,
    tenant: str,
    space: Space,
    category: str,
    factors: Mapping[str, float],
    calibration: Calibration | None = None,
) -> Probe:
    """Called inside the caller's read snapshot. Never attaches a scorer or issues a receipt."""
    cfg = space.config
    x = vector(cfg, factors)
    category_index = cfg.categories.index(category)
    if session is None:
        current = request.app.state.spaces.get((tenant, space.id))
        if (
            current is None
            or current.config != cfg
            or current.revision != space.revision
        ):
            raise HTTPException(409, "Scorer snapshot changed")
        live = request.app.state.scorers.get((tenant, space.id))
        scorer = deepcopy(live) if live is not None else build_scorer(cfg)
    else:
        row = (
            (
                await session.execute(
                    select(spaces).where(
                        spaces.c.tenant_id == tenant,
                        spaces.c.id == str(space.id),
                        spaces.c.deleted_at.is_(None),
                    )
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None or row["revision"] != space.revision:
            raise HTTPException(409, "Scorer snapshot changed")
        scorer = flows._scorer(
            row, tenant, flows._checkpoint_secret(request.app.state.settings, row)
        )
    ranked = score_factors(scorer, x, category_index)
    distance = min(row.distance for row in ranked)
    compatible = (
        calibration is not None
        and bool(calibration.version)
        and calibration.geometry == geometry_version(space, tenant, category)
        and math.isfinite(calibration.radius)
        and calibration.radius >= 0
    )
    return Probe(
        ranked,
        distance,
        distance <= calibration.radius if compatible and calibration else None,
    )
