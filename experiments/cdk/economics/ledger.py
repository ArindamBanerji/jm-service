"""Small, integer-accounting ledger for the CDK-10 simulated scenario.

The ledger keeps gross attribution and scoring expense separate. This is
intentional: the holdout comparison is the counterfactual baseline, so its
effect is not subtracted a second time when computing net recovery.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from enum import StrEnum
from typing import Iterable

SCORING_COST_DOLLARS = 0.02


class AttributionMethod(StrEnum):
    BACKFILL_FILLED = "Backfill filled"
    MIGHT_HAVE_SHOWN = "Might have shown"
    SLOT_IMPROVEMENT = "Slot improvement"
    SCORING_COST = "Scoring cost"
    HOLDOUT_BASELINE = "Holdout baseline"
    NO_ATTRIBUTION = "No attributable recovery"
    GATE_CLOSED = "Gate closed — zero-dollar week"


@dataclass(frozen=True)
class LedgerReceipt:
    date: str
    receipt_id: str | None
    category: str
    action: str
    outcome: str
    ro_number: str | None
    attributed_dollars: float
    method: str
    scoring_cost_dollars: float = 0.0
    is_holdout: bool = False
    gate_state: str = "OPEN"
    week: str | None = None
    evidence: str = "MODELED"

    @property
    def gross_dollars(self) -> float:
        return self.attributed_dollars

    @property
    def ro(self) -> str | None:
        """Short alias used by export consumers that call the field RO."""
        return self.ro_number

    @property
    def attribution_method(self) -> str:
        return self.method

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class MonthlySummary:
    month: str
    total_appointments: int
    holdout_count: int
    scored_count: int
    holdout_no_show_rate: float
    scored_no_show_rate: float
    no_show_delta: float
    gross_attributed_dollars: float
    scoring_cost_dollars: float
    net_attributed_dollars: float
    evidence: str = "MODELED"
    baseline_method: str = "10% holdout no-show rate"

    def as_dict(self) -> dict[str, object]:
        return asdict(self)

    @property
    def gross_attributed(self) -> float:
        return self.gross_attributed_dollars

    @property
    def scoring_cost(self) -> float:
        return self.scoring_cost_dollars

    @property
    def net_attributed(self) -> float:
        return self.net_attributed_dollars


def _money(value: float) -> float:
    return round(value + 0.0, 2)


def attribute_decision(
    *,
    decision_date: date | str,
    receipt_id: str | None,
    category: str,
    action: str,
    outcome: str,
    ro_number: str | None,
    ro_value_dollars: float = 0.0,
    baseline_show_probability: float = 0.0,
    backfill_ro_value_dollars: float = 0.0,
    moved_to_better_slot: bool = False,
    is_holdout: bool = False,
    gate_state: str = "OPEN",
    week: str | None = None,
) -> LedgerReceipt:
    """Create one receipt and apply the CDK-10 attribution rule.

    A scored decision always carries the two-cent scoring expense while only
    modeled recovery contributes to gross attribution. Closed gates produce a
    zero-dollar receipt and incur no scoring expense.
    """

    shown = outcome.lower() in {"show", "showed", "walk-in"}
    no_show = outcome.lower() in {"no_show", "no-show", "no show"}
    if isinstance(decision_date, date):
        day = decision_date.isoformat()
    else:
        day = decision_date
    if gate_state.upper() == "CLOSED":
        return LedgerReceipt(
            day,
            receipt_id,
            category,
            action,
            outcome,
            ro_number,
            0.0,
            AttributionMethod.GATE_CLOSED,
            0.0,
            is_holdout,
            "CLOSED",
            week,
        )
    if is_holdout:
        return LedgerReceipt(
            day,
            None,
            category,
            "holdout",
            outcome,
            ro_number,
            0.0,
            AttributionMethod.HOLDOUT_BASELINE,
            0.0,
            True,
            gate_state,
            week,
        )
    method: AttributionMethod = AttributionMethod.SCORING_COST
    gross = 0.0
    if action == "hold_backfill" and no_show and backfill_ro_value_dollars > 0:
        gross = backfill_ro_value_dollars
        method = AttributionMethod.BACKFILL_FILLED
    elif action == "extra_confirm" and shown:
        method = AttributionMethod.MIGHT_HAVE_SHOWN
    elif action == "offer_better_slot" and shown and moved_to_better_slot:
        probability = min(1.0, max(0.0, baseline_show_probability))
        gross = ro_value_dollars * (1.0 - probability)
        method = AttributionMethod.SLOT_IMPROVEMENT
    return LedgerReceipt(
        day,
        receipt_id,
        category,
        action,
        outcome,
        ro_number,
        _money(gross),
        method,
        SCORING_COST_DOLLARS,
        False,
        gate_state,
        week,
    )


def summarize_month(
    month: str, receipts: Iterable[LedgerReceipt], *, evidence: str = "MODELED"
) -> MonthlySummary:
    rows = tuple(receipts)
    total = len(rows)
    holdouts = tuple(row for row in rows if row.is_holdout)
    scored = tuple(row for row in rows if not row.is_holdout and row.receipt_id is not None)
    holdout_misses = sum(row.outcome.lower() in {"no_show", "no-show", "no show"} for row in holdouts)
    scored_misses = sum(row.outcome.lower() in {"no_show", "no-show", "no show"} for row in scored)
    holdout_rate = holdout_misses / len(holdouts) if holdouts else 0.0
    scored_rate = scored_misses / len(scored) if scored else 0.0
    gross = _money(sum(row.attributed_dollars for row in rows))
    cost = _money(sum(row.scoring_cost_dollars for row in rows))
    return MonthlySummary(
        month,
        total,
        len(holdouts),
        len(scored),
        holdout_rate,
        scored_rate,
        holdout_rate - scored_rate,
        gross,
        cost,
        _money(gross - cost),
        evidence,
    )


def zero_dollar_week(
    rows: Iterable[LedgerReceipt], *, week: str, gate_state: str
) -> tuple[LedgerReceipt, ...]:
    """Return a week whose closed category is visibly accountable at $0."""

    if gate_state.upper() != "CLOSED":
        return tuple(rows)
    return tuple(
        LedgerReceipt(
            row.date,
            row.receipt_id,
            row.category,
            row.action,
            row.outcome,
            row.ro_number,
            0.0,
            AttributionMethod.GATE_CLOSED,
            0.0,
            row.is_holdout,
            "CLOSED",
            week,
        )
        for row in rows
    )
