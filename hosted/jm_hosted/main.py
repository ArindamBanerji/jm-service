"""JM hosted fixture application. Durable stores and auth arrive in JM-3."""
from typing import Any, cast
from threading import RLock
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from time import perf_counter
import json
import logging
from fastapi import FastAPI, Request
from cryptography.fernet import Fernet
from dakshineshwari_common.egress import no_egress
import os
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from jm_hosted.config import Settings
from jm_hosted.billing.metering import ScoreLimitExceeded
from jm_hosted.routers import health, spaces, score, verify, gate, compat, admin, auth, billing, usage, jev, ledger, webhooks
from jm_hosted.middleware.auth import authenticate
from jm_hosted.storage.postgres import PostgresStore

telemetry_log = logging.getLogger("jm_hosted.telemetry")
telemetry_log.setLevel(logging.INFO)
if not telemetry_log.hasHandlers():
    telemetry_log.addHandler(logging.StreamHandler())

def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if app.state.store is not None:
                await app.state.store.close()

    offline = no_egress()
    app = FastAPI(title="jm-service", version="0.1.0", lifespan=lifespan,
                  docs_url=None if offline else "/docs", redoc_url=None if offline else "/redoc")
    app.state.settings = Settings()
    if app.state.settings.jm_env != "development" and not app.state.settings.database_url:
        raise RuntimeError("DATABASE_URL is required outside development")
    app.state.store = PostgresStore(app.state.settings.database_url) if app.state.settings.database_url else None
    app.state.spaces = {}
    app.state.scores = {}
    app.state.scorers = {}
    app.state.decisions = {}
    app.state.observations = {}
    app.state.webhooks = {}
    app.state.deliveries = {}
    app.state.hook_encryption_key = os.environ.get("HOOK_ENCRYPTION_KEY", Fernet.generate_key().decode())
    app.state.finals = {}
    app.state.evidence = {}
    app.state.usage_counts = {}
    app.state.admin_act_enabled = {}
    app.state.write_lock = RLock()
    @app.exception_handler(ScoreLimitExceeded)
    async def score_limit(_: Request, exc: ScoreLimitExceeded) -> JSONResponse:  # type: ignore[type-arg]
        return JSONResponse(status_code=429, content=exc.body)
    @app.exception_handler(RequestValidationError)
    async def safe_validation(_: Request, exc: RequestValidationError) -> JSONResponse:  # type: ignore[type-arg]
        return JSONResponse(status_code=422, content={"detail": "Invalid request fields"})
    @app.middleware("http")
    async def database_auth(request: Request, call_next: Any) -> Any:  # type: ignore[type-arg]
        if app.state.store is not None:
            denial = await authenticate(request, app.state.store)
            if denial is not None:
                return denial
        return await call_next(request)
    @app.middleware("http")
    async def request_telemetry(request: Request, call_next: Any) -> Any:  # type: ignore[type-arg]
        started = perf_counter()
        response = await call_next(request)
        fields = {
            "endpoint": getattr(request.scope.get("route"), "path", "unmatched"),
            "method": request.method,
            "status_code": response.status_code,
            "latency_ms": round((perf_counter() - started) * 1000, 2),
            "tier": getattr(request.state, "plan", "unknown"),
        }
        telemetry_log.info(json.dumps({"event": "request_complete", **fields}), extra=fields)
        return response
    @app.middleware("http")
    async def replay_status(request: Request, call_next: Any) -> Any:  # type: ignore[type-arg]
        response = await call_next(request)
        if getattr(request.state, "replay", False) and response.status_code == 201:
            response.status_code = 200
        return response
    app.include_router(health.router)
    app.include_router(spaces.router, prefix="/v1")
    app.include_router(score.router, prefix="/v1")
    app.include_router(verify.router, prefix="/v1")
    app.include_router(gate.router, prefix="/v1")
    app.include_router(compat.router, prefix="/v1")
    app.include_router(admin.router, prefix="/v1")
    app.include_router(auth.router, prefix="/v1")
    app.include_router(billing.router, prefix="/v1")
    app.include_router(usage.router, prefix="/v1")
    app.include_router(jev.router, prefix="/v1")
    app.include_router(ledger.router, prefix="/v1")
    app.include_router(webhooks.router, prefix="/v1")
    return app
app = create_app()
