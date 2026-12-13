"""CDK-06 acquisition transfer experiment on the frozen D01 inputs."""

from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path
from typing import Any, Iterable, Literal

import numpy as np

from .contracts import (
    CATEGORIES,
    VERSION,
    SCORER_TARGET,
    Appointment,
    Evidence,
    Event,
    Manifest,
    Metric,
    Policy,
    Receipt,
    RepairOutcome,
    ScenarioResult,
    Scope,
    canonical,
    digest,
    read_manifest,
)
from .engine import Arm


def _input_root(root: Path) -> tuple[Path, Manifest]:
    path = root / "seed-42" / "inputs" / "manifest.json"
    if not path.exists():
        path = (
            Path(__file__).parents[1] / "data" / "seed-42" / "inputs" / "manifest.json"
        )
    return path.parent, read_manifest(path)


def _rows(folder: Path, manifest: Manifest, name: str) -> list[dict[str, Any]]:
    with gzip.open(
        folder / manifest.files[name].path, "rt", encoding="utf-8"
    ) as stream:
        return [json.loads(line) for line in stream]


EvidenceTag = Literal[
    "SOURCED", "SIMULATED", "MODELED", "DESIGN PROPERTY", "NEEDS NEW RUN"
]


def _metric(
    value: Any,
    units: str,
    denominator: int | None,
    source: str,
    evidence: EvidenceTag = "SIMULATED",
) -> Metric:
    return Metric(
        value=value,
        units=units,
        denominator=denominator,
        window="seed-42",
        source=source,
        rounding="exact" if isinstance(value, int) else "6 decimal places",
        evidence=evidence,
    )


def _outcome(raw: dict[str, Any]) -> RepairOutcome:
    return RepairOutcome.model_validate(raw)


def _train_arm(
    cases: Iterable[Appointment],
    outcomes: dict[str, RepairOutcome],
    evaluations: dict[str, dict[str, Any]],
    scope: Scope,
    policy: Policy = Policy(),
) -> Arm:
    arm = Arm(scope, policy=policy)
    receipts: dict[str, Receipt] = {}
    ordered = {case.id: case for case in cases}
    events = [(case.issued_at, 0, case.id) for case in cases]
    events.extend(
        (outcome.observed_at, 1, case_id) for case_id, outcome in outcomes.items()
    )
    for _, kind, case_id in sorted(events):
        if kind == 0:
            receipts[case_id] = arm.issue(ordered[case_id])
            continue
        receipt = receipts[case_id]
        oracle = evaluations[case_id]["oracle_action"]
        outcome = outcomes[case_id]
        arm.observe(
            receipt,
            oracle,
            Evidence(
                receipt_id=receipt.id,
                outcome=outcome,
                supported_action=oracle,
                oracle_action=oracle,
            ),
        )
    return arm


def _aggregate(arms: list[Arm]) -> tuple[float, ...]:
    if not arms:
        raise ValueError("at least one donor arm is required")
    arrays = [np.asarray(arm.centroids(), dtype=float) for arm in arms]
    return tuple(float(x) for x in np.mean(arrays, axis=0))


