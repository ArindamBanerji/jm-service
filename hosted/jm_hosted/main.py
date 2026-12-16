"""Hosted application, startup validation, and request lifecycle."""
from typing import Any
from threading import RLock
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from time import perf_counter
import json
import logging
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from dakshineshwari_common.egress import no_egress
import os
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from jm_hosted.config import Settings
from jm_hosted.billing.metering import ScoreLimitExceeded
from jm_hosted.routers import health, spaces, score, verify, gate, compat, admin, auth, billing, usage, jev, ledger, webhooks, register, entities, entity_epochs, entity_dream, connectors, feedback, regime, temporal, dashboard, events, judgment, counterfactual
from jm_hosted.middleware.auth import authenticate
from jm_hosted.middleware.fence import check as check_erasure_fence
from jm_hosted.middleware.request_log import RequestLogBuffer, request_log_middleware
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.scoring.epochs import EpochRegistry

telemetry_log = logging.getLogger("jm_hosted.telemetry")
telemetry_log.setLevel(logging.INFO)
if not telemetry_log.hasHandlers():
    telemetry_log.addHandler(logging.StreamHandler())

def create_app(*, in_memory: bool = False, settings: Settings | None = None,
               store: PostgresStore | None = None) -> FastAPI:
    initial_settings = settings or Settings()
    if in_memory and (initial_settings.jm_env != "development" or initial_settings.database_url or store is not None):
        raise ValueError("In-memory fixtures require development mode without a database")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if not in_memory:
            loaded = settings or Settings()
            app.state.settings = loaded
            loaded.validate_startup()
            app.state.store = store or PostgresStore(loaded.database_url, settings=loaded)
            await feedback.replay_queued_feedback(app)
        app.state.hook_encryption_key = os.environ.get("HOOK_ENCRYPTION_KEY", "")
        try:
            yield
        finally:
            if app.state.store is not None:
                await app.state.store.close()
                app.state.store = None

    offline = no_egress()
    app = FastAPI(title="jm-service", version=initial_settings.jm_version, lifespan=lifespan,
                  docs_url=None if offline else "/docs", redoc_url=None if offline else "/redoc")
    app.state.settings = initial_settings
    app.state.in_memory = in_memory
    app.state.store = store
    app.state.spaces = {}
    app.state.scores = {}
    app.state.scorers = {}
    app.state.decisions = {}
    app.state.observations = {}
    app.state.webhooks = {}
    app.state.deliveries = {}
    app.state.finals = {}
    app.state.evidence = {}
    app.state.entities = {}
    app.state.entity_timeline = {}
    app.state.entity_links = {}
    app.state.entity_configs = {}
    app.state.entity_maps = {}
    app.state.entity_epochs = EpochRegistry()
    app.state.entity_hooks = {}
    app.state.connector_workers = {}
    app.state.event_mappings = {}
    app.state.events = {}
    app.state.event_idempotency = {}
    app.state.event_rate_windows = {}
    app.state.event_lock = RLock()
    app.state.graduation_ledgers = {}
    app.state.judgment_capital_configs = {}
    app.state.dream_schedulers = {}
    app.state.dream_patterns = {}
    app.state.dream_gate_status = {}
    from jm_hosted.feedback.engine import FeedbackEngine
    app.state.feedback_engine = FeedbackEngine()
    from jm_hosted.regime.detector import RegimeDetector
    from jm_hosted.regime.qualification import QualificationEngine
    app.state.regime_detector = RegimeDetector()
    app.state.qualification_engine = QualificationEngine()
    app.state.regime_closed = set()
    app.state.regime_notifications = []
    app.state.entity_write_windows = {}
    app.state.entity_feature_tenants = set()
    app.state.zdr_tenants = set()
    app.state.usage_counts = {}
    app.state.admin_act_enabled = {}
    app.state.write_lock = RLock()
    app.state.registration_attempts = {}
    app.state.registration_lock = RLock()
    app.state.request_log = RequestLogBuffer(maxlen=500)
    @app.exception_handler(ScoreLimitExceeded)
    async def score_limit(_: Request, exc: ScoreLimitExceeded) -> JSONResponse:  # type: ignore[type-arg]
        return JSONResponse(status_code=429, content=exc.body)
    @app.exception_handler(RequestValidationError)
    async def safe_validation(_: Request, exc: RequestValidationError) -> JSONResponse:  # type: ignore[type-arg]
        return JSONResponse(status_code=422, content={"detail": "Invalid request fields"})
    @app.middleware("http")
    async def database_auth(request: Request, call_next: Any) -> Any:  # type: ignore[type-arg]
        if app.state.store is None and not in_memory:
            return health.configuration_response(request)
        if request.url.path == "/register":
            limited = register.enforce_rate_limit(request)
            if limited is not None:
                return limited
        if app.state.store is not None:
            denial = await authenticate(request, app.state.store)
            if denial is not None:
                return denial
        elif in_memory:
            fixtures = {"demo-owner-a": "tenant-a", "demo-owner-b": "tenant-b"}
            request.state.tenant_id = fixtures.get(request.headers.get("x-api-key", ""))
            fenced = await check_erasure_fence(request)
            if fenced is not None:
                return fenced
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
        if request.url.path != "/v1/admin/log-drain":
            telemetry_log.info(json.dumps({"event": "request_complete", **fields}), extra=fields)
        return response
    @app.middleware("http")
    async def replay_status(request: Request, call_next: Any) -> Any:  # type: ignore[type-arg]
        response = await call_next(request)
        if getattr(request.state, "replay", False) and response.status_code == 201:
            response.status_code = 200
        return response
    @app.middleware("http")
    async def request_logging(request: Request, call_next: Any) -> Any:  # type: ignore[type-arg]
        return await request_log_middleware(request, call_next)
    from jm_hosted.conservation.integration import routes as v3_routes
    app.include_router(v3_routes(), prefix="/v1")
    app.include_router(health.router)
    app.include_router(register.router)
    app.include_router(spaces.router, prefix="/v1")
    app.include_router(entities.router, prefix="/v1")
    app.include_router(entity_epochs.router, prefix="/v1")
    app.include_router(entity_dream.router, prefix="/v1")
    app.include_router(connectors.router, prefix="/v1")
    app.include_router(events.router, prefix="/v1")
    app.include_router(judgment.router, prefix="/v1")
    app.include_router(counterfactual.router, prefix="/v1")
    app.include_router(feedback.router, prefix="/v1")
    app.include_router(regime.router, prefix="/v1")
    app.include_router(temporal.router, prefix="/v1")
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
    app.include_router(dashboard.router, prefix="/v1/dashboard")
    # The same static build targets the public JM prefix in both deployment topologies.
    app.include_router(dashboard.router, prefix="/jm/v1/dashboard", include_in_schema=False)
    dashboard_dist = os.path.join(os.path.dirname(__file__), "dashboard", "dist")
    if os.path.isdir(dashboard_dist):
        app.mount("/jm/dashboard", StaticFiles(directory=dashboard_dist, html=True), name="jm-dashboard")
    return app
app = create_app()
