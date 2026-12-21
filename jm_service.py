"""
jm_service.py — Judgment Memory API (MVP)

FastAPI service wrapping the JM engine.
Multi-tenancy via API key → tenant state in SQLite.

Endpoints:
  POST /v1/register              — create a tenant, get API key
  POST /v1/domains               — create a decision domain
  GET  /v1/domains               — list domains for this tenant
  POST /v1/domains/{id}/score    — score an input
  POST /v1/domains/{id}/learn    — learn from verified outcome
  GET  /v1/domains/{id}/diagnostics — noise fingerprint, conservation
  GET  /v1/domains/{id}/state    — export centroid state
  GET  /v1/health                — service health
"""

from __future__ import annotations

import json
import logging
import re
from math import isfinite
import asyncio
import hashlib
import os
import sqlite3
import time
import uuid
import sentry_sdk
from collections.abc import Awaitable, Callable
from dakshineshwari_common.egress import no_egress
from pathlib import Path
from contextlib import asynccontextmanager, closing, contextmanager

from fastapi import FastAPI, HTTPException, Header, Depends, Query, Request
from starlette.types import Scope
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from media_intake import MediaIntake
from safety.preprocessor import validate_factor_names
from cryptography.fernet import Fernet
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect, text
from db.connection import engine as labeling_engine
from db import journal_checkpoint, tenant_erasure, withdrawal
from db.tenant_erasure import replay_tenant_erasures, tenant_journal_required
from db.withdrawal import journal_path, reconcile as reconcile_withdrawals
from pydantic import BaseModel, Field, field_validator
from dashboard_router import router as dashboard_router
from dashboard_router import project_dashboard_router
from analytics_router import router as analytics_router
from auth import router as admin_router, signup_router
from account import router as account_router
from label_studio import router as label_studio_router
from label_health.api import router as label_health_router
from labeling_router import router as labeling_router
from labeling_router import autonomy_router
from labeling_router import project_labels_router
from labeling_router import project_meta_router
from legal_pages import router as legal_router
from billing import paddle_prices, paddle_transaction_url, router as billing_router
from projects_router import router as projects_router
from scheduler import scheduler_loop
from webhook_router import router as webhook_router
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from rate_limit import RateLimitHeaders, admit_routed_request, charge_request, limiter, warn_if_process_local


# ─── Database (SQLite — swap for Postgres in R2) ─────────────────

DB_PATH = os.environ.get("JM_DB_PATH", "jm_tenants.db")


def _tenant_digest(api_key: str) -> str:
    return "sha256:" + hashlib.sha256(api_key.encode()).hexdigest()


