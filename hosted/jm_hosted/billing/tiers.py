"""C6 flat monthly subscription prices and entitlements."""
from __future__ import annotations

import os

from fastapi import HTTPException

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal, cast

Plan = Literal["free", "pro", "scale"]


@dataclass(frozen=True)
class Entitlement:
    price_cents: int
    decision_limit: int
    max_spaces: int
    paddle_price_id_env: str


TIERS: dict[Plan, Entitlement] = {
    "free": Entitlement(0, 10_000, int(os.environ.get("JM_FREE_MAX_SPACES", "1")), "PADDLE_FREE_PRICE_ID"),
    "pro": Entitlement(1900, 50_000, 5, "PADDLE_PRO_PRICE_ID"),
    "scale": Entitlement(4900, 250_000, 25, "PADDLE_SCALE_PRICE_ID"),
}


def tier(name: str) -> Entitlement:
    if name not in TIERS:
        raise ValueError("Unknown billing plan")
    return TIERS[cast(Plan, name)]


def enforce_space_limit(plan: str, count: int) -> None:
    cap = tier(plan).max_spaces
    if count >= cap:
        raise HTTPException(409, f"Space quota reached for {plan} ({cap} active spaces allowed). "
                                 "Delete a space to create another.")


def paddle_price_id(name: str) -> str:
    """Return the configured catalog price for a C6 plan."""
    env_key = tier(name).paddle_price_id_env
    price_id = os.environ.get(env_key, "")
    if not price_id:
        raise ValueError(f"{env_key} not set")
    return price_id


def next_month(today: date) -> date:
    return (today.replace(day=28) + timedelta(days=4)).replace(day=1)
