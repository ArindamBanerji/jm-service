"""Database authentication, tenant admission and live credential scope checks."""
# mypy: disable-error-code=type-arg
from __future__ import annotations

from collections import OrderedDict
from threading import Lock
from time import monotonic
import json
import logging
import hmac
import hashlib
import ipaddress
import re
from sqlalchemy import select
from datetime import datetime, timezone
from jm_hosted._typing import Request
from jm_hosted.auth import _token, is_exempt, router_path
from fastapi.responses import JSONResponse, Response
from dakshineshwari_common.auth import Principal as AuthenticatedKey, hash_key as hash_key, resolve_principal
from sqlalchemy.exc import DBAPIError, TimeoutError as PoolTimeout
from jm_hosted.middleware.errors import database_error, limited
from jm_hosted.middleware.tenant_rate import admit_tenant

from jm_hosted.storage.postgres import PostgresStore, RotationExpired
from jm_hosted.billing.metering import usage_snapshot
from jm_hosted.middleware.fence import check as check_erasure_fence
from jm_hosted.score_trace import LogBudget, timed


logger = logging.getLogger(__name__)
logger.addFilter(LogBudget(20))


class BindingCache:
    """Per-application LRU of immutable agent-to-space bindings."""

    def __init__(self, maximum: int = 1024, ttl: float = 60.0):
        self.maximum = maximum
        self.ttl = ttl
        self.entries: OrderedDict[tuple[str, str], tuple[float, str, str]] = OrderedDict()
        self.lock = Lock()

    def get(self, key: tuple[str, str], agent: str) -> str | None:
        with self.lock:
            entry = self.entries.get(key)
            if entry is None:
                return None
            expires, cached_agent, space = entry
            if expires <= monotonic() or agent != cached_agent:
                del self.entries[key]
                return None
            self.entries.move_to_end(key)
            return space

    def put(self, key: tuple[str, str], agent: str, space: str) -> None:
        with self.lock:
            self.entries[key] = (monotonic() + self.ttl, agent, space)
            self.entries.move_to_end(key)
            if len(self.entries) > self.maximum:
                self.entries.popitem(last=False)


async def authenticate_fixture(request: Request) -> Response | None:
    fixtures = {"demo-owner-a": "tenant-a", "demo-owner-b": "tenant-b"}
    token = _token(request)
    request.state.tenant_id = fixtures.get(token)
    request.state.plan = getattr(request.app.state, "fixture_plans", {}).get(request.state.tenant_id, "free")
    request.state.rate_limit_exempt = bool(request.state.tenant_id and is_exempt(
        token, request.app.state.settings.jm_rate_limit_exempt_keys))
    return await check_erasure_fence(request)


async def authenticate(request: Request, store: PostgresStore, *, route_prefix: str = "") -> Response | None:
    try:
        return await _authenticate(request, store, route_prefix)
    except RotationExpired:
        return JSONResponse({"stage": "auth", "error": "key_rotated",
                             "detail": "Key rotated. Use your new key."}, status_code=401)
    except (DBAPIError, PoolTimeout) as exc:
        return await database_error(request, exc)
    except ConnectionError:
        return JSONResponse({"stage": "database", "error": "database_unavailable",
                             "detail": "Database connection unavailable"}, status_code=503)


