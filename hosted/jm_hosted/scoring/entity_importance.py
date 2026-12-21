"""Read-only factor-importance projection for entity scorers.

Importance is deliberately derived from the scorer tensor and the immutable
epoch prior.  It does not update a scorer, apply expressions, or infer a
factor from wall-clock state.  Those properties make the projection safe to
use from reporting endpoints and easy to compare across epochs.
"""
from __future__ import annotations

from jm_hosted.scoring.scorer_wrapper import tensor

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any, cast

import numpy as np


@dataclass(frozen=True)
class ImportanceItem:
    """One ranked factor displacement."""

    factor: str
    displacement: float
    absolute_displacement: float
    missing: bool = False
    defaulted: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ImportanceProjection:
    """Category-scoped, read-only importance output."""

    category: str
    epoch: int
    supported_final_count: int
    map_revision: int | None
    items: tuple[ImportanceItem, ...]

    @property
    def ranking(self) -> tuple[ImportanceItem, ...]:
        """Compatibility name for callers that call the list a ranking."""
        return self.items

    def as_dict(self) -> dict[str, Any]:
        items = [item.as_dict() for item in self.items]
        return {
            "category": self.category,
            "epoch": self.epoch,
            "supported_final_count": self.supported_final_count,
            "map_revision": self.map_revision,
            "items": items,
            "ranking": items,
        }


def _finite_unit_array(value: Any) -> np.ndarray[Any, Any]:
    """Convert a tensor to bounded finite values without propagating NaN."""
    array = np.asarray(value, dtype=np.float64)
    return np.nan_to_num(array, nan=0.0, posinf=1.0, neginf=0.0).clip(0.0, 1.0)


def _prior_array(prior: Any, shape: tuple[int, ...], factors: Sequence[str]) -> np.ndarray[Any, Any]:
    """Normalize the supported persisted prior representations."""
    if isinstance(prior, Mapping):
        for key in ("centroids", "prior", "values"):
            if key in prior:
                return _prior_array(prior[key], shape, factors)
        if all(factor in prior for factor in factors):
            return np.asarray([prior[factor] for factor in factors], dtype=np.float64)
    array = _finite_unit_array(prior)
    if array.size == int(np.prod(shape)):
        return array.reshape(shape, order="C")
    if array.ndim == 1 and array.size == len(factors):
        return array
    if array.shape == shape:
        return array
    raise ValueError("epoch prior shape does not match scorer tensor")


def _category_tensor(array: np.ndarray[Any, Any], category_index: int, factor_count: int) -> np.ndarray[Any, Any]:
    """Return action-by-factor values for the requested category."""
    if array.ndim == 3:
        if not 0 <= category_index < array.shape[0]:
            raise IndexError("category index is outside scorer tensor")
        return cast(np.ndarray[Any, Any], array[category_index])
    if array.ndim == 2:
        return array
    if array.ndim == 1 and array.size == factor_count:
        return array.reshape(1, factor_count)
    raise ValueError("scorer tensor must be factors, actions-by-factors, or categories-by-actions-by-factors")


def _flag(flags: Mapping[str, bool] | Sequence[bool] | None, factor: str, index: int) -> bool:
    if flags is None:
        return False
    if isinstance(flags, Mapping):
        return bool(flags.get(factor, False))
    return bool(flags[index]) if index < len(flags) else False


def scorer_supported_final_count(scorer: Any, category_index: int) -> int:
    """Read a scorer's category support across GAE runtime variants."""
    method = getattr(scorer, "verified_count", None)
    if callable(method):
        return max(0, int(method(category_index)))
    values = getattr(scorer, "_verified_count", None)
    if isinstance(values, Mapping):
        return max(0, int(values.get(category_index, values.get(str(category_index), 0))))
    if isinstance(values, Sequence) and not isinstance(values, (str, bytes)):
        return max(0, int(values[category_index])) if category_index < len(values) else 0
    return max(0, int(getattr(scorer, "verified", 0) or 0))


