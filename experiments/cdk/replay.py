"""Chronological, receipt-scoped replay of C21 single-space fixtures."""

from __future__ import annotations

import heapq
from collections import deque
from dataclasses import dataclass
from typing import Any

import numpy as np
from gae.calibration import check_conservation, compute_theta_min
from gae.profile_scorer import ProfileScorer

Row = dict[str, Any]
WINDOW = 50


@dataclass
class Receipt:
    case_id: str
    category: str
    factors: list[float]
    action: str
    generation: int
    success: bool | None = None


class Arm:
    def __init__(self, name: str, schema: Row):
        self.name = name
        self.categories = list(schema["categories"])
        self.actions = list(schema["actions"])
        self.factors = [f["name"] for f in schema["factors"]]
        self.generation = 0
        self.updates = 0
        self.reset()

    def reset(self) -> None:
        self.generation += 1
        shape = (len(self.categories), len(self.actions), len(self.factors))
        self.scorer = ProfileScorer(
            np.full(shape, 0.5),
            self.actions,
            categories=self.categories,
            factors=self.factors,
        )
        if self.name == "frozen":
            self.scorer.freeze()
        self.history: dict[str, deque[Receipt]] = {
            c: deque(maxlen=100) for c in self.categories
        }

    def score(self, case: Row) -> Receipt:
        category = case["category"]
        values = case["factors"]
        scores = self.scorer.score(np.asarray(values), self.categories.index(category))
        allowed = set(case["allowed_actions"])
        index = max(
            (i for i, a in enumerate(self.actions) if a in allowed),
            key=lambda i: scores.probabilities[i],
        )
        receipt = Receipt(
            case["case_id"], category, values, self.actions[index], self.generation
        )
        self.history[category].append(receipt)
        return receipt

    def gate(self, category: str) -> Row:
        history = self.history[category]
        observed = [r.success for r in history if r.success is not None]
        v = len(observed)
        alpha = v / len(history) if history else 0.0
        q = sum(observed) / v if v else 0.0
        theta = compute_theta_min(alpha, v) if v else None
        opened = v >= 20 and check_conservation(alpha, q, v, theta).passed
        return dict(
            state="open" if opened else "closed",
            verified=v,
            issued=len(history),
            alpha=alpha,
            q=q,
            signal=alpha * q * v,
            theta_min=theta,
        )

    def verify(self, receipt: Receipt, success: bool) -> None:
        if receipt.generation != self.generation:
            return
        receipt.success = success
        if (
            self.name == "frozen"
            or not success
            or self.gate(receipt.category)["state"] != "open"
        ):
            return
        self.scorer.update(
            np.asarray(receipt.factors),
            self.categories.index(receipt.category),
            self.actions.index(receipt.action),
            correct=True,
        )
        self.updates += 1

    def changes(self) -> list[Row]:
        delta = self.scorer.mu - 0.5
        return [
            dict(
                category=self.categories[c],
                action=self.actions[a],
                factor=self.factors[f],
                delta=float(delta[c, a, f]),
            )
            for c, a, f in np.argwhere(delta != 0)
        ]


def recovery(hits: list[int], before: list[int]) -> Row:
    reference = sum(before) / len(before) if before else None
    streak = 0
    for end in range(WINDOW, len(hits) + 1, WINDOW):
        rate = sum(hits[end - WINDOW : end]) / WINDOW
        streak = (
            streak + 1
            if reference is not None and abs(rate - reference) <= 0.050000000001
            else 0
        )
        if streak == 3:
            return dict(
                reference=reference, decisions=end, followup=len(hits), censored=False
            )
    return dict(reference=reference, decisions=None, followup=len(hits), censored=True)


def totals(rows: list[Row]) -> Row:
    n = len(rows)
    correct = sum(r["hit"] for r in rows)
    successes = sum(r["success"] for r in rows)
    return dict(
        n=n,
        correct=correct,
        successes=successes,
        accuracy=correct / n if n else None,
        business_rate=successes / n if n else None,
        deferred=sum(r["action"] == "defer" for r in rows),
        unsuccessful=n - successes,
        unsupported=sum(not r["supported"] for r in rows),
    )


