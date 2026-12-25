import asyncio
import json

import numpy as np
import pytest
from PIL import Image

from experiments.cdk.fleet_experiment import save, simulate
from experiments.cdk.fleet_transfer import (
    AttendanceScorer, CHANNELS, FACTOR_NAMES, compute_fleet_priors,
    create_cold_start_rooftop, seed_global_mean,
)


@pytest.fixture(scope="module")
def result():
    return asyncio.run(simulate())


def trained_store():
    store = {}
    for eid, values in (("group-honda-dallas", [0.25, 0.75]), ("group-ford-reno", [0.5])):
        roof = create_cold_start_rooftop(store, eid)
        for value in values:
            asyncio.run(roof.verify([value] * 6, value < 0.6))
    return store


def test_fleet_prior_computation():
    store = trained_store()
    priors = compute_fleet_priors(store, list(store))
    for key in FACTOR_NAMES:
        prior = priors[key]
        assert (prior.count, prior.sum, prior.sum_sq) == (3, 1.5, 0.875)
        assert prior.variance == pytest.approx(1 / 24)
        assert priors["miss_" + key].sum == 0.75
    assert priors["miss"].sum == 2


def test_global_mean_seeding():
    store = trained_store()
    scorer = AttendanceScorer()
    priors = compute_fleet_priors(store, ["group-honda-dallas"])
    seed_global_mean(scorer, priors)
    cold = create_cold_start_rooftop(store, "group-subaru-salem")
    assert all(scorer.posterior(cold, k) == priors[k].mean for k in CHANNELS)
    show, miss = scorer.centroids(cold)
    np.testing.assert_allclose(show, 0.75)
    np.testing.assert_allclose(miss, 0.25)
    assert scorer.score(cold, "repair", [0.25] * 6) == "likely_no_show"


def test_cold_start_entity():
    roof = create_cold_start_rooftop({}, "group-honda-dallas")
    assert all((r.count, r.sum, r.sum_sq) == (0, 0.0, 0.0) for r in roof.stats.values())


@pytest.mark.parametrize("n,weight", [(0, 1), (5, 0.5), (6, 5 / 11), (20, 0.2)])
def test_kappa_convergence(n, weight):
    roof = create_cold_start_rooftop({}, "group-honda-dallas")
    scorer = AttendanceScorer()
    for _ in range(n):
        asyncio.run(roof.verify([0] * 6, False))
    assert scorer.posterior(roof, "miss") == pytest.approx(weight * 0.5)


def test_empty_fleet_prior():
    with pytest.raises(ValueError):
        compute_fleet_priors({}, [])


def test_duplicate_fleet_donor():
    store = trained_store()
    with pytest.raises(ValueError):
        compute_fleet_priors(store, [next(iter(store))] * 2)


def test_cold_start_preserves_existing_entity():
    store = trained_store()
    with pytest.raises(ValueError):
        create_cold_start_rooftop(store, next(iter(store)))
    assert next(iter(store.values())).stats["miss"].count == 2


def test_invalid_factors_leave_all_channels_unchanged():
    roof = create_cold_start_rooftop({}, "group-honda-dallas")
    with pytest.raises(ValueError):
        asyncio.run(roof.verify([0] * 5 + [float("nan")], True))
    assert all(r.count == 0 for r in roof.stats.values())


def test_bayshore_strategy_preserved(result):
    row = result["r02"]["bayshore"]
    assert row["top_factor"] == "appointment_lead_time"
    assert row["strategy"] == "offer_better_slot"
    assert round(100 * row["attendance"], 2) == 98.48


def test_ridgeline_strategy_preserved(result):
    row = result["r02"]["ridgeline"]
    assert row["top_factor"] == "confirmation_status"
    assert row["strategy"] == "extra_confirm"
    assert round(100 * row["attendance"], 2) == 97.90


@pytest.mark.parametrize("alias,bounds", [("bayshore", [10641, 14552]), ("ridgeline", [9536, 13283])])
def test_revenue_ci_excludes_zero(result, alias, bounds):
    row = result["r02"][alias]
    assert row["bookings"] == 1050
    assert list(map(round, row["monthly_modeled_revenue_ci95"])) == bounds


def test_24_rooftop_fleet_runs(result, tmp_path):
    save(result, tmp_path)
    saved = json.loads((tmp_path / "result.json").read_bytes())
    assert len(saved["rooftops"]) == 24
    for tier, low, high in (("high", 200, 999), ("medium", 80, 200), ("low", 20, 80)):
        rows = [r for r in saved["rooftops"] if r["tier"] == tier]
        assert len(rows) == 8
        assert all(low <= r["volume"] < high and r["verified"] == 3 * r["volume"] for r in rows)
    images = sorted((tmp_path / "charts").glob("*.jpg"))
    assert len(images) == 3
    for path in images:
        with Image.open(path) as image:
            assert image.format == "JPEG"
            image.verify()


@pytest.mark.parametrize("decision", [10, 20, 50])
def test_transfer_advantage_positive(result, decision):
    row = next(r for r in result["checkpoints"] if r["decision"] == decision)
    assert row["fleet_hits"] / decision == row["fleet"] > row["neutral"] == row["neutral_hits"] / decision


def test_factor_divergence_nonzero(result):
    matrix = np.array([row["divergence"] for row in result["rooftops"]])
    weights = [row["verified"] for row in result["rooftops"]]
    assert matrix.shape == (24, 6)
    assert np.all(np.ptp(matrix, axis=0) > 0)
    np.testing.assert_allclose(np.average(matrix, axis=0, weights=weights), 0, atol=1e-12)


def test_month_one_prior_excludes_acquisition(result):
    assert result["priors"]["miss"]["count"] == sum(r["volume"] for r in result["rooftops"])
    assert [r["month"] for r in result["series"]] == [2] * 100 + [3] * 100
    m2, m3 = [np.abs(m["acquisition_factor_contrast"]) for m in result["months"][1:]]
    assert m3[4] > m2[4] and m3[1] < m2[1]
