"""Hosted scorer dispatch and factor geometry."""
from __future__ import annotations
from collections.abc import Mapping
from typing import Any, TypeAlias
import numpy as np
from numpy.typing import NDArray
from gae import GLVQScorer
from gae.profile_scorer import ProfileScorer
from gae.calibration import check_conservation, compute_theta_min
from jm_hosted.models import Ranked, SpaceCreate

Scorer: TypeAlias = ProfileScorer | GLVQScorer


def tensor(scorer: Scorer) -> NDArray[np.float64]:
    """Writable checkpoint view: category, prototype slot, factor (including legacy K=1)."""
    if isinstance(scorer, GLVQScorer):
        return scorer.prototypes.reshape(scorer.n_categories, -1, scorer.n_factors)
    return scorer.mu


def importance_prior(config: SpaceCreate, scorer: Scorer, epoch_prior: Any = None) -> Any:
    """Match an importance projection's prior to the live scorer's slot geometry."""
    if config.scorer_type == "profile":
        prior = epoch_prior if epoch_prior is not None else config.prior
        return tensor(scorer) if prior is None else prior
    if epoch_prior is not None:
        config = config.model_copy(update={"prior": np.asarray(epoch_prior).ravel().tolist()})
    return tensor(build_scorer(config))


def build_scorer(config: SpaceCreate) -> Scorer:
    shape = (len(config.categories), len(config.actions), len(config.factors))
    if len(set(config.categories)) != shape[0] or len(set(config.actions)) != shape[1] or len(set(config.factors)) != shape[2]:
        raise ValueError("Duplicate axis")
    if config.scorer_type == "glvq":
        k = config.prototypes_per_category
        proto_shape = (shape[0], shape[1], k, shape[2])
        if config.prior is not None and len(config.prior) == int(np.prod(proto_shape)):
            prototypes = np.asarray(config.prior, dtype=np.float64).reshape(proto_shape)
        else:
            # Each action starts at its configured prior. Verified updates specialize
            # the competing slots without introducing randomness on checkpoint reload.
            centers = np.full(shape, .5) if config.prior is None else np.asarray(config.prior).reshape(shape)
            prototypes = np.repeat(centers[:, :, None, :], k, axis=2)
        return GLVQScorer(prototypes=prototypes, n_prototypes=k, categories=config.categories,
                          actions=config.actions, factors=config.factors)
    if config.prior is not None and len(config.prior) != int(np.prod(shape)):
        raise ValueError("Invalid prior length")
    mu = np.full(shape, .5, dtype=np.float64) if config.prior is None else np.asarray(config.prior, dtype=np.float64).reshape(shape, order="C")
    if not np.isfinite(mu).all() or np.any((mu < 0) | (mu > 1)):
        raise ValueError("Invalid prior")
    return ProfileScorer(mu=mu, categories=list(config.categories), actions=list(config.actions), factors=list(config.factors), eta_override=.01, auto_pause_on_amber=False)

def vector(config: SpaceCreate, factors: Mapping[str, Any]) -> NDArray[np.float64]:
    if set(factors) != set(config.factors):
        raise ValueError("Factor keys do not match the space")
    if any(type(factors[name]) not in (float, int) for name in config.factors):
        raise ValueError("Factors must be numbers")
    values = np.asarray([factors[name] for name in config.factors], dtype=np.float64)
    if not np.isfinite(values).all() or np.any((values < 0) | (values > 1)):
        raise ValueError("Factors must be finite units")
    return values

def score_factors(scorer: Scorer, factors_vec: NDArray[np.float64], category_index: int) -> list[Ranked]:
    result = scorer.score(factors_vec, category_index=category_index)
    order = sorted(range(len(scorer.actions)), key=lambda i: (-float(result.probabilities[i]), i))
    return [Ranked(action=scorer.actions[i], probability=float(result.probabilities[i]), distance=float(result.distances[i])) for i in order]


def category_view(scorer: Scorer, category_index: int, config: SpaceCreate) -> tuple[Scorer, int]:
    """Resolve an override against the prototypes learned in this checkpoint."""
    if config.category_scorers.get(config.categories[category_index]) != "glvq" or isinstance(scorer, GLVQScorer):
        return scorer, category_index
    k = config.category_prototypes.get(config.categories[category_index], 3)
    centers = np.asarray(scorer.mu[category_index], dtype=np.float64)
    name = config.categories[category_index]
    saved = getattr(scorer, "_category_prototypes", {}).get(name)
    prototypes = np.asarray(saved) if saved is not None else np.array([])
    if prototypes.shape != (1, len(config.actions), k, len(config.factors)):
        prototypes = np.repeat(centers[:, None, :], k, axis=1)[None, ...]
    view = GLVQScorer(prototypes=prototypes, n_prototypes=k,
                      categories=[config.categories[category_index]], actions=config.actions,
                      factors=config.factors)
    return view, 0


def score_category(scorer: Scorer, factors_vec: NDArray[np.float64], category_index: int,
                   config: SpaceCreate) -> list[Ranked]:
    view, axis = category_view(scorer, category_index, config)
    return score_factors(view, factors_vec, axis)


def learn_category(scorer: Scorer, config: SpaceCreate, factors: NDArray[np.float64],
                   category_index: int, **evidence: Any) -> None:
    view, axis = category_view(scorer, category_index, config)
    if view is not scorer:
        view.counts[axis] = scorer.counts[category_index]
        view._paused_by_conservation = scorer._paused_by_conservation
        view._frozen = scorer._frozen
    view.update(factors, category_index=axis, **evidence)
    if view is not scorer and isinstance(view, GLVQScorer):
        scorer.counts[category_index] = view.counts[axis]
        scorer.decision_count += view.decision_count
        scorer._verified_count[category_index] += view._verified_count[axis]
        scorer._correct_count[category_index] += view._correct_count[axis]
        scorer._centroid_drift[category_index] = view._centroid_drift[axis]
        scorer._applied_count += view._applied_count
        scorer._gated_count += view._gated_count
        states = dict(getattr(scorer, "_category_prototypes", {}))
        states[config.categories[category_index]] = view.prototypes.tolist()
        setattr(scorer, "_category_prototypes", states)

def admit(alpha: float, q: float, verified: int) -> bool:
    if verified < 20:
        return False
    return bool(check_conservation(alpha, q, verified, compute_theta_min(alpha, verified)).passed)
