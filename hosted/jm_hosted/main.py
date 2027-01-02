"""Hosted application, startup validation, and request lifecycle."""
from typing import Any
from threading import RLock
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from time import perf_counter
import json
import asyncio
import logging
import tempfile
from fastapi import FastAPI, Request
from fastapi.openapi.utils import get_openapi
from fastapi.staticfiles import StaticFiles
import os
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import DBAPIError, TimeoutError as PoolTimeout
from starlette.exceptions import HTTPException as StarletteHTTPException
from jm_hosted.middleware.errors import database_error, route_error, RateLimited, route_limit_response, score_limit_response, validation_response
from jm_hosted.config import Settings
from jm_hosted.billing.metering import ScoreLimitExceeded
from jm_hosted.routers import account, agents, data_export, integrations, tasks
from jm_hosted.retention import schedule
from jm_hosted.routers import brain, entity_importance, features, mcp, tenants as tenants_router
from jm_hosted.routers import expertise_demand, expertise_policy, expertise_scan, expertise_ingest
from jm_hosted.routers import expertise_review, extractors
from jm_hosted.routers import health, chains, diagnostics, modality, transfer, cohorts, uncertainty, drift, spaces, score, verify, gate, compat, admin, auth, billing, usage, jev, ledger, webhooks, register, entities, entity_epochs, entity_dream, connectors, feedback, regime, temporal, dashboard, events, judgment, counterfactual, pricing
from jm_hosted.openapi_auth import document_auth, SWAGGER_OPTIONS
from jm_hosted.auth import authenticate
from jm_hosted.middleware.auth import BindingCache
from jm_hosted.middleware.tenant_rate import TenantRateLimiter
from jm_hosted.routers import account_billing
from jm_hosted.middleware.request_log import RequestLogBuffer, request_log_middleware
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.entity_memory import EntityMemoryStore
from jm_hosted.embeddings import EmbeddingStore
from jm_hosted.routers import labels
from jm_hosted.routers import entity_memory as entity_memory_router
from jm_hosted.scoring.epochs import EpochRegistry

from jm_hosted.score_trace import LogBudget

telemetry_log = logging.getLogger("jm_hosted.telemetry")
telemetry_log.addFilter(LogBudget(100))
telemetry_log.setLevel(logging.INFO)
if not telemetry_log.hasHandlers():
    telemetry_log.addHandler(logging.StreamHandler())


OPENAPI_TAGS = [
    {"name": "Scoring", "description": "Space configuration and recommendation scoring."},
    {"name": "Verification", "description": "Outcome submission and durable verification."},
    {"name": "Gate", "description": "Conservation, regime, and qualification state."},
    {"name": "Conservation", "description": "Tenant policy, budget, and propagation controls."},
    {"name": "Feedback", "description": "Explicit and implicit expert feedback."},
    {"name": "Entities", "description": "Entity records, links, timelines, and importance."},
    {"name": "Transfer", "description": "Validated cross-space learning transfer."},
    {"name": "Counterfactual", "description": "Read-only policy trials and comparisons."},
    {"name": "Graduation", "description": "Judgment capital and graduation history."},
    {"name": "Connectors", "description": "Connector synchronization and Dream enrichment."},
    {"name": "Webhooks", "description": "Inbound events and outbound webhook management."},
    {"name": "MCP", "description": "Model Context Protocol compatibility endpoints."},
    {"name": "Dashboard", "description": "Management dashboard aggregation endpoints."},
    {"name": "Admin", "description": "Tenant administration, billing, and usage."},
    {"name": "Health", "description": "Service health and registration endpoints."},
]


