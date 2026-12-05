"""Behavioral tests proving each I1-I6 ablation removes one protection."""
from __future__ import annotations

from jm_core import DomainConfig, ScoreResult
from experiments.invariant_ablation.run_invariant_ablation import (
    AdaptiveDecisionFormEngine,
    CurrentConfidenceGateEngine,
    InvariantEngine,
    ResetOnShockEngine,
    SelfTrainingEngine,
    SigmaCoupledEngine,
    StaleRescoreEngine,
)


def small_config() -> DomainConfig:
    return DomainConfig(
        domain_id="test",
        name="Invariant test",
        factors=["x", "y"],
        categories=["c"],
        actions=["near", "large"],
    )


def test_i1_adaptive_form_can_change_fixed_input_action() -> None:
    engine = AdaptiveDecisionFormEngine(small_config())
    engine.centroids["c|near"] = [0.2, 0.2]
    engine.centroids["c|large"] = [0.9, 0.9]
    factors = {"x": 0.1, "y": 0.1}
    engine.use_dot = False
    l2_action = engine.score(factors, "c").recommended_action
    engine.use_dot = True
    dot_action = engine.score(factors, "c").recommended_action
    assert l2_action == "near"
    assert dot_action == "large"


def test_i2_sigma_changes_update_scale() -> None:
    engine = SigmaCoupledEngine(small_config())
    for value in (0.0, 1.0, 0.0, 1.0):
        engine.variance_trackers["x"].update(value)
    for value in (0.49, 0.50, 0.51, 0.50):
        engine.variance_trackers["y"].update(value)
    scales = engine._factor_scales()
    assert scales[0] > scales[1]
    assert scales != [1.0, 1.0]


def test_i3_stale_score_mutates_geometry_only_in_ablation() -> None:
    full = InvariantEngine(small_config(), seed=7)
    ablated = StaleRescoreEngine(small_config(), seed=7)
    before_full = {key: list(value) for key, value in full.centroids.items()}
    before_ablated = {key: list(value) for key, value in ablated.centroids.items()}
    factors = {"x": 0.4, "y": 0.6}
    full.score(factors, "c")
    ablated.score(factors, "c")
    assert full.centroids == before_full
    assert ablated.centroids != before_ablated


def test_i4_current_confidence_can_override_failed_historical_gate() -> None:
    engine = CurrentConfidenceGateEngine(small_config())
    engine.conservation.total_verified = 400
    engine.conservation.category_coverage = {"c": 400}
    engine.conservation.rolling_accuracy = 0.2
    engine.conservation.baseline_accuracy = 0.9
    engine.conservation.accuracy_window = [False] * 400
    engine.conservation.short_window = [False] * 20
    result = ScoreResult("d", "near", 0.95, {"near": 0.95, "large": 0.05},
                         "clear", "c", {"x": 0.4, "y": 0.6})
    assert engine.historical_gate_allows_learning() is False
    assert engine.current_gate_allows_learning(result) is True


def test_i5_unverified_self_training_moves_without_certification() -> None:
    full = InvariantEngine(small_config())
    ablated = SelfTrainingEngine(small_config())
    factors = {"x": 0.9, "y": 0.1}
    full_result = full.score(factors, "c")
    ablated_result = ablated.score(factors, "c")
    full_before = {key: list(value) for key, value in full.centroids.items()}
    ablated_before = {key: list(value) for key, value in ablated.centroids.items()}
    full.self_train(full_result.decision_id)
    ablated.self_train(ablated_result.decision_id)
    assert full.centroids == full_before
    assert ablated.centroids != ablated_before
    assert ablated.certified_records == []
    assert ablated.unverified_updates == 1


def test_i5_certified_chain_detects_tampering() -> None:
    engine = InvariantEngine(small_config())
    result = engine.score({"x": 0.3, "y": 0.7}, "c")
    engine.apply_verified(result.decision_id, "near")
    assert engine.verify_chain() is True
    engine.certified_records[0]["actual_action"] = "large"
    assert engine.verify_chain() is False


def test_i6_full_preserves_geometry_but_ablation_resets() -> None:
    full = InvariantEngine(small_config(), seed=3)
    ablated = ResetOnShockEngine(small_config(), seed=3)
    full_before = {key: list(value) for key, value in full.centroids.items()}
    ablated_before = {key: list(value) for key, value in ablated.centroids.items()}
    full.on_shock()
    ablated.on_shock()
    assert full.centroids == full_before
    assert ablated.centroids != ablated_before
