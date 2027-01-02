"""Serve hosted JM and DLJ on one port, preserving each app's own routes."""

import json
import logging
import os
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from time import perf_counter
from typing import Any

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import DBAPIError, TimeoutError as PoolTimeout
from starlette.exceptions import HTTPException as StarletteHTTPException
from jm_hosted.middleware.errors import database_error, route_error, RateLimited, route_limit_response, score_limit_response, validation_response
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.datastructures import Headers
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send
from jm_hosted.billing.metering import ScoreLimitExceeded
from jm_hosted.routers import account_billing
from jm_hosted.main import app as jm_app
from jm_hosted.openapi_auth import document_auth, SWAGGER_OPTIONS
from jm_hosted.routers import account, agents, data_export, integrations, runs, tasks
from jm_hosted.routers import brain, entity_importance, features, mcp, pricing, tenants
from jm_hosted.routers import expertise_demand, expertise_policy, expertise_scan, expertise_ingest
from jm_hosted.routers import expertise_review, extractors
from jm_hosted.auth import authenticate
from jm_hosted.score_trace import trace
from jm_hosted.middleware.request_log import request_log_middleware
from jm_hosted.routers import (
    admin, auth, billing, compat, gate, health, jev, ledger, score,
    chains, diagnostics, modality, transfer, cohorts, uncertainty, drift, spaces, usage, verify, webhooks, register, entities, entity_epochs, entity_dream,
    connectors, feedback, regime, temporal, dashboard, events, judgment, counterfactual,
)
from jm_hosted.routers import entity_memory as entity_memory_router
from jm_hosted.routers import labels
from jm_service import app as dlj_app


@asynccontextmanager
async def combined_lifespan(_: FastAPI):
    async with AsyncExitStack() as stack:
        # Shared state and lifespan also own the single BrainEngine for /jm/v1 scans.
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


class JMCORS(CORSMiddleware):
    """Apply the JM browser origin allowlist only to JM routes."""

    def preflight_response(self, request_headers: Headers) -> Response:
        response = super().preflight_response(request_headers)
        if response.status_code < 400:
            return response
        headers = {k: v for k, v in response.headers.items() if k not in {"content-length", "content-type"}}
        return JSONResponse({"stage": "cors", "error": "preflight_denied",
                             "detail": bytes(response.body).decode("ascii")},
                            status_code=response.status_code, headers=headers)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/jm/"):
            await super().__call__(scope, receive, send)
        else:
            await self.app(scope, receive, send)


class CombinedApp(FastAPI):
    openapi_schema: dict[str, Any] | None

    def openapi(self) -> dict[str, Any]:
        if self.openapi_schema is None:
            self.openapi_schema = document_auth(super().openapi())
        return self.openapi_schema

    def build_middleware_stack(self) -> ASGIApp:
        return JMCORS(super().build_middleware_stack(), allow_origins=self.state.settings.cors_origins,
                      allow_methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"],
                      allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-API-Key", "Prefer"],
                      expose_headers=["Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset"])


app = CombinedApp(title=jm_app.title, version=jm_app.version, lifespan=combined_lifespan,
                  docs_url="/jm/docs", redoc_url=None, openapi_url="/jm/openapi.json",
                  swagger_ui_oauth2_redirect_url=None, swagger_ui_parameters=SWAGGER_OPTIONS)
# Included JM endpoints share the state managed by the hosted lifespan.
app.state = jm_app.state


@app.exception_handler(StarletteHTTPException)
async def combined_http_error(request: Request, exc: StarletteHTTPException) -> Response:
    if request.url.path.startswith("/jm/"):
        return await route_error(request, exc)
    return await http_exception_handler(request, exc)


app.exception_handler(DBAPIError)(database_error)
app.exception_handler(PoolTimeout)(database_error)
app.exception_handler(RateLimited)(route_limit_response)
app.exception_handler(ScoreLimitExceeded)(score_limit_response)
app.exception_handler(RequestValidationError)(validation_response)


@app.middleware("http")
async def jm_request_handling(request: Request, call_next: Any) -> Any:
    if not request.url.path.startswith("/jm/"):
        return await call_next(request)
    path = request.url.path
    if request.method in {"GET", "HEAD"} and (
        path in {"/jm/docs", "/jm/openapi.json", "/jm/brain"} or
        (path.startswith("/jm/brain/") and not path.startswith("/jm/brain/api/"))
    ):
        return await call_next(request)
    started = perf_counter()
    denial = await authenticate(request, route_prefix="/jm")
    if denial is None:
        trace("HANDLING before=call_next")
        response = await call_next(request)
        trace(f"HANDLING after=call_next status={response.status_code}")
    else:
        response = denial
    response.headers.update(getattr(request.state, "rate_headers", {}))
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


@app.middleware("http")
async def dlj_access_logging(request: Request, call_next: Any) -> Any:
    if request.url.path.startswith("/jm/"):
        return await call_next(request)
    request.scope.setdefault("state", {})  # Shared with the mounted DLJ app.
    started = perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        if request.url.path != "/v1/health":
            fields = {"endpoint": getattr(request.state, "route_template", "unmatched"), "method": request.method,
                      "status_code": status_code,
                      "latency_ms": round((perf_counter() - started) * 1000, 2)}
            logging.getLogger("dlj.telemetry").info(
                json.dumps({"event": "request_complete", **fields}), extra=fields,
            )


