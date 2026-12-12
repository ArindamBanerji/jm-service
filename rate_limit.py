"""Shared rate limiter for API routes."""

import hashlib
import logging
from math import ceil
from time import time
from typing import Annotated, NamedTuple
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from limits import parse
from limits.storage import MemoryStorage
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from db.connection import get_db
from db.models import ApiKey
from media_intake import is_media_route


TIER_RPM = {"trial": 60, "starter": 60, "professional": 300,
            "business": 600, "scale": 1200, "enterprise": 600}

limiter = Limiter(key_func=get_remote_address)
access_logger = logging.getLogger("uvicorn.error")


def warn_if_process_local() -> None:
    if limiter.enabled and isinstance(limiter.limiter.storage, MemoryStorage):
        access_logger.warning("Rate counters are process-local. Each worker has its own budget and restarts reset active windows.")


class RateActor(NamedTuple):
    id: UUID
    tenant_id: str
    tier: str


async def request_actor(request: Request, session: AsyncSession, digest: str) -> RateActor | None:
    if getattr(request.state, "rate_key_digest", None) != digest:
        # The later locked billing read must see the current state after acquiring its lock.
        row = (await session.execute(select(ApiKey.id, ApiKey.tenant_id, ApiKey.tier).where(
            ApiKey.key_hash == digest, ApiKey.is_active.is_(True)))).one_or_none()
        actor = RateActor(*row) if row is not None else None
        request.state.rate_key_digest = digest
        request.state.rate_actor = actor
        request.state.rate_tier = actor.tier if actor else None
    return request.state.rate_actor


def charge_request(request: Request, tenant: str | None, tier: str | None) -> None:
    template = getattr(request.scope.get("route"), "path", "<unmatched>")
    budget = parse(f"{TIER_RPM.get(tier or 'trial', 60)}/minute")
    identity = (("dlj-tenant", tenant) if tenant is not None else
                ("dlj-ip", request.client.host if request.client else "unknown", template))
    request.state.view_rate_limit = (budget, identity)
    if not limiter.limiter.hit(budget, *identity):
        raise HTTPException(429, "Rate limit exceeded")


async def admit_routed_request(request: Request, session: Annotated[AsyncSession, Depends(get_db)]) -> None:
    route = request.scope["route"]
    request.state.route_template = route.path
    if not getattr(request.state, "rate_by_tenant", False):
        return
    if is_media_route(request.url.path, request.method):
        return  # Media routes charge the authenticated tenant after bounded intake.
    raw = request.headers.get("X-Api-Key")
    if raw and route.path.startswith("/v1/domains") and route.endpoint.__module__ in {"jm_service", "__main__"}:
        return  # The legacy dependency authenticates its SQLite tenant.
    actor = await request_actor(request, session, hashlib.sha256(raw.encode()).hexdigest()) if raw else None
    charge_request(request, actor.tenant_id if actor else None, getattr(request.state, "rate_tier", None))


class RateLimitHeaders:
    """Apply public intake budgets and report the window that governed the response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.public = {
            **{path: parse("1200/minute") for path in (
                "/", "/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json",
                "/terms", "/privacy", "/refund", "/attribution", "/dlj_client.py",
            )},
            "/v1/health": parse("120/minute"),
            **{"/v1/label-health/" + path: parse("30/minute") for path in ("analyze", "report", "report/pdf")},
            "/v1/billing/webhook": parse("600/minute"),
        }

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"].rstrip("/") or "/"
        limit = self.public.get(path)
        client = scope.get("client")
        identity: tuple[str, ...] = (client[0] if client else "unknown", path)
        scope.setdefault("state", {})["rate_by_tenant"] = limiter.enabled and limit is None and path.startswith("/v1/")

        fallback_rejection = False

        async def send_headers(message: Message) -> None:
            nonlocal fallback_rejection
            if fallback_rejection:
                return
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                # Shared caches do not treat a custom API-key header as Authorization.
                if path.startswith("/v1/") and path != "/v1/health":
                    headers.setdefault("Cache-Control", "private, no-store")
                state = scope.setdefault("state", {})
                route = (getattr(scope.get("route"), "path", None) or state.get("route_template")
                         or (path if path in self.public else "<unmatched>"))
                state["route_template"] = route
                # Routing or JSON parsing can fail before FastAPI runs dependencies.
                # Keep these responses inside a bounded IP/template window too.
                if (state["rate_by_tenant"] and "view_rate_limit" not in state
                        and not is_media_route(path, scope["method"])):
                    budget = parse("60/minute")
                    fallback_keys = ("dlj-ip", client[0] if client else "unknown", route)
                    state["view_rate_limit"] = (budget, fallback_keys)
                    if not limiter.limiter.hit(budget, *fallback_keys):
                        denial = JSONResponse({"detail": "Rate limit exceeded"}, 429)
                        await denial(scope, receive, send_headers)
                        fallback_rejection = True
                        return
                if path not in {"/v1/health", "/jm/health"}:
                    access_logger.info("http_response route=%s status=%d", route, message["status"])
                window = scope.get("state", {}).get("view_rate_limit") or ((limit, identity) if limit else None)
                if limiter.enabled and window is not None:
                    item, keys = window
                    reset, remaining = limiter.limiter.get_window_stats(item, *keys)
                    headers["X-RateLimit-Limit"] = str(item.amount)
                    headers["X-RateLimit-Remaining"] = str(remaining)
                    headers["X-RateLimit-Reset"] = str(ceil(reset))
                    if message["status"] == 429:
                        headers.setdefault("Retry-After", str(max(1, ceil(reset - time()))))
            await send(message)

        if limiter.enabled and limit and not limiter.limiter.hit(limit, *identity):
            await JSONResponse({"detail": "Rate limit exceeded"}, 429)(scope, receive, send_headers)
            return
        await self.app(scope, receive, send_headers)
