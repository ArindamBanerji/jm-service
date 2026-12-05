"""Frozen score prices and tier entitlement policy."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

Plan = Literal["explorer", "builder", "volume", "volume_full", "enterprise"]

@dataclass(frozen=True)
class Entitlement:
    price: Decimal
    quota: int | None
    writable_spaces: int | None
    full_analytics: bool

TIERS: dict[Plan, Entitlement] = {
    "explorer": Entitlement(Decimal("0"), 1000, 1, False),
    "builder": Entitlement(Decimal("0.005"), None, None, True),
    "volume": Entitlement(Decimal("0.001"), None, None, False),
    "volume_full": Entitlement(Decimal("0.004"), None, None, True),
    "enterprise": Entitlement(Decimal("0"), None, None, True),
}

def tier(name: str) -> Entitlement:
    if name not in TIERS:
        raise ValueError("Unknown billing plan")
    return TIERS[name]  # type: ignore[index]

def next_month(today: date) -> date:
    return (today.replace(day=28) + timedelta(days=4)).replace(day=1)

def volume_qualified(committed_daily: int | None, last_complete_30d: int) -> bool:
    return (committed_daily is not None and committed_daily >= 10_000) or last_complete_30d >= 300_000
