"""Readiness includes the expected durable schema revision."""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from jm_hosted.models import Health
from jm_hosted.storage.schema import version_table
router = APIRouter()
@router.get("/health", response_model=Health)
async def health(request: Request) -> Health | JSONResponse:  # type: ignore[type-arg]
    store = request.app.state.store
    if store is not None:
        try:
            async with store.sessions() as session:
                table = version_table(store.engine.dialect.name) if hasattr(store, "engine") else "alembic_version"
                revision = (await session.execute(text(f"SELECT version_num FROM {table}"))).scalar_one()
            if revision != "010_self_serve_auth":
                raise ValueError("Database revision mismatch")
        except (SQLAlchemyError, OSError, ValueError):
            return JSONResponse(status_code=503, content=Health(status="unavailable", version=request.app.state.settings.jm_version).model_dump())
    return Health(status="ok", version=request.app.state.settings.jm_version)
