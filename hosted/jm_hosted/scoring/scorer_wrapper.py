"""Pinned GAE 0.8 scoring boundary."""
from __future__ import annotations
from collections.abc import Mapping
from typing import Any
import numpy as np
from numpy.typing import NDArray
from gae.profile_scorer import ProfileScorer
from gae.calibration import check_conservation, compute_theta_min
from jm_hosted.models import Ranked, SpaceCreate

def build_scorer(config: SpaceCreate) -> ProfileScorer:
    shape = (len(config.categories), len(config.actions), len(config.factors))
    if len(set(config.categories)) != shape[0] or len(set(config.actions)) != shape[1] or len(set(config.factors)) != shape[2]:
        raise ValueError("Duplicate axis")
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

def score_factors(scorer: ProfileScorer, factors_vec: NDArray[np.float64], category_index: int) -> list[Ranked]:
    result = scorer.score(factors_vec, category_index=category_index)
    order = sorted(range(len(scorer.actions)), key=lambda i: (-float(result.probabilities[i]), i))
    return [Ranked(action=scorer.actions[i], probability=float(result.probabilities[i]), distance=float(result.distances[i])) for i in order]

def admit(alpha: float, q: float, verified: int) -> bool:
    if verified < 20:
        return False
    return bool(check_conservation(alpha, q, verified, compute_theta_min(alpha, verified)).passed)
