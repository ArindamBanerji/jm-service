"""Allowlisted GAE runtime checkpoint with keyed integrity."""
from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import numpy as np
from gae import GLVQScorer
from jm_hosted.scoring.scorer_wrapper import Scorer, tensor


def capture(scorer: Scorer, revision: int) -> dict[str, Any]:
    overrides = getattr(scorer, "_category_prototypes", {})
    return {**({"category_prototypes": overrides} if overrides else {}),
            "version": 2 if isinstance(scorer, GLVQScorer) else 1, "revision": revision, "mu": tensor(scorer).flatten(order="C").tolist(),
            "counts": scorer.counts.flatten(order="C").tolist(), "decision_count": scorer.decision_count,
            "verified_count": list(scorer._verified_count.values()),
            "correct_count": list(scorer._correct_count.values()),
            "centroid_drift": list(scorer._centroid_drift.values()),
            "gated_count": scorer._gated_count, "applied_count": scorer._applied_count,
            "frozen": scorer._frozen, "conservation_status": scorer._conservation_status,
            "paused_by_conservation": scorer._paused_by_conservation}


def mac(state: dict[str, Any], tenant_id: str, space_id: str, secret: bytes) -> str:
    payload = json.dumps(state, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    key = hmac.new(secret, f"jm-checkpoint:{tenant_id}:{space_id}".encode(), hashlib.sha256).digest()
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def restore(scorer: Scorer, state: dict[str, Any], expected_mac: str,
            tenant_id: str, space_id: str, revision: int, secret: bytes) -> None:
    if state.get("version") != (2 if isinstance(scorer, GLVQScorer) else 1) or state.get("revision") != revision:
        raise ValueError("Checkpoint version or revision mismatch")
    if not hmac.compare_digest(mac(state, tenant_id, space_id, secret), expected_mac):
        raise ValueError("Checkpoint integrity failure")
    mu = np.asarray(state["mu"], dtype=np.float64)
    counts = np.asarray(state["counts"], dtype=np.int64)
    if mu.size != tensor(scorer).size or counts.size != scorer.counts.size or not np.isfinite(mu).all() or np.any((mu < 0) | (mu > 1)):
        raise ValueError("Checkpoint shape or values invalid")
    tensor(scorer)[:] = mu.reshape(tensor(scorer).shape, order="C")
    setattr(scorer, "_category_prototypes", state.get("category_prototypes", {}))
    scorer.counts[:] = counts.reshape(scorer.counts.shape, order="C")
    scorer.decision_count = int(state["decision_count"])
    for name, target in (("verified_count", scorer._verified_count), ("correct_count", scorer._correct_count),
                         ("centroid_drift", scorer._centroid_drift)):
        values = state[name]
        if len(values) != scorer.n_categories:
            raise ValueError("Checkpoint category count mismatch")
        target.update(enumerate(values))
    scorer._gated_count = int(state["gated_count"])
    scorer._applied_count = int(state["applied_count"])
    scorer._frozen = bool(state["frozen"])
    scorer._conservation_status = str(state["conservation_status"])
    scorer._paused_by_conservation = bool(state["paused_by_conservation"])
