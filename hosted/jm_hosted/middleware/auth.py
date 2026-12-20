"""Database API key authentication and fixed-minute rate limiting."""
# mypy: disable-error-code=type-arg
from __future__ import annotations

import hmac
import hashlib
import ipaddress
import re
from sqlalchemy import select
from datetime import datetime, timezone
from jm_hosted._typing import Request
from fastapi.responses import JSONResponse, Response
from dakshineshwari_common.auth import hash_key, resolve_principal

from jm_hosted.storage.postgres import InactiveKey, PostgresStore
from jm_hosted.billing.metering import usage_snapshot
from jm_hosted.middleware.fence import check as check_erasure_fence
from jm_hosted.score_trace import timed


async def authenticate(request: Request, store: PostgresStore, *, route_prefix: str = "") -> Response | None:
    # Mounted deployments expose /jm/... externally while hosted routers still
    # match /... internally. Apply public-route rules to the router path.
    route_path = request.scope.get("path", "")
    root_path = route_prefix or request.scope.get("root_path", "").rstrip("/")
    if root_path and route_path.startswith(root_path + "/"):
        route_path = route_path[len(root_path):]
    if request.method in {"GET", "HEAD"} and re.fullmatch(
            r"/jm/dashboard(?:/?|/index\.html|/assets/[A-Za-z0-9_-]+\.(?:css|js))", request.scope["path"]):
        return None
    public_limits = {"/v1/auth/register": 10, "/v1/auth/recover": 5,
                     "/v1/auth/recover/confirm": 5}
    maximum = public_limits.get(route_path)
    registration = route_path == "/register" and isinstance(store, PostgresStore)
    if registration or maximum is not None:
        pepper = request.app.state.settings.key_pepper
        address = request.client.host if request.client is not None else "unknown"
        ip_hash = hmac.new(pepper.encode(), address.encode(), hashlib.sha256).hexdigest()
        if registration:
            with timed("registration_retry_after"):
                retry = await store.registration_retry_after(ip_hash, datetime.now(timezone.utc))  # TIMING-SAFE: server-owned UTC timestamp
            if retry:
                return JSONResponse({"detail": "Registration rate limit exceeded"}, status_code=429,
                                    headers={"Retry-After": str(retry)})
            return None
        assert maximum is not None
        with timed("public_rate_limit"):
            allowed = await store.public_rate_limit(route_path, ip_hash, maximum, datetime.now(timezone.utc))  # TIMING-SAFE: server-owned UTC timestamp
        if not allowed:
            return JSONResponse({"detail": "Rate limit exceeded"}, status_code=429,
                                headers={"Retry-After": "60"})
        return None
    if route_path in {"/health", "/v1/health", "/register", "/v1/tenants", "/v1/billing/events", "/v1/admin/set-tier", "/v1/admin/log-drain", "/v1/admin/logs"}:
        return None
    authorization = request.headers.get("authorization", "")
    if not authorization.startswith("Bearer ") or authorization.count(" ") != 1:
        return JSONResponse({"detail": "Invalid API key"}, status_code=401)
    pepper = request.app.state.settings.key_pepper
    with timed("resolve_principal"):
        principal = await resolve_principal(authorization, pepper, store)
    if principal is None:
        return JSONResponse({"detail": "Invalid API key"}, status_code=401)
    key_prefix = authorization[7:17]
    exempt_prefixes = {prefix.strip()[:10] for prefix in request.app.state.settings.jm_rate_limit_exempt_keys
                       if prefix.strip()}
    rate_limit_exempt = key_prefix in exempt_prefixes
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    async with store.sessions() as session:
        with timed("usage_snapshot"):
            snapshot = await usage_snapshot(session, principal.tenant_id, now)
        if principal.role in {"scorer", "verifier"}:
            from jm_hosted.conservation.partitions import credentials
            with timed("credential_lookup"):
                binding = (await session.execute(select(credentials).filter_by(
                    tenant_id=principal.tenant_id, key_id=principal.key_id).limit(1))).mappings().first()
            if binding:
                # Bound keys may only use endpoints that enforce the registry field/category grants.
                path = re.fullmatch(r"/v1/spaces/([^/]+)/(score|verify|predict|warn|brain|agents/([^/]+)/(?:gate|importance))", route_path)
                if (not binding["active"] or not request.app.state.settings.jm_v3_agents
                        or path is None or path[1] != binding["space_id"]
                        or (path[3] is not None and path[3] != binding["agent_id"])):
                    return JSONResponse({"detail": "Agent credential outside permitted scope"}, status_code=403)
    cidrs = snapshot.allowed_cidrs
    if cidrs:
        try:
            client_ip = ipaddress.ip_address(request.client.host if request.client else "")
            allowed = any(client_ip in ipaddress.ip_network(cidr, strict=False) for cidr in cidrs)
        except ValueError:
            allowed = False
        if not allowed:
            return JSONResponse({"detail": "Request IP not in tenant allowlist"}, status_code=403)
    plan = snapshot.plan
    request.state.zdr = snapshot.zdr
    request.state.plan = plan
    request.state.account_status = snapshot.account_status
    maximum = {"free": 60, "pro": 600, "scale": 3000}.get(plan, 60)
    if not rate_limit_exempt:
        try:
            with timed("rate_limit"):
                admitted = await store.rate_limit(principal.key_id, maximum, now)
        except InactiveKey:
            return JSONResponse({"detail": "Invalid API key"}, status_code=401)
        if not admitted:
            return JSONResponse({"detail": "Rate limit exceeded"}, status_code=429,
                                headers={"Retry-After": "60"})
    request.state.tenant_id = principal.tenant_id
    request.state.key_role = principal.role
    request.state.key_id = principal.key_id
    with timed("check_erasure_fence"):
        fenced = await check_erasure_fence(request)
    if fenced is not None:
        return fenced
    return None