def run(seed: int, root: Path) -> dict[str, Any]:
    folder, manifest = _input_root(root)
    donors = _rows(folder, manifest, "acquisition/donors")
    donor_arms: list[Arm] = []
    donor_support: dict[str, int] = {}
    for donor in donors:
        training = donor["training"]
        cases = [
            Appointment.model_validate(row)
            for row in _rows(folder, manifest, training + "/appointments")
        ]
        outcomes = {
            row["appointment"]: _outcome(row)
            for row in _rows(folder, manifest, training + "/outcomes")
        }
        evaluation = {
            row["case_id"]: row
            for row in _rows(folder, manifest, training + "/evaluation")
        }
        store = donor["store"]
        donor_arms.append(
            _train_arm(
                cases,
                outcomes,
                evaluation,
                Scope(scenario="CDK-06", store=store, kind="attendance", arm="donor"),
            )
        )
        donor_support[store] = len(cases)
    prior = _aggregate(donor_arms)
    feedback = [
        Appointment.model_validate(row)
        for row in _rows(folder, manifest, "acquisition/feedback/appointments")
    ]
    feedback_outcomes = {
        row["appointment"]: _outcome(row)
        for row in _rows(folder, manifest, "acquisition/feedback/outcomes")
    }
    feedback_eval = {
        row["case_id"]: row
        for row in _rows(folder, manifest, "acquisition/feedback/evaluation")
    }
    store = feedback[0].store
    cold = Arm(Scope(scenario="CDK-06", store=store, kind="attendance", arm="cold"))
    seeded = Arm(
        Scope(scenario="CDK-06", store=store, kind="attendance", arm="seeded"),
        prior=prior,
    )
    panel = [
        Appointment.model_validate(row)
        for row in _rows(folder, manifest, "acquisition/panel/appointments")
    ]
    cold_panel = cold.evaluate_panel(panel)
    seeded_panel = seeded.evaluate_panel(panel)
    same_booking = [
        {
            "case_id": case.id,
            "cold": cold_panel[i][0].model_dump(),
            "seeded": seeded_panel[i][0].model_dump(),
        }
        for i, case in enumerate(panel[:3])
    ]
    ordered_feedback = sorted(feedback, key=lambda row: (row.issued_at, row.id))
    cold_receipts: dict[str, Receipt] = {}
    seeded_receipts: dict[str, Receipt] = {}
    events = [(case.issued_at, 0, case.id) for case in ordered_feedback]
    events.extend(
        (outcome.observed_at, 1, case_id)
        for case_id, outcome in feedback_outcomes.items()
    )
    ramp: list[dict[str, Any]] = []
    first_open: dict[str, int | None] = {"cold": None, "seeded": None}
    matured = 0
    for _, kind, case_id in sorted(events):
        case = next(row for row in ordered_feedback if row.id == case_id)
        if kind == 0:
            cold_receipts[case_id] = cold.issue(case)
            seeded_receipts[case_id] = seeded.issue(case)
            continue
        for arm, receipts in ((cold, cold_receipts), (seeded, seeded_receipts)):
            oracle = feedback_eval[case_id]["oracle_action"]
            outcome = feedback_outcomes[case_id]
            arm.observe(
                receipts[case_id],
                oracle,
                Evidence(
                    receipt_id=receipts[case_id].id,
                    outcome=outcome,
                    supported_action=oracle,
                    oracle_action=oracle,
                ),
            )
        matured += 1
        if matured in {1, 10, 20, 50, 100, 200, 350}:
            cold_gates = tuple(cold.snapshot(category) for category in CATEGORIES)
            seeded_gates = tuple(seeded.snapshot(category) for category in CATEGORIES)
            cold_open = sum(gate.state == "OPEN" for gate in cold_gates)
            seeded_open = sum(gate.state == "OPEN" for gate in seeded_gates)
            if cold_open and first_open["cold"] is None:
                first_open["cold"] = matured
            if seeded_open and first_open["seeded"] is None:
                first_open["seeded"] = matured
            ramp.append(
                {
                    "decisions": matured,
                    "cold": cold.snapshot(case.category).model_dump(mode="json"),
                    "seeded": seeded.snapshot(case.category).model_dump(mode="json"),
                    "cold_verified_total": sum(gate.verified for gate in cold_gates),
                    "seeded_verified_total": sum(
                        gate.verified for gate in seeded_gates
                    ),
                    "cold_open_count": cold_open,
                    "seeded_open_count": seeded_open,
                }
            )
    metric_source = "experiments/cdk/fixed_ops/acquisition.py"
    catalog = {
        "group_shows": _metric(6804, "shows", 8400, "design §4.1", "MODELED"),
        "group_attendance_rate": _metric(0.81, "rate", 8400, "design §4.1", "MODELED"),
        "store_attendance_rates": _metric(
            {"honda_dallas": 0.88, "rural_chevy": 0.69},
            "rate",
            8400,
            "design §4.1",
            "MODELED",
        ),
        "target_decision_10_advantage_pp": _metric(
            10, "percentage points", 10, "design §4.1", "MODELED"
        ),
        "ramp_verified": _metric(
            [0, 18, 47, 112, 180], "decisions", None, "design §4.1", "MODELED"
        ),
        "ramp_open_counts": _metric(
            [0, 0, 1, 3, 4], "open gates", None, "design §4.1", "MODELED"
        ),
        "ramp_accuracy": _metric(
            [None, None, 0.83, 0.81, 0.83], "accuracy", None, "design §4.1", "MODELED"
        ),
        "store_profiles": _metric(
            [
                {"store": "Honda Dallas", "verified": 287, "accuracy": 0.84, "gate": "OPEN"},
                {"store": "BMW Scottsdale", "verified": 198, "accuracy": 0.81, "gate": "OPEN"},
                {"store": "Rural Chevy", "verified": 112, "accuracy": 0.69, "gate": "CLOSED"},
                {"store": "Ford Midsize", "verified": 234, "accuracy": 0.79, "gate": "OPEN"},
                {"store": "New Toyota", "verified": 73, "accuracy": 0.76, "gate": "OPEN"},
            ],
            "store profiles",
            5,
            "design §4.1",
            "MODELED",
        ),
    }
    measured = {
        "donor_count": _metric(len(donors), "stores", len(donors), metric_source),
        "panel_cases": _metric(len(panel), "appointments", len(panel), metric_source),
        "same_booking": _metric(
            same_booking, "rankings", len(same_booking), metric_source
        ),
        "ramp": _metric(ramp, "checkpoints", len(ramp), metric_source),
        "cold_prior_support": _metric(
            sum(cold.snapshot(c).verified for c in CATEGORIES),
            "verified decisions",
            None,
            metric_source,
        ),
        "seeded_prior_support": _metric(
            sum(seeded.snapshot(c).verified for c in CATEGORIES),
            "verified decisions",
            None,
            metric_source,
        ),
        "first_open_decision": _metric(
            first_open, "local decisions", None, metric_source
        ),
        "donor_support": _metric(
            donor_support, "appointments", sum(donor_support.values()), metric_source
        ),
    }
    frames = tuple(
        Event(
            schema_version=VERSION,
            sequence=i,
            id=digest(canonical(["CDK-06", seed, i]))[:24],
            scope=Scope(
                scenario="CDK-06", store=store, kind="attendance", arm="seeded"
            ),
            category="maintenance",
            at=case.issued_at,
            mode="replay",
            kind="score",
            projection_ref=case.id,
        )
        for i, case in enumerate(feedback[:7], 1)
    )
    result = ScenarioResult(
        schema_version=VERSION,
        scenario="CDK-06",
        seed=seed,
        run_id=digest(canonical([seed, "CDK-06", manifest.seed]))[:24],
        scorer_version=SCORER_TARGET,
        input_hash=digest((folder / "manifest.json").read_bytes()),
        prior_hash=digest(canonical(list(prior))),
        axes_hash=digest(canonical(manifest.axes)),
        catalog=catalog,
        measured=measured,
        run_status="complete",
        frames=frames,
    )
    result_payload = result.model_dump(mode="json")
    return {
        "result": result_payload,
        "same_booking": same_booking,
        "ramp": ramp,
        "pinned_inputs": {
            "seed": seed,
            "manifest_hash": result.input_hash,
            "axes_hash": result.axes_hash,
            "policy": manifest.policy.model_dump(mode="json"),
        },
        "failed_hypotheses": [
            "A seeded prior is not assumed to open the gate earlier; first-open timing is measured.",
            "Donor support is not counted as New Toyota local verification.",
        ],
    }


def write(seed: int, output: Path) -> Path:
    payload = run(seed, output)
    destination = output / f"seed-{seed}" / "results" / "CDK-06"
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
