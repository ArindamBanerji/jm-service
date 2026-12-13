"""Run with python -m experiments.cdk.scenarios.two_store_v1 from the repository root."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from math import sqrt
from pathlib import Path
from statistics import NormalDist
from typing import Any, cast

from ..fixed_ops.acquisition import _input_root, _rows
from ..fixed_ops.attendance import ATTENDANCE_ACTIONS, ATTENDANCE_FACTORS, train_arm
from ..fixed_ops.contracts import (
    Appointment,
    Evidence,
    Manifest,
    Rank,
    Receipt,
    RepairOutcome,
    Rooftop,
    Scope,
    canonical,
    digest,
)
from ..fixed_ops.diagnosis import _factor_strength
from ..fixed_ops.diagnosis_followup import diagnosis_followup
from ..fixed_ops.engine import Arm
from ..fixed_ops.generate import Cohort, ident

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "experiments/cdk/data"
OUTPUT = ROOT / "artifacts/cdk/two_store_v1"
STORES = ("bayshore", "ridgeline")
SEEDS = (42, 43, 44)
POLICIES = {
    "leave_alone": "Existing CDK workflow",
    "extra_confirm": "Additional confirmation",
    "offer_better_slot": "Earlier appointment offer",
    "rgi": "RGI-selected intervention",
}
RO_DOLLARS = 275


def wilson(shows: int, n: int) -> tuple[float, float]:
    """Two-sided 95% Wilson score interval for one binomial proportion."""
    if not 0 <= shows <= n or n == 0:
        raise ValueError("Expected 0 <= successes <= trials and positive trials")
    z = NormalDist().inv_cdf(0.975)
    p = shows / n
    denominator = 1 + z**2 / n
    center = (p + z**2 / (2 * n)) / denominator
    radius = z * sqrt(p * (1 - p) / n + z**2 / (4 * n * n)) / denominator
    return (
        0.0 if shows == 0 else center - radius,
        1.0 if shows == n else center + radius,
    )


def eligible_choice(ranking: Sequence[Rank]) -> str:
    return next(
        item.action
        for item in ranking
        if item.action in POLICIES and item.action != "rgi"
    )


def associations(cases: list[Appointment], misses: set[str]) -> dict[str, float | None]:
    if len(misses) in (0, len(cases)):
        return dict.fromkeys(ATTENDANCE_FACTORS)
    return {row["factor"]: row["strength"] for row in _factor_strength(cases, misses)}


@dataclass
class History:
    store: Rooftop
    cases: list[Appointment]
    misses: set[str]
    prior: tuple[float, ...]


def november(folder: Path, manifest: Manifest, alias: str, store: Rooftop) -> History:
    prefix = f"diagnosis/{alias}/"
    cases = [
        Appointment.model_validate(obj)
        for obj in _rows(folder, manifest, prefix + "appointments")
    ]
    outcomes = [
        RepairOutcome.model_validate(obj)
        for obj in _rows(folder, manifest, prefix + "outcomes")
    ]
    labels = {
        row["case_id"]: row["oracle_action"]
        for row in _rows(folder, manifest, prefix + "evaluation")
    }
    scope = Scope(
        scenario="CDK-08", store=store.store, kind="attendance", arm="november"
    )
    arm = train_arm(cases, {ro.appointment: ro for ro in outcomes}, labels, scope)
    return History(
        store,
        cases,
        {ro.appointment for ro in outcomes if ro.outcome == "no_show"},
        arm.centroids(),
    )


def revenue_and_attendance(
    shows: int, controls: int, n: int, control: bool
) -> dict[str, Any]:
    # Monotone potential outcomes make each paired difference either a rescue or zero.
    extra = shows - controls
    interval = (0.0, 0.0) if control else wilson(extra, n)
    attendance_ci = wilson(shows, n)
    workflow_ci = wilson(controls, n)
    # Retain R01's marginal endpoint envelope for comparison with its archived ledger.
    envelope = (
        (0.0, 0.0)
        if control
        else (attendance_ci[0] - workflow_ci[1], attendance_ci[1] - workflow_ci[0])
    )
    return {
        "bookings": n,
        "shows": shows,
        "workflow_shows": controls,
        "group_attendance_rate": shows / n,
        "attendance_ci95": attendance_ci,
        "additional_shows": extra,
        "attendance_change": extra / n,
        "attendance_change_ci95": interval,
        "modeled_incremental_usd": extra * RO_DOLLARS,
        "modeled_incremental_usd_ci95": [rate * n * RO_DOLLARS for rate in interval],
        "r01_marginal_wilson_envelope": {
            "attendance_change": envelope,
            "modeled_incremental_usd": [rate * n * RO_DOLLARS for rate in envelope],
        },
    }


def replay(
    seed: int,
    policy: str,
    history: History,
    month: Cohort,
    panel: list[Appointment],
    deployed: dict[str, str],
    panel_before: list[str],
) -> dict[str, Any]:
    scope = Scope(
        scenario="CDK-08", store=history.store.store, kind="attendance", arm=policy
    )
    reviewer = Arm(scope, history.prior)
    cases = {case.id: case for case in month.appointments}
    truth = {row["case_id"]: row for row in month.potentials}
    workflow_misses = {
        ro.appointment for ro in month.outcomes if ro.outcome == "no_show"
    }
    receipts: dict[str, Receipt] = {}
    actions: dict[str, str] = {}
    missed: set[str] = set()
    events = [(case.issued_at, 0, case.id) for case in cases.values()]
    events.extend((case.no_show_cutoff, 1, case.id) for case in cases.values())
    for _, phase, case_id in sorted(events):
        case = cases[case_id]
        if phase == 0:
            receipts[case_id] = reviewer.issue(case)
            actions[case_id] = deployed[case_id] if policy == "rgi" else policy
            continue
        action = actions[case_id]
        row = truth[case_id]
        showed = row["show_under_action"][ATTENDANCE_ACTIONS.index(action)]
        if not showed:
            missed.add(case_id)
        receipt = receipts[case_id]
        outcome = RepairOutcome(
            event_id=ident(seed, case_id, "attendance"),
            appointment=case_id,
            store=case.store,
            observed_at=case.no_show_cutoff,
            outcome="show" if showed else "no_show",
            ro=ident(seed, case_id, "ro") if showed else None,
            cents=case.estimate_cents if showed else 0,
            disposition="mature",
        )
        reviewer.observe(
            receipt,
            action,
            Evidence(
                receipt_id=receipt.id,
                outcome=outcome,
                supported_action=action if action == row["oracle_action"] else None,
            ),
        )
    if not missed <= workflow_misses or (
        policy == "leave_alone" and missed != workflow_misses
    ):
        raise ValueError(
            "Paired rescue interval requires monotone potential outcomes and aligned workflow"
        )
    n = len(cases)
    metrics = revenue_and_attendance(
        n - len(missed), n - len(workflow_misses), n, policy == "leave_alone"
    )
    post = associations(month.appointments, missed)
    pre = associations(history.cases, history.misses)
    shift: dict[str, float | None] = {}
    for factor, after in post.items():
        before = pre[factor]
        shift[factor] = None if before is None or after is None else after - before
    panel_after = [eligible_choice(r) for r in reviewer.evaluate_panel(panel)]
    changed = sum(a != b for a, b in zip(panel_before, panel_after, strict=True))
    return dict(
        metrics,
        seed=seed,
        store=history.store.store,
        policy=policy,
        case_ids_sha256=digest(canonical(sorted(cases))),
        executed_actions=dict(Counter(actions.values())),
        change_from_november=metrics["group_attendance_rate"]
        - (1 - len(history.misses) / len(history.cases)),
        simulated_completed_ro_cents=sum(
            case.estimate_cents for case in cases.values() if case.id not in missed
        ),
        factor_association_november=pre,
        factor_association_december=post,
        factor_importance_shift=shift,
        review_updates=reviewer.revision,
        panel_size=len(panel),
        changed_recommendations=changed,
        recommendation_changed=bool(changed),
        panel_transitions=dict(
            Counter(
                f"{a} -> {b}" for a, b in zip(panel_before, panel_after, strict=True)
            )
        ),
    )


def run(seeds: Sequence[int] = SEEDS) -> dict[str, Any]:
    if not seeds or len(set(seeds)) != len(seeds):
        raise ValueError("Provide distinct December seeds")
    folder, manifest = _input_root(DATA)
    rooftops = {store["store"]: store for store in _rows(folder, manifest, "rooftops")}
    rows = []
    histories = {}
    for alias in STORES:
        store = Rooftop.model_validate(rooftops[f"pacific/{alias}"])
        history = november(folder, manifest, alias, store)
        histories[alias] = {
            "bookings": len(history.cases),
            "no_shows": len(history.misses),
        }
        scope = Scope(
            scenario="CDK-08", store=store.store, kind="attendance", arm="deployed"
        )
        fixed = Arm(scope, history.prior, frozen=True)
        for seed in seeds:
            month = diagnosis_followup(seed, store, history.cases)
            panel = diagnosis_followup(
                seed, store, history.cases, panel=True
            ).appointments
            choices = {
                case.id: eligible_choice(ranking)
                for case, ranking in zip(
                    month.appointments,
                    fixed.evaluate_panel(month.appointments),
                    strict=True,
                )
            }
            before = [
                eligible_choice(ranking) for ranking in fixed.evaluate_panel(panel)
            ]
            for policy in POLICIES:
                rows.append(
                    replay(seed, policy, history, month, panel, choices, before)
                )
    return {
        "scenario": "CDK-R02",
        "evidence": "SIMULATED",
        "fixture_seed": 42,
        "input_manifest_sha256": digest((folder / "manifest.json").read_bytes()),
        "december_seeds": list(seeds),
        "november": histories,
        "rows": rows,
        "financial_basis": {
            "label": "MODELED ILLUSTRATION",
            "usd_per_additional_show": RO_DOLLARS,
        },
        "intervals": "95% Wilson score, conditional on the simulator and frozen policy. "
        "Paired attendance lift uses rescued visits / all visits; self-comparison is exact.",
    }


def write_report(result: dict[str, Any], output: Path) -> None:
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure
    from matplotlib.ticker import PercentFormatter

    output.mkdir(parents=True, exist_ok=True)
    (output / "result.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    lines = [
        "# Two-store intervention experiment",
        "",
        f"December attendance pooled across {len(result['december_seeds'])} replay seeds. Parentheses give the change in "
        "percentage points against the same store’s December workflow.",
        "",
        "| Intervention | Bayshore | Ridgeline |",
        "|---|---:|---:|",
    ]
    fig = Figure(figsize=(9, 4.6), layout="constrained")
    FigureCanvasAgg(fig)
    ax = cast(Axes, fig.subplots())
    economics = [
        "",
        "### Modeled incremental monthly revenue",
        "",
        "Each cell scales the paired attendance lift and its 95% Wilson interval to a "
        "350-booking month at $275 per additional appearance.",
        "",
        "| Intervention | Bayshore | Ridgeline |",
        "|---|---:|---:|",
    ]
    for i, (policy, label) in enumerate(POLICIES.items()):
        cells = []
        dollars = []
        for j, alias in enumerate(STORES):
            group = [
                r
                for r in result["rows"]
                if r["policy"] == policy and r["store"] == f"pacific/{alias}"
            ]
            n = sum(r["bookings"] for r in group)
            rate = sum(r["shows"] for r in group) / n
            lift = sum(r["additional_shows"] for r in group) / n
            cells.append(f"{rate:.2%} ({100*lift:+.2f} pp)")
            metrics = revenue_and_attendance(
                sum(r["shows"] for r in group),
                sum(r["workflow_shows"] for r in group),
                n,
                policy == "leave_alone",
            )
            scale = len(group)
            low, high = metrics["modeled_incremental_usd_ci95"]
            dollars.append(
                f"${metrics['modeled_incremental_usd']/scale:,.0f} "
                f"(${low/scale:,.0f}–${high/scale:,.0f})"
            )
            lo, hi = wilson(sum(r["shows"] for r in group), n)
            ax.errorbar(
                rate,
                i + (j - 0.5) * 0.23,
                xerr=[[rate - lo], [hi - rate]],
                fmt="os"[j],
                color=("#216478", "#974720")[j],
                capsize=4,
                label=alias.title() if i == 0 else None,
            )
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
        economics.append(f"| {label} | " + " | ".join(dollars) + " |")
    ax.set_yticks(range(len(POLICIES)), list(POLICIES.values()))
    ax.invert_yaxis()
    ax.xaxis.set_major_formatter(PercentFormatter(1))
    ax.set_xlabel("Simulated attendance (95% Wilson intervals)")
    ax.set_title("December attendance by intervention")
    ax.legend()
    ax.grid(axis="x", alpha=0.25)
    fig.savefig(output / "attendance.png", dpi=160)
    lines.extend(economics)
    lines.extend(
        [
            "",
            "Both November fixtures had 49 no-shows in 350 bookings. Each December seed draws "
            "350 new visits per store using the D01 store-specific effects. The simulator draws each "
            "month’s workflow miss count at the November 14% rate, then assigns misses with the D01 "
            "risk pattern. December attendance is free to vary.",
            "",
            "Each policy sees the same visits and latent outcomes. RGI uses November’s store-specific "
            "D01 scorer to select among the three available workflow actions for each booking. Its deployed "
            "policy stays fixed during December. Each arm separately learns from mature, synthetically "
            "adjudicated feedback for the action it executed. A separate 100-booking January panel measures "
            "changes to the next recommendation on identical inputs before and after December.",
            "",
            "Factor importance is the absolute difference in mean booking factor between misses and "
            "shows. The result file gives each November-to-December shift. A missing value means one "
            "group was empty. These associations also reflect changes in the booking mix.",
            "",
            "The result file gives simulated completed-RO totals and a separate modeled incremental "
            "revenue illustration at $275 per additional appearance. Because the simulator allows rescues "
            "and no losses, the paired lift interval uses a 95% Wilson interval on rescued bookings. "
            "Multiplying its limits by bookings and $275 gives conditional revenue bounds. These exclude "
            "uncertainty in the intervention mechanism, prices and costs. For comparison with R01, "
            "each result also records the wider envelope obtained by subtracting the two arms’ "
            "opposite Wilson endpoints, which does not use the visit pairing.",
        ]
    )
    (output / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    write_report(run(), args.output)
