"""Readiness includes the expected durable schema revision."""
import logging
from fastapi import APIRouter
from jm_hosted._typing import Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from jm_hosted.db.migrate import HEAD
from jm_hosted.models import Health, MisconfiguredHealth
router = APIRouter()


def configuration_response(request: Request) -> JSONResponse:
    settings = request.app.state.settings
    if settings.configuration_errors:
        return JSONResponse(status_code=503, content=MisconfiguredHealth(
            missing=sorted(settings.configuration_errors)).model_dump() | {"stage": "configuration"})
    return JSONResponse(status_code=503, content={"status": "unavailable", "version": settings.jm_version, "stage": "configuration"})


@router.get("/v1/health", response_model=Health, responses={503: {"model": Health | MisconfiguredHealth}})
@router.get("/health", response_model=Health, responses={503: {"model": Health | MisconfiguredHealth}})
async def health(request: Request) -> Health | JSONResponse:
    if not request.app.state.in_memory and request.app.state.settings.configuration_errors:
        return configuration_response(request)
    store = request.app.state.store
    if store is not None:
        try:
            async with store.sessions() as session:
                table = getattr(store, "version_table", "alembic_version")
                if table == "jm.jm_alembic_version":
                    query = text("SELECT version_num FROM jm.jm_alembic_version")
                elif table == "alembic_version":
                    query = text("SELECT version_num FROM alembic_version")
                else:
                    raise ValueError("Unknown revision table")
                revision = (await session.execute(query)).scalar_one()
            if revision != HEAD:
                raise ValueError("Database revision mismatch")
        except (SQLAlchemyError, OSError, ValueError) as exc:
            error = "schema_revision_mismatch" if isinstance(exc, ValueError) else "database_unavailable"
            return JSONResponse(status_code=503, content={"status": "unavailable", "stage": "database",
                                "version": request.app.state.settings.jm_version, "error": error})
    return Health(status="ok", version=request.app.state.settings.jm_version)


@router.get("/health/deep", response_model=None)
async def deep_health(request: Request) -> JSONResponse:
    from jm_hosted.selftest import ProbeFailure, score_probe

    readiness = await health(request)
    if isinstance(readiness, JSONResponse):
        return readiness
    try:
        timings = await score_probe(request.app.state.store, request.app.state.settings)
    except ProbeFailure as exc:
        logging.getLogger("jm_hosted.health").error("%s", exc)
        return JSONResponse({"status": "unavailable", "stage": "scorer", "error": "scoring_probe_failed",
                             "operation": exc.step, "upstream_status": exc.status}, status_code=503)
    except Exception as exc:
        logging.getLogger("jm_hosted.health").error("Scoring self-test failed (%s)", type(exc).__name__)
        return JSONResponse({"status": "unavailable", "stage": "scorer", "error": "scoring_probe_failed"}, status_code=503)
    if request.app.state.settings.brain_engine_enabled:
        engine = getattr(request.app.state, "brain_engine", None)
        if engine is not None:
            try:
                metrics = await engine.status()
                if metrics["healthy"]:
                    return JSONResponse({"status": "ok", "timings": timings, "brain_engine": metrics})
                return JSONResponse({"status": "unavailable", "stage": "brain_engine",
                                     "brain_engine": metrics}, status_code=503)
            except (OSError, SQLAlchemyError):
                pass
        return JSONResponse({"status": "unavailable", "stage": "brain_engine"}, status_code=503)
    return JSONResponse({"status": "ok", "timings": timings})
