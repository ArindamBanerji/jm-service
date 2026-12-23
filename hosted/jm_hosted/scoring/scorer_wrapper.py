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


def score_category(scorer: Scorer, factors_vec: NDArray[np.float64], category_index: int,
                   config: SpaceCreate) -> list[Ranked]:
    """Score one category with its optional GLVQ override.

    The live checkpoint remains the existing space-wide tensor.  A category
    override creates a deterministic GLVQ view from that category's current
    action centroids, so switching does not invalidate persisted checkpoints.
    """
    if config.category_scorers.get(config.categories[category_index]) != "glvq" or isinstance(scorer, GLVQScorer):
        return score_factors(scorer, factors_vec, category_index)
    k = config.category_prototypes.get(config.categories[category_index], 3)
    centers = np.asarray(scorer.mu[category_index], dtype=np.float64)
    prototypes = np.repeat(centers[:, None, :], k, axis=1)
    view = GLVQScorer(prototypes=prototypes[None, ...], n_prototypes=k,
                      categories=[config.categories[category_index]], actions=config.actions,
                      factors=config.factors)
    return score_factors(view, factors_vec, 0)

def admit(alpha: float, q: float, verified: int) -> bool:
    if verified < 20:
        return False
    return bool(check_conservation(alpha, q, verified, compute_theta_min(alpha, verified)).passed)