async def _authenticate(request: Request, store: PostgresStore, route_prefix: str) -> Response | None:
    route_path = router_path(request, route_prefix)
    if request.method in {"GET", "HEAD"} and request.scope["path"] in {
            "/jm/pricing/api", "/jm/pricing/catalog", "/pricing/catalog"}:
        return None
    if request.method in {"GET", "HEAD"} and re.fullmatch(
            r"/jm/dashboard(?:/?|/index\.html|/assets/[A-Za-z0-9_-]+\.(?:css|js))", request.scope["path"]):
        return None
    public_limits = {"/v1/auth/register": 10, "/v1/auth/recover": 5,
                     "/v1/auth/recover/confirm": 5}
    maximum = public_limits.get(route_path)
    registration = route_path == "/register" and isinstance(store, PostgresStore)
    token = _token(request)
    configured = is_exempt(token, request.app.state.settings.jm_rate_limit_exempt_keys)
    principal: AuthenticatedKey | None = None
    if configured and (registration or maximum is not None):
        principal = await resolve_principal("Bearer " + token, request.app.state.settings.key_pepper, store)
    if principal is None and (registration or maximum is not None):
        pepper = request.app.state.settings.key_pepper
        address = request.client.host if request.client is not None else "unknown"
        ip_hash = hmac.new(pepper.encode(), address.encode(), hashlib.sha256).hexdigest()
        if registration:
            with timed("registration_retry_after"):
                retry = await store.registration_retry_after(ip_hash, datetime.now(timezone.utc))  # TIMING-SAFE: server-owned UTC timestamp
            if retry:
                return limited("Registration rate limit exceeded", "registration_limit", retry, "registration")
            return None
        assert maximum is not None
        with timed("public_rate_limit"):
            allowed = await store.public_rate_limit(route_path, ip_hash, maximum, datetime.now(timezone.utc))  # TIMING-SAFE: server-owned UTC timestamp
        if not allowed:
            return limited("Rate limit exceeded", "rate_limited", 60, "auth")
        return None
    if principal is None and route_path in {"/health", "/v1/health", "/register", "/v1/tenants", "/v1/billing/events", "/v1/admin/set-tier", "/v1/admin/log-drain", "/v1/admin/logs"}:
        return None
    if not token:
        return JSONResponse({"stage": "auth", "error": "invalid_api_key", "detail": "Invalid API key"}, status_code=401)
    if principal is None:
        with timed("resolve_principal"):
            principal = await resolve_principal("Bearer " + token, request.app.state.settings.key_pepper, store)
    if principal is None:
        return JSONResponse({"stage": "auth", "error": "invalid_api_key", "detail": "Invalid API key"}, status_code=401)
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    async with store.sessions() as session:
        with timed("usage_snapshot"):
            key_id = principal.key_id if principal.role in {"scorer", "verifier"} else None
            limiter = request.app.state.tenant_limiter
            month = now.date().replace(day=1)
            cached = limiter.inherited_plan(principal.tenant_id, month)
            snapshot = await usage_snapshot(session, principal.tenant_id, now, credential_key_id=key_id,
                                            inherited_plan=cached)
            if cached is None:
                limiter.remember_plan(principal.tenant_id, month, snapshot.base_plan)
        request.state.tenant_id = principal.tenant_id
        request.state.plan = snapshot.plan
        request.state.rate_limit_exempt = configured
        rate_denial = admit_tenant(request)
        if rate_denial is not None:
            return rate_denial
        agent = snapshot.credential_agent
        if agent is not None:
            denial = JSONResponse({"stage": "auth", "error": "insufficient_scope",
                                   "detail": "Agent credential outside permitted scope"}, status_code=403)
            path = re.fullmatch(r"/v1/spaces/([^/]+)/(score|verify|predict|warn|brain|agents/([^/]+)/(?:gate|importance))", route_path)
            if (agent == "inactive" or not request.app.state.settings.jm_v3_agents or path is None
                    or (path[3] is not None and path[3] != agent)):
                return denial
            key = (principal.tenant_id, principal.key_id)
            cache: BindingCache = request.app.state.credential_bindings
            space_id = cache.get(key, agent)
            if space_id is None:
                from jm_hosted.conservation.partitions import credentials
                with timed("credential_lookup"):
                    space_id = await session.scalar(select(credentials.c.space_id).filter_by(
                        tenant_id=principal.tenant_id, key_id=principal.key_id, agent_id=agent, active=True))
                if space_id is None:
                    return denial
                cache.put(key, agent, space_id)
            if path[1] != space_id:
                return denial
    cidrs = snapshot.allowed_cidrs
    if cidrs:
        try:
            client_ip = ipaddress.ip_address(request.client.host if request.client else "")
            allowed = any(client_ip in ipaddress.ip_network(cidr, strict=False) for cidr in cidrs)
        except ValueError:
            allowed = False
        if not allowed:
            fields = {"event": "client_ip_denied", "tenant_id": principal.tenant_id,
                      "client_ip": request.client.host if request.client else None,
                      "allowed_cidrs": list(cidrs)}
            logger.warning("%s", json.dumps(fields), extra=fields)
            return JSONResponse({"stage": "auth", "error": "ip_not_allowed", "detail": "Request IP not in tenant allowlist"}, status_code=403)
    request.state.zdr = snapshot.zdr
    request.state.account_status = snapshot.account_status
    request.state.authenticated_key = principal
    request.state.key_role = principal.role
    request.state.key_id = principal.key_id
    with timed("check_erasure_fence"):
        fenced = await check_erasure_fence(request)
    if fenced is not None:
        return fenced
    return None

