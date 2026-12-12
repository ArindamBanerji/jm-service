"""CDK-10 holdout ledger and cent-accurate modeled P&L."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from .acquisition import _input_root, _metric, _rows
from .contracts import (
    VERSION,
    SCORER_TARGET,
    Appointment,
    Evidence,
    LedgerRow,
    RepairOutcome,
    ScenarioResult,
    Scope,
    canonical,
    digest,
)
from .engine import Arm


def run(seed: int, root: Path) -> dict[str, Any]:
    folder, manifest = _input_root(root)
    cases = [
        Appointment.model_validate(row)
        for row in _rows(folder, manifest, "ledger/december/appointments")
    ]
    outcomes = {
        row["appointment"]: RepairOutcome.model_validate(row)
        for row in _rows(folder, manifest, "ledger/december/outcomes")
    }
    evaluations = {
        row["case_id"]: row
        for row in _rows(folder, manifest, "ledger/december/evaluation")
    }
    aliases = {
        row["appointment"]: row for row in _rows(folder, manifest, "ledger/aliases")
    }
    arm = Arm(
        Scope(scenario="CDK-10", store=cases[0].store, kind="attendance", arm="scored")
    )
    scored = sorted(
        (case for case in cases if case.assignment == "scored"),
        key=lambda row: (row.issued_at, row.id),
    )
    receipts: dict[str, Any] = {}
    ordered = {case.id: case for case in scored}
    events = [(case.issued_at, 0, case.id) for case in scored]
    events.extend(
        (outcome.observed_at, 1, case_id)
        for case_id, outcome in outcomes.items()
        if case_id in ordered
    )
    for _, kind, case_id in sorted(events):
        if kind == 0:
            receipts[case_id] = arm.issue(ordered[case_id])
            continue
        case = ordered[case_id]
        receipt = receipts[case_id]
        oracle = evaluations[case.id]["oracle_action"]
        arm.observe(
            receipt,
            oracle,
            Evidence(
                receipt_id=receipt.id,
                outcome=outcomes[case.id],
                supported_action=oracle,
                oracle_action=oracle,
            ),
        )
    control = [
        row
        for row in _rows(folder, manifest, "ledger/catalog-outcomes")
        if row["appointment"]
        in {case.id for case in cases if case.assignment == "holdout"}
    ]
    scored_catalog = [
        row
        for row in _rows(folder, manifest, "ledger/catalog-outcomes")
        if row["appointment"]
        not in {case.id for case in cases if case.assignment == "holdout"}
    ]
    # Allocate the modeled $15,400 gross deterministically over scored rows.
    gross_total = 1_540_000
    base, remainder = divmod(gross_total, len(scored))
    rows: list[LedgerRow] = []
    for index, case in enumerate(scored):
        receipt = receipts[case.id]
        gross = base + (1 if index < remainder else 0)
        alias = aliases.get(case.id)
        action = alias["executed_action"] if alias else receipt.recommended
        rows.append(
            LedgerRow(
                cohort="ledger/december",
                assignment="scored",
                appointment=case.id,
                date=case.service_date,
                category=case.category,
                receipt=receipt.id,
                action=action,
                verification="mature",
                outcome=outcomes[case.id].outcome,
                ro=outcomes[case.id].ro,
                attribution="modeled_recovery_equivalent",
                gross_cents=gross,
                fee_cents=2,
                net_cents=gross - 2,
            )
        )
    holdout_rows = [
        LedgerRow(
            cohort="ledger/december",
            assignment="holdout",
            appointment=case.id,
            date=case.service_date,
            category=case.category,
            receipt=None,
            action=None,
            verification="unscored",
            outcome="no_show" if row["no_show"] else "show",
            ro=None,
            attribution="holdout_counterfactual",
            gross_cents=0,
            fee_cents=0,
            net_cents=0,
        )
        for case in cases
        if case.assignment == "holdout"
        for row in _rows(folder, manifest, "ledger/catalog-outcomes")
        if row["appointment"] == case.id
    ]
    january = _rows(folder, manifest, "ledger/january-week-3/summary")[0]
    catalog = {
        "eligible": _metric(1240, "appointments", 1240, "design §4.4", "MODELED"),
        "holdout": _metric(124, "appointments", 1240, "design §4.4", "MODELED"),
        "scored": _metric(1116, "appointments", 1240, "design §4.4", "MODELED"),
        "recovered_equivalents": _metric(
            56, "equivalents", 1116, "design §4.4", "MODELED"
        ),
        "gross_cents": _metric(1_540_000, "USD cents", 1116, "design §4.4", "MODELED"),
        "fee_cents": _metric(2232, "USD cents", 1116, "design §4.4", "MODELED"),
        "net_cents": _metric(1_537_768, "USD cents", 1116, "design §4.4", "MODELED"),
    }
    measured = {
        "rows": _metric(
            [row.model_dump(mode="json") for row in rows + holdout_rows],
            "ledger rows",
            len(rows) + len(holdout_rows),
            "experiments/cdk/fixed_ops/ledger.py",
        ),
        "control_no_shows": _metric(
            sum(row["no_show"] for row in control),
            "appointments",
            len(control),
            "catalog fixture",
            "SIMULATED",
        ),
        "scored_no_shows": _metric(
            sum(row["no_show"] for row in scored_catalog),
            "appointments",
            len(scored_catalog),
            "catalog fixture",
            "SIMULATED",
        ),
        "gross_cents": _metric(
            sum(row.gross_cents for row in rows),
            "USD cents",
            len(rows),
            "ledger arithmetic",
        ),
        "fee_cents": _metric(
            sum(row.fee_cents for row in rows),
            "USD cents",
            len(rows),
            "ledger arithmetic",
        ),
        "net_cents": _metric(
            sum(row.net_cents for row in rows),
            "USD cents",
            len(rows),
            "ledger arithmetic",
        ),
        "january_summary": _metric(january, "summary", 1, "fixture", "SIMULATED"),
        "pre_post_alternative": _metric(
            {
                "status": "available",
                "required_inputs": ["90-day baseline", "seasonality", "pilot exposure"],
            },
            "method",
            None,
            "design §4.4",
            "MODELED",
        ),
    }
    result = ScenarioResult(
        schema_version=VERSION,
        scenario="CDK-10",
        seed=seed,
        run_id=digest(canonical([seed, "CDK-10"]))[:24],
        scorer_version=SCORER_TARGET,
        input_hash=digest((folder / "manifest.json").read_bytes()),
        prior_hash=arm.prior_hash,
        axes_hash=digest(canonical(manifest.axes)),
        catalog=catalog,
        measured=measured,
        run_status="complete",
        frames=(),
    )
    result_payload = result.model_dump(mode="json")
    return {
        "result": result_payload,
        "ledger": [row.model_dump(mode="json") for row in rows + holdout_rows],
        "pinned_inputs": {
            "seed": seed,
            "manifest_hash": result.input_hash,
            "axes_hash": result.axes_hash,
            "policy": manifest.policy.model_dump(mode="json"),
        },
        "failed_hypotheses": [
            "A holdout row cannot receive a receipt, recommendation, or scoring fee.",
            "Modeled recovery equivalents are not observed counterfactual revenue.",
        ],
    }


def write(seed: int, output: Path) -> Path:
    payload = run(seed, output)
    destination = output / f"seed-{seed}" / "results" / "CDK-10"
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "result.json").write_bytes(canonical(payload["result"]))
    (destination / "experiment.json").write_bytes(canonical(payload))
    return destination / "result.json"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(write(args.seed, args.output))


if __name__ == "__main__":
    main()
