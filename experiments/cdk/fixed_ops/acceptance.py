"""CDK-11 acceptance learning and parts-staging experiment."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from .acquisition import _input_root, _metric, _rows
from .contracts import (
    VERSION,
    SCORER_TARGET,
    Evidence,
    RepairOutcome,
    ScenarioResult,
    Scope,
    ServiceFlag,
    canonical,
    digest,
)
from .engine import Arm


def run(seed: int, root: Path) -> dict[str, Any]:
    folder, manifest = _input_root(root)
    flags = [
        ServiceFlag.model_validate(row)
        for row in _rows(folder, manifest, "acceptance/flags")
    ]
    lines = {
        row["flag"]: RepairOutcome.model_validate(row)
        for row in _rows(folder, manifest, "acceptance/lines")
    }
    evaluation = {
        row["case_id"]: row for row in _rows(folder, manifest, "acceptance/evaluation")
    }
    shelf = {
        row["flag"]: row for row in _rows(folder, manifest, "acceptance/catalog-shelf")
    }
    arm = Arm(
        Scope(scenario="CDK-11", store=flags[0].store, kind="acceptance", arm="learner")
    )
    frozen = Arm(
        Scope(scenario="CDK-11", store=flags[0].store, kind="acceptance", arm="frozen"),
        frozen=True,
    )
    panel = [
        ServiceFlag.model_validate(row)
        for row in _rows(folder, manifest, "acceptance/panel-flags")
    ]
    panel_eval = [row for row in _rows(folder, manifest, "acceptance/panel-evaluation")]
    panel_correct = sum(
        (arm.evaluate_panel(panel)[i][0].action == panel_eval[i]["oracle_action"])
        for i in range(len(panel))
    )
    checkpoints: list[dict[str, Any]] = []
    ordered = sorted(flags, key=lambda row: (row.issued_at, row.id))
    receipts: dict[str, Any] = {}
    events = [(flag.issued_at, 0, flag.id) for flag in ordered]
    events.extend(
        (outcome.observed_at, 1, flag_id) for flag_id, outcome in lines.items()
    )
    for _, kind, flag_id in sorted(events):
        if kind == 0:
            receipts[flag_id] = arm.issue(
                next(flag for flag in ordered if flag.id == flag_id)
            )
            continue
        flag = next(flag for flag in ordered if flag.id == flag_id)
        receipt = receipts[flag_id]
        action = shelf[flag.id]["action"]
        outcome = lines[flag.id]
        arm.observe(
            receipt,
            action,
            Evidence(
                receipt_id=receipt.id,
                outcome=outcome,
                supported_action=action,
                oracle_action=evaluation[flag.id]["oracle_action"],
            ),
        )
        index = ordered.index(flag) + 1
        if index in {20, 50, 100, 150, 200, 250, 300, 340}:
            learned_panel = arm.evaluate_panel(panel)
            frozen_panel = frozen.evaluate_panel(panel)
            checkpoints.append(
                {
                    "decisions": index,
                    "learner_revision": arm.revision,
                    "learner_accuracy": sum(
                        learned_panel[i][0].action == panel_eval[i]["oracle_action"]
                        for i in range(len(panel))
                    )
                    / len(panel),
                    "frozen_accuracy": sum(
                        frozen_panel[i][0].action == panel_eval[i]["oracle_action"]
                        for i in range(len(panel))
                    )
                    / len(panel),
                    "gate": arm.snapshot(flag.category).model_dump(mode="json"),
                }
            )
    used = sum(row["used"] for row in shelf.values())
    staged = sum(row["action"] == "stage_parts_now" for row in shelf.values())
    held = sum(row["action"] == "hold_parts_until_confirmed" for row in shelf.values())
    safety = [
        ServiceFlag.model_validate(row)
        for row in _rows(folder, manifest, "acceptance/safety")
    ]
    catalog = {
        "flags": _metric(340, "flags", 340, "design §4.5", "DESIGN PROPERTY"),
        "parts_used": _metric(228, "parts", 340, "design §4.5", "MODELED"),
        "parts_returned": _metric(22, "parts", 250, "design §4.5", "MODELED"),
        "restocking_labor_cents": _metric(
            162_000, "USD cents", 90, "design §4.5", "MODELED"
        ),
        "safety_bypass": _metric(
            1, "visible flags", 1, "design §4.5", "DESIGN PROPERTY"
        ),
    }
    measured = {
        "flags": _metric(
            len(flags), "flags", len(flags), "experiments/cdk/fixed_ops/acceptance.py"
        ),
        "parts_used": _metric(
            used, "parts", len(shelf), "fixture shelf movements", "SIMULATED"
        ),
        "parts_returned": _metric(
            staged - used, "parts", staged, "fixture shelf movements", "SIMULATED"
        ),
        "staged": _metric(
            staged, "flags", len(shelf), "fixture shelf movements", "SIMULATED"
        ),
        "held": _metric(
            held, "flags", len(shelf), "fixture shelf movements", "SIMULATED"
        ),
        "safety_visible": _metric(
            len(safety), "flags", len(safety), "fixture", "DESIGN PROPERTY"
        ),
        "panel_baseline_accuracy": _metric(
            panel_correct / len(panel),
            "accuracy",
            len(panel),
            "panel evaluation",
            "SIMULATED",
        ),
        "checkpoints": _metric(
            checkpoints,
            "checkpoints",
            len(checkpoints),
            "chronological learner",
            "SIMULATED",
        ),
        "aliases": _metric(
            _rows(folder, manifest, "acceptance/aliases"),
            "named customers",
            2,
            "fixture",
            "SIMULATED",
        ),
    }
    result = ScenarioResult(
        schema_version=VERSION,
        scenario="CDK-11",
        seed=seed,
        run_id=digest(canonical([seed, "CDK-11"]))[:24],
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
        "checkpoints": checkpoints,
        "shelf": list(shelf.values()),
        "pinned_inputs": {
            "seed": seed,
            "manifest_hash": result.input_hash,
            "axes_hash": result.axes_hash,
            "policy": manifest.policy.model_dump(mode="json"),
        },
        "failed_hypotheses": [
            "The acceptance learner must not suppress safety-critical flags.",
            "Fewer returns do not establish increased repair sales.",
        ],
    }


def write(seed: int, output: Path) -> Path:
    payload = run(seed, output)
    destination = output / f"seed-{seed}" / "results" / "CDK-11"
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
