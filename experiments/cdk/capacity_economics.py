"""Modeled capacity economics for the CDK service-appointment demo.

This module deliberately attributes revenue conservatively.  A recovered
appointment must have been predicted as a risk, receive an intervention, and
then show up.  Correct low-risk predictions are useful model diagnostics but
are not recovered revenue.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from math import isfinite
from typing import Any, TypeAlias

Outcome: TypeAlias = Any
MODELED = "MODELED"
JM_COST_PER_SCORE = 0.02
RISK_PREDICTIONS = frozenset({"at_risk", "likely_no_show"})


def _value(row: Outcome, key: str, default: Any = None) -> Any:
    if isinstance(row, Mapping):
        return row.get(key, default)
    return getattr(row, key, default)


def _text(value: Any) -> str:
    return str(value).strip().lower().replace("-", "_").replace(" ", "_") if value is not None else ""


def _showed(row: Outcome) -> bool:
    explicit = _value(row, "customer_showed_after_intervention")
    if explicit is not None:
        return bool(explicit)
    explicit = _value(row, "showed")
    if explicit is not None:
        return bool(explicit)
    return _text(_value(row, "actual_outcome", _value(row, "outcome"))) in {
        "show", "showed", "attended", "attendance", "completed_show"
    }


def _intervened(row: Outcome) -> bool:
    explicit = _value(row, "intervention")
    if isinstance(explicit, bool):
        return explicit
    if explicit is not None:
        return _text(explicit) not in {"", "none", "no_intervention", "no", "false", "0"}
    return bool(_value(row, "intervention_applied", False))


def _is_recovered(row: Outcome) -> bool:
    prediction = _text(_value(row, "prediction", _value(row, "predicted")))
    return prediction in RISK_PREDICTIONS and _intervened(row) and _showed(row)


def _is_missed(row: Outcome) -> bool:
    prediction = _text(_value(row, "prediction", _value(row, "predicted")))
    outcome = _text(_value(row, "actual_outcome", _value(row, "outcome")))
    return prediction in RISK_PREDICTIONS and outcome in {"no_show", "noshow", "missed", "cancelled"}


def _money(value: float) -> float:
    return round(float(value), 2)


def _modeled(values: dict[str, Any]) -> dict[str, Any]:
    values["evidence"] = MODELED
    values["label"] = MODELED
    return values


def _validate_ro_value(avg_ro_value: float) -> float:
    value = float(avg_ro_value)
    if not isfinite(value) or value < 0:
        raise ValueError("avg_ro_value must be a finite non-negative number")
    return value


def attribute_dollar_impact(
    verified_outcomes: Iterable[Outcome], avg_ro_value: float = 400,
) -> dict[str, Any]:
    """Attribute modeled revenue, cost, net impact and ROI to verified rows."""
    rows = list(verified_outcomes)
    ro_value = _validate_ro_value(avg_ro_value)
    recovered = sum(_is_recovered(row) for row in rows)
    missed = sum(_is_missed(row) for row in rows)
    recovered_revenue = _money(recovered * ro_value)
    jm_cost = _money(len(rows) * JM_COST_PER_SCORE)
    return _modeled({
        "total_scored": len(rows),
        "count_recovered": recovered,
        "count_missed": missed,
        "recovered_revenue": recovered_revenue,
        "jm_cost": jm_cost,
        "net_impact": _money(recovered_revenue - jm_cost),
        "roi": recovered_revenue / jm_cost if jm_cost else 0.0,
        "avg_ro_value": ro_value,
    })


def _format_date(value: Any, fallback: str) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value) if value is not None else fallback


def _coerce_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def monthly_ledger(
    rooftop_id: str, month: str, outcomes: Iterable[Outcome], avg_ro_value: float = 400,
) -> dict[str, Any]:
    """Build a traceable modeled monthly ledger for one rooftop."""
    rows: list[dict[str, Any]] = []
    ro_value = _validate_ro_value(avg_ro_value)
    for index, outcome in enumerate(outcomes, start=1):
        recovered = _is_recovered(outcome)
        rows.append(_modeled({
            "date": _format_date(_value(outcome, "date", _value(outcome, "at")), month),
            "appointment_id": str(_value(outcome, "appointment_id", _value(outcome, "id", f"{rooftop_id}-{index:04d}"))),
            "prediction": _value(outcome, "prediction", _value(outcome, "predicted")),
            "intervention": _value(outcome, "intervention", _value(outcome, "intervention_applied", False)),
            "actual_outcome": _value(outcome, "actual_outcome", _value(outcome, "outcome")),
            "attributed_revenue": _money(ro_value if recovered else 0.0),
            "jm_cost": JM_COST_PER_SCORE,
        }))
    impact = attribute_dollar_impact(outcomes if isinstance(outcomes, Sequence) else rows, ro_value)
    # Re-materialize when the caller supplied a generator; the ledger rows are
    # authoritative for the summary in that case.
    if not isinstance(outcomes, Sequence):
        recovered = sum(row["attributed_revenue"] > 0 for row in rows)
        missed = sum(_is_missed(row) for row in rows)
        revenue = _money(sum(row["attributed_revenue"] for row in rows))
        cost = _money(sum(row["jm_cost"] for row in rows))
        impact = _modeled({
            "total_scored": len(rows), "count_recovered": recovered, "count_missed": missed,
            "recovered_revenue": revenue, "jm_cost": cost,
            "net_impact": _money(revenue - cost), "roi": revenue / cost if cost else 0.0,
            "avg_ro_value": ro_value,
        })
    return _modeled({
        "rooftop_id": rooftop_id,
        "month": month,
        "columns": ["date", "appointment_id", "prediction", "intervention", "actual_outcome",
                    "attributed_revenue", "jm_cost"],
        "rows": rows,
        "summary": _modeled({
            "total_recovered": impact["count_recovered"],
            "total_missed": impact["count_missed"],
            "recovered_revenue": impact["recovered_revenue"],
            "jm_cost": impact["jm_cost"],
            "net_impact": impact["net_impact"],
            "roi": impact["roi"],
            "total_scored": impact["total_scored"],
        }),
    })


def _ledgers(rooftop_ledgers: Mapping[str, Any] | Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    if isinstance(rooftop_ledgers, Mapping):
        if "rows" in rooftop_ledgers:
            return [dict(rooftop_ledgers)]
        return [dict(ledger) for ledger in rooftop_ledgers.values()]
    return [dict(ledger) for ledger in rooftop_ledgers]


def fleet_rollup(rooftop_ledgers: Mapping[str, Any] | Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregate modeled monthly ledgers and rank rooftops by net impact."""
    ledgers = _ledgers(rooftop_ledgers)
    ranking: list[dict[str, Any]] = []
    for ledger in ledgers:
        summary = ledger.get("summary", {})
        ranking.append(_modeled({
            "rooftop_id": ledger.get("rooftop_id"),
            "total_recovered": summary.get("total_recovered", 0),
            "recovered_revenue": summary.get("recovered_revenue", 0.0),
            "jm_cost": summary.get("jm_cost", 0.0),
            "net_impact": summary.get("net_impact", 0.0),
            "roi": summary.get("roi", 0.0),
        }))
    ranking.sort(key=lambda row: (float(row["net_impact"]), str(row["rooftop_id"])), reverse=True)
    recovered = sum(int(row["total_recovered"]) for row in ranking)
    revenue = _money(sum(float(row["recovered_revenue"]) for row in ranking))
    cost = _money(sum(float(row["jm_cost"]) for row in ranking))
    net = _money(revenue - cost)
    return _modeled({
        "total_recovered": recovered,
        "recovered_revenue": revenue,
        "total_cost": cost,
        "jm_cost": cost,
        "net_impact": net,
        "fleet_roi": revenue / cost if cost else 0.0,
        "rooftop_ranking": ranking,
        "per_rooftop": ranking,
        "quarterly_projection": _modeled({
            "recovered_revenue": _money(revenue * 3),
            "total_cost": _money(cost * 3),
            "net_impact": _money(net * 3),
            "fleet_roi": revenue / cost if cost else 0.0,
            "months_projected": 3,
        }),
    })


