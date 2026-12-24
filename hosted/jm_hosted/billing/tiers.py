"""C6 flat monthly subscription prices and entitlements."""
from __future__ import annotations

import os

from fastapi import HTTPException

from dataclasses import dataclass, replace
from functools import lru_cache
from pydantic import BaseModel, ConfigDict, PositiveInt, TypeAdapter
from datetime import date, timedelta
from typing import Literal, cast

Plan = Literal["free", "starter", "pro", "business", "enterprise"]


@dataclass(frozen=True)
class Entitlement:
    price_cents: int | None
    decision_limit: int | None
    max_spaces: int | None
    paddle_price_id_env: str
    scans_limit: int | None = 0


TIERS: dict[Plan, Entitlement] = {
    "free": Entitlement(0, 10_000, 1, "PADDLE_FREE_PRICE_ID"),
    "starter": Entitlement(4_900, 50_000, 5, "PADDLE_STARTER_PRICE_ID", 5),
    "pro": Entitlement(14_900, 200_000, 15, "PADDLE_PRO_PRICE_ID", 100),
    "business": Entitlement(39_900, 500_000, 25, "PADDLE_BUSINESS_PRICE_ID", 100),
    "enterprise": Entitlement(None, None, None, "PADDLE_ENTERPRISE_PRICE_ID", None),
}


class EnterpriseContract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    decision_limit: PositiveInt | None = None
    max_spaces: PositiveInt | None = None
    scans_limit: PositiveInt | None = None


@lru_cache(maxsize=1)
def _contracts(raw: str) -> dict[str, EnterpriseContract]:
    return TypeAdapter(dict[str, EnterpriseContract]).validate_json(raw)


def tier(name: str, tenant_id: str | None = None) -> Entitlement:
    name = name.strip().lower()
    if name not in TIERS:
        raise ValueError("Unknown billing plan")
    policy = TIERS[cast(Plan, name)]
    if name == "enterprise" and tenant_id is not None:
        contract = _contracts(os.getenv("JM_ENTERPRISE_LIMITS", "{}")).get(tenant_id)
        if contract:
            return replace(policy, decision_limit=contract.decision_limit,
                           max_spaces=contract.max_spaces, scans_limit=contract.scans_limit)
    return policy


def enforce_space_limit(plan: str, count: int, tenant_id: str | None = None) -> None:
    cap = tier(plan, tenant_id).max_spaces
    if cap is not None and count >= cap:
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