def _openapi_tag(path: str) -> str:
    lowered = path.lower()
    choices = (
        ("dashboard", "Dashboard"), ("counterfactual", "Counterfactual"),
        ("transfer", "Transfer"), ("feedback", "Feedback"),
        ("connector", "Connectors"), ("dream", "Connectors"),
        ("webhook", "Webhooks"), ("/events", "Webhooks"),
        ("verify", "Verification"), ("score", "Scoring"),
        ("gate", "Gate"), ("regime", "Gate"), ("qualification", "Gate"),
        ("conservation", "Conservation"), ("propagation", "Conservation"),
        ("graduation", "Graduation"), ("judgment-capital", "Graduation"),
        ("jev", "Graduation"), ("entity", "Entities"), ("timeline", "Entities"),
        ("validity", "Entities"), ("mcp", "MCP"),
        ("health", "Health"), ("register", "Health"),
        ("admin", "Admin"), ("billing", "Admin"), ("usage", "Admin"),
        ("auth", "Admin"), ("tenant", "Admin"),
    )
    for marker, tag in choices:
        if marker in lowered:
            return tag
    return "Scoring"


def _openapi_summary(method: str, path: str) -> str:
    words = [part.replace("-", " ").replace("_", " ") for part in path.split("/")
             if part and not part.startswith("{") and part not in {"v1", "jm"}]
    resource = words[-1].strip().title() if words else "API operation"
    verbs = {"get": "Get", "post": "Create or run", "put": "Update", "patch": "Update",
             "delete": "Delete"}
    return f"{verbs.get(method.lower(), method.title())} {resource}"


def _example_for_schema(schema: dict[str, Any], schemas: dict[str, Any], seen: set[str] | None = None) -> Any:
    seen = seen or set()
    reference = schema.get("$ref")
    if reference:
        name = reference.rsplit("/", 1)[-1]
        if name in seen:
            return {}
        seen.add(name)
        return _example_for_schema(schemas.get(name, {}), schemas, seen)
    if "example" in schema:
        return schema["example"]
    if "examples" in schema and schema["examples"]:
        return schema["examples"][0]
    if "enum" in schema and schema["enum"]:
        return schema["enum"][0]
    if "anyOf" in schema or "oneOf" in schema:
        branches = schema.get("anyOf", schema.get("oneOf", []))
        return _example_for_schema(branches[0], schemas, seen) if branches else None
    schema_type = schema.get("type")
    if schema_type == "object" or "properties" in schema:
        return {name: _example_for_schema(value, schemas, set(seen))
                for name, value in schema.get("properties", {}).items()}
    if schema_type == "array":
        return [_example_for_schema(schema.get("items", {}), schemas, set(seen))]
    if schema_type == "boolean":
        return True
    if schema_type == "integer":
        return 1
    if schema_type == "number":
        return 0.5
    if schema_type == "string":
        return "example"
    return None


