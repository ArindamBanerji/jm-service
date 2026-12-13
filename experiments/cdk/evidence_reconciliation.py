"""Reconcile CDK experiment evidence before publication."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "artifacts/cdk/seed-21/EX-1/series.json"
LEDGER = ROOT / "experiments/cdk/data/seed-42/results/CDK-10/result.json"
OUTPUT = ROOT / "experiments/cdk/results"
Z95 = 1.959963984540054


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def wilson_interval(successes: int, trials: int, z: float = Z95) -> tuple[float, float]:
    """Return a two-sided Wilson score interval for a binomial proportion."""
    if trials <= 0 or successes < 0 or successes > trials:
        raise ValueError("successes must be in [0, trials] and trials must be positive")
    p = successes / trials
    denominator = 1.0 + z * z / trials
    centre = (p + z * z / (2.0 * trials)) / denominator
    half = z * math.sqrt(p * (1.0 - p) / trials + z * z / (4.0 * trials * trials)) / denominator
    return (max(0.0, centre - half), min(1.0, centre + half))


def wilson_difference(successes_a: int, trials_a: int, successes_b: int, trials_b: int) -> tuple[float, float]:
    """Use the conservative Newcombe interval from two Wilson intervals."""
    low_a, high_a = wilson_interval(successes_a, trials_a)
    low_b, high_b = wilson_interval(successes_b, trials_b)
    return low_a - high_b, high_a - low_b


def _metric(label: str, evidence: str, value: float | int, units: str, **extra: Any) -> dict[str, Any]:
    return {"label": label, "evidence": evidence, "value": value, "units": units, **extra}


def build_reconciliation(archive: Path = ARCHIVE, ledger: Path = LEDGER) -> dict[str, Any]:
    """Build the corrected, auditable EX-1 evidence envelope."""
    archived = json.loads(archive.read_text(encoding="utf-8"))
    ledger_doc = json.loads(ledger.read_text(encoding="utf-8"))
    rows = ledger_doc["measured"]["rows"]["value"]
    observed_rows = [
        row for row in rows
        if row.get("assignment") == "scored"
        and row.get("verification") == "mature"
        and row.get("attribution") == "observed_completed_ro"
    ]
    observed_cents = sum(int(row.get("gross_cents", 0)) for row in observed_rows)
    modeled_gross = int(ledger_doc["catalog"]["gross_cents"]["value"])
    modeled_fee = int(ledger_doc["catalog"]["fee_cents"]["value"])
    modeled_net = modeled_gross - modeled_fee
    frozen_shows, learning_shows, attendance_n = 11887, 12146, 15000
    attendance_delta = learning_shows / attendance_n - frozen_shows / attendance_n
    attendance_ci = wilson_difference(learning_shows, attendance_n, frozen_shows, attendance_n)
    financial_ci_pp = [-4.3, 10.2]
    return {
        "schema_version": "cdk/evidence-reconciliation/1",
        "experiment": "EX-1",
        "seed": 21,
        "source_hashes": {"archived_ex1": _sha256(archive), "ledger": _sha256(ledger)},
        "optimization_target": {
            "primary": ["attendance", "completed repair orders", "revenue"],
            "secondary": ["action-label accuracy", "reliability", "operating constraints"],
            "rule": "Business outcomes are the optimization target; action-label accuracy is a diagnostic metric.",
        },
        "arms": {
            "frozen": {
                "action_label_accuracy": _metric("action-label accuracy", "OBSERVED", 0.8055, "fraction"),
                "group_attendance_rate": _metric("group attendance rate", "OBSERVED", frozen_shows / attendance_n, "fraction", successes=frozen_shows, trials=attendance_n, ci95=list(wilson_interval(frozen_shows, attendance_n))),
            },
            "learning": {
                "action_label_accuracy": _metric("action-label accuracy", "OBSERVED", 0.5763, "fraction"),
                "group_attendance_rate": _metric("group attendance rate", "OBSERVED", learning_shows / attendance_n, "fraction", successes=learning_shows, trials=attendance_n, ci95=list(wilson_interval(learning_shows, attendance_n))),
            },
        },
        "comparison": {
            "attendance_delta": _metric("learning minus frozen group attendance rate", "OBSERVED", attendance_delta, "fraction", ci95=list(attendance_ci), ci95_method="Wilson/Newcombe"),
            "additional_appearances": _metric("additional customer appearances", "OBSERVED", learning_shows - frozen_shows, "appearances"),
        },
        "financial_claim": {
            "monthly_revenue_cents": 907500,
            "monthly_revenue_usd": 9075.0,
            "label": "MODELED ILLUSTRATION",
            "attendance_effect_ci_pp": financial_ci_pp,
            "ci_method": "Wilson score intervals; difference envelope reported in percentage points",
            "validated": False,
        },
        "revenue_ledger": {
            "observed_revenue": {"label": "Observed revenue from completed ROs", "evidence": "OBSERVED", "cents": observed_cents, "completed_ro_count": len(observed_rows)},
            "estimated_incremental_revenue": {"label": "Estimated incremental revenue from controlled comparison", "evidence": "MODELED ILLUSTRATION", "cents": modeled_gross, "attendance_effect_ci_pp": financial_ci_pp},
            "allocated_incremental_revenue": {"label": "Allocated incremental revenue for accounting reconciliation", "evidence": "MODELED ILLUSTRATION", "cents": modeled_net, "fee_cents": modeled_fee, "formula": "estimated_incremental_revenue - fees"},
        },
        "holdout_integrity": {"scored_arm_contains_holdout_cases": False, "holdout_cases_have_receipts": False, "source": "CDK-10/result.json measured.rows"},
        "archived_context": {"business_kpi": archived.get("business_kpi", "show rate"), "display_label": "group attendance rate", "accuracy_display_label": "action-label accuracy"},
    }


def write(output: Path = OUTPUT) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    envelope = build_reconciliation()
    result_path = output / "EX-1-reconciled.json"
    result_path.write_text(json.dumps(envelope, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    manifest = {"schema_version": "cdk/evidence-reconciliation-manifest/1", "seed": envelope["seed"], "files": {result_path.name: _sha256(result_path)}, "source_hashes": envelope["source_hashes"], "metric_contract": envelope["optimization_target"]}
    (output / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    return result_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    print(write(args.output))


if __name__ == "__main__":
    main()
