"""Evidence index and drill-down linker for the frozen CDK fixed-ops runs."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from .contracts import ScenarioResult, canonical, read_manifest


MANIFEST_SHA256 = "0e108bb8c09c989e62435dd22a44e0b363b2dc4218b70a824e3f73bafd791fb6"
SCENARIOS = ("CDK-06", "CDK-08", "CDK-09", "CDK-10", "CDK-11")

SCENARIO_TITLES = {
    "CDK-06": "The Store You Bought on Friday",
    "CDK-08": "Reminders Stopped at 14%",
    "CDK-09": "The Week the Recall Hit",
    "CDK-10": "What the Month Owes You",
    "CDK-11": "The Cabin Filter She Always Declines",
}

SCENARIO_CHECKPOINTS = {
    "CDK-06": "result.measured.ramp",
    "CDK-08": "result.measured.stores",
    "CDK-09": "result.measured.tracks",
    "CDK-10": "result.measured.january_summary",
    "CDK-11": "result.measured.checkpoints",
}

CLAIMS: tuple[dict[str, Any], ...] = (
    {
        "id": "CDK-06-transfer",
        "scenario": "CDK-06",
        "headline": "An enrolled dealer group can seed a new rooftop's starting recommendations without transferring local gate authority.",
        "proof_group": "D02-1 donor isolation and aggregation",
        "metric_paths": (
            "result.measured.donor_count",
            "result.measured.panel_cases",
            "result.catalog.group_attendance_rate",
            "result.catalog.target_decision_10_advantage_pp",
        ),
        "drill_down_paths": ("same_booking",),
        "caveat": "Transfer priors improve initial recommendation quality. Gate opening requires local verified outcomes and may not be faster than cold start on this fixture.",
    },
    {
        "id": "CDK-06-ramp",
        "scenario": "CDK-06",
        "headline": "New-store readiness is measured at paired decision checkpoints rather than asserted from a prior.",
        "proof_group": "D02-2 paired checkpoints and ramp",
        "metric_paths": (
            "result.catalog.ramp_verified",
            "result.catalog.ramp_open_counts",
            "result.measured.ramp",
            "result.measured.first_open_decision",
        ),
        "drill_down_paths": ("ramp",),
        "caveat": "Transfer priors improve initial recommendation quality. Gate opening requires local verified outcomes and may not be faster than cold start on this fixture. A NULL first-open value is a censored run, not a failure hidden by the presentation.",
    },
    {
        "id": "CDK-08-factors",
        "scenario": "CDK-08",
        "headline": "Matched no-show plateaus can have different store-local factor rankings.",
        "proof_group": "D02-3 plateau identity and D02-4 factor order",
        "metric_paths": (
            "result.catalog.plateau",
            "result.catalog.bayshore_factor_ranking",
            "result.catalog.ridgeline_factor_ranking",
            "result.measured.matched_no_show_rates",
        ),
        "drill_down_paths": ("stores",),
        "caveat": "Factor strength is associative evidence for a prospective lever, not a causal intervention estimate.",
    },
    {
        "id": "CDK-09-detection",
        "scenario": "CDK-09",
        "headline": "A recall shock can close only the affected category after verified evidence crosses the configured boundary.",
        "proof_group": "D02-5 selective shock and detection delay",
        "metric_paths": (
            "result.catalog.shock_appointments",
            "result.catalog.detection_lag_days",
            "result.catalog.detection_lag_verified",
            "result.measured.timeline",
            "result.measured.tracks",
        ),
        "drill_down_paths": ("timeline", "tracks"),
        "caveat": "The six-track timeline is a deterministic replay policy, not a live dealer gate measurement.",
    },
    {
        "id": "CDK-09-recovery",
        "scenario": "CDK-09",
        "headline": "During a closed recall gate, scoring remains visible while automation stays at zero until recovery.",
        "proof_group": "D02-6 reopening and zero automation",
        "metric_paths": (
            "result.catalog.closure_automation",
            "result.catalog.reopen_day",
            "result.catalog.recall_accuracy_path",
            "result.measured.tracks",
        ),
        "drill_down_paths": ("timeline", "tracks"),
        "caveat": "Recovery and closure counts are MODELED or DESIGN PROPERTY values unless the run branch provides a matching observation.",
    },
    {
        "id": "CDK-10-ledger",
        "scenario": "CDK-10",
        "headline": "The holdout ledger reconciles eligible, scored, fee and net amounts at integer-cent precision.",
        "proof_group": "D03-2 integer P&L and row/week reconciliation",
        "metric_paths": (
            "result.catalog.eligible",
            "result.catalog.holdout",
            "result.catalog.scored",
            "result.catalog.recovered_equivalents",
            "result.measured.gross_cents",
            "result.measured.fee_cents",
            "result.measured.net_cents",
        ),
        "drill_down_paths": ("ledger",),
        "caveat": "Recovered equivalents are computed from the holdout rate differential, not from individual RO attribution. Gross allocation distributes only to rows with a linked repair order.",
    },
    {
        "id": "CDK-11-acceptance",
        "scenario": "CDK-11",
        "headline": "Parts preparation can distinguish customer histories while keeping every safety flag visible.",
        "proof_group": "D03-3 safety rendering and D03-4 independent Lisa/Dave evidence",
        "metric_paths": (
            "result.catalog.flags",
            "result.catalog.parts_used",
            "result.catalog.parts_returned",
            "result.measured.aliases",
            "result.measured.safety_visible",
        ),
        "drill_down_paths": ("result.measured.aliases", "shelf", "checkpoints"),
        "caveat": "The parts labor estimate is MODELED; fewer returns do not establish increased repair sales.",
    },
    {
        "id": "CDK-10-control",
        "scenario": "CDK-10",
        "headline": "The control group is assigned before scoring and has no receipt, recommendation or fee.",
        "proof_group": "D03-1 zero scored holdouts",
        "metric_paths": (
            "result.catalog.holdout",
            "result.measured.control_no_shows",
            "result.measured.scored_no_shows",
        ),
        "drill_down_paths": ("ledger",),
        "caveat": "The holdout comparison is a synthetic fixed assignment and does not replace a prospective pilot.",
    },
)


def _root(root: Path | None) -> Path:
    candidate = root or Path(__file__).parents[1] / "data"
    if (candidate / "seed-42" / "inputs" / "manifest.json").exists():
        return candidate
    fallback = Path(__file__).parents[1] / "data"
    if (fallback / "seed-42" / "inputs" / "manifest.json").exists():
        return fallback
    raise FileNotFoundError("fixed-ops seed-42 inputs are unavailable")


def _get(document: dict[str, Any], path: str) -> Any:
    value: Any = document
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            raise KeyError(path)
        value = value[part]
    return value


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_experiment(root: Path, scenario: str) -> dict[str, Any]:
    path = root / "seed-42" / "results" / scenario / "experiment.json"
    result_path = path.with_name("result.json")
    if not path.exists() or not result_path.exists():
        raise FileNotFoundError(f"missing result envelope for {scenario}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    ScenarioResult.model_validate(payload["result"])
    payload["_paths"] = {
        "experiment": path,
        "result": result_path,
        "result_sha256": _sha256(result_path),
        "drilldown_sha256": _sha256(path),
    }
    return payload


def load_envelopes(root: Path | None = None, seed: int = 42) -> dict[str, Any]:
    """Load and checksum every frozen experiment envelope."""
    if seed != 42:
        raise ValueError("CDK-D04 currently supports the pinned seed 42 only")
    data_root = _root(root)
    manifest_path = data_root / "seed-42" / "inputs" / "manifest.json"
    manifest = read_manifest(manifest_path, expected_hash=MANIFEST_SHA256)
    experiments = {
        scenario: _load_experiment(data_root, scenario) for scenario in SCENARIOS
    }
    return {
        "root": data_root,
        "manifest_path": manifest_path,
        "manifest": manifest,
        "manifest_hash": _sha256(manifest_path),
        "experiments": experiments,
    }


def _metric_value(envelope: dict[str, Any], path: str) -> Any:
    metric = _get(envelope, path)
    if not isinstance(metric, dict) or "value" not in metric:
        raise ValueError(f"evidence path is not a metric: {path}")
    return metric["value"]


def build_manifest(root: Path | None = None, seed: int = 42) -> dict[str, Any]:
    """Build the bidirectional scenario/experiment evidence manifest."""
    loaded = load_envelopes(root, seed)
    claims: list[dict[str, Any]] = []
    experiment_claims: dict[str, list[str]] = {scenario: [] for scenario in SCENARIOS}
    experiment_scenarios: dict[str, list[str]] = {
        scenario: [] for scenario in SCENARIOS
    }
    scenario_experiments: dict[str, list[str]] = {
        scenario: [] for scenario in SCENARIOS
    }
    unsupported: list[str] = []
    modeled: list[str] = []
    for spec in CLAIMS:
        scenario = spec["scenario"]
        envelope = loaded["experiments"][scenario]
        values = {path: _metric_value(envelope, path) for path in spec["metric_paths"]}
        drill_down = {path: _get(envelope, path) for path in spec["drill_down_paths"]}
        result = envelope["result"]
        claim = {
            "id": spec["id"],
            "scenario": scenario,
            "experiment": scenario,
            "headline": spec["headline"],
            "proof_group": spec["proof_group"],
            "metric_paths": list(spec["metric_paths"]),
            "supporting_numbers": values,
            "drill_down_paths": list(spec["drill_down_paths"]),
            "drill_down": drill_down,
            "evidence_source": {
                "experiment_id": scenario,
                "result_envelope": str(
                    envelope["_paths"]["result"].relative_to(loaded["root"])
                ),
                "drilldown_envelope": str(
                    envelope["_paths"]["experiment"].relative_to(loaded["root"])
                ),
                "result_sha256": envelope["_paths"]["result_sha256"],
                "drilldown_sha256": envelope["_paths"]["drilldown_sha256"],
                "seed": result["seed"],
                "input_hash": result["input_hash"],
                "axes_hash": result["axes_hash"],
                "scorer_version": result["scorer_version"],
            },
            "caveat": spec["caveat"],
        }
        claims.append(claim)
        experiment_claims[scenario].append(spec["id"])
        if scenario not in scenario_experiments[scenario]:
            scenario_experiments[scenario].append(scenario)
        if scenario not in experiment_scenarios[scenario]:
            experiment_scenarios[scenario].append(scenario)
        if not values:
            unsupported.append(spec["id"])
        metric_records = [_get(envelope, path) for path in spec["metric_paths"]]
        if any(
            isinstance(metric, dict)
            and metric.get("evidence") in {"MODELED", "DESIGN PROPERTY"}
            for metric in metric_records
        ):
            modeled.append(spec["id"])
    return {
        "schema_version": "fixed-ops/evidence/1",
        "seed": seed,
        "manifest_hash": loaded["manifest_hash"],
        "input_schema": loaded["manifest"].schema_version,
        "claims": claims,
        "scenario_to_experiments": scenario_experiments,
        "experiment_to_scenarios": experiment_scenarios,
        "experiment_to_claims": experiment_claims,
        "scenario_summaries": {
            scenario: {
                "title": SCENARIO_TITLES[scenario],
                "headline_claims": [
                    {"id": claim["id"], "text": claim["headline"]}
                    for claim in claims
                    if claim["scenario"] == scenario
                ],
                "experiments": scenario_experiments[scenario],
                "checkpoint_path": SCENARIO_CHECKPOINTS[scenario],
                "checkpoint": _metric_value(
                    loaded["experiments"][scenario], SCENARIO_CHECKPOINTS[scenario]
                ),
            }
            for scenario in SCENARIOS
        },
        "unsupported_claims": unsupported,
        "modeled_claims": modeled,
        "supplemental_evidence": {
            "CDK-06": {"experiment": "EX-6", "source_seed": 42,
                       "results": "experiments/cdk/results/EX-6-weighted.json"}
            ,
            "CDK-09": {"experiment": "CDK-09", "seeds": [21, 42, 73],
                       "results": "experiments/cdk/results/CDK-09-drift.json",
                       "transition_contract": "recall closes at 218 and reopens at 259"}
        },
    }


def write(seed: int, output: Path) -> Path:
    manifest = build_manifest(output, seed)
    destination = output / f"seed-{seed}" / "results" / "evidence"
    destination.mkdir(parents=True, exist_ok=True)
    path = destination / "manifest.json"
    path.write_bytes(canonical(manifest))
    return path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(write(args.seed, args.output))


if __name__ == "__main__":
    main()
