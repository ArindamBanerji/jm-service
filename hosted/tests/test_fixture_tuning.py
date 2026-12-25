"""Measured acceptance checks for the tuned Expertise Journey fixture."""
from __future__ import annotations

import json
import os

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from jm_hosted.main import create_app
from scripts.seed_expertise_journey import FIXTURE, JourneyClient, booking, seed_journey
from fixtures.expertise_journey.truth_generator import determine_truth, generate_factors


@pytest.fixture(scope="module")
def tuned_result(tmp_path_factory: pytest.TempPathFactory):
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    key = Ed25519PrivateKey.generate()
    old_keys = os.environ.get("JM_EVIDENCE_PUBLIC_KEYS")
    os.environ["JM_EVIDENCE_PUBLIC_KEYS"] = json.dumps({
        "tenant-a": {fixture["oracle_policy"]: {"v1": key.public_key().public_bytes_raw().hex()}}
    })
    app = create_app(in_memory=True)
    app.state.fixture_plans = {"tenant-a": "pro"}
    with TestClient(app) as http:
        http.headers.update({"X-API-Key": "demo-owner-a"})
        client = JourneyClient(http, "tenant-a", key)
        journal = tmp_path_factory.mktemp("tuned-journey") / "journal.json"
        result = seed_journey(client, fixture, journal)
    if old_keys is None:
        os.environ.pop("JM_EVIDENCE_PUBLIC_KEYS", None)
    else:
        os.environ["JM_EVIDENCE_PUBLIC_KEYS"] = old_keys
    return result, fixture


def _gates(result):
    return {row["category"]: row for row in result.spaces["mature"]["gates"]}


def test_tier1_categories_open_gates(tuned_result):
    result, fixture = tuned_result
    gates = _gates(result)
    print("per-category accuracy:", {category: {"verified": row["verified"], "accuracy": row["q"], "status": row["status"]}
                                     for category, row in gates.items()})
    expected = {category for category, tier in fixture["tiers"].items() if tier == "tier1"}
    assert {category for category, row in gates.items() if row["status"] == "OPEN"} == expected


def test_tier2_categories_closed(tuned_result):
    result, fixture = tuned_result
    gates = _gates(result)
    for category, tier in fixture["tiers"].items():
        if tier == "tier2":
            assert gates[category]["status"] == "CLOSED"
            assert gates[category]["verified"] == 10


def test_cold_accuracy_range_70_72(tuned_result):
    result, _ = tuned_result
    cold = result.spaces["mature"]["jev"]["cold_accuracy"]
    print(f"cold accuracy: {cold:.6f}")
    assert 0.70 <= cold <= 0.72


def test_learned_accuracy_range_81_83(tuned_result):
    result, _ = tuned_result
    learned = result.spaces["mature"]["jev"]["learned_accuracy"]
    print(f"learned accuracy: {learned:.6f}")
    assert 0.81 <= learned <= 0.83


def test_jev_positive_lift_10_12pp(tuned_result):
    result, _ = tuned_result
    jev = result.spaces["mature"]["jev"]
    lift = jev["delta"]
    print(f"JEV lift: {lift:.6f} ({lift * 100:.2f}pp)")
    assert 0.10 <= lift <= 0.12


def test_entity_specific_patterns_differ(tuned_result):
    _, fixture = tuned_result
    factors = generate_factors("warranty", "demo-alder", 0)
    alder = determine_truth("warranty", "demo-alder", factors,
                            fixture["category_rules"], fixture["entity_overrides"])
    birch = determine_truth("warranty", "demo-birch", factors,
                            fixture["category_rules"], fixture["entity_overrides"])
    assert alder != birch


def test_fixture_deterministic_seed42(tuned_result):
    _, fixture = tuned_result
    def sequence():
        rows = []
        verified = 0
        for index in range(200):
            row = booking(fixture, "mature", index, verified)
            rows.append(row)
            verified += int(row["verify"])
        return rows
    first = sequence()
    second = sequence()
    assert first == second
    assert fixture["seed"] == 42


def test_existing_seed_tests_still_pass(tuned_result):
    result, _ = tuned_result
    mature = result.spaces["mature"]
    early = result.spaces["early"]
    assert (mature["scored"], mature["verified"], sum(row["status"] == "OPEN" for row in mature["gates"])) == (200, 150, 4)
    assert (early["scored"], early["verified"], sum(row["status"] == "OPEN" for row in early["gates"])) == (30, 10, 0)
