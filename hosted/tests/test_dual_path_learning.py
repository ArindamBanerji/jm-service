from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import numpy as np

from jm_hosted.models import SpaceCreate
from jm_hosted.routers import verify as verify_router
from jm_hosted.scoring.oracle import Decision


def test_learning_update_receives_raw_factors_not_personalized_factors(
    monkeypatch: Any,
) -> None:
    config = SpaceCreate(
        name="dual-path",
        categories=["raw"],
        actions=["approve", "review"],
        factors=["signal"],
        oracle_policy="nearest",
    )
    decision = Decision(
        "tenant-a",
        uuid4(),
        uuid4(),
        "case-1",
        datetime.now(timezone.utc),
        "raw",
        (0.95,),
        "approve",
        "approve",
        0.8,
        raw_factors=(0.15,),
    )
    captured: dict[str, Any] = {}

    def capture(_scorer: Any, _config: Any, factors: Any, **kwargs: Any) -> None:
        captured["factors"] = np.asarray(factors).tolist()
        captured.update(kwargs)

    monkeypatch.setattr(verify_router, "learn_category", capture)

    verify_router._learn_decision(object(), config, decision, "CONFIRM", "approve")

    assert captured["factors"] == [0.15]
    assert captured["category_index"] == 0

