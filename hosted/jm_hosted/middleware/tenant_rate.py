"""Single-instance admission state shared by every credential for a tenant."""
from collections import OrderedDict, deque
from datetime import date
from math import ceil
from threading import Lock
import time

from fastapi.responses import JSONResponse
from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import PRICING, canonical

LIMITS = {"free": 10, "starter": 100, "pro": 1000, "business": 5000, "enterprise": 5000}


class TenantRateLimiter:
    def __init__(self) -> None:
        self._lock = Lock()
        self._windows: OrderedDict[str, deque[float]] = OrderedDict()
        self._plans: OrderedDict[tuple[str, date], tuple[float, str]] = OrderedDict()

    def inherited_plan(self, tenant: str, month: date) -> str | None:
        with self._lock:
            entry = self._plans.get((tenant, month))
            if entry and time.monotonic() < entry[0]:
                return entry[1]
            return None

    def remember_plan(self, tenant: str, month: date, plan: str) -> None:
        with self._lock:
            key = (tenant, month)
            self._plans[key] = (time.monotonic() + 60, plan)
            self._plans.move_to_end(key)
            if len(self._plans) > 4096:
                self._plans.popitem(last=False)

    def check(self, tenant: str, limit: int, exempt: bool) -> tuple[bool, int, int, int]:
        with self._lock:
            now = time.monotonic()
            cutoff = now - 60
            # Entries are ordered by most recent admitted (charged) request.
            while self._windows and next(iter(self._windows.values()))[-1] <= cutoff:
                self._windows.popitem(last=False)
            window = self._windows.get(tenant)
            if window is not None:
                while window and window[0] <= cutoff:
                    window.popleft()
            used = len(window) if window else 0
            admitted = exempt or used < limit
            if admitted and not exempt:
                if window is None:
                    window = self._windows[tenant] = deque()
                window.append(now)
                self._windows.move_to_end(tenant)
                used += 1
            # A downgrade can leave more than the new limit in the window.
            wait = 60 if not window else window[max(0, used - limit)] + 60 - now
            return admitted, max(0, limit - used), max(1, ceil(wait)), ceil(time.time() + wait)


def admit_tenant(request: Request) -> JSONResponse | None:
    tenant = getattr(request.state, "tenant_id", None)
    if tenant is None:
        return None
    plan = canonical(request.state.plan)
    limit = LIMITS[plan]
    admitted, remaining, retry, reset = request.app.state.tenant_limiter.check(
        tenant, limit, request.state.rate_limit_exempt)
    request.state.rate_headers = {"X-RateLimit-Limit": str(limit), "X-RateLimit-Remaining": str(remaining),
                                  "X-RateLimit-Reset": str(reset)}
    if admitted:
        return None
    return JSONResponse({"stage": "auth", "error": "rate_limited", "detail": "Rate limit exceeded", "exempt": False,
                         "tier": plan, "limit": limit, "retry_after": retry, "upgrade_url": PRICING},
                        status_code=429, headers={"Retry-After": str(retry)})
