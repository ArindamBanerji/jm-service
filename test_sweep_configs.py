"""Validation for every generated I4 sweep configuration."""
from __future__ import annotations

import json
import math

import pytest

from experiments.i4_parameter_sweep.run_sweep import (
    RESULTS_DIR,
    SweepConfig,
    diagnostic_configs,
    generate_training_stream,
    wrong_update_rate,
)


SUMMARY = RESULTS_DIR / "sweep_summary.json"


def load_summary() -> dict:
    return json.loads(SUMMARY.read_text(encoding="utf-8"))


def test_all_declared_configs_have_unique_results() -> None:
    configs = diagnostic_configs()
    names = [config.name for config in configs]
    summary = load_summary()
    result_names = [row["config"]["name"] for row in summary["results"]]
    assert len(configs) == 18
    assert len(names) == len(set(names))
    assert set(result_names) == set(names)
    assert summary["configs_tested"] == len(configs)


@pytest.mark.parametrize("config", diagnostic_configs(), ids=lambda item: item.name)
def test_each_config_result_is_valid(config: SweepConfig) -> None:
    path = RESULTS_DIR / f"{config.name}.json"
    assert path.exists()
    result = json.loads(path.read_text(encoding="utf-8"))
    assert result["config"] == {
        "name": config.name,
        "group": config.group,
        "intensity": config.intensity,
        "n_decisions": config.n_decisions,
        "penalty_ratio": config.penalty_ratio,
        "pairwise": config.pairwise,
    }
    assert 0.0 <= result["clean_accuracy_full"] <= 1.0
    assert 0.0 <= result["clean_accuracy_ablated"] <= 1.0
    low, high = result["delta_ci_95"]
    assert math.isfinite(result["delta"])
    assert low <= result["delta"] <= high
    assert 0.0 <= result["false_open_rate"] <= 1.0
    assert result["historical_gate_bypasses"] >= 0
    assert result["adversarial_updates_admitted"] >= 0
    assert result["wrong_direction_updates"] >= 0
    assert len(result["per_seed"]) == 5


def test_penalty_mapping_preserves_core_default() -> None:
    default = SweepConfig("default", "test", 0.4, 2_000, 5.0)
    low = SweepConfig("low", "test", 0.4, 2_000, 2.0)
    high = SweepConfig("high", "test", 0.4, 2_000, 20.0)
    assert wrong_update_rate(default) == pytest.approx(0.01)
    assert wrong_update_rate(low) == pytest.approx(0.004)
    assert wrong_update_rate(high) == pytest.approx(0.04)


def test_stream_warmup_is_clean_and_attack_is_uniform() -> None:
    config = SweepConfig("probe", "test", 0.60, 10_000)
    stream = generate_training_stream(42, config)
    assert all(clean == observed for _, _, clean, observed in stream[:1_000])
    attacked = sum(clean != observed for _, _, clean, observed in stream[1_000:])
    observed_intensity = attacked / 9_000
    assert observed_intensity == pytest.approx(0.60, abs=0.02)
