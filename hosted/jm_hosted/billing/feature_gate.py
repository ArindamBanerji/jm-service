"""Entitlements for authenticated JM requests. Scale is the legacy Pro subscription."""
from collections.abc import Awaitable, Callable

from fastapi import Depends, HTTPException

from jm_hosted._typing import Request
from jm_hosted.auth import tenant_id

PRICING = "/jm/brain/#pricing"


class FeatureGate:
    _starter = {"entity_memory", "chaining", "policy_routing", "cohorts", "scavenging",
                "uncertainty_queue", "export_csv"}
    _pro = _starter | {"drift", "transfer", "export_json"}
    TIER_FEATURES: dict[str, set[str]] = {"free": set(), "starter": _starter, "pro": _pro, "enterprise": _pro}

    def check(self, tenant_tier: str, feature: str) -> bool:
        return feature in self.TIER_FEATURES.get(canonical(tenant_tier), set())

    def require(self, tenant_tier: str, feature: str) -> None:
        if not self.check(tenant_tier, feature):
            minimum = next((t for t, features in self.TIER_FEATURES.items() if feature in features), None)
            raise HTTPException(403, {"error": "tier_required", "feature": feature,
                                     "current_tier": canonical(tenant_tier), "required_tier": minimum,
                                     "upgrade_url": PRICING})

    def entity_limit(self, tenant_tier: str) -> int | None:
        return {"starter": 100, "pro": None, "enterprise": None}.get(canonical(tenant_tier), 0)


def canonical(plan: str) -> str:
    name = plan.strip().lower()
    return "pro" if name == "scale" else name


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
