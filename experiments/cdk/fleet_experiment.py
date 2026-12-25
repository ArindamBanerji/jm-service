"""Reproduce the three-month Entity Memory experiment with python -m experiments.cdk.fleet_experiment."""
from __future__ import annotations

import asyncio
import json
from collections import Counter
from pathlib import Path
from random import Random
from typing import Any

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from .fleet_transfer import (
    AttendanceScorer, FACTOR_NAMES, RISK_ACTIONS, RooftopMemory, compute_fleet_priors,
    create_cold_start_rooftop, seed_global_mean,
)
from .fixed_ops.contracts import CATEGORIES, Rooftop, canonical, digest
from .scenarios import two_store_v1 as r02

OUTPUT = r02.ROOT / "artifacts/cdk/fleet_transfer_v1"
BRANDS = ("honda", "toyota", "ford")
CITIES = ("dallas", "reno", "boston", "tampa", "salem", "austin", "denver", "miami")


def booking(rng: Random, profile: int, shifted: bool = False) -> tuple[str, list[float], bool]:
    # Store-specific booking mix and outcome mechanism. Draw truth independently
    # of both scorers. Month three changes the acquisition's dominant risk axis.
    mix = profile / 100
    factors = [rng.random() ** (1 + mix * (i - 2)) for i in range(6)]
    confirm_weight = (0.85, 0.15, 0.5)[profile % 3]
    if shifted:
        confirm_weight = 0.05
    risk = (confirm_weight * (1 - factors[1]) + (1 - confirm_weight) * factors[4]
            + 0.35 * (0.5 - factors[0]) + rng.uniform(-0.06, 0.06))
    return rng.choice(CATEGORIES), factors, risk > 0.58


async def validate_r02(store: dict[str, RooftopMemory], donors: list[str]) -> dict[str, Any]:
    archived = json.loads((r02.OUTPUT / "result.json").read_bytes())
    folder, manifest = r02._input_root(r02.DATA)
    assert digest((folder / "manifest.json").read_bytes()) == archived["input_manifest_sha256"]
    stores = {r["store"]: Rooftop.model_validate(r) for r in r02._rows(folder, manifest, "rooftops")}
    scorer = AttendanceScorer()
    seed_global_mean(scorer, compute_fleet_priors(store, donors))
    targets: dict[str, RooftopMemory] = {}
    result = {}
    for alias, expected, percent in (("bayshore", "offer_better_slot", 98.48),
                                      ("ridgeline", "extra_confirm", 97.90)):
        dealer = stores["pacific/" + alias]
        roof = create_cold_start_rooftop(targets, f"pacific-{dealer.brand.lower()}-{alias}")
        history = r02.november(folder, manifest, alias, dealer)
        for case in history.cases:
            await roof.verify(case.factors, case.id in history.misses)
        show, miss = scorer.centroids(roof)
        leader = FACTOR_NAMES[int(np.argmax(abs(miss - show)))]
        policy = {"appointment_lead_time": "offer_better_slot", "time_slot_risk": "offer_better_slot",
                  "confirmation_status": "extra_confirm"}[leader]
        counts: Counter[str] = Counter()
        correct = 0
        for seed in archived["december_seeds"]:
            month = r02.diagnosis_followup(seed, dealer, history.cases)
            truth = {r["case_id"]: r["show_under_action"] for r in month.potentials}
            row = next(r for r in archived["rows"] if
                       (r["seed"], r["store"], r["policy"]) == (seed, dealer.store, policy))
            assert digest(canonical(sorted(truth))) == row["case_ids_sha256"]
            shows = controls = 0
            for case in month.appointments:
                prediction = scorer.score(roof, case.category, case.factors)
                outcomes = truth[case.id]
                control = outcomes[r02.ATTENDANCE_ACTIONS.index("leave_alone")]
                correct += (prediction == "will_show") == bool(control)
                controls += control
                shows += outcomes[r02.ATTENDANCE_ACTIONS.index(policy)]
            assert (shows, controls) == (row["shows"], row["workflow_shows"])
            counts.update(shows=shows, controls=controls, n=len(truth))
        metrics = r02.revenue_and_attendance(counts["shows"], counts["controls"], counts["n"], False)
        monthly_ci = [rate * 350 * r02.RO_DOLLARS for rate in metrics["attendance_change_ci95"]]
        assert policy == expected and round(100 * metrics["group_attendance_rate"], 2) == percent
        assert monthly_ci[0] > 0
        result[alias] = dict(top_factor=leader, strategy=policy, attendance=metrics["group_attendance_rate"],
                             monthly_modeled_revenue_ci95=monthly_ci, bookings=counts["n"],
                             workflow_prediction_accuracy=correct / counts["n"])
    return result