def replay(fixture: Row, schema: Row, seed: int) -> Row:
    exp = fixture["experiment"]
    cases = sorted(fixture["cases"], key=lambda c: (c["occurrence_time"], c["case_id"]))
    for axis in ("categories", "actions", "factors"):
        expected = (
            [f["name"] for f in schema[axis]] if axis == "factors" else schema[axis]
        )
        if axis in fixture and fixture[axis] != expected:
            raise ValueError(f"Fixture {axis} differs from the schema")
    if any(c["occurrence_time"] > c["maturity_time"] for c in cases):
        raise ValueError("Maturity precedes occurrence")
    if len({c["case_id"] for c in cases}) != len(cases):
        raise ValueError("Duplicate decision ID")
    names = ["continued", "fresh_prior"] if exp == "EX-8" else ["learning", "frozen"]
    arms = {name: Arm(name, schema) for name in names}
    results: dict[str, list[Row]] = {name: [{} for _ in cases] for name in names}
    checkpoints: dict[str, list[Row]] = {name: [] for name in names}
    pending: list[tuple[str, int, dict[str, Receipt]]] = []
    breaks: list[int] = []

    def mature(clock: str) -> None:
        while pending and pending[0][0] <= clock:
            _, i, receipts = heapq.heappop(pending)
            case = cases[i]
            ev = case["evaluation"]
            supported = not any(case["evidence"][k] for k in ("missing", "cancelled"))
            for name, receipt in receipts.items():
                outcome = ev["outcome_by_action"][receipt.action]
                success = bool(outcome["converted" if exp == "EX-4" else "showed"])
                if supported:
                    arms[name].verify(receipt, success)
                results[name][i] = dict(
                    category=receipt.category,
                    action=receipt.action,
                    hit=int(receipt.action == ev["correct_action"]),
                    success=success,
                    supported=supported,
                )

    # Rank both arms before this case enters the maturity queue. The fixture format
    # uses fixed-width UTC timestamps, so lexical order is simulated clock order.
    previous_holiday = False
    for i, case in enumerate(cases):
        clock = case["occurrence_time"]
        mature(clock)
        holiday = bool(case["environment"]["holiday_period"])
        if exp == "EX-8" and holiday and not previous_holiday:
            breaks.append(i)
            arms["fresh_prior"].reset()
        previous_holiday = holiday
        receipts = {name: arm.score(case) for name, arm in arms.items()}
        heapq.heappush(pending, (case["maturity_time"], i, receipts))
        if (i + 1) % WINDOW == 0 or i + 1 == len(cases):
            for name, arm in arms.items():
                checkpoints[name].append(
                    dict(
                        end=i + 1,
                        clock=clock,
                        updates=arm.updates,
                        gate={c: arm.gate(c) for c in arm.categories},
                    )
                )
    if pending:
        mature(max(item[0] for item in pending))
    output: Row = dict(dealer=fixture["dealer"], seed=seed, arms={}, breaks=[])
    for name, arm in arms.items():
        rows = results[name]
        start = 0
        for checkpoint in checkpoints[name]:
            end = checkpoint["end"]
            checkpoint.update(window=[start + 1, end], **totals(rows[start:end]))
            start = end
        output["arms"][name] = dict(
            arm=name,
            total=totals(rows),
            windows=checkpoints[name],
            categories={
                c: totals([r for r in rows if r["category"] == c])
                for c in arm.categories
            },
            updates=arm.updates,
            changed_coordinates=arm.changes(),
        )
    for j, start in enumerate(breaks):
        end = breaks[j + 1] if j + 1 < len(breaks) else len(cases)
        period: Row = dict(
            start=start + 1, occurrence_time=cases[start]["occurrence_time"]
        )
        for name in names:
            hits = [r["hit"] for r in results[name]]
            period[name] = recovery(
                hits[start:end], hits[max(0, start - WINDOW) : start]
            )
            period[name]["correct"] = sum(hits[start:end])
        a, b = (period[n]["decisions"] for n in names)
        period["continued_over_fresh_ratio"] = a / b if a and b else None
        output["breaks"].append(period)
    return output
