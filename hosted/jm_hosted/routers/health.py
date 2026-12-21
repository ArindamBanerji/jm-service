"""Readiness includes the expected durable schema revision."""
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
        except (SQLAlchemyError, OSError, ValueError):
            return JSONResponse(status_code=503, content=Health(status="unavailable", version=request.app.state.settings.jm_version).model_dump())
    return Health(status="ok", version=request.app.state.settings.jm_version)