def project_importance(
    current_centroids: Any,
    prior: Any,
    *,
    factors: Sequence[str],
    category: str,
    category_index: int = 0,
    epoch: int = 0,
    active_epoch: int | None = None,
    supported_final_count: int = 0,
    minimum_support: int = 20,
    map_revision: int | None = None,
    missing_flags: Mapping[str, bool] | Sequence[bool] | None = None,
    default_flags: Mapping[str, bool] | Sequence[bool] | None = None,
) -> ImportanceProjection:
    """Project centroid displacement for one category.

    The mean signed displacement across actions is reported for each factor.
    Ranking uses its absolute value and then the factor name, so ties remain
    deterministic.  A stale epoch or insufficient final support returns an
    empty ranking while preserving the audit metadata in the response.
    """
    names = tuple(str(factor) for factor in factors)
    if not names or len(set(names)) != len(names):
        raise ValueError("factors must be a non-empty unique sequence")
    current = _finite_unit_array(current_centroids)
    if current.ndim == 0:
        raise ValueError("scorer tensor cannot be scalar")
    current_category = _category_tensor(current, category_index, len(names))
    prior_values = _prior_array(prior, current.shape, names)
    prior_category = _category_tensor(prior_values, category_index, len(names))
    if current_category.shape != prior_category.shape:
        if prior_category.ndim == 2 and prior_category.shape[1] == len(names) and prior_category.shape[0] == 1:
            prior_category = np.broadcast_to(prior_category, current_category.shape)
        elif prior_category.ndim == 1 and prior_category.size == len(names):
            prior_category = np.broadcast_to(prior_category, current_category.shape)
        else:
            raise ValueError("epoch prior action shape does not match scorer tensor")

    support = max(0, int(supported_final_count))
    eligible = (active_epoch is None or int(epoch) == int(active_epoch)) and support >= int(minimum_support)
    items: list[ImportanceItem] = []
    if eligible:
        displacement = np.mean(current_category - prior_category, axis=0)
        for index, factor in enumerate(names):
            value = float(np.nan_to_num(displacement[index], nan=0.0, posinf=1.0, neginf=-1.0))
            items.append(ImportanceItem(
                factor=factor,
                displacement=value,
                absolute_displacement=abs(value),
                missing=_flag(missing_flags, factor, index),
                defaulted=_flag(default_flags, factor, index),
            ))
        items.sort(key=lambda item: (-item.absolute_displacement, item.factor))
    return ImportanceProjection(category=category, epoch=int(epoch),
                                supported_final_count=support, map_revision=map_revision,
                                items=tuple(items))


def importance_from_scorer(
    scorer: Any,
    prior: Any,
    *,
    factors: Sequence[str] | None = None,
    category: str,
    category_index: int = 0,
    epoch: int = 0,
    active_epoch: int | None = None,
    supported_final_count: int | None = None,
    minimum_support: int = 20,
    map_revision: int | None = None,
    missing_flags: Mapping[str, bool] | Sequence[bool] | None = None,
    default_flags: Mapping[str, bool] | Sequence[bool] | None = None,
) -> ImportanceProjection:
    """Project directly from a GAE ``ProfileScorer``-compatible object."""
    names = tuple(factors) if factors is not None else tuple(cast(Sequence[str], getattr(scorer, "factors", ())))
    if not names:
        raise ValueError("factors are required when the scorer has no factor axis")
    support = scorer_supported_final_count(scorer, category_index) if supported_final_count is None else supported_final_count
    return project_importance(
        tensor(scorer), prior, factors=names, category=category,
        category_index=category_index, epoch=epoch, active_epoch=active_epoch,
        supported_final_count=support, minimum_support=minimum_support,
        map_revision=map_revision, missing_flags=missing_flags,
        default_flags=default_flags)


compute_importance = project_importance

__all__ = [
    "ImportanceItem", "ImportanceProjection", "compute_importance",
    "importance_from_scorer", "project_importance", "scorer_supported_final_count",
]
