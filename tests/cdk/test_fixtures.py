"""Contract checks for the committed fictional dealer fixtures."""
import hashlib
import json
import math
from datetime import datetime
from pathlib import Path

from experiments.cdk.generate import DEALERS, generate

ROOT = Path(__file__).resolve().parents[2] / "fixtures" / "cdk"


def files():
    return [ROOT / dealer / f"EX-{index}.json" for dealer in DEALERS for index in range(1, 9)]


def test_all_fixture_files_exist():
    assert all(path.exists() for path in files())
    assert (ROOT / "schema.json").exists() and (ROOT / "manifest.json").exists()
    assert len(list(ROOT.rglob("*.json"))) == 42


def test_factor_axes_match_schema():
    schema = json.loads((ROOT / "schema.json").read_text())
    for path in files():
        fixture = json.loads(path.read_text())
        for surface in fixture["surfaces"]:
            names = [factor["name"] for factor in schema["surfaces"][surface]["factors"]]
            actual = fixture["factors"] if len(fixture["surfaces"]) == 1 else fixture["factors"][surface]
            assert actual == names
        for case in fixture["cases"]:
            surface = case.get("surface", fixture["surface"])
            assert len(case["factors"]) == len(schema["surfaces"][surface]["factors"])


def test_numeric_bounds():
    for path in files():
        for case in json.loads(path.read_text())["cases"]:
            assert all(isinstance(value, (float, int)) and math.isfinite(value) and 0 <= value <= 1 for value in case["factors"])


def test_action_eligibility():
    schema = json.loads((ROOT / "schema.json").read_text())
    for path in files():
        fixture = json.loads(path.read_text())
        for case in fixture["cases"]:
            surface = case.get("surface", fixture["surface"])
            allowed = case["allowed_actions"]
            assert allowed and set(allowed) <= set(schema["surfaces"][surface]["actions"])
            assert case["evaluation"]["correct_action"] in allowed
            assert set(case["evaluation"]["outcome_by_action"]) == set(allowed)


def test_evidence_chronology():
    for path in files():
        for case in json.loads(path.read_text())["cases"]:
            assert datetime.fromisoformat(case["maturity_time"].replace("Z", "+00:00")) >= datetime.fromisoformat(case["occurrence_time"].replace("Z", "+00:00"))


def test_cross_space_joins_ex5():
    fixture = json.loads((ROOT / "ford_midsize" / "EX-5.json").read_text())
    by_id = {case["case_id"]: case for case in fixture["cases"]}
    assert len(by_id) == 720
    for case in fixture["cases"]:
        assert len(case["cross_space_case_ids"]) == 2
        assert all(by_id[linked]["repair_order_id"] == case["repair_order_id"] for linked in case["cross_space_case_ids"])


def test_byte_stable_replay(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    generate(21, a)
    generate(21, b)
    for relative in [Path("schema.json"), *(Path(dealer) / f"EX-{index}.json" for dealer in DEALERS for index in range(1, 9))]:
        assert (a / relative).read_bytes() == (b / relative).read_bytes()
    ma = json.loads((a / "manifest.json").read_text())
    mb = json.loads((b / "manifest.json").read_text())
    ma["cli_arguments"]["out"] = mb["cli_arguments"]["out"]
    assert ma == mb


def test_different_seed_variation(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    generate(21, a)
    generate(42, b)
    assert hashlib.sha256((a / "honda_dallas" / "EX-1.json").read_bytes()).digest() != hashlib.sha256((b / "honda_dallas" / "EX-1.json").read_bytes()).digest()


def test_cdk_scheduling_vocabulary():
    from experiments.cdk.appointment_contract import FACTORS, SERVICES, repair_type_value
    bundle = json.loads((ROOT / "schema.json").read_bytes())
    replay = json.loads((ROOT.parents[1] / "experiments/cdk/frontend/src/data/appointment_replay.json").read_bytes())
    assert tuple(bundle["surfaces"]["aiva"]["categories"]) == SERVICES
    assert tuple(f["name"] for f in bundle["surfaces"]["aiva"]["factors"]) == FACTORS
    assert tuple(replay["factors"]) == FACTORS
    assert replay["services"] == {s: repair_type_value(s) for s in SERVICES}
    assert set(replay["cases"]) == {d + "__" + s for d in DEALERS for s in SERVICES}