def init_db():
    """Create tables if they don't exist."""
    with get_db(write=True) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tenants (
                api_key TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                created_at REAL NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS domains (
                domain_id TEXT PRIMARY KEY,
                tenant_key TEXT NOT NULL,
                config_json TEXT NOT NULL,
                state_json TEXT NOT NULL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                FOREIGN KEY (tenant_key) REFERENCES tenants(api_key)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS decision_log (
                decision_id TEXT PRIMARY KEY,
                domain_id TEXT NOT NULL,
                tenant_key TEXT NOT NULL,
                factors_json TEXT NOT NULL,
                category TEXT NOT NULL,
                recommended_action TEXT NOT NULL,
                confidence REAL NOT NULL,
                actual_action TEXT,
                confirmed INTEGER,
                scored_at REAL NOT NULL,
                learned_at REAL,
                FOREIGN KEY (domain_id) REFERENCES domains(domain_id)
            )
        """)
        # Older releases used the bearer credential as the ownership identifier.
        # Serialize startup migrations so concurrent workers see one complete state.
        if conn.execute("SELECT 1 FROM tenants WHERE api_key GLOB 'jm_*' LIMIT 1").fetchone():
            conn.create_function("tenant_digest", 1, _tenant_digest, deterministic=True)
            conn.execute("PRAGMA defer_foreign_keys=ON")
            conn.execute("UPDATE tenants SET api_key=tenant_digest(api_key) WHERE api_key GLOB 'jm_*'")
            conn.execute("UPDATE domains SET tenant_key=tenant_digest(tenant_key) WHERE tenant_key GLOB 'jm_*'")
            conn.execute("UPDATE decision_log SET tenant_key=tenant_digest(tenant_key) WHERE tenant_key GLOB 'jm_*'")


@contextmanager
def get_db(*, write: bool = False):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        if write:
            # Legacy SQLite has one writer across tenants and domains. Score and
            # learn hold it across snapshot read, calculation and replacement.
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    finally:
        conn.close()


# ─── Pydantic models ────────────────────────────────────────────

class RegisterRequest(BaseModel):
    name: str = Field("default", min_length=1, max_length=200, description="Tenant display name")


class CreateDomainRequest(BaseModel):
    name: str = Field(
        ...,
        description="Human-readable domain name (e.g. 'Procurement Decisions')",
        min_length=1,
        max_length=200,
        json_schema_extra={"example": "Procurement Decisions"},
    )
    factors: list[str] = Field(
        ...,
        description="Factor names that define the decision space (1-50). Values will be normalized to [0, 1].",
        min_length=1,
        max_length=50,
        json_schema_extra={"example": ["spend_amount", "supplier_risk", "urgency"]},
    )
    categories: list[str] = Field(
        ...,
        description="Decision categories (1-20). Each category gets its own set of centroids.",
        min_length=1,
        max_length=20,
        json_schema_extra={"example": ["invoice", "purchase_order", "contract"]},
    )
    actions: list[str] = Field(
        ...,
        description="Possible actions/outcomes (2-10). The engine learns which action fits which factor pattern.",
        min_length=2,
        max_length=10,
        json_schema_extra={"example": ["approve", "escalate", "reject", "hold"]},
    )
    factor_ranges: dict[str, list[float]] = Field(
        default_factory=dict,
        description="Optional per-factor [min, max] ranges for normalization. Defaults to [0, 1].",
    )

    @field_validator("factors")
    @classmethod
    def safe_factor_names(cls, names: list[str]) -> list[str]:
        validate_factor_names(names)
        return names

    @field_validator("factor_ranges")
    @classmethod
    def valid_factor_ranges(cls, ranges: dict[str, list[float]]) -> dict[str, list[float]]:
        validate_factor_names(ranges)
        for name, bounds in ranges.items():
            if len(bounds) != 2 or not all(isfinite(value) for value in bounds) or bounds[0] > bounds[1]:
                raise ValueError("Factor ranges must contain two ordered finite numbers")
        return ranges

    @field_validator("factors", "categories", "actions")
    @classmethod
    def no_duplicates(cls, v: list[str]) -> list[str]:
        if len(v) != len(set(v)):
            raise ValueError("Duplicate entries not allowed")
        return v

    @field_validator("factors", "categories", "actions")
    @classmethod
    def no_empty_strings(cls, v: list[str]) -> list[str]:
        for item in v:
            if not item.strip():
                raise ValueError("Empty strings not allowed")
        return v

    @field_validator("categories", "actions")
    @classmethod
    def no_centroid_separator(cls, values: list[str]) -> list[str]:
        if any("|" in value for value in values):
            raise ValueError("Category/action names must not contain '|'")
        return values


class ScoreRequest(BaseModel):
    factors: dict[str, float] = Field(
        ...,
        description="Factor name → value mapping. Values outside [0, 1] will be clamped. Unknown factor names are rejected.",
        json_schema_extra={"example": {"spend_amount": 0.8, "supplier_risk": 0.3, "urgency": 0.6}},
    )
    category: str = Field(
        ...,
        description="Which decision category this input belongs to. Must match a category defined for the domain.",
        json_schema_extra={"example": "invoice"},
    )


class LearnRequest(BaseModel):
    decision_id: str = Field(
        ...,
        description="The decision_id returned from a prior /score call.",
        json_schema_extra={"example": "abc123def456"},
    )
    actual_action: str = Field(
        ...,
        description="What actually happened or was correct. Must be one of the domain's defined actions.",
        json_schema_extra={"example": "approve"},
    )
    confirmed: bool = Field(
        True,
        description="True = the recommendation was correct (η=0.05). False = human overrode it (η=0.01).",
    )


class ScoreResponse(BaseModel):
    decision_id: str = Field(..., description="Unique ID for this decision. Use it in /learn to provide the outcome.")
    recommended_action: str = Field(..., description="The action with highest centroid proximity score.")
    confidence: float = Field(..., description="Softmax probability of the recommended action (0-1).")
    all_scores: dict[str, float] = Field(..., description="All actions with their softmax scores.")
    gate_status: str = Field(..., description="Conservation gate: 'clear', 'warmup', or 'PAUSED: <reason>'.")
    category: str = Field(..., description="The category this decision was scored under.")


class LearnResponse(BaseModel):
    decision_id: str = Field(..., description="The decision that was learned from.")
    centroid_moved: bool = Field(..., description="Whether the centroid was updated.")
    old_distance: float = Field(..., description="L2 distance from input to centroid before update.")
    new_distance: float = Field(..., description="L2 distance from input to centroid after update.")
    learning_rate_used: float = Field(..., description="η used: 0.05 (confirm) or 0.01 (override).")
    gate_status: str = Field(..., description="Conservation gate status after this learn step.")


class DomainSummary(BaseModel):
    domain_id: str = Field(..., description="Unique domain identifier.")
    name: str = Field(..., description="Human-readable domain name.")
    created_at: float = Field(..., description="Unix timestamp of creation.")
    updated_at: float = Field(..., description="Unix timestamp of last update.")


class DomainListResponse(BaseModel):
    domains: list[DomainSummary] = Field(..., description="All domains belonging to this tenant.")


class ErrorResponse(BaseModel):
    detail: str = Field(..., description="Human-readable error message.")


# ─── App ─────────────────────────────────────────────────────────


def validate_production_config() -> None:
    environments = ("RAILWAY_ENVIRONMENT_NAME", "RAILWAY_ENVIRONMENT", "ENVIRONMENT")
    if not any(os.getenv(name, "").strip().lower() == "production" for name in environments):
        return
    required = ["DATABASE_URL", "ADMIN_API_KEY"]
    if not no_egress():
        required.extend(("RESEND_API_KEY", "PADDLE_API_KEY", "PADDLE_PRICE_MAP",
                         "PADDLE_WEBHOOK_SECRET", "WEBHOOK_ENCRYPTION_KEY"))
    missing = [name for name in required if not os.getenv(name, "").strip()]
    if missing:
        raise RuntimeError("Missing production configuration: " + ", ".join(missing))
    if labeling_engine.dialect.name != "postgresql":
        raise RuntimeError("Production requires PostgreSQL")
    if no_egress():
        return
    try:
        paddle_transaction_url()
        if set(("starter", "professional", "business", "scale")) - paddle_prices().keys():
            raise ValueError("Missing checkout tiers in PADDLE_PRICE_MAP")
    except ValueError as exc:
        raise RuntimeError(str(exc)) from None
    try:
        Fernet(os.environ["WEBHOOK_ENCRYPTION_KEY"].encode())
    except (TypeError, ValueError):
        raise RuntimeError("Invalid WEBHOOK_ENCRYPTION_KEY") from None


async def _admit_journals(withdrawal_path: Path) -> None:
    """Provision once, then require the independent checkpoints on every boot."""
    if not os.getenv("DLJ_JOURNAL_CHECKPOINT_DIR"):
        return
    async with labeling_engine.begin() as connection:
        if labeling_engine.dialect.name == "postgresql":
            await connection.execute(text("SELECT pg_advisory_xact_lock(563321040917)"))
        exists = await connection.run_sync(
            lambda sync: inspect(sync).has_table("dlj_journal_admission"))
        if not exists:
            await connection.execute(text(
                "CREATE TABLE dlj_journal_admission (id INTEGER PRIMARY KEY)"))
        admitted = await connection.scalar(text(
            "SELECT id FROM dlj_journal_admission WHERE id = 1"))
        journals: list[tuple[Path, journal_checkpoint.Journal]] = [
            (withdrawal_path, "withdrawals")]
        if tenant_journal_required():
            journals.insert(0, (tenant_erasure._journal_path(), "tenant_erasures"))
        for path, kind in journals:
            if not journal_checkpoint.marker(path).exists() and admitted is None:
                digest = None
                if path.exists():
                    with path.open("rb") as source:
                        digest = hashlib.file_digest(source, "sha256").hexdigest()
                if kind == "tenant_erasures":
                    tenant_erasure.initialize_journal(trusted_sha256=digest)
                else:
                    withdrawal.initialize(path, trusted_sha256=digest)
            with closing(journal_checkpoint.open_verified(path, kind)):
                pass
        if admitted is None:
            await connection.execute(text("INSERT INTO dlj_journal_admission (id) VALUES (1)"))


@asynccontextmanager
async def lifespan(application: FastAPI):
    validate_production_config()
    warn_if_process_local()
    init_db()
    application.state.withdrawal_journal = journal_path(DB_PATH)
    await _admit_journals(application.state.withdrawal_journal)
    if tenant_journal_required():
        await replay_tenant_erasures(labeling_engine)
    await reconcile_withdrawals(labeling_engine, application.state.withdrawal_journal)
    application.state.engine_hash_verified = (
        hashlib.sha256(Path(__file__).with_name("jm_core.py").read_bytes()).hexdigest()
        == "1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09"
    )
    task = asyncio.create_task(scheduler_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


_sentry_dsn = os.environ.get("SENTRY_DSN")
if _sentry_dsn and not no_egress():
    sentry_sdk.init(dsn=_sentry_dsn, traces_sample_rate=0.1, max_request_body_size="never",
                    data_collection={"http_bodies": [], "stack_frame_variables": False,
                                     "http_headers": {"request": {"mode": "off"}},
                                     "url_query_params": {"mode": "off"}, "cookies": {"mode": "off"},
                                     "user_info": False, "database_query_data": False},
                    environment=os.environ.get("ENVIRONMENT", "development"))


app = FastAPI(
    title="Judgment Memory API",
    dependencies=[Depends(admit_routed_request)],
    description=(
        "Decision intelligence that compounds. "
        "Score decisions → learn from outcomes → watch accuracy improve automatically.\n\n"
        "**Core loop**: POST /score with factors → get recommended action → "
        "POST /learn with actual outcome → centroids update → next score is smarter.\n\n"
        "**Conservation gate**: Three-layer safety mechanism prevents drift. "
        "Monitors aggregate accuracy, per-factor delta, and rate-of-change."
    ),
    version="0.2.0",
    lifespan=lifespan,
    responses={401: {"model": ErrorResponse, "description": "Invalid API key"}},
)
app.state.limiter = limiter


if no_egress():
    @app.middleware("http")
    async def restrict_browser_egress(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; object-src 'none'; frame-src 'none'; "
            "base-uri 'self'; form-action 'self'")
        response.headers["X-DNS-Prefetch-Control"] = "off"
        return response


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Report the failing field without returning request bodies or validation context."""
    details = [{key: error[key] for key in ("loc", "type", "msg")} for error in exc.errors()]
    return JSONResponse({"detail": details}, status_code=422, headers={"Cache-Control": "no-store"})


app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]
app.include_router(label_health_router)
app.include_router(labeling_router)
app.include_router(project_labels_router)
app.include_router(project_meta_router)
app.include_router(autonomy_router)
app.include_router(dashboard_router)
app.include_router(project_dashboard_router)
app.include_router(analytics_router)
app.include_router(label_studio_router)
app.include_router(admin_router)
app.include_router(signup_router)
app.include_router(account_router)
app.include_router(billing_router)
app.include_router(projects_router)
app.include_router(webhook_router)
app.include_router(legal_router)

app.add_middleware(MediaIntake)  # type: ignore[arg-type, call-arg]
app.add_middleware(RateLimitHeaders)  # type: ignore[arg-type, call-arg]
app.add_middleware(  # type: ignore[call-arg]
    CORSMiddleware,  # type: ignore[arg-type]
    allow_origins=[origin.strip() for origin in os.getenv(
        "DLJ_CORS_ORIGINS", "https://dlj.dakshineshwari.net,https://rgi.dakshineshwari.net,"
        "http://localhost:5173,http://localhost:8100").split(",") if origin.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count", "X-Next-Offset", "X-DLJ-Content-Type", "X-DLJ-Label-Schema",
                    "X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset", "Retry-After"],
)


# ─── Auth ────────────────────────────────────────────────────────

def get_tenant(x_api_key: str = Header(..., description="Your API key from /register")) -> str:
    with get_db() as db:
        digest = _tenant_digest(x_api_key)
        row = db.execute("SELECT 1 FROM tenants WHERE api_key = ?", (digest,)).fetchone()
        if not row:
            raise HTTPException(401, "Invalid API key")
    return digest


def legacy_tenant(request: Request, x_api_key: str = Header(...)) -> str:
    try:
        tenant = get_tenant(x_api_key)
    except HTTPException:
        if limiter.enabled:
            charge_request(request, None, None)
        raise
    if limiter.enabled:
        charge_request(request, tenant, "trial")
    return tenant


# ─── Engine loader ───────────────────────────────────────────────

def load_engine(db: sqlite3.Connection, domain_id: str, tenant_key: str):
    from jm_core import JudgmentMemoryEngine
    row = db.execute(
        "SELECT state_json FROM domains WHERE domain_id = ? AND tenant_key = ?",
        (domain_id, tenant_key),
    ).fetchone()
    if not row:
        raise HTTPException(404, f"Domain {domain_id} not found")
    state = json.loads(row["state_json"])
    return JudgmentMemoryEngine.from_state(state)


def save_engine(db: sqlite3.Connection, domain_id: str, tenant: str, engine):
    state_json = json.dumps(engine.export_state())
    db.execute(
        "UPDATE domains SET state_json = ?, updated_at = ? WHERE domain_id = ? AND tenant_key = ?",
        (state_json, time.time(), domain_id, tenant),
    )


# ─── Validation helpers ─────────────────────────────────────────

def validate_score_input(req: ScoreRequest, engine) -> dict[str, float]:
    """Validate and sanitize score inputs. Returns clamped factor dict."""
    config = engine.config

    # Check category
    if req.category not in config.categories:
        raise HTTPException(
            422,
            f"Unknown category '{req.category}'. Valid: {config.categories}"
        )

    # Check for unknown factors
    unknown = set(req.factors.keys()) - set(config.factors)
    if unknown:
        raise HTTPException(
            422,
            f"Unknown factors: {sorted(unknown)}. Valid: {config.factors}"
        )

    if any(not isfinite(value) for value in req.factors.values()):
        logging.getLogger(__name__).warning("Rejected non-finite legacy score factor")
        raise HTTPException(422, "Factors must be finite")

    # Clamp finite values to [0, 1]
    clamped = {}
    for k, v in req.factors.items():
        clamped[k] = max(0.0, min(1.0, float(v)))

    return clamped


def validate_learn_input(db: sqlite3.Connection, req: LearnRequest, engine, domain_id: str, tenant: str):
    """Validate learn inputs. Returns decision row from DB."""
    config = engine.config

    # Check action is valid
    if req.actual_action not in config.actions:
        raise HTTPException(
            422,
            f"Unknown action '{req.actual_action}'. Valid: {config.actions}"
        )

    # Fetch decision from DB
    dec_row = db.execute(
        "SELECT factors_json, category, recommended_action, learned_at "
        "FROM decision_log WHERE decision_id=? AND domain_id=? AND tenant_key=?",
        (req.decision_id, domain_id, tenant),
    ).fetchone()

    if not dec_row:
        raise HTTPException(404, f"Decision {req.decision_id} not found")

    # Reject duplicate learn
    if dec_row["learned_at"] is not None:
        raise HTTPException(
            409,
            f"Decision {req.decision_id} already has a learn result (learned_at={dec_row['learned_at']})"
        )

    return dec_row


# ─── Endpoints ───────────────────────────────────────────────────

def _check_legacy_store() -> None:
    uri = Path(DB_PATH).resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=1)
    try:
        connection.execute("SELECT api_key FROM tenants LIMIT 0")
    finally:
        connection.close()


