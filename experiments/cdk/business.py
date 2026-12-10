"""Paired C25 decisions on C21 calendars, with executed-action evidence at maturity."""

from __future__ import annotations

import heapq
import os
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from statistics import pstdev
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from .generate import START
from .inventory import HORIZON, PAR, Inventory
from .replay import WINDOW, Arm, Receipt, Row

ARMS = ("learning", "control")


class Learner(Arm):
    """C22 recent-category gate around the SDK's score and receipt-based learn."""

    def __init__(self, schema: Row, domain: str, directory: Path):
        from copilot_sdk.graph.memory_store import InMemoryGraphStore  # type: ignore[import]
        from copilot_sdk.scoring.config import DomainShape  # type: ignore[import]
        from copilot_sdk.scoring.scorer import CompoundingScorer  # type: ignore[import]

        super().__init__("learning", schema)
        shape = DomainShape(
            len(self.categories),
            len(self.actions),
            len(self.factors),
            tuple(self.categories),
            tuple(self.actions),
            tuple(self.factors),
        )
        preset = SimpleNamespace(
            name=domain,
            shape=shape,
            bootstrap_centroids=self.scorer.mu.copy(),
            eta_confirm=0.05,
            eta_override=0.01,
            penalty_ratio=1.0,
            temperature=1.0,
            plateau_config=None,
            conservation_recent_window=100,
            conservation_recent_q_threshold=0.75,
        )
        with patch.dict(
            os.environ,
            {
                "CI_PERSISTENCE_OUTBOX_PATH": str(directory / "outbox.db"),
                "COPILOT_PRESEED_MODE": "false",
            },
        ):
            self.sdk = CompoundingScorer(
                preset,
                self.scorer,
                InMemoryGraphStore(domain=domain),
                profile="offline",
                governed_writes=True,
            )
        self.paused = 0

    def issue(
        self, case_id: str, category: str, values: list[float], allowed: list[str]
    ) -> tuple[Receipt, str]:
        ranked = self.sdk.score(dict(zip(self.factors, values, strict=True)), category)
        index = max(
            (i for i, a in enumerate(self.actions) if a in allowed),
            key=lambda i: ranked.probabilities[i],
        )
        receipt = Receipt(
            case_id, category, values, self.actions[index], self.generation
        )
        self.history[category].append(receipt)
        return receipt, ranked.decision_id

    def resolve(self, receipt: Receipt, decision_id: str, success: bool) -> None:
        if receipt not in self.history[receipt.category]:
            return
        receipt.success = success
        if success and self.gate(receipt.category)["state"] == "open":
            result = self.sdk.learn(
                decision_id,
                receipt.action,
                context={"benchmark": True},
                persist_artifacts=False,
            )
            if isinstance(result, dict) and result.get("status") != "complete":
                self.paused += 1
            elif getattr(result, "status", "complete") != "complete":
                raise RuntimeError("SDK failed to persist the executed outcome")
            else:
                self.updates += 1


