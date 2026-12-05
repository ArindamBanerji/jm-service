"""Paired lifetime Judgment Economic Value measurement."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from jm_hosted.models import Jev


def _value(row: Any, name: str) -> Any:
    if isinstance(row, Mapping):
        return row[name]
    return getattr(row, name)


def measure_jev(decisions: Iterable[Any], observations: Iterable[Any]) -> Jev:
    """Compute paired cold/live agreement from immutable issuance records."""
    decision_rows = list(decisions)
    finals: dict[str, Any] = {}
    for observation in observations:
        if _value(observation, "verdict") in {"CONFIRM", "OVERRIDE"}:
            finals[str(_value(observation, "receipt_id"))] = _value(observation, "resolved_action")
    scored = len(decision_rows)
    paired = 0
    cold_hits = 0
    live_hits = 0
    for decision in decision_rows:
        resolved = finals.get(str(_value(decision, "receipt_id")))
        if resolved is None:
            continue
        paired += 1
        cold_hits += _value(decision, "cold_action") == resolved
        live_hits += _value(decision, "action") == resolved
    coverage = paired / scored if scored else None
    cold = cold_hits / paired if paired else None
    live = live_hits / paired if paired else None
    return Jev(scored=scored, paired=paired, coverage=coverage,
               cold_accuracy=cold, learned_accuracy=live,
               delta=live - cold if live is not None and cold is not None else None,
               catchup_n=None)


compute_jev = measure_jev
