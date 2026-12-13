"""D04 evidence-linker and FAQ proof groups."""

from __future__ import annotations

import hashlib
import importlib
from pathlib import Path
from typing import Any

from experiments.cdk.fixed_ops.evidence import build_manifest, load_envelopes
from experiments.cdk.fixed_ops.faq import build_faq, verify_faq


ROOT = Path(__file__).resolve().parents[2] / "experiments/cdk/data"


def _get(document: dict[str, Any], path: str) -> Any:
    value: Any = document
    for part in path.split("."):
        value = value[part]
    return value


def test_all_faq_answers_use_real_envelope_values() -> None:
    faq = build_faq(ROOT)
    envelopes = load_envelopes(ROOT)["experiments"]
    assert len(faq["entries"]) == 8
    for entry in faq["entries"]:
        source = entry["evidence_source"]["experiment_id"]
        envelope = envelopes[source]
        for path, value in entry["supporting_numbers"].items():
            metric = _get(envelope, path)
            assert value == metric["value"]
        assert entry["short_answer"]


def test_evidence_manifest_covers_all_five_scenarios() -> None:
    manifest = build_manifest(ROOT)
    assert set(manifest["scenario_to_experiments"]) == {
        "CDK-06",
        "CDK-08",
        "CDK-09",
        "CDK-10",
        "CDK-11",
    }
    assert len(manifest["claims"]) == 8
    assert all(
        manifest["scenario_summaries"][scenario]["experiments"]
        for scenario in manifest["scenario_to_experiments"]
    )


def test_unsupported_claims_are_explicitly_empty_and_modeled_claims_documented() -> (
    None
):
    manifest = build_manifest(ROOT)
    assert manifest["unsupported_claims"] == []
    assert set(manifest["modeled_claims"]) == {
        claim["id"] for claim in manifest["claims"] if claim["id"] != "CDK-10-control"
    }


def test_cross_references_are_bidirectional() -> None:
    manifest = build_manifest(ROOT)
    for scenario, experiments in manifest["scenario_to_experiments"].items():
        for experiment in experiments:
            assert scenario in manifest["experiment_to_scenarios"][experiment]
    for experiment, scenarios in manifest["experiment_to_scenarios"].items():
        for scenario in scenarios:
            assert experiment in manifest["scenario_to_experiments"][scenario]
    for experiment, claim_ids in manifest["experiment_to_claims"].items():
        assert claim_ids
        assert all(
            claim_id in {claim["id"] for claim in manifest["claims"]}
            for claim_id in claim_ids
        )


def test_drilldown_checksums_match_source_envelopes() -> None:
    manifest = build_manifest(ROOT)
    envelopes = load_envelopes(ROOT)["experiments"]
    for claim in manifest["claims"]:
        source = claim["evidence_source"]
        experiment = envelopes[source["experiment_id"]]
        assert (
            source["result_sha256"]
            == hashlib.sha256(experiment["_paths"]["result"].read_bytes()).hexdigest()
        )
        assert (
            source["drilldown_sha256"]
            == hashlib.sha256(
                experiment["_paths"]["experiment"].read_bytes()
            ).hexdigest()
        )
        assert claim["drill_down"]


def test_faq_and_evidence_import_cleanly_with_fixed_ops_modules() -> None:
    for module in (
        "experiments.cdk.fixed_ops.evidence",
        "experiments.cdk.fixed_ops.faq",
    ):
        assert importlib.import_module(module)
    assert verify_faq(ROOT) == {"entries": 8, "claims": 8, "unsupported": 0}
