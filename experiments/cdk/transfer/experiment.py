"""Reproduce the CDK-06 verified-count EX-6 comparison from synthetic appointments."""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date, datetime, timezone
from itertools import groupby
from pathlib import Path
from typing import Any

import numpy as np

from ..fixed_ops.contracts import CATEGORIES, Evidence, Receipt, Scope
from ..fixed_ops.engine import Arm
from ..fixed_ops.generate import ORIGIN, Cohort, make_cohort, profile
from .engine import transfer

SEEDS = (21, 42, 73)
TRANSFER_AT = datetime(2026, 6, 1, tzinfo=timezone.utc)
ARTIFACT = Path(__file__).resolve().parents[1] / "results" / "EX-6-weighted.json"


def scope(store: str, arm: str) -> Scope:
    return Scope(scenario="CDK-06", store=store, kind="attendance", arm=arm)


def replay(arm: Arm, cohort: Cohort, panel: Cohort | None = None) -> dict[str, Any]:
    cases = {case.id: case for case in cohort.appointments}
    outcomes = {row.appointment: row for row in cohort.outcomes}
    labels = {row["case_id"]: row["oracle_action"] for row in cohort.potentials}
    receipts: dict[str, Receipt] = {}
    events = [(case.issued_at, 0, case.id) for case in cases.values()]
    events.extend((ro.observed_at, 1, ro.appointment) for ro in outcomes.values())
    checkpoints = []
    first_open = None

    def checkpoint() -> None:
        if panel is None:
            return
        oracle = {row["case_id"]: row["oracle_action"] for row in panel.potentials}
        ranks = arm.evaluate_panel(panel.appointments)
        correct = sum(r[0].action == oracle[c.id] for r, c in zip(ranks, panel.appointments, strict=True))
        checkpoints.append(dict(decisions=len(receipts), correct=correct, n=len(ranks),
                                accuracy=correct / len(ranks)))

    checkpoint()
    for _, batch in groupby(sorted(events), key=lambda event: event[0].date()):
        for at, kind, key in batch:
            if kind == 0:
                receipts[key] = arm.issue(cases[key])
                if len(receipts) in (10, 50, 100, 200, len(cases)):
                    checkpoint()
            else:
                receipt = receipts[key]
                oracle = labels[key]
                arm.observe(receipt, oracle, Evidence(receipt_id=receipt.id, outcome=outcomes[key],
                                                      oracle_action=oracle, supported_action=oracle))
        # Evaluate every category at the final event of each UTC day.
        gates = [arm.evaluate_gate(category, at) for category in CATEGORIES]
        if first_open is None and any(g.state == "OPEN" for g in gates):
            first_open = len(receipts)
    return dict(curve=checkpoints, first_open=first_open, decisions=len(receipts))


def donors(mismatch: bool = False) -> tuple[list[Arm], list[dict[str, Any]]]:
    arms, metrics = [], []
    for store in (profile(0), profile(1), profile(2), profile(0, slug="urban-honda", name="Urban Honda")):
        slug = store.store.split("/")[-1]
        cohort = make_cohort(42, "base/" + slug, store, 6 * store.weekly, ORIGIN,
                             discriminator="confirmation_status" if mismatch else "")
        arm = Arm(scope(store.store, "donor"))
        result = replay(arm, cohort)
        metrics.append(dict(name=store.name, store=store.store, first_open=result["first_open"],
                            decisions=result["decisions"]))
        arms.append(arm)
    return arms, metrics


def run() -> dict[str, Any]:
    matched, stores = donors()
    other, _ = donors(mismatch=True)
    toyota = profile(4)
    runs: list[dict[str, Any]] = []
    for seed in SEEDS:
        feedback = make_cohort(seed, "acquisition/feedback", toyota, 350, date(2026, 7, 1))
        panel = make_cohort(seed, "acquisition/panel", toyota, 100, date(2027, 1, 1), panel=True)
        cold = Arm(scope(toyota.store, "cold"))
        seeded, provenance = transfer(matched, scope(toyota.store, "seeded"), at=TRANSFER_AT)
        sensitivity, _ = transfer(other, scope(toyota.store, "mismatched"), at=TRANSFER_AT)
        arms = {arm.scope.arm: replay(arm, feedback, panel) for arm in (cold, seeded, sensitivity)}
        delta = [round(100 * (s["accuracy"] - c["accuracy"]), 6)
                 for s, c in zip(arms["seeded"]["curve"], arms["cold"]["curve"], strict=True)]
        runs.append(dict(seed=seed, arms=arms, paired_difference_pp=delta))
    return dict(scenario="CDK-06", experiment="EX-6", source_seed=42, stores=stores,
                provenance=asdict(provenance), runs=runs,
                gate_policy="Priors accelerate learning. Gates still start CLOSED.",
                gate_schedule="End of each UTC event day. Null means no opening through follow-up.",
                outcome="Held-out synthetic oracle action accuracy on 100 appointments per seed.",
                mismatch="Source cohorts emphasize confirmation status.",
                mean_difference_pp=np.mean([r["paired_difference_pp"] for r in runs], axis=0).round(6).tolist())


def write_artifacts() -> None:
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    result = run()
    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    figure = Figure(figsize=(7, 4), layout="constrained")
    FigureCanvasAgg(figure)
    ax = figure.add_subplot(111)
    for name, color in (("cold", "#626d78"), ("seeded", "#1763aa")):
        curves = [r["arms"][name]["curve"] for r in result["runs"]]
        x = [p["decisions"] for p in curves[0]]
        y = np.array([[100 * p["accuracy"] for p in curve] for curve in curves])
        ax.plot(x, y.mean(axis=0), marker="o", color=color, label=name.capitalize())
        ax.fill_between(x, y.min(axis=0), y.max(axis=0), color=color, alpha=0.15)
    ax.set(xlabel="New Toyota decisions issued", ylabel="Held-out action accuracy (%)",
           title="Group prior versus cold start", ylim=(0, 100))
    ax.legend()
    figure.savefig(ARTIFACT.with_suffix(".png"), dpi=140)


if __name__ == "__main__":
    write_artifacts()
