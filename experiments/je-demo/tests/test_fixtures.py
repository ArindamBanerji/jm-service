from __future__ import annotations

from collections import Counter
import json
import re
from uuid import UUID

import pytest

from fixtures.common import CODES, fixture
from jm_hosted.models import SpaceCreate

EXPECTED = {"eb01": [50], "eb02": [80], "eb03": [30, 20, 10], "eb04": [106], "eb05": [40], "eb06": [1000]}


@pytest.mark.parametrize("code", CODES)
def test_fixture_contract(code):
    data = fixture(code)
    rows = data["decisions"]
    for config in data["spaces"].values():
        assert SpaceCreate.model_validate(config).name == config["name"]
    assert list(Counter(r["space"] for r in rows).values()) == EXPECTED[code]
    for row in rows:
        space = data["spaces"][row["space"]]
        assert row["category"] in space["categories"]
        assert set(row["factors"]) == set(space["factors"])
        assert all(0 <= value <= 1 for value in row["factors"].values())
        assert re.fullmatch(code + r"-case-\d{4}", row["reference_id"])
        assert row["outcome"] in {"confirm", "override", "pending"}
    assert len({(r["space"], r["reference_id"]) for r in rows}) == len(rows)


@pytest.mark.parametrize("code", CODES)
def test_seed_cli_is_repeatable_and_ids_are_real(cli, api, code):
    script = f"fixtures/seed_{code}.py"
    ids = []
    for repeat in range(2):
        if code == "eb06" and repeat:
            baseline = cli(script, "--dispatch-phase", "baseline")
            assert baseline.returncode == 0, baseline.stderr
            saved = json.loads(baseline.stdout)
            assert saved["baseline_ready_at"]
            result = cli(script, "--dispatch-phase", "recent")
            assert result.returncode == 0, result.stderr
            assert json.loads(result.stdout)["dispatch_id"] == saved["dispatch_id"]
        else:
            result = cli(script)
        assert result.returncode == 0, result.stderr
        parsed = json.loads(result.stdout)
        by_name = {s["config"]["name"]: s["id"] for s in api.pages("/spaces")}
        names = fixture(code)["spaces"]
        created = {parsed[key + "_id"] for key in names}
        assert created == {by_name[spec["name"]] for spec in names.values()}
        assert len(created) == len(names)
        ids.append(created)
    assert ids[0].isdisjoint(ids[1])
    assert ids[0].isdisjoint(s["id"] for s in api.pages("/spaces"))
    if code == "eb03":
        chains = [api.call("GET", f'/spaces/{parsed[role + "_id"]}/chain')["chains"][0] for role in ("buyer", "ap")]
        assert [c["chain_id"] for c in chains] == parsed["chain_ids"]
        assert all(c["propagation_count"] > 0 for c in chains)


def test_dispatch_per_agent_outcomes():
    data = fixture("eb06")
    reps = data["agents"]
    assert list(reps) == [f"rep_{i:03}" for i in range(1, 6)]
    assert all(UUID(x) for x in reps.values())
    assert Counter(r["agent_id"] for r in data["decisions"]) == dict.fromkeys(reps.values(), 200)
    counts = Counter(r["phase"] for r in data["decisions"] if r["agent_id"] == reps["rep_003"] and r["outcome"] == "confirm")
    assert counts == {"baseline": 90, "recent": 70}


def test_policy_edges_and_reserved_packets():
    data = fixture("eb02")
    assert data["spaces"]["old_policy"]["effective_until"] == "2026-12-31"
    assert data["spaces"]["new_policy"]["effective_from"] == "2027-01-01"
    assert Counter(r["outcome"] for r in data["decisions"]) == {"confirm": 50, "pending": 30}


def test_payroll_and_aviation_counts():
    assert Counter(r["category"] for r in fixture("eb05")["decisions"]) == {"shift_correction": 30, "pay_dispute": 10}
    assert Counter(r["category"] for r in fixture("eb04")["decisions"]) == {"routine_receipt": 100, "serial_conflict": 6}
