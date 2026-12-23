"""Evidence accounting, formula parity and release criteria for GATE-R1."""
from dataclasses import replace
import json
from math import log1p, sqrt

import numpy as np
import pytest
from gae.calibration import check_conservation, compute_theta_min

from experiments.gate_redesign import gate_sim as sim


@pytest.fixture(scope="module")
def saved():
    return json.loads((sim.HERE / "results.json").read_text(encoding="utf8"))


def mask(trial, rate=.10, adaptive=False):
    return sim.verification_mask(trial.segments, trial.priorities, rate, adaptive,
                                 trial.permutation, trial.offset)


def test_reproducibility_and_no_label_leakage():
    a, b = sim.make_trial(8), sim.make_trial(8)
    selected = mask(a)
    for method in ("flat", *sim.CANDIDATES):
        assert sim.simulate(a, selected, method, 2) == sim.simulate(b, mask(b), method, 2)
    # Force openings so the invariance test cannot pass by universal abstention.
    a = replace(a, segments=np.zeros(100, dtype=int), outcomes=np.ones(100, dtype=bool))
    selected = np.arange(100) % 2 == 0
    altered = replace(a, truth=np.full(sim.SEGMENTS, .30), outcomes=selected)
    for method in ("flat", *sim.CANDIDATES):
        x = sim.simulate(a, selected, method, 2)
        y = sim.simulate(altered, selected, method, 2)
        assert x["opened"] == 1
        for field in ("first_step_sum", "unlocks", "positive_update_weight"):
            assert x[field] == y[field]
        assert 0 < x["positive_update_weight"] <= selected.sum()
        assert y["false_unlocks"] == y["unlocks"]


def test_flat_native_parity_and_historical_incompatibility(saved):
    for v in (1, 19, 20, 40, 100):
        for c in range(v + 1):
            a = v / 100
            native = check_conservation(a, c/v, v, compute_theta_min(a, v)).passed
            assert sim.passes(100, v, c, v, 2) == (v >= 20 and native and c >= 2*(v-c))
    rows = [r for r in saved["runs"] if r["method"] == "flat" and
            r["penalty_ratio"] == 20 and r["verification_rate"] == .01]
    assert len(rows) == 30
    assert all(r["verified"] == 10 and r["starvation_rate"] == 1 for r in rows)


def test_constant_size_gate_inputs_and_candidate_denominators(monkeypatch):
    # The input to a check has the same bounded representation even at a million segments.
    for n in (100, 1_000_000):
        volumes = sim.Volumes(n)
        assert len(volumes.hist) == 101
        volumes.hist = [0] * 101
        volumes.hist[100] = n
        volumes.total = 100*n
        local = sim.Window(issued=5, verified=4, correct=4, lifetime_verified=4)
        denominators = []
        def record(i, v, c, denom, ratio, **options):
            denominators.append(denom)
            return True
        with monkeypatch.context() as m:
            m.setattr(sim, "passes", record)
            for method in ("flat", "A", "B", "C", "E", "F"):
                sim.gate(method, local, sim.Counts(), volumes, 2)
        assert denominators == pytest.approx([4, 10, log1p(5), 100, 4, 4])
    volumes = sim.Volumes(100)
    volumes.update(0, 1)
    assert volumes.total == 1 and volumes.percentile10() == 0


def test_parent_requires_own_evidence_and_cold_phase_ends_permanently():
    volumes = sim.Volumes(100)
    parent = sim.Counts(100, 80, 80)
    child = sim.Window(issued=3, verified=3, correct=3, lifetime_verified=3)
    assert sim.gate("D", sim.Window(), parent, volumes, 2) == 0
    assert sim.gate("D", child, parent, volumes, 2) == 1
    assert sim.gate("D", child, sim.Counts(3, 3, 3), volumes, 2) == 0
    assert sim.gate("F", child, parent, volumes, 2) == .1
    child.lifetime_verified = sim.N_WARM
    assert sim.gate("F", child, parent, volumes, 2) == 0


def test_window_eviction_keeps_correct_support_and_quantile():
    win = sim.Window()
    for x in [1, 0] + [-1]*99 + [1]:
        win.append(x)
    assert (win.issued, win.verified, win.correct, win.lifetime_verified) == (100, 1, 1, 3)
    volumes = sim.Volumes(100)
    for x in range(100):
        volumes.update(0, x)
    assert volumes.percentile10() == pytest.approx(9.9)