def _annotate_openapi(document: dict[str, Any]) -> dict[str, Any]:
    schemas = document.setdefault("components", {}).setdefault("schemas", {})
    for schema in schemas.values():
        if isinstance(schema, dict):
            for property_schema in schema.get("properties", {}).values():
                if isinstance(property_schema, dict) and "example" not in property_schema:
                    property_schema["example"] = _example_for_schema(property_schema, schemas)
    for path, methods in document.get("paths", {}).items():
        for method, operation in methods.items():
            if method.lower() not in {"get", "post", "put", "patch", "delete", "head", "options"}:
                continue
            operation.setdefault("summary", _openapi_summary(method, path))
            operation.setdefault(
                "description",
                f"{operation['summary']} for the authenticated tenant. "
                "The response reflects the current durable JM state and is safe to retry when an idempotency key is accepted.",
            )
            operation["tags"] = [_openapi_tag(path)]
            for parameter in operation.get("parameters", []):
                parameter_schema = parameter.get("schema", {})
                parameter.setdefault("description", f"{parameter.get('name', 'Parameter')} for this operation.")
                parameter_schema.setdefault("example", _example_for_schema(parameter_schema, schemas))
            request_body = operation.get("requestBody", {})
            for media in request_body.get("content", {}).values():
                if isinstance(media, dict) and "example" not in media:
                    media["example"] = _example_for_schema(media.get("schema", {}), schemas)
            for response in operation.get("responses", {}).values():
                response.setdefault("description", "Successful response or documented API error.")
                for media in response.get("content", {}).values():
                    if isinstance(media, dict) and "example" not in media:
                        media["example"] = _example_for_schema(media.get("schema", {}), schemas)
    return document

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
            app.state.entity_memory.store = app.state.store
            app.state.store.sessions.configure(info={"brain_engine_enabled": loaded.brain_engine_enabled})
            from jm_hosted.drift import restore_from_store
            try:
                await restore_from_store(app.state.store, app.state.drift_detectors)
            except Exception:
                logging.getLogger("jm_hosted.drift").warning("Unable to restore drift windows", exc_info=True)
            await feedback.replay_queued_feedback(app)
        from asyncio import create_task, CancelledError
        from contextlib import suppress
        from jm_hosted.storage.expertise_retention import maintain
        from jm_hosted.brain_engine import BrainEngine
        from jm_hosted.storage.brain_queue import BrainQueue
        engine = None
        if app.state.settings.brain_engine_enabled and app.state.store is not None:
            engine = BrainEngine(app, BrainQueue(app.state.store))
            await engine.start()
        app.state.brain_engine = engine
        retention = create_task(maintain(app.state))
        decision_retention = (create_task(schedule(app.state.store)) if app.state.store is not None
                              and os.getenv("RETENTION_ENFORCEMENT_ENABLED") == "true" else None)
        app.state.hook_encryption_key = os.environ.get("HOOK_ENCRYPTION_KEY", "")
        try:
            yield
        finally:
            if decision_retention is not None:
                decision_retention.cancel()
                with suppress(CancelledError):
                    await decision_retention
            if engine is not None:
                await engine.stop()
            app.state.brain_engine = None
            retention.cancel()
            with suppress(CancelledError):
                await retention
            if app.state.store is not None:
                await app.state.store.close()
                app.state.store = None

    app = FastAPI(
        title="Judgment Memory API",
        description=(
            "Judgment Memory learns from verified outcomes, propagates judgment across linked entities, "
            "and gates automation by evidence. This tenant-scoped API supports scoring, verification, "
            "feedback, temporal queries, connectors, and conservation controls."
        ),
        version="3.3.1",
        contact={"name": "Judgment Memory API", "url": "https://dlj.dakshineshwari.net/jm"},
        license_info={"name": "Proprietary"},
        openapi_tags=OPENAPI_TAGS,
        lifespan=lifespan,
        docs_url="/jm/docs",
        swagger_ui_parameters=SWAGGER_OPTIONS,
        redoc_url="/jm/redoc",
        openapi_url="/jm/openapi.json",
    )
    app.state.settings = initial_settings
    app.state.credential_bindings = BindingCache()
    app.state.tenant_limiter = TenantRateLimiter()
    app.state.in_memory = in_memory
    app.state.store = store
    app.state.spaces = {}
    app.state.eval_agents = {}
    app.state.tasks = {}
    app.state.task_lock = asyncio.Lock()
    app.state.eval_agent_lock = asyncio.Lock()
    app.state.entity_memory = EntityMemoryStore(app.state.spaces)
    app.state.expertise_policies = {}
    app.state.expertise_records = {}
    app.state.counterfactual_rate_windows = {}
    app.state.scores = {}
    app.state.scorers = {}
    app.state.decisions = {}
    app.state.gold_decisions = {}
    app.state.embedding_store = EmbeddingStore(os.getenv("JM_EMBEDDING_CACHE_DIR",
        os.path.join(tempfile.gettempdir(), "jm_embeddings")))
    app.state.brain_records = {}
    app.state.observations = {}
    app.state.drift_detectors = {}
    app.state.webhooks = {}
    app.state.deliveries = {}
    app.state.finals = {}
    app.state.evidence = {}
    app.state.decision_chains = {}
    app.state.chain_events = {}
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
    app.state.transfer_log = []
    app.state.scorer_resets = {}
    app.state.first_gate_openings = {}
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
    app.state.monthly_scores = {}
    app.state.monthly_scans = {}
    app.state.admin_act_enabled = {}
    app.state.write_lock = RLock()
    app.state.registration_attempts = {}
    app.state.registration_lock = RLock()
    app.state.request_log = RequestLogBuffer(maxlen=500)
    app.exception_handler(StarletteHTTPException)(route_error)
    app.exception_handler(DBAPIError)(database_error)
    app.exception_handler(PoolTimeout)(database_error)
    app.exception_handler(RateLimited)(route_limit_response)
    app.exception_handler(ScoreLimitExceeded)(score_limit_response)
    app.exception_handler(RequestValidationError)(validation_response)
    @app.middleware("http")
    async def database_auth(request: Request, call_next: Any) -> Any:  # type: ignore[type-arg]
        if request.method in {"GET", "HEAD"} and request.url.path in {"/jm/docs", "/jm/openapi.json"}:
            return await call_next(request)
        denial = await authenticate(request)
        response = denial if denial is not None else await call_next(request)
        response.headers.update(getattr(request.state, "rate_headers", {}))
        return response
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
    app.include_router(agents.router, prefix="/v1")
    app.include_router(tasks.router, prefix="/v1")
    app.include_router(diagnostics.router, prefix="/v1")
    app.include_router(modality.router, prefix="/v1")
    app.include_router(chains.router, prefix="/v1")
    app.include_router(transfer.router, prefix="/v1")
    app.include_router(cohorts.router, prefix="/v1")
    app.include_router(uncertainty.router, prefix="/v1")
    app.include_router(drift.router, prefix="/v1")
    app.include_router(expertise_policy.router, prefix="/v1")
    app.include_router(expertise_demand.router, prefix="/v1")
    app.include_router(expertise_scan.router, prefix="/v1")
    app.include_router(expertise_ingest.router, prefix="/v1")
    app.include_router(expertise_review.router, prefix="/v1")
    app.include_router(extractors.router, prefix="/v1")
    app.include_router(brain.router, prefix="/v1")
    app.include_router(entities.router, prefix="/v1")
    app.include_router(entity_memory_router.router, prefix="/v1")
    app.include_router(labels.router, prefix="/v1")
    app.include_router(entity_importance.router, prefix="/v1")
    app.include_router(features.router, prefix="/v1")
    app.include_router(mcp.router, prefix="/v1/mcp")
    app.include_router(tenants_router.router, prefix="/v1")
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
    app.include_router(account_billing.router, prefix="/v1")
    app.include_router(usage.router, prefix="/v1")
    app.include_router(account.router, prefix="/v1")
    app.include_router(data_export.router, prefix="/v1")
    app.include_router(jev.router, prefix="/v1")
    app.include_router(ledger.router, prefix="/v1")
    from jm_hosted.routers import runs
    app.include_router(runs.router, prefix="/v1")
    app.include_router(integrations.router)
    app.include_router(webhooks.router, prefix="/v1")
    app.include_router(dashboard.router, prefix="/v1/dashboard")
    # The same static build targets the public JM prefix in both deployment topologies.
    app.include_router(dashboard.router, prefix="/jm/v1/dashboard", include_in_schema=False)
    app.include_router(pricing.router)
    dashboard_dist = os.path.join(os.path.dirname(__file__), "dashboard", "dist")
    if os.path.isdir(dashboard_dist):
        app.mount("/jm/dashboard", StaticFiles(directory=dashboard_dist, html=True), name="jm-dashboard")
    docs_dist = os.path.join(os.path.dirname(__file__), "..", "..", "jm-frontend", "dist", "docs")
    if os.path.isdir(docs_dist):
        app.mount("/docs", StaticFiles(directory=docs_dist, html=True), name="jm-developer-docs")

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        document = get_openapi(
            title="Judgment Memory API",
            version="3.3.1",
            description=app.description or "Judgment Memory API",
            routes=app.routes,
            tags=OPENAPI_TAGS,
            contact={"name": "Judgment Memory API", "url": "https://dlj.dakshineshwari.net/jm"},
            license_info={"name": "Proprietary"},
        )
        app.openapi_schema = document_auth(_annotate_openapi(document))
        return app.openapi_schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
    app.add_api_route("/openapi.json", app.openapi, include_in_schema=False, methods=["GET"])
    return app
app = create_app()