def compare_baseline_treatment(
    outcomes: Iterable[Outcome], rooftop_id: str | None = None, baseline_days: int = 30,
) -> dict[str, Any]:
    """Compare the first 30 modeled days with the following treatment period.

    This is a before/after comparison, not a randomized holdout.  Callers may
    provide an explicit ``period`` field (``baseline`` or ``treatment``);
    otherwise dates are split at the first date plus ``baseline_days``.
    """
    rows = list(outcomes)
    groups: dict[str, list[Outcome]] = {}
    for row in rows:
        store = str(_value(row, "rooftop_id", _value(row, "store", rooftop_id or "fleet")))
        groups.setdefault(store, []).append(row)
    per_rooftop: list[dict[str, Any]] = []
    for store, store_rows in sorted(groups.items()):
        dates = [_value(row, "date", _value(row, "at")) for row in store_rows]
        parsed = [value for raw in dates if (value := _coerce_date(raw)) is not None]
        start = min(parsed) if parsed else None
        baseline: list[Outcome] = []
        treatment: list[Outcome] = []
        for row, raw_date in zip(store_rows, dates, strict=True):
            period = _text(_value(row, "period"))
            if period in {"baseline", "treatment"}:
                target = baseline if period == "baseline" else treatment
            else:
                current = _coerce_date(raw_date)
                target = baseline if start is None or not isinstance(current, date) or (current - start).days < baseline_days else treatment
            target.append(row)
        def rate(values: list[Outcome]) -> float | None:
            return sum(_showed(value) for value in values) / len(values) if values else None
        per_rooftop.append(_modeled({
            "rooftop_id": store,
            "baseline_scored": len(baseline), "treatment_scored": len(treatment),
            "baseline_show_rate": rate(baseline), "treatment_show_rate": rate(treatment),
            "comparison_type": "before_after_not_randomized",
        }))
    baseline_counts = sum(int(row["baseline_scored"]) for row in per_rooftop)
    treatment_counts = sum(int(row["treatment_scored"]) for row in per_rooftop)
    baseline_rate = sum(float(row["baseline_show_rate"] or 0) * int(row["baseline_scored"]) for row in per_rooftop) / baseline_counts if baseline_counts else None
    treatment_rate = sum(float(row["treatment_show_rate"] or 0) * int(row["treatment_scored"]) for row in per_rooftop) / treatment_counts if treatment_counts else None
    return _modeled({
        "baseline_show_rate": baseline_rate,
        "treatment_show_rate": treatment_rate,
        "baseline_scored": baseline_counts,
        "treatment_scored": treatment_counts,
        "per_rooftop": per_rooftop,
        "comparison_type": "before_after_not_randomized",
        "caveat": "MODELED before/after comparison; not a randomized holdout",
    })


baseline_vs_treatment = compare_baseline_treatment

