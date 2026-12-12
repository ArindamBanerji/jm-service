"""CDK-D06 production-package qualification proofs."""

from __future__ import annotations

import hashlib
from pathlib import Path

from experiments.cdk.fixed_ops.evidence import build_manifest, load_envelopes
from experiments.cdk.fixed_ops.live_adapter import FixedOpsAdapter, ScoreInput


ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "experiments/cdk/frontend"
DATA = ROOT / "experiments/cdk/data"
DIST = FRONTEND / "dist"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_production_build_contains_index_and_cdk_base() -> None:
    index = DIST / "index.html"
    assert index.is_file()
    text = index.read_text(encoding="utf-8")
    assert "/cdk/" in text
    assert (FRONTEND / "vite.config.ts").read_text(encoding="utf-8").count('base: "/cdk/"') == 1


def test_all_result_envelope_hashes_match_evidence_manifest() -> None:
    manifest = build_manifest(DATA)
    envelopes = load_envelopes(DATA)["experiments"]
    for claim in manifest["claims"]:
        source = claim["evidence_source"]
        result_path = envelopes[source["experiment_id"]]["_paths"]["result"]
        drilldown_path = envelopes[source["experiment_id"]]["_paths"]["experiment"]
        assert source["result_sha256"] == _sha(result_path)
        assert source["drilldown_sha256"] == _sha(drilldown_path)


def test_evidence_manifest_has_no_unsupported_claims() -> None:
    manifest = build_manifest(DATA)
    assert manifest["unsupported_claims"] == []
    assert len(manifest["claims"]) == 8


def test_replay_adapter_covers_all_five_scenarios_without_network() -> None:
    adapter = FixedOpsAdapter()
    for scenario in ("CDK-06", "CDK-08", "CDK-09", "CDK-10", "CDK-11"):
        kind = "acceptance" if scenario == "CDK-11" else "attendance"
        result = adapter.score(ScoreInput(scenario=scenario, store="qualification/store", kind=kind, category="maintenance", case_id=f"{scenario}-case", idempotency_key=f"qualification-{scenario}", factors=(0.5, 0.5, 0.5, 0.5, 0.5, 0.5)))
        assert result["mode"] == "replay"
        assert result["replay"] is True
        assert result["receipt_id"]


def test_production_build_is_under_two_megabytes() -> None:
    files = [path for path in DIST.rglob("*") if path.is_file()]
    total = sum(path.stat().st_size for path in files)
    assert total < 2 * 1024 * 1024, f"production bundle is {total} bytes"

