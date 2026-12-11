"""Serve hosted JM and DLJ on one port, preserving each app's own routes."""

import json
import logging
from contextlib import AsyncExitStack, asynccontextmanager
from time import perf_counter
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.routing import Match
from jm_hosted.main import app as jm_app
from jm_hosted.middleware.auth import authenticate
from jm_hosted.routers import (
    admin, auth, billing, compat, gate, health, jev, ledger, score,
    spaces, usage, verify, webhooks, register, entities,
)
from jm_service import app as dlj_app


@asynccontextmanager
async def lifespan(_: FastAPI):
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(jm_app.router.lifespan_context(jm_app))
        await stack.enter_async_context(dlj_app.router.lifespan_context(dlj_app))
        pg_handler = None
        if app.state.settings.jm_hosted_enabled and app.state.store is not None:
            from jm_hosted.logging_handler import PostgresLogHandler
            pg_handler = PostgresLogHandler(app.state.store)
            pg_handler.setLevel(logging.INFO)
            logging.getLogger("jm_hosted").addHandler(pg_handler)
            logging.getLogger("uvicorn.error").addHandler(pg_handler)
        try:
            yield
        finally:
            if pg_handler is not None:
                logging.getLogger("jm_hosted").removeHandler(pg_handler)
                logging.getLogger("uvicorn.error").removeHandler(pg_handler)
                await pg_handler.aclose()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
# Included JM endpoints see the combined app as request.app. Share the same
# state that JM's lifespan manages; mounted DLJ continues to use its own state.
app.state = jm_app.state


@app.exception_handler(RequestValidationError)
async def safe_jm_validation(_: Request, __: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": "Invalid request fields"})


@app.middleware("http")
async def jm_request_handling(request: Request, call_next: Any) -> Any:
    if not request.url.path.startswith("/jm/"):
        return await call_next(request)
    started = perf_counter()
    store = app.state.store
    if store is None and not app.state.in_memory:
        return health.configuration_response(request)
    if request.url.path == "/jm/register":
        limited = register.enforce_rate_limit(request)
        if limited is not None:
            return limited
    if store is not None:
        # authenticate() expects the path relative to the JM app. Use a copy
        # so the real scope still matches the /jm-prefixed routes.
        auth_scope = dict(request.scope, root_path="/jm",
                          state=request.scope.setdefault("state", {}))
        denial = await authenticate(Request(auth_scope, receive=request.receive), store)
    else:
        denial = None
    response = denial if denial is not None else await call_next(request)
    if getattr(request.state, "replay", False) and response.status_code == 201:
        response.status_code = 200
    fields = {
        "endpoint": getattr(request.scope.get("route"), "path", "unmatched"),
        "method": request.method,
        "status_code": response.status_code,
        "latency_ms": round((perf_counter() - started) * 1000, 2),
        "tier": getattr(request.state, "plan", "unknown"),
    }
    if request.url.path not in {"/jm/health", "/jm/v1/admin/log-drain"}:
        logging.getLogger("jm_hosted.telemetry").info(
            json.dumps({"event": "request_complete", **fields}), extra=fields,
        )
    return response


def _dlj_endpoint(request: Request) -> str:
    """Resolve the DLJ route template without logging user-supplied path values."""
    def find(routes: Any) -> str | None:
        for route in routes:
            nested = getattr(route, "original_router", None)
            if nested is not None:
                found = find(nested.routes)
                if found is not None:
                    return found
            elif route.matches(request.scope)[0] == Match.FULL:
                return str(getattr(route, "path", "unmatched"))
        return None

    return find(dlj_app.router.routes) or "unmatched"


@app.middleware("http")
async def dlj_access_logging(request: Request, call_next: Any) -> Any:
    if request.url.path.startswith("/jm/"):
        return await call_next(request)
    started = perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        if request.url.path != "/v1/health":
            fields = {"endpoint": _dlj_endpoint(request), "method": request.method,
                      "status_code": status_code,
                      "latency_ms": round((perf_counter() - started) * 1000, 2)}
            logging.getLogger("dlj.telemetry").info(
                json.dumps({"event": "request_complete", **fields}), extra=fields,
            )


app.include_router(health.router, prefix="/jm")
app.include_router(register.router, prefix="/jm")
app.include_router(spaces.router, prefix="/jm/v1")
app.include_router(entities.router, prefix="/jm/v1")
app.include_router(score.router, prefix="/jm/v1")
app.include_router(verify.router, prefix="/jm/v1")
app.include_router(gate.router, prefix="/jm/v1")
app.include_router(compat.router, prefix="/jm/v1")
app.include_router(admin.router, prefix="/jm/v1")
app.include_router(auth.router, prefix="/jm/v1")
app.include_router(billing.router, prefix="/jm/v1")
app.include_router(usage.router, prefix="/jm/v1")
app.include_router(jev.router, prefix="/jm/v1")
app.include_router(ledger.router, prefix="/jm/v1")
app.include_router(webhooks.router, prefix="/jm/v1")
# Keep this catch-all last. DLJ handles its own API and frontend routes.
app.mount("/", dlj_app)