@app.get("/v1/health", tags=["System"])
async def health():
    """Check both stores and the frozen engine before reporting readiness."""
    checks = {"labeling_db": "connected", "legacy_db": "connected",
              "engine_hash": "verified" if getattr(app.state, "engine_hash_verified", False) else "mismatch"}
    try:
        async with asyncio.timeout(1.5):
            async with labeling_engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
    except Exception as exc:
        checks["labeling_db"] = f"error: {type(exc).__name__}"
    try:
        await asyncio.to_thread(_check_legacy_store)
    except Exception as exc:
        checks["legacy_db"] = f"error: {type(exc).__name__}"
    status = ("unhealthy" if checks["labeling_db"] != "connected" or checks["engine_hash"] != "verified"
              else "degraded" if checks["legacy_db"] != "connected" else "healthy")
    payload = {"status": status, "version": "0.2.0", "checks": checks}
    return JSONResponse(payload, status_code=503 if status == "unhealthy" else 200)


@app.post("/v1/register", tags=["Tenants"])
@limiter.limit("10/minute")
def register_tenant(request: Request, req: RegisterRequest | None = None):
    """Register a new tenant. Returns an API key for all subsequent requests."""
    req = req or RegisterRequest(name="default")
    api_key = f"jm_{uuid.uuid4().hex[:24]}"
    with get_db() as db:
        db.execute(
            "INSERT INTO tenants (api_key, name, created_at) VALUES (?, ?, ?)",
            (_tenant_digest(api_key), req.name, time.time()),
        )
    return {"api_key": api_key, "name": req.name}


