"""Proofs for verified-count transfer and the published CDK-06 comparison."""
import json
from datetime import datetime
from typing import Any

import numpy as np
import pytest

from experiments.cdk.fixed_ops.contracts import CATEGORIES
from experiments.cdk.fixed_ops.engine import Arm
from experiments.cdk.transfer.engine import transfer
from experiments.cdk.transfer.experiment import ARTIFACT, SEEDS, TRANSFER_AT, donors, run, scope


@pytest.fixture(scope="module")
def sources() -> list[Arm]:
    return donors()[0]


def state(arm: Arm) -> tuple[Any, ...]:
    return arm.centroids(), arm.sequence, arm.revision, tuple(arm.snapshot(c) for c in CATEGORIES)


def test_immutable_and_cold_runtime(sources: list[Arm]) -> None:
    before = list(map(state, sources))
    target, _ = transfer(sources, scope("new", "seeded"))
    assert list(map(state, sources)) == before
    assert target.revision == target.sequence == 0
    for c in CATEGORIES:
        gate = target.snapshot(c)
        assert gate.state == "CLOSED" and gate.verified == gate.issued_recent == 0


def test_verified_weighted_average(sources: list[Arm]) -> None:
    target, _ = transfer(sources, scope("new", "seeded"))
    counts = [sum(a.snapshot(c).verified for c in CATEGORIES) for a in sources]
    assert len(set(counts)) > 1
    expected = sum(np.asarray(a.centroids()) * n for a, n in zip(sources, counts)) / sum(counts)
    np.testing.assert_allclose(target.centroids(), expected)


def test_single_source_excludes_empty(sources: list[Arm]) -> None:
    empty = Arm(scope("empty", "donor"))
    target, log = transfer([empty, sources[0]], scope("new", "seeded"))
    assert target.centroids() == sources[0].centroids()
    assert [c.store for c in log.sources] == [sources[0].scope.store]


def test_no_verified_source_rejected() -> None:
    with pytest.raises(ValueError, match="verified"):
        transfer([Arm(scope("empty", "donor"))], scope("new", "seeded"))


def test_duplicate_and_self_rejected(sources: list[Arm]) -> None:
    with pytest.raises(ValueError):
        transfer(sources[:1] * 2, scope("new", "seeded"))
    with pytest.raises(ValueError):
        transfer(sources, sources[0].scope)


def test_provenance(sources: list[Arm]) -> None:
    target, log = transfer(sources, scope("new", "seeded"), at=TRANSFER_AT)
    assert datetime.fromisoformat(log.transferred_at) == TRANSFER_AT
    assert log.target == "new" and log.prior_hash == target.prior_hash
    assert {c.store: c.verified for c in log.sources} == {
        a.scope.store: sum(a.snapshot(k).verified for k in CATEGORIES) for a in sources
    }


@pytest.fixture(scope="module")
def result() -> dict[str, Any]:
    return run()


def test_artifact_reproduces(result: dict[str, Any]) -> None:
    assert json.loads(ARTIFACT.read_bytes()) == json.loads(json.dumps(result))


@pytest.mark.parametrize("seed", SEEDS)
def test_paired_early_advantage(result: dict[str, Any], seed: int) -> None:
    row = next(r for r in result["runs"] if r["seed"] == seed)
    cold, seeded = (row["arms"][k]["curve"] for k in ("cold", "seeded"))
    assert cold[1]["decisions"] == seeded[1]["decisions"] == 10
    assert seeded[1]["correct"] > cold[1]["correct"]
    for c, s, delta in zip(cold, seeded, row["paired_difference_pp"], strict=True):
        assert c["decisions"] == s["decisions"] and c["n"] == s["n"] == 100
        assert delta == pytest.approx(100 * (s["accuracy"] - c["accuracy"]))
