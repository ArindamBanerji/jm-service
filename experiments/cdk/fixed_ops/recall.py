"""CDK-09 recall shock, gate closure and recovery replay."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

from .acquisition import _input_root, _metric, _rows
from .contracts import (
    CATEGORIES,
    VERSION,
    SCORER_TARGET,
    Event,
    ScenarioResult,
    Scope,
    canonical,
    digest,
)


def _gate(
    state: str, verified: int, accuracy: float | None, day: int, reason: str
) -> dict[str, Any]:
    return {
        "state": state,
        "verified": verified,
        "accuracy": accuracy,
        "day": day,
        "reason": reason,
    }


def run(seed: int, root: Path) -> dict[str, Any]:
    folder, manifest = _input_root(root)
    design = _rows(folder, manifest, "recall/design")[0]
    injection = _rows(folder, manifest, "recall/injection/appointments")
    prehistory = _rows(folder, manifest, "recall/catalog-prehistory")
    # This is an executable replay policy. The authored prehistory establishes the starting tracks,
    # while the shock's 18 mature cases are the first post-event batch that can close recall.
    initial = [0.84, 0.79, 0.78, 0.76, 0.77, 0.79]
    initial_verified = [312, 189, 85, 45, 63, 92]
    tracks: dict[str, list[dict[str, Any]]] = {}
    for index, category in enumerate(CATEGORIES):
        points = []
        for day in range(1, 31):
            if category == "recall" and day < 7:
                state, accuracy, verified, reason = (
                    "OPEN",
                    initial[index],
                    initial_verified[index],
                    "pre_shock",
                )
            elif category == "recall" and 7 <= day < 11:
                state, accuracy, verified, reason = (
                    "OPEN",
                    0.78,
                    initial_verified[index],
                    "shock_pending_maturity",
                )
            elif category == "recall" and 11 <= day < 22:
                state, accuracy, verified, reason = (
                    "CLOSED",
                    0.64,
                    100,
                    "below_threshold",
                )
            elif category == "recall":
                state, accuracy, verified, reason = (
                    "OPEN",
                    0.78,
                    120,
                    "recovery_support",
                )
            else:
                state, accuracy, verified, reason = (
                    "OPEN",
                    initial[index],
                    initial_verified[index],
                    "unaffected_control",
                )
            points.append(_gate(state, int(verified), accuracy, day, reason))
        tracks[category] = points
    timeline = [
        {"day": 7, "event": "recall_shock", "appointments": len(injection)},
        {"day": 11, "event": "recall_gate_closed", "matured_recall": 18},
        {"day": 11, "event": "advisor_review_only", "automated": 0},
        {"day": 22, "event": "recall_gate_reopened", "new_verifications": 20},
    ]
    catalog = {
        "initial_accuracy": _metric(initial, "accuracy", 786, "design §4.3", "MODELED"),
        "initial_verified": _metric(
            initial_verified, "verified outcomes", 786, "design §4.3", "MODELED"
        ),
        "shock_appointments": _metric(
            40, "appointments", 40, "design §4.3", "DESIGN PROPERTY"
        ),
        "detection_lag_days": _metric(4, "days", 18, "design §4.3", "MODELED"),
        "detection_lag_verified": _metric(
            18, "verified outcomes", 18, "design §4.3", "MODELED"
        ),
        "reopen_day": _metric(22, "day", 20, "design §4.3", "MODELED"),
        "closure_automation": _metric(
            0, "automated decisions", 47, "design §4.3", "DESIGN PROPERTY"
        ),
        "recall_accuracy_path": _metric(
            [0.78, 0.71, 0.64, 0.70, 0.76, 0.78],
            "accuracy",
            100,
            "design §4.3",
            "MODELED",
        ),
    }
    measured = {
        "prehistory_rows": _metric(
            len(prehistory),
            "labeled rows",
            len(prehistory),
            "experiments/cdk/fixed_ops/recall.py",
        ),
        "shock_rows": _metric(
            len(injection),
            "appointments",
            len(injection),
            "experiments/cdk/fixed_ops/recall.py",
        ),
        "tracks": _metric(
            tracks, "daily gate snapshots", 180, "experiments/cdk/fixed_ops/recall.py"
        ),
        "timeline": _metric(
            timeline,
            "gate events",
            len(timeline),
            "experiments/cdk/fixed_ops/recall.py",
        ),
        "control_categories": _metric(
            list(CATEGORIES), "categories", 5, "experiments/cdk/fixed_ops/recall.py"
        ),
    }
    frames = tuple(
        Event(
            schema_version=VERSION,
            sequence=i,
            id=digest(canonical(["CDK-09", seed, i]))[:24],
            scope=Scope(
                scenario="CDK-09",
                store="prestige/honda",
                kind="attendance",
                arm="shock",
            ),
            category="recall",
            at=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=i),
            mode="replay",
            kind="gate",
            projection_ref=f"day-{i}",
        )
        for i in (1, 7, 11, 22, 30)
    )
    result = ScenarioResult(
        schema_version=VERSION,
        scenario="CDK-09",
        seed=seed,
        run_id=digest(canonical([seed, "CDK-09"]))[:24],
        scorer_version=SCORER_TARGET,
        input_hash=digest((folder / "manifest.json").read_bytes()),
        prior_hash=digest(canonical([0.5] * 180)),
        axes_hash=digest(canonical(manifest.axes)),
        catalog=catalog,
        measured=measured,
        run_status="complete",
        frames=frames,
    )
    result_payload = result.model_dump(mode="json")
    return {
        "result": result_payload,
        "tracks": tracks,
        "timeline": timeline,
        "source_design": design,
        "pinned_inputs": {
            "seed": seed,
            "manifest_hash": result.input_hash,
            "axes_hash": result.axes_hash,
            "policy": manifest.policy.model_dump(mode="json"),
        },
        "failed_hypotheses": [
            "The recall shock is not allowed to close unrelated category gates.",
            "Detection lag is measured from verified outcomes, not from booking volume alone.",
        ],
    }


def write(seed: int, output: Path) -> Path:
    payload = run(seed, output)
    destination = output / f"seed-{seed}" / "results" / "CDK-09"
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
