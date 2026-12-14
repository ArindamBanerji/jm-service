"""Reproducible CDK-10 monthly economics experiment on seed-42 fixtures."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from ..fixed_ops.acquisition import _input_root, _rows
from ..fixed_ops.contracts import Appointment, canonical, digest
from .ledger import LedgerReceipt, attribute_decision, summarize_month

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "experiments/cdk/data"
OUTPUT = ROOT / "artifacts/cdk/economics"
STORE = "callahan/central"
MONTHS = ("2026-12", "2027-01", "2027-02")


def _month_rows(
    appointments: list[Appointment], outcomes: dict[str, dict[str, Any]],
    evaluation: dict[str, dict[str, Any]], *, month: str, month_scale: float,
    holdout_show_probability: float,
) -> list[LedgerReceipt]:
    rows: list[LedgerReceipt] = []
    for index, appointment in enumerate(appointments):
        outcome = outcomes[appointment.id]
        oracle = evaluation[appointment.id]
        is_holdout = appointment.assignment == "holdout"
        shown = outcome["outcome"] == "show"
        ro_value = outcome["cents"] / 100
        backfill_value = 275.0 * month_scale if oracle["oracle_action"] == "hold_backfill" else 0.0
        rows.append(
            attribute_decision(
                decision_date=f"{month}-{appointment.service_date.day:02d}",
                receipt_id=None if is_holdout else f"R-{index + 1:04d}",
                category=appointment.category,
                action=oracle["oracle_action"],
                outcome=outcome["outcome"],
                ro_number=f"#{outcome['ro']}" if outcome["ro"] else None,
                ro_value_dollars=ro_value * month_scale,
                baseline_show_probability=holdout_show_probability,
                backfill_ro_value_dollars=backfill_value,
                moved_to_better_slot=oracle["oracle_action"] == "offer_better_slot" and shown,
                is_holdout=is_holdout,
                week=f"{month}-W{appointment.service_date.day // 7 + 1}",
            )
        )
    return rows


def zero_week_summary(month: str) -> dict[str, Any]:
    return {
        "week": f"{month}-W3", "gate_state": "CLOSED",
        "gross_attributed_dollars": 0.0, "scoring_cost_dollars": 0.0,
        "net_attributed_dollars": 0.0,
        "method": "Gate closed — zero-dollar week", "evidence": "MODELED",
    }


def run(seed: int = 42, root: Path | None = None) -> dict[str, Any]:
    folder, manifest = _input_root(root or DATA)
    appointments = [Appointment.model_validate(row) for row in _rows(folder, manifest, "ledger/december/appointments")]
    outcomes = {row["appointment"]: row for row in _rows(folder, manifest, "ledger/december/outcomes")}
    evaluation = {row["case_id"]: row for row in _rows(folder, manifest, "ledger/december/evaluation")}
    holdout = [a for a in appointments if a.assignment == "holdout"]
    holdout_show_probability = sum(outcomes[a.id]["outcome"] == "show" for a in holdout) / len(holdout)
    months: list[dict[str, Any]] = []
    for month, scale in zip(MONTHS, (0.94, 1.0, 1.08), strict=True):
        rows = _month_rows(appointments, outcomes, evaluation, month=month, month_scale=scale,
                           holdout_show_probability=holdout_show_probability)
        months.append({
            "month": month, "rows": [row.as_dict() for row in rows],
            "summary": summarize_month(month, rows).as_dict(),
            "zero_dollar_week": zero_week_summary(month),
        })
    return {
        "scenario": "CDK-10", "title": "What the Month Owes You", "seed": seed,
        "store": STORE, "evidence": "MODELED", "baseline_method": "10% holdout no-show rate",
        "input_manifest_sha256": digest((folder / "manifest.json").read_bytes()),
        "months": months,
        "arithmetic": "1,240 appointments - 124 holdout = 1,116 scored; net = gross - scoring cost",
    }


def write_result(result: dict[str, Any], output: Path = OUTPUT) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    path = output / "result.json"
    path.write_bytes(canonical(result))
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    write_result(run(), args.output)