def ratio(numerator: float, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def summarize(exp: int, rows: list[Row], daily: list[Row], channels: list[str]) -> Row:
    metrics: Row = {}
    if exp == 2:
        demand = sum(d["demand"] for d in daily)
        filled = sum(d["filled"] for d in daily)
        metrics.update(
            dead_stock_usd=daily[-1]["dead_stock_usd"],
            demand=demand,
            filled=filled,
            fill_rate=ratio(filled, demand),
            stockout_days=sum(d["stockout_day"] for d in daily),
            observed_days=len(daily),
        )
    elif exp == 3:
        groups: dict[str, dict[int, float]] = defaultdict(dict)
        for r in rows:
            groups[r["vehicle"]][r["appraiser"]] = r["midpoint"]
        dispersions = [pstdev(g.values()) for g in groups.values() if len(g) == 3]
        errors = [r["error"] for r in rows if r["error"] is not None]
        days = sum(r["days"] for r in rows)
        metrics.update(
            dispersion_sum_usd=sum(dispersions),
            matched_vehicles=len(dispersions),
            incomplete_vehicles=len(groups) - len(dispersions),
            dispersion_usd=ratio(sum(dispersions), len(dispersions)),
            absolute_error_sum_usd=sum(errors),
            sold=len(errors),
            unsold=len(rows) - len(errors),
            mean_error_usd=ratio(sum(errors), len(errors)),
            days_sum=days,
            mean_days=ratio(days, len(rows)),
            appraisals=len(rows),
        )
    else:
        for name, cohort in [("all", rows)] + [
            (c, [r for r in rows if r["action"] == c]) for c in channels
        ]:
            booked = sum(r["booked"] for r in cohort)
            completed = sum(r["completed"] for r in cohort)
            metrics[name] = dict(
                contacted=len(cohort),
                booked=booked,
                completed=completed,
                booking_rate=ratio(booked, len(cohort)),
                completion_rate=ratio(completed, len(cohort)),
            )
    return metrics


def simulate(fixture: Row, schema: Row, seed: int) -> Row:
    with TemporaryDirectory() as tmp:
        return _simulate(fixture, schema, seed, Path(tmp))


def _simulate(fixture: Row, schema: Row, seed: int, directory: Path) -> Row:
    exp = int(fixture["experiment"].split("-")[1])
    actions = schema["actions"]
    categories = schema["categories"]
    if (
        fixture["factors"] != [f["name"] for f in schema["factors"]]
        or fixture["actions"] != actions
        or fixture["categories"] != categories
    ):
        raise ValueError("Fixture and schema axes differ")
    cases = sorted(fixture["cases"], key=lambda c: (c["occurrence_time"], c["case_id"]))
    if len({c["case_id"] for c in cases}) != len(cases):
        raise ValueError("Duplicate case ID")
    models: dict[int, Learner] = {}
    stocks = {a: Inventory(categories) for a in ARMS} if exp == 2 else {}
    rows: dict[str, list[Row]] = {a: [] for a in ARMS}
    counters: dict[str, Counter[str]] = {a: Counter() for a in ARMS}
    snapshots: list[Row] = []
    pending: list[tuple[datetime, int, str, Row]] = []
    cursor = 0

    def mature(clock: datetime) -> None:
        while pending and pending[0][0] <= clock:
            due, _, arm, evidence = heapq.heappop(pending)
            success = evidence["success"]
            if exp == 2:
                success = stocks[arm].first_service(
                    evidence["category"],
                    evidence["arrival"],
                    (due.date() - START.date()).days - 1,
                )
            if evidence["unavailable"] or success is None:
                counters[arm]["unsupported_labels"] += 1
                if evidence["missing"] or success is None:
                    counters[arm]["unresolved"] += 1
            elif arm == "learning":
                model = models[evidence["appraiser"]]
                model.resolve(evidence["receipt"], evidence["decision_id"], success)

    for i, case in enumerate(cases):
        when = datetime.fromisoformat(case["occurrence_time"])
        minimum = datetime.fromisoformat(case["maturity_time"])
        if minimum < when:
            raise ValueError("Maturity precedes issuance")
        day = (when.date() - START.date()).days
        for stock in stocks.values():
            stock.advance(day)
        mature(when)
        appraiser = case.get("appraiser_id", 0)
        if appraiser not in models:
            models[appraiser] = Learner(
                schema, f"cdk-{fixture['dealer']}-{exp}-{appraiser}", directory
            )
        model = models[appraiser]
        selected: dict[str, str] = {}
        category = case["category"]
        receipt: Receipt | None = None
        decision_id = ""
        for arm in ARMS:
            values = list(case["factors"])
            allowed = list(case["allowed_actions"])
            if exp == 2:
                item = stocks[arm].items[category]
                values[0] = min(1.0, item.on_hand / 18)
                if values[0] < 0.15 and "reduce_stock" in allowed:
                    allowed.remove("reduce_stock")
            if not allowed:
                counters[arm]["abstentions"] += 1
                continue
            if arm == "learning":
                receipt, decision_id = model.issue(
                    case["case_id"], category, values, allowed
                )
                action = receipt.action
            elif exp == 2:
                action = (
                    "increase_stock"
                    if item.on_hand + item.in_transit < PAR
                    else "hold_stock"
                )
            elif exp == 3:
                action = "middle_band"
            else:
                action = next(
                    actions[(cursor + j) % len(actions)]
                    for j in range(len(actions))
                    if actions[(cursor + j) % len(actions)] in allowed
                )
                cursor = (actions.index(action) + 1) % len(actions)
            if action not in allowed:
                raise ValueError("Control action is ineligible")
            selected[arm] = action

        # Both arms have committed. Only realized feedback enters the maturity queue.
        for arm, action in selected.items():
            evaluation = case["evaluation"]
            outcome = evaluation["outcome_by_action"][action]
            row: Row = dict(
                day=day,
                case_id=case["case_id"],
                action=action,
                hit=int(action == evaluation["correct_action"]),
            )
            due = minimum
            success: bool | None = None
            arrival = day
            if exp == 2:
                _, trailing, seasonal, lead_factor, _ = case["factors"]
                demand = round(3 + 15 * trailing * (0.6 + seasonal))
                lead = 1 + round(6 * lead_factor)
                arrival += lead
                stocks[arm].order_and_issue(
                    category, action, demand, lead, fixed=arm == "control"
                )
            elif exp == 3:
                net = outcome["net_sale_value"]
                days = HORIZON if outcome["unsold"] else outcome["days_to_sale"]
                due = max(minimum, when + timedelta(days=days))
                midpoint = outcome["appraisal_value"]
                error = abs(midpoint - net) if net is not None else None
                success = error <= 0.10 * net if net is not None else None
                row.update(
                    vehicle=case["matched_vehicle_id"],
                    appraiser=appraiser,
                    midpoint=midpoint,
                    error=error,
                    days=min(days, HORIZON),
                )
            else:
                booked, completed = outcome["booked"], outcome["remedy_completed_60d"]
                if completed and not booked:
                    raise ValueError("Completion without booking")
                success = booked and completed
                row.update(booked=int(booked), completed=int(completed))
            rows[arm].append(row)
            flags = case["evidence"]
            heapq.heappush(
                pending,
                (
                    due,
                    i,
                    arm,
                    dict(
                        receipt=receipt,
                        decision_id=decision_id,
                        appraiser=appraiser,
                        category=category,
                        arrival=arrival,
                        success=success,
                        missing=flags["missing"],
                        unavailable=flags["cancelled"] or flags["missing"],
                    ),
                ),
            )
        if (i + 1) % WINDOW == 0 or i + 1 == len(cases):
            checkpoint: Row = dict(
                issued=i + 1,
                clock=case["occurrence_time"],
                gates={
                    str(k): {c: m.gate(c) for c in categories}
                    for k, m in models.items()
                },
                updates=sum(m.updates for m in models.values()),
            )
            if exp == 7:
                checkpoint["after_followup"] = {
                    a: summarize(exp, rows[a], [], actions) for a in ARMS
                }
            snapshots.append(checkpoint)

    if exp == 2:
        for stock in stocks.values():
            stock.advance(364)
            stock.close_day()
        mature(START + timedelta(days=365))
        for _, _, arm, _ in pending:
            counters[arm]["unresolved"] += 1
    elif pending:
        mature(max(record[0] for record in pending))
    result: Row = dict(
        dealer=fixture["dealer"], seed=seed, checkpoints=snapshots, arms={}
    )
    for arm in ARMS:
        daily = stocks[arm].daily[-HORIZON:] if exp == 2 else []
        measured = [r for r in rows[arm] if exp != 2 or r["day"] >= 365 - HORIZON]
        hits = sum(r["hit"] for r in measured)
        data: Row = dict(
            kpis=summarize(exp, measured, daily, actions),
            correct=hits,
            scored=len(measured),
            accuracy=ratio(hits, len(measured)),
            issued=len(cases),
            updates=sum(m.updates for m in models.values()) if arm == "learning" else 0,
            sdk_pauses=sum(m.paused for m in models.values())
            if arm == "learning"
            else 0,
            **{
                k: counters[arm][k]
                for k in ("unsupported_labels", "unresolved", "abstentions")
            },
        )
        if daily:
            data["daily"] = daily
        result["arms"][arm] = data
    return result