def test_false_unlock_limit_rejects_unsafe_and_undefined(saved):
    at_twenty = [r for r in saved["runs"] if r["penalty_ratio"] == 20]
    assert all(r["false_unlocks"] == r["unlocks"] for r in at_twenty)
    assert any(r["unlocks"] for r in at_twenty)
    for row in saved["summary"]:
        if sim.qualifies(row):
            assert row["false_unlock_rate"][0] <= .01
    assert not sim.qualifies({"starvation_rate": [.1], "false_unlock_rate": [None]})
    assert not sim.qualifies({"starvation_rate": [.1], "false_unlock_rate": [.011]})


def test_twenty_to_one_budget_bound(saved):
    for row in saved["runs"]:
        assert 0 <= row["positive_update_weight"] <= row["verified"]
        assert row["opened"] <= row["verified"]
        if row["penalty_ratio"] == 20 and row["verification_rate"] == .01:
            assert row["starvation_rate"] >= .90
    assert not any(sim.qualifies(r) for r in saved["summary"] if r["penalty_ratio"] == 20)


def test_easy_case_preserves_cost_boundary_and_ranking(saved):
    assert sim.passes(30, 30, 20, 30, 2)
    assert not sim.passes(30, 30, 19, 30, 2)
    assert not sim.passes(30, 30, 20, 30, 20)
    easy = [r for r in saved["summary"] if r["penalty_ratio"] == 2]
    assert len(easy) == 21 and any(r["unlocks"] for r in easy)
    assert all(not sim.qualifies(r) for r in easy)
    assert sim.qualifies({"starvation_rate": [.199], "false_unlock_rate": [.01]})


def test_zipf_law_and_budget_neutral_random_sampling():
    p = sim.zipf_probabilities()
    assert p.sum() == pytest.approx(1)
    assert p[0]/p[9] == pytest.approx(10**1.5)
    trial = sim.make_trial(11)
    volumes = np.bincount(trial.segments, minlength=100)
    for rate in sim.RATES:
        rates = sim.adaptive_rates(volumes, rate)
        assert rates @ volumes == pytest.approx(1000 * rate)
        assert np.all((0 <= rates) & (rates <= 1))
        assert rates[volumes.argmax()] < rates[volumes == 1][0]
        uniform = mask(trial, rate)
        assert uniform.sum() == mask(trial, rate, True).sum() == int(1000*rate)
        assert trial.priorities[uniform].max() < trial.priorities[~uniform].min()
    # Also exercise saturation when one stratum has most of the population.
    counts = np.array([1, 2, 997])
    rates = sim.adaptive_rates(counts, .9)
    assert rates[0] == 1 and rates @ counts == pytest.approx(900)


def test_seed_intervals_and_pooled_denominators():
    m, lo, hi = sim.mean_ci(range(30))
    expected_margin = 2.045229642 * np.std(range(30), ddof=1) / sqrt(30)
    assert (m, lo, hi) == pytest.approx((14.5, 14.5-expected_margin, 14.5+expected_margin))
    rows = [{"n": 1, "d": 1}, {"n": 0, "d": 9}] * 15
    point, low, high = sim.pooled(rows, "n", "d")
    assert low < point == .1 < high
    assert sim.pooled([{"n": 0, "d": 0}] * 30, "n", "d") == [None]*3


def test_results_complete_with_exact_budgets(saved):
    runs = saved["runs"]
    keys = {(r["method"], r["penalty_ratio"], r["verification_rate"], r["seed"]) for r in runs}
    assert len(runs) == len(keys) == 2520
    assert keys == {(m, p, v, s) for m in ("flat", *sim.CANDIDATES)
                    for p in sim.RATIOS for v in sim.RATES for s in range(30)}
    assert all(r["verified"] == round(1000*r["verification_rate"]) for r in runs)
    assert len(saved["summary"]) == 84


def test_analysis_matches_results_and_declares_no_winner(saved):
    text = (sim.HERE / "analysis.md").read_text(encoding="utf8")
    assert text == sim.report(saved)
    assert sum(line.startswith(("| 1%", "| 5%", "| 10%")) for line in text.splitlines()) == 84
    assert "retain the current production gate" in text
    assert all(f"- {m} ({sim.NAMES[m]}): 0/12." in text for m in sim.CANDIDATES)