@app.middleware("http")
async def jm_request_logging(request: Request, call_next: Any) -> Any:
    if not request.url.path.startswith("/jm/"):
        return await call_next(request)
    trace(f"JM_LOG entry {request.method}")
    try:
        return await request_log_middleware(request, call_next)
    finally:
        trace(f"JM_LOG exit {request.method}")


from jm_hosted.conservation.integration import routes as v3_routes
app.include_router(v3_routes(), prefix="/jm/v1")
app.include_router(health.router, prefix="/jm")
app.include_router(register.router, prefix="/jm")
app.include_router(spaces.router, prefix="/jm/v1")
app.include_router(agents.router, prefix="/jm/v1")
app.include_router(tasks.router, prefix="/jm/v1")
app.include_router(diagnostics.router, prefix="/jm/v1")
app.include_router(modality.router, prefix="/jm/v1")
app.include_router(chains.router, prefix="/jm/v1")
app.include_router(transfer.router, prefix="/jm/v1")
app.include_router(cohorts.router, prefix="/jm/v1")
app.include_router(uncertainty.router, prefix="/jm/v1")
app.include_router(drift.router, prefix="/jm/v1")
app.include_router(expertise_policy.router, prefix="/jm/v1")
app.include_router(expertise_demand.router, prefix="/jm/v1")
app.include_router(expertise_scan.router, prefix="/jm/v1")
app.include_router(expertise_ingest.router, prefix="/jm/v1")
app.include_router(expertise_review.router, prefix="/jm/v1")
app.include_router(extractors.router, prefix="/jm/v1")
app.include_router(brain.router, prefix="/jm/v1")
app.include_router(entities.router, prefix="/jm/v1")
app.include_router(entity_memory_router.router, prefix="/jm/v1")
app.include_router(labels.router, prefix="/jm/v1")
app.include_router(entity_importance.router, prefix="/jm/v1")
app.include_router(features.router, prefix="/jm/v1")
app.include_router(mcp.router, prefix="/jm/v1/mcp")
app.include_router(pricing.router)
app.include_router(tenants.router, prefix="/jm/v1")
app.include_router(entity_epochs.router, prefix="/jm/v1")
app.include_router(entity_dream.router, prefix="/jm/v1")
app.include_router(connectors.router, prefix="/jm/v1")
app.include_router(events.router, prefix="/jm/v1")
app.include_router(judgment.router, prefix="/jm/v1")
app.include_router(counterfactual.router, prefix="/jm/v1")
app.include_router(feedback.router, prefix="/jm/v1")
app.include_router(regime.router, prefix="/jm/v1")
app.include_router(temporal.router, prefix="/jm/v1")
app.include_router(score.router, prefix="/jm/v1")
app.include_router(verify.router, prefix="/jm/v1")
app.include_router(gate.router, prefix="/jm/v1")
app.include_router(compat.router, prefix="/jm/v1")
app.include_router(admin.router, prefix="/jm/v1")
app.include_router(auth.router, prefix="/jm/v1")
app.include_router(billing.router, prefix="/jm/v1")
app.include_router(account_billing.router, prefix="/jm/v1")
app.include_router(usage.router, prefix="/jm/v1")
app.include_router(account.router, prefix="/jm/v1")
app.include_router(data_export.router, prefix="/jm/v1")
app.include_router(jev.router, prefix="/jm/v1")
app.include_router(ledger.router, prefix="/jm/v1")
app.include_router(runs.router, prefix="/jm/v1")
app.include_router(integrations.router, prefix="/jm")
app.include_router(webhooks.router, prefix="/jm/v1")
app.include_router(dashboard.router, prefix="/jm/v1/dashboard")
dashboard_dist = os.path.join(os.path.dirname(__file__), "hosted", "jm_hosted", "dashboard", "dist")
if os.path.isdir(dashboard_dist):
    app.mount("/jm/dashboard", StaticFiles(directory=dashboard_dist, html=True), name="jm-dashboard")

app.add_api_route("/docs/quickstart", register.welcome_quickstart, include_in_schema=False)

docs_dist = Path(__file__).resolve().parent / "jm-frontend" / "dist" / "docs"
if docs_dist.is_dir():
    app.mount("/docs", StaticFiles(directory=docs_dist, html=True), name="jm-developer-docs")

brain_dist = Path(__file__).resolve().parent / "jm-frontend" / "dist"
if (brain_dist / "assets").is_dir():
    app.mount("/jm/brain/assets", StaticFiles(directory=brain_dist / "assets"), name="jm-brain-assets")


@app.api_route("/jm/brain", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/jm/brain/{client_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def brain_shell(client_path: str = "") -> Response:
    index = brain_dist / "index.html"
    if not index.is_file() or client_path.startswith("assets/"):
        raise StarletteHTTPException(404)
    return FileResponse(index, headers={"Cache-Control": "no-cache", "Referrer-Policy": "no-referrer"})


# Keep this catch-all last. DLJ handles its own API and frontend routes.
app.mount("/", dlj_app)
