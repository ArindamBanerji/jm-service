"""Deterministic, linear-size modality estimation for category factor vectors."""
from __future__ import annotations

from typing import Any, cast

import numpy as np


def _vector(decision: Any) -> np.ndarray | None:
    value = decision.get("factors") if isinstance(decision, dict) else getattr(decision, "factors", None)
    if value is None:
        return None
    array = np.asarray(value, dtype=float).reshape(-1)
    return array if array.size and np.isfinite(array).all() else None


def _silhouette_score(values: np.ndarray, centers: np.ndarray, labels: np.ndarray) -> float:
    """Approximate silhouette from distances to cluster centers in O(n*k)."""
    distances = np.abs(values[:, None] - centers[None, :])
    own = distances[np.arange(values.size), labels]
    other = np.min(np.where(np.arange(centers.size)[None, :] == labels[:, None], np.inf, distances), axis=1)
    denominator = np.maximum(own, other)
    return float(np.mean(np.divide(other - own, denominator, out=np.zeros_like(own), where=denominator > 0)))


def _fit(values: np.ndarray, clusters: int) -> tuple[np.ndarray, np.ndarray]:
    # Quantile seeds are deterministic and avoid random state in diagnostics.
    centers = np.quantile(values, np.linspace(0.0, 1.0, clusters))
    for _ in range(12):
        labels = np.argmin(np.abs(values[:, None] - centers[None, :]), axis=1)
        updated = np.array([values[labels == i].mean() if np.any(labels == i) else centers[i]
                            for i in range(clusters)])
        if np.allclose(updated, centers, rtol=0.0, atol=1e-10):
            break
        centers = updated
    return centers, labels


def detect_modes(decisions: list[Any], category: str, min_cluster_size: int = 10) -> int:
    """Estimate modes using deterministic 1-D PCA projection and silhouettes.

    The projection is computed from factor vectors in one pass.  Candidate
    clusters are capped by the available sample count and never manufacture a
    multi-modal result from a small category.
    """
    if type(min_cluster_size) is not int or min_cluster_size < 2:
        raise ValueError("min_cluster_size must be at least 2")
    selected = [d for d in decisions
                if (d.get("category") if isinstance(d, dict) else getattr(d, "category", None)) == category]
    vectors = [_vector(d) for d in selected]
    vectors = [v for v in vectors if v is not None]
    if len(vectors) < min_cluster_size * 2:
        return 1
    matrix = np.vstack(cast(list[np.ndarray], vectors))
    centered = matrix - matrix.mean(axis=0)
    if matrix.shape[1] == 1:
        projection = centered[:, 0]
    else:
        _, _, vh = np.linalg.svd(centered, full_matrices=False)
        projection = centered @ vh[0]
    if float(np.ptp(projection)) <= 1e-12:
        return 1
    maximum = min(8, len(projection) // min_cluster_size)
    best_k, best_score = 1, 0.0
    for clusters in range(2, maximum + 1):
        centers, labels = _fit(projection, clusters)
        if min(np.bincount(labels, minlength=clusters)) < min_cluster_size:
            continue
        score = _silhouette_score(projection, centers, labels)
        # A split of a smooth unimodal ramp can have a deceptively positive
        # silhouette.  Require strong separation before calling it a mode.
        if score > max(0.80, best_score + 1e-9):
            best_k, best_score = clusters, score
    return best_k


def should_switch(category_accuracy: float, mode_count: int) -> bool:
    if not np.isfinite(category_accuracy) or not 0 <= category_accuracy <= 1:
        raise ValueError("category_accuracy must be between 0 and 1")
    if type(mode_count) is not int or mode_count < 1:
        raise ValueError("mode_count must be positive")
    return category_accuracy < 0.80 and mode_count >= 4
