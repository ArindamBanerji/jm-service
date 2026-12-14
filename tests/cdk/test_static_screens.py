"""Exercise the distribution pipeline against the published, multi-seed artifact panel."""
import hashlib
import json
from pathlib import Path
from shutil import copytree
from statistics import mean, stdev

import pytest

from experiments.cdk.build_static_data import EXPERIMENTS, ROOT, package

ARTIFACTS = ROOT / "artifacts/cdk"


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("static-cdk")
    package(ARTIFACTS, target)
    return target


def load(target: Path, name: str):
    return json.loads((target / "src/data" / f"{name}.json").read_bytes())


def test_build_static_data_produces_all_files(built: Path, tmp_path: Path) -> None:
    for name in ("manifests", "results", "dealers", "build_meta", "evidence"):
        assert load(built, name)
    for ex in EXPERIMENTS:
        chart = built / "public/charts" / ex / "chart.png"
        source = ARTIFACTS / "seed-21" / ex / ("aggregate_chart.png" if ex == "EX-5" else "chart.png")
        assert chart.read_bytes() == source.read_bytes()
        assert (built / "public/evidence/seed-21" / ex / "series.json").is_file()
    with pytest.warns(UserWarning, match="Incomplete evidence"):
        package(tmp_path / "absent", tmp_path / "empty")
    assert all(not x["seeds"] for x in load(tmp_path / "empty", "evidence").values())


def test_dealers_json_has_five_dealers(built: Path) -> None:
    dealers = load(built, "dealers")
    assert [d["name"] for d in dealers] == ["Honda Dallas", "BMW Scottsdale", "Rural Chevy", "Ford Midsize", "New Toyota"]
    assert [d["name"] for d in dealers if d["target"]] == ["New Toyota"]
    cases = load(built, "results")["seed-21"]["EX-1"]["dealers"]
    for dealer in dealers:
        rates = [r["arms"]["learning"]["total"]["business_rate"] for r in cases if r["dealer"] == dealer["id"]]
        result = dealer["experiments"]["EX-1"]
        assert result["metrics"][0]["learning"] == {"mean": mean(rates), "sd": stdev(rates), "n": 3}
        assert sum(result["mix"].values()) == result["counts"][0][1]


def test_results_json_has_all_experiments(built: Path) -> None:
    results = load(built, "results")["seed-21"]
    assert set(results) == set(EXPERIMENTS)
    for ex, series in results.items():
        folder = ARTIFACTS / "seed-21" / ex
        if ex == "EX-5":
            assert series == {s: json.loads((folder / f"{s}_series.json").read_bytes()) for s in ("upsell", "dispatch", "parts")}
        else:
            assert series == json.loads((folder / "series.json").read_bytes())
    transfer = load(built, "evidence")["EX-6"]["transfer"]
    assert len(transfer) == 3
    for actual, original in zip(transfer, results["EX-6"]["runs"]):
        assert actual["arms"]["cold"]["opening"] == original["arms"]["cold"]["first_gate_open"]


def test_manifest_hashes_match(built: Path, tmp_path: Path) -> None:
    meta = load(built, "build_meta")
    assert len(meta["manifest_hashes"]) == 8
    for key, digest in meta["manifest_hashes"].items():
        folder = ARTIFACTS / key
        source = folder / "manifest.json"
        if not source.is_file():
            source = folder.parent / "manifest.json"
        assert hashlib.sha256(source.read_bytes()).hexdigest() == digest
        manifest = json.loads(source.read_bytes())
        for name, expected in manifest["outputs"].items():
            output = source.parent / name
            if output.parent == folder:
                assert meta["hashes"][key + "/" + output.name] == {"expected": expected, "actual": expected}
    root = tmp_path / "artifacts"
    folder = root / "seed-21/EX-2"
    copytree(ARTIFACTS / "seed-21/EX-2", folder)
    with (folder / "chart.png").open("ab") as f:
        f.write(b"hash-drift")
    with pytest.warns(UserWarning) as messages:
        package(root, tmp_path / "drift")
    assert any("hash mismatch" in str(item.message) for item in messages)
    assert load(tmp_path / "drift", "results")["seed-21"]["EX-2"]
    with pytest.warns(UserWarning, match="Incomplete evidence"):
        package(tmp_path / "absent", tmp_path / "drift")
    assert not (tmp_path / "drift/public/charts/EX-2/chart.png").exists()


def test_build_meta_has_required_fields(built: Path) -> None:
    from datetime import datetime
    meta = load(built, "build_meta")
    assert datetime.fromisoformat(meta["timestamp"]).utcoffset() is not None
    assert meta["code_revision"] and meta["seeds"] == [21, 22, 23]
    assert all(item["seeds"] == meta["seeds"] for item in load(built, "evidence").values())


def test_six_screen_routes_and_gap_sources() -> None:
    frontend = ROOT / "experiments/cdk/frontend/src"
    layout = (frontend / "components/Layout.tsx").read_text(encoding="utf-8")
    for route in ("fleet", "fixedops", "evidence", "transfer", "recall", "ledger"):
        assert f'id: "{route}"' in layout
    gap = (frontend / "screens/GapScreen.tsx").read_text(encoding="utf-8")
    for domain in ("www.cdkglobal.com", "news.dealershipguy.com", "www.nada.org", "www.solera.com", "tekion.com"):
        assert "https://" + domain + "/" in gap
    assert "How will we measure success?" in gap


def test_factor_separation_and_replay_provenance(built: Path) -> None:
    from experiments.cdk.capture_live_replay import capture
    for dealer in load(built, "dealers"):
        result = dealer["experiments"]["EX-1"]
        assert result["topFactor"] and 0 < result["separation"] <= 1
        assert set(result["accuracy"]) == set(result["mix"])
    captures = load(ROOT / "experiments/cdk/frontend", "appointment_replay")["cases"]
    assert len(captures) == 35
    for category, saved in captures.items():
        assert capture(*category.split("__")) == saved
        assert not saved["no_show"]["learned"]


def test_pricing_card_states_terms_and_contact():
    from urllib.parse import unquote
    source = (ROOT / "experiments/cdk/frontend/src/components/PricingCard.tsx").read_text(encoding="utf-8")
    for term in ("$149/mo", "2,000", "$0.02", "3 rooftops", "90 days", "illustrative", "weekly accuracy report"):
        assert term in source
    assert "mailto:banerji.arindam@gmail.com?subject=CDK JM Pilot Inquiry" in unquote(source)


def test_pooled_gates_use_each_seeds_five_rooftops(built):
    evidence = load(built, "evidence")["EX-1"]
    series = load(built, "results")["seed-21"]["EX-1"]
    assert [p["seed"] for p in evidence["pooledGates"]] == [21, 22, 23]
    for pooled in evidence["pooledGates"]:
        rows = [r for r in series["dealers"] if r["seed"] == pooled["seed"]]
        assert len(rows) == 5
        windows = [s for r in rows for s in r["arms"]["learning"]["windows"][-1]["gate"].values()]
        assert pooled["verified"] == sum(s["verified"] for s in windows)
        assert pooled["issued"] == sum(s["issued"] for s in windows)
        assert pooled["status"] == "OPEN"
