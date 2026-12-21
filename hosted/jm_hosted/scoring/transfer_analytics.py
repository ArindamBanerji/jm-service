"""Facts about the dense transfer package and observed gate trajectory."""
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True)
class TrajectoryEvent:
    at: datetime
    kind: Literal["issued", "OPEN", "CLOSED"]


def compute_shadow_estimate(decisions_timeline: Iterable[TrajectoryEvent]) -> int | None:
    """Number issued by the first observed opening, independent of verification order.

    Count same-instant scores before the gate observation they could have caused.
    Persisted timestamps belong to the JM server clock.
    """
    issued = 0
    for event in sorted(decisions_timeline, key=lambda e: (e.at, e.kind != "issued")):
        if event.kind == "issued":
            issued += 1
        elif event.kind == "OPEN":
            return issued
    return None


def factor_coverage(categories: Sequence[str], actions: Sequence[str], factors: Sequence[str], prototypes: int = 1) -> dict[str, int]:
    """Each category/action centroid includes every factor, including zero-valued coordinates."""
    return dict.fromkeys(factors, len(categories) * len(actions) * prototypes)