@app.post(
    "/v1/domains",
    status_code=201,
    tags=["Domains"],
    responses={422: {"model": ErrorResponse, "description": "Validation error"}},
)
def create_domain(req: CreateDomainRequest, tenant: str = Depends(legacy_tenant)):
    """Create a new decision domain. Initializes centroids at the center of factor space."""
    from jm_core import JudgmentMemoryEngine, DomainConfig

    domain_id = f"dom_{uuid.uuid4().hex[:16]}"

    config = DomainConfig(
        domain_id=domain_id,
        name=req.name,
        factors=req.factors,
        categories=req.categories,
        actions=req.actions,
        factor_ranges={k: (v[0], v[1]) for k, v in req.factor_ranges.items()},
    )

    engine = JudgmentMemoryEngine(config)
    state_json = json.dumps(engine.export_state())

    with get_db() as db:
        db.execute(
            "INSERT INTO domains (domain_id, tenant_key, config_json, state_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (domain_id, tenant, json.dumps(config.to_dict()), state_json, time.time(), time.time()),
        )

    n_centroids = config.n_categories * config.n_actions
    return {
        "domain_id": domain_id,
        "name": req.name,
        "centroids_initialized": n_centroids,
        "state_size_bytes": len(state_json),
        "factors": req.factors,
        "categories": req.categories,
        "actions": req.actions,
    }


