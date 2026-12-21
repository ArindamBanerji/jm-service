"""Read-only cohort measurements. Ratios use final labels and server score time."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isclose
from typing import Literal

from gae.calibration import check_conservation, compute_theta_min

Group = Literal["agent_id", "category", "tag"]
Metric = Literal["accuracy", "count", "q", "alpha"]
Period = Literal["7d", "30d", "all"]
DAY = timedelta(days=1)


@dataclass(frozen=True)
class Sample:
    scored_at: datetime
    agent_id: str | None
    category: str
    tags: tuple[str, ...]
    verdict: str | None
    count: int = 1  # SQL may combine receipts sharing a cohort, verdict and time band.


@dataclass(frozen=True)
class Quality:
    decision_count: int
    verified_count: int
    accuracy: float | None
    q: float | None
    alpha: float
    signal: float
    theta: float | None
    gate_status: str


def compute_cohort_accuracy(rows: Iterable[Sample]) -> Quality:
    issued = verified = correct = 0
    for row in rows:
        issued += row.count
        if row.verdict in ("CONFIRM", "OVERRIDE"):
            verified += row.count
            if row.verdict == "CONFIRM":
                correct += row.count
    alpha = verified / issued if issued else 0.0
    if not verified:
        return Quality(issued, 0, None, None, alpha, 0.0, None, "CLOSED")
    q = correct / verified
    theta = float(compute_theta_min(alpha, verified))
    gate = check_conservation(alpha, q, verified, theta)
    status = "OPEN" if verified >= 20 and gate.passed else "CLOSED"
    return Quality(issued, verified, q, q, alpha, float(gate.signal), theta, status)


def groups(rows: Iterable[Sample], by: Group) -> dict[str, list[Sample]]:
    result: dict[str, list[Sample]] = defaultdict(list)
    for row in rows:
        if by == "tag":
            keys = set(row.tags)
        elif by == "category":
            keys = {row.category}
        else:
            keys = {row.agent_id} if row.agent_id else set()
        for key in keys:
            result[key].append(row)
    return result


def period_start(now: datetime, period: Period) -> datetime | None:
    return None if period == "all" else now - (7 if period == "7d" else 30) * DAY


def trend(rows: list[Sample], now: datetime) -> float | None:
    cut = now - 7 * DAY
    recent = compute_cohort_accuracy(r for r in rows if r.scored_at >= cut).accuracy
    previous = compute_cohort_accuracy(r for r in rows if now - 14 * DAY <= r.scored_at < cut).accuracy
    return None if recent is None or previous is None else recent - previous


@dataclass(frozen=True)
class Window:
    window_start: datetime
    window_end: datetime
    accuracy: float | None
    decision_count: int


def compute_timeline_windows(rows: list[Sample]) -> list[Window]:
    if not rows:
        return []
    first = min(r.scored_at for r in rows)
    span = max(r.scored_at for r in rows) - first
    # Include the last receipt, even when all timestamps coincide.
    micros = span // timedelta(microseconds=1) + 1
    width = timedelta(microseconds=(micros + 9) // 10)
    buckets: list[list[Sample]] = [[] for _ in range(10)]
    for row in rows:
        buckets[(row.scored_at - first) // width].append(row)
    result = []
    for i, bucket in enumerate(buckets):
        q = compute_cohort_accuracy(bucket)
        result.append(Window(first + i * width, first + (i + 1) * width, q.accuracy, q.decision_count))
    return result


@dataclass(frozen=True)
class Alert:
    agent_id: str
    alert_type: str
    current_value: float
    baseline_value: float
    delta: float
    category: str | None
    detected_at: datetime


def detect_regression(current: float | None, baseline: float | None, threshold_pp: float) -> bool:
    if current is None or baseline is None:
        return False
    drop = (baseline - current) * 100
    return drop > threshold_pp and not isclose(drop, threshold_pp, abs_tol=1e-9)


def active_alerts(
    rows: list[Sample], now: datetime, drop_pp: float, stale_days: int, baseline_days: int
) -> list[Alert]:
    """Compare the last 24 hours to the immediately preceding rolling baseline."""
    cut = now - DAY
    start = cut - baseline_days * DAY
    gate_start = now - 30 * DAY
    total = compute_cohort_accuracy(r for r in rows if r.scored_at >= gate_start)
    alerts = []
    for agent, history in sorted(groups(rows, "agent_id").items()):
        silent_days = (now - max(r.scored_at for r in history)) / DAY
        if silent_days > stale_days:
            alerts.append(Alert(agent, "stale", silent_days, stale_days, silent_days - stale_days, None, now))
        gate = compute_cohort_accuracy(r for r in history if r.scored_at >= gate_start)
        if (
            gate.theta is not None
            and total.theta is not None
            and gate.signal < gate.theta
            and total.signal > total.theta
        ):
            alerts.append(
                Alert(
                    agent, "shadow_divergence", gate.signal, gate.theta, gate.signal - gate.theta, None, now
                )
            )
        categories = groups(history, "category")
        scopes: list[tuple[str | None, list[Sample]]] = list(categories.items())
        if len(categories) > 1:
            scopes.append((None, history))
        for category, scope in scopes:
            current = compute_cohort_accuracy(r for r in scope if r.scored_at >= cut).accuracy
            baseline = compute_cohort_accuracy(r for r in scope if start <= r.scored_at < cut).accuracy
            if current is not None and baseline is not None and detect_regression(current, baseline, drop_pp):
                alerts.append(
                    Alert(agent, "accuracy_drop", current, baseline, current - baseline, category, now)
                )
    return alerts
