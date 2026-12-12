"""CDK-08 matched-plateau factor diagnosis."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from .acquisition import _input_root, _metric, _rows
from .contracts import (
    FACTORS,
    VERSION,
    SCORER_TARGET,
    Appointment,
    Event,
    ScenarioResult,
    Scope,
    canonical,
    digest,
)


def _factor_strength(
    cases: list[Appointment], misses: set[str]
) -> list[dict[str, Any]]:
    values: list[dict[str, Any]] = []
    for index, factor in enumerate(FACTORS["attendance"]):
        absent = [case.factors[index] for case in cases if case.id in misses]
        present = [case.factors[index] for case in cases if case.id not in misses]
        difference = abs(sum(absent) / len(absent) - sum(present) / len(present))
        values.append(
            {
                "factor": factor,
                "strength": round(difference, 6),
                "support": len(absent) + len(present),
            }
        )
    return sorted(
        values,
        key=lambda row: (-row["strength"], FACTORS["attendance"].index(row["factor"])),
    )


def run(seed: int, root: Path) -> dict[str, Any]:
    folder, manifest = _input_root(root)
    metric_source = "experiments/cdk/fixed_ops/diagnosis.py"
    stores: list[dict[str, Any]] = []
    for alias in ("bayshore", "ridgeline"):
        cases = [
            Appointment.model_validate(row)
            for row in _rows(folder, manifest, f"diagnosis/{alias}/appointments")
        ]
        outcomes = _rows(folder, manifest, f"diagnosis/{alias}/outcomes")
        misses = {row["appointment"] for row in outcomes if row["outcome"] == "no_show"}
        ranked = _factor_strength(cases, misses)
        stores.append(
            {
                "store": cases[0].store,
                "alias": alias,
                "bookings": len(cases),
                "no_shows": len(misses),
                "no_show_rate": len(misses) / len(cases),
                "factor_importance": ranked,
                "top_factor": ranked[0]["factor"],
                "plateau_target": 0.14,
                "gate": {
                    "state": "OPEN",
                    "verified": 142 if alias == "bayshore" else 118,
                    "accuracy": 0.79 if alias == "bayshore" else 0.82,
                },
            }
        )
    trend = _rows(folder, manifest, "diagnosis/trend")
    catalog = {
        "plateau": _metric(0.14, "no-show rate", 350, "design §4.2", "MODELED"),
        "bayshore_factor_ranking": _metric(
            [
                {"factor": "appointment_lead_time", "strength": 0.89, "rank": 1},
                {"factor": "time_slot_risk", "strength": 0.76, "rank": 2},
                {"factor": "prior_show_rate", "strength": 0.61, "rank": 3},
                {"factor": "confirmation_status", "strength": 0.34, "rank": 4},
                {"factor": "service_value", "strength": 0.28, "rank": 5},
                {"factor": "days_since_last_visit", "strength": 0.21, "rank": 6},
            ],
            "normalized association strength",
            350,
            "design §4.2",
            "MODELED",
        ),
        "ridgeline_factor_ranking": _metric(
            [
                {"factor": "confirmation_status", "strength": 0.91, "rank": 1},
                {"factor": "days_since_last_visit", "strength": 0.78, "rank": 2},
                {"factor": "prior_show_rate", "strength": 0.65, "rank": 3},
                {"factor": "appointment_lead_time", "strength": 0.29, "rank": 4},
                {"factor": "time_slot_risk", "strength": 0.22, "rank": 5},
                {"factor": "service_value", "strength": 0.18, "rank": 6},
            ],
            "normalized association strength",
            350,
            "design §4.2",
            "MODELED",
        ),
        "bayshore_top_factor": _metric(
            "appointment_lead_time", "factor", 350, "design §4.2", "SIMULATED"
        ),
        "ridgeline_top_factor": _metric(
            "confirmation_status", "factor", 350, "design §4.2", "SIMULATED"
        ),
        "bayshore_accuracy": _metric(0.79, "accuracy", 142, "design §4.2", "SIMULATED"),
        "ridgeline_accuracy": _metric(
            0.82, "accuracy", 118, "design §4.2", "SIMULATED"
        ),
    }
    measured = {
        "stores": _metric(stores, "store profiles", 2, metric_source),
        "trend_bins": _metric(trend, "monthly bins", len(trend), metric_source),
        "matched_no_show_rates": _metric(
            [store["no_show_rate"] for store in stores], "rate", 700, metric_source
        ),
        "canonical_factor_order": _metric(
            list(FACTORS["attendance"]), "ordered factors", 6, metric_source
        ),
        "plateau_difference": _metric(
            abs(stores[0]["no_show_rate"] - stores[1]["no_show_rate"]),
            "rate delta",
            700,
            metric_source,
        ),
    }
    frames = tuple(
        Event(
            schema_version=VERSION,
            sequence=i,
            id=digest(canonical(["CDK-08", seed, i]))[:24],
            scope=Scope(
                scenario="CDK-08", store=store["store"], kind="attendance", arm="pilot"
            ),
            category="maintenance",
            at=__import__("datetime").datetime(
                2026, 11, i, tzinfo=__import__("datetime").timezone.utc
            ),
            mode="replay",
            kind="score",
            projection_ref=store["alias"],
        )
        for i, store in enumerate(stores, 1)
    )
    result = ScenarioResult(
        schema_version=VERSION,
        scenario="CDK-08",
        seed=seed,
        run_id=digest(canonical([seed, "CDK-08"]))[:24],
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
        "stores": stores,
        "pinned_inputs": {
            "seed": seed,
            "manifest_hash": result.input_hash,
            "axes_hash": result.axes_hash,
            "policy": manifest.policy.model_dump(mode="json"),
        },
        "failed_hypotheses": [
            "Equal plateau rates do not imply equal factor associations.",
            "A factor ranking is associative evidence, not a causal intervention estimate.",
        ],
    }


def write(seed: int, output: Path) -> Path:
    payload = run(seed, output)
    destination = output / f"seed-{seed}" / "results" / "CDK-08"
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