@app.get("/v1/domains", response_model=DomainListResponse, tags=["Domains"])
def list_domains(request: Request, tenant: str = Depends(legacy_tenant),
                 limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    """List a stable page of domains for this tenant."""
    with get_db() as db:
        rows = db.execute(
            "SELECT domain_id, config_json, created_at, updated_at FROM domains WHERE tenant_key = ? "
            "ORDER BY created_at, domain_id LIMIT ? OFFSET ?",
            (tenant, limit, offset),
        ).fetchall()

    return DomainListResponse(
        domains=[
            DomainSummary(
                domain_id=r["domain_id"],
                name=json.loads(r["config_json"])["name"],
                created_at=r["created_at"],
                updated_at=r["updated_at"],
            )
            for r in rows
        ]
    )


@app.post(
    "/v1/domains/{domain_id}/score",
    response_model=ScoreResponse,
    tags=["Decisions"],
    responses={
        404: {"model": ErrorResponse, "description": "Domain not found"},
        422: {"model": ErrorResponse, "description": "Invalid factors or category"},
    },
)
@limiter.limit("30/minute")
def score_decision(request: Request, domain_id: str, req: ScoreRequest,
                   tenant: str = Depends(legacy_tenant)):
    """Score an input against the centroid geometry.

    Returns the recommended action and confidence. The decision_id in the
    response must be passed to /learn when the actual outcome is known.
    Factor values are clamped to [0, 1]. Unknown factors or categories are rejected.
    """
    with get_db(write=True) as db:
        engine = load_engine(db, domain_id, tenant)

        # Validate and clamp
        clamped_factors = validate_score_input(req, engine)

        result = engine.score(clamped_factors, req.category)

        # Log the decision
        db.execute(
            """INSERT INTO decision_log
               (decision_id, domain_id, tenant_key, factors_json, category,
                recommended_action, confidence, scored_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (result.decision_id, domain_id, tenant, json.dumps(clamped_factors),
             req.category, result.recommended_action, result.confidence, time.time()),
        )

        save_engine(db, domain_id, tenant, engine)

    return ScoreResponse(
        decision_id=result.decision_id,
        recommended_action=result.recommended_action,
        confidence=result.confidence,
        all_scores=result.all_scores,
        gate_status=result.gate_status,
        category=req.category,
    )


@app.post(
    "/v1/domains/{domain_id}/learn",
    response_model=LearnResponse,
    tags=["Decisions"],
    responses={
        404: {"model": ErrorResponse, "description": "Domain or decision not found"},
        409: {"model": ErrorResponse, "description": "Decision already learned"},
        422: {"model": ErrorResponse, "description": "Invalid action"},
    },
)
def learn_outcome(domain_id: str, req: LearnRequest, tenant: str = Depends(legacy_tenant)):
    """Learn from a verified outcome — updates the centroid.

    Call this after a human has verified the actual outcome of a decision.
    Each decision can only be learned from once (duplicate learns are rejected).
    The actual_action must be one of the domain's defined actions.
    """
    with get_db(write=True) as db:
        engine = load_engine(db, domain_id, tenant)

        # Validate (checks action, fetches row, rejects duplicates)
        dec_row = validate_learn_input(db, req, engine, domain_id, tenant)

        # Re-inject the decision into the engine's in-memory log
        factors = json.loads(dec_row["factors_json"])
        category = dec_row["category"]
        factor_vec = [factors.get(f, 0.5) for f in engine.config.factors]
        engine.decision_log[req.decision_id] = {
            "factors": factors,
            "factor_vec": factor_vec,
            "category": category,
            "recommended_action": dec_row["recommended_action"],
        }

        result = engine.learn(req.decision_id, req.actual_action, req.confirmed)

        # Update decision log
        db.execute(
            "UPDATE decision_log SET actual_action=?, confirmed=?, learned_at=? WHERE decision_id=? AND domain_id=? AND tenant_key=?",
            (req.actual_action, int(req.confirmed), time.time(), req.decision_id, domain_id, tenant),
        )

        save_engine(db, domain_id, tenant, engine)

    return LearnResponse(
        decision_id=req.decision_id,
        centroid_moved=result.centroid_moved,
        old_distance=result.old_distance,
        new_distance=result.new_distance,
        learning_rate_used=result.learning_rate_used,
        gate_status=result.gate_status,
    )


@app.get(
    "/v1/domains/{domain_id}/diagnostics",
    tags=["Diagnostics"],
    responses={404: {"model": ErrorResponse}},
)
def get_diagnostics(request: Request, domain_id: str,
                    tenant: str = Depends(legacy_tenant)):
    """Get noise fingerprint, conservation gate status, accuracy metrics, and state size.

    The noise fingerprint shows per-factor Welford variance (σ), which reveals
    which factors carry signal vs. noise. The conservation gate shows whether
    the system is operating within its safety envelope.
    """
    with get_db() as db:
        engine = load_engine(db, domain_id, tenant)
    diag = engine.diagnostics()
    diag["state_size_bytes"] = engine.state_size_bytes()
    return diag


@app.get(
    "/v1/domains/{domain_id}/state",
    tags=["Diagnostics"],
    responses={404: {"model": ErrorResponse}},
)
def export_state(request: Request, domain_id: str,
                 tenant: str = Depends(legacy_tenant)):
    """Export full engine state as JSON for backup or migration.

    The state includes all centroids, variance trackers, conservation gate state,
    and config. Can be imported into another engine instance.
    """
    with get_db() as db:
        engine = load_engine(db, domain_id, tenant)
    return engine.export_state()


# Keep the client outside the SPA mount so the download always has the Python
# media type and attachment disposition.
client_path = Path(__file__).resolve().parent / "backend" / "static" / "dlj_client.py"


@app.get("/dlj_client.py", tags=["Client"], response_class=FileResponse,
         responses={200: {"content": {"text/x-python": {}}}})
async def download_python_client() -> FileResponse:
    """Download the dependency-light, single-file DLJ Python client."""
    if not client_path.is_file():
        raise HTTPException(status_code=404, detail="Python client is unavailable")
    return FileResponse(
        client_path,
        media_type="text/x-python",
        filename="dlj_client.py",
        headers={"Cache-Control": "public, max-age=300"},
    )


# Serve the built review UI after every API route. HashRouter keeps deep links
# on the client so StaticFiles can serve a single index.html at the root.
class FrontendFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        asset = Path(path)
        if path in (".", "", "index.html") or asset.name == "index.html":
            response.headers["Cache-Control"] = "no-cache"
        elif asset.parts[:1] == ("assets",) and re.search(r"-[A-Za-z0-9_-]{8,}\.[^.]+$", asset.name):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


frontend_dist = Path(__file__).resolve().parent / "frontend" / "dist"
if frontend_dist.is_dir():
    app.mount("/", FrontendFiles(directory=frontend_dist, html=True), name="frontend")


# ─── Run ─────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8100)