async def simulate(seed: int = 42) -> dict[str, Any]:
    rng = Random(seed)
    store: dict[str, RooftopMemory] = {}
    fleet = [create_cold_start_rooftop(store, f"prestige-{brand}-{city}")
             for brand in BRANDS for city in CITIES]
    volumes = [base + i * step for base, step in ((204, 8), (89, 12), (26, 7)) for i in range(8)]
    scorer, neutral = AttendanceScorer(), AttendanceScorer()
    series: list[dict[str, Any]] = []
    monthly = []
    acquisition: RooftopMemory
    for month in range(1, 4):
        seen = hits = 0
        for i, roof in enumerate(fleet):
            for _ in range(volumes[i]):
                category, factors, missed = booking(rng, i)
                prediction = scorer.score(roof, category, factors)
                hits += (prediction != "will_show") == missed
                await roof.verify(factors, missed)
                seen += 1
        monthly.append(dict(month=month, incumbent_bookings=seen, incumbent_accuracy=hits / seen))
        if month == 1:
            ids = [r.entity_id for r in fleet]
            priors = compute_fleet_priors(store, ids)
            seed_global_mean(scorer, priors)
            validation = await validate_r02(store, ids[:22])
            acquisition = create_cold_start_rooftop(store, "prestige-subaru-phoenix")
            continue
        # Both arms score the identical history before observing each new outcome.
        for _ in range(100):
            category, factors, missed = booking(rng, 24, shifted=month == 3)
            row: dict[str, Any] = dict(decision=len(series) + 1, month=month)
            for name, arm in (("fleet", scorer), ("neutral", neutral)):
                hit = (arm.score(acquisition, category, factors) != "will_show") == missed
                row[name + "_hits"] = int(hit) + (series[-1][name + "_hits"] if series else 0)
                row[name] = row[name + "_hits"] / row["decision"]
            await acquisition.verify(factors, missed)
            series.append(row)
        monthly[-1]["acquisition_factor_contrast"] = np.subtract(*scorer.centroids(acquisition)).tolist()

    final_priors = compute_fleet_priors(store, [r.entity_id for r in fleet])
    rooftops = []
    for i, roof in enumerate(fleet):
        n = roof.stats["miss"].count
        kappa = roof.memory.kappa
        first_local_majority = int(kappa) + 1
        rooftops.append(dict(entity_id=roof.entity_id, verified=n, volume=volumes[i],
                             tier=("high", "medium", "low")[i // 8],
                             first_local_majority=first_local_majority,
                             days_to_majority=30 * first_local_majority / volumes[i],
                             divergence=[roof.stats[f].mean - final_priors[f].mean for f in FACTOR_NAMES]))
    return dict(seed=seed, evidence="SIMULATED", kappa=acquisition.memory.kappa,
                acquisition=acquisition.entity_id, factors=FACTOR_NAMES, categories=CATEGORIES, actions=RISK_ACTIONS,
                convergence_definition="Days estimated for six verified outcomes at uniform volume over 30 days.",
                r02_protocol="Freeze November entity contrasts after shrinking toward 22 month-one donors. "
                             "Apply the leading factor's intervention to each paired December booking.",
                accuracy_definition="Prequential workflow miss detection: at_risk and likely_no_show flag a miss.",
                priors={k: dict(count=v.count, sum=v.sum, sum_sq=v.sum_sq, mean=v.mean,
                                variance=v.variance) for k, v in priors.items()},
                rooftops=rooftops, months=monthly, series=series,
                checkpoints=[series[n - 1] for n in (10, 20, 50)], r02=validation)


def save(result: dict[str, Any], output: Path) -> None:
    charts = output / "charts"
    charts.mkdir(parents=True, exist_ok=True)
    (output / "result.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    for name in ("convergence", "divergence", "transfer_advantage"):
        fig = Figure(figsize=(9, 7), layout="constrained")
        FigureCanvasAgg(fig)
        ax = fig.add_subplot()
        if name == "convergence":
            for i, marker in enumerate(("o", "x", "+")):
                roof = result["rooftops"][i * 8]
                x = np.arange(roof["volume"] + 1)
                ax.plot(x, result["kappa"] / (result["kappa"] + x), marker=marker,
                        markevery=(i, 12), label=roof["tier"])
            ax.set(xlabel="Verified decisions", ylabel="Fleet weight",
                   title="Identical shrinkage per outcome, different monthly volumes")
            ax.legend()
        elif name == "divergence":
            matrix = np.array([r["divergence"] for r in result["rooftops"]])
            limit = np.max(abs(matrix))
            im = ax.imshow(matrix, aspect="auto", cmap="RdBu_r", vmin=-limit, vmax=limit)
            fig.colorbar(im, ax=ax, label="Local mean minus pooled fleet mean")
            ax.set_yticks(range(24), [r["entity_id"] for r in result["rooftops"]], fontsize=8)
            ax.set_xticks(range(6), FACTOR_NAMES, rotation=25, ha="right")
        else:
            for arm in ("fleet", "neutral"):
                ax.plot([r["decision"] for r in result["series"]], [r[arm] for r in result["series"]], label=arm)
            ax.axvline(100.5, color="gray", linestyle=":", label="Month 3 shift")
            ax.set(xlabel="Acquired rooftop decisions", ylabel="Cumulative prediction accuracy")
            ax.legend()
        fig.savefig(charts / (name + ".jpg"), dpi=120, pil_kwargs={"quality": 82, "optimize": True})


if __name__ == "__main__":
    save(asyncio.run(simulate()), OUTPUT)
