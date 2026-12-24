"""Entitlements for authenticated JM requests."""
from collections.abc import Awaitable, Callable

from fastapi import Depends, HTTPException

from jm_hosted._typing import Request
from jm_hosted.auth import tenant_id

PRICING = "/jm/brain/#pricing"


class FeatureGate:
    _free = {"score", "verify", "learn", "conservation_gate"}
    _starter = _free | {"export_csv", "je_v1", "je_v2", "chaining"}
    _pro = _starter | {"entity_memory", "policy_routing", "cohorts"}
    _business = _pro | {"drift", "transfer", "scavenging", "glvq", "webhooks"}
    TIER_FEATURES: dict[str, set[str]] = {
        "free": _free,
        "starter": _starter,
        "pro": _pro,
        "business": _business,
        "enterprise": _business | {"sso", "custom_retention", "dedicated_support"},
    }

    def check(self, tenant_tier: str, feature: str) -> bool:
        return feature in self.TIER_FEATURES.get(canonical(tenant_tier), set())

    def require(self, tenant_tier: str, feature: str) -> None:
        if not self.check(tenant_tier, feature):
            minimum = next((t for t, features in self.TIER_FEATURES.items() if feature in features), None)
            raise HTTPException(403, {"error": "tier_required", "feature": feature,
                                     "current_tier": canonical(tenant_tier), "required_tier": minimum,
                                     "upgrade_url": PRICING})

    def entity_limit(self, tenant_tier: str) -> int | None:
        return {"pro": 100, "business": None, "enterprise": None}.get(canonical(tenant_tier), 0)


def canonical(plan: str) -> str:
    return plan.strip().lower()


def access_plan(request: Request) -> str:
    if getattr(request.state, "rate_limit_exempt", False):
        return "enterprise"
    return canonical(getattr(request.state, "plan", "free"))


gate = FeatureGate()


def gated(feature: str) -> Callable[..., Awaitable[None]]:
    async def guard(request: Request, tenant: str = Depends(tenant_id)) -> None:
        gate.require(access_plan(request), feature)
    return guard


def billing_scope(request: Request, tenant: str) -> str | None:
    """An authenticated exemption also bypasses custom Enterprise allowances."""
    return None if getattr(request.state, "rate_limit_exempt", False) else tenant
