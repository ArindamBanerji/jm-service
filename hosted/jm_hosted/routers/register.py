"""Public Free signup with a one-time owner key response."""
from __future__ import annotations

from math import ceil
from time import monotonic
from typing import Literal
from uuid import UUID

import logging
from fastapi import APIRouter, BackgroundTasks, HTTPException, Response
from jm_hosted.email import send_welcome
from jm_hosted._typing import Request
from jm_hosted.middleware.errors import limited
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from jm_hosted.billing.tiers import tier
from jm_hosted.db.models import tenants
from jm_hosted.routers.admin import provision_owner
from jm_hosted.routers.auth import EmailIn

router = APIRouter()
_WINDOW_SECONDS = 3600
_MAX_ATTEMPTS = 5


@router.get("/docs/quickstart", include_in_schema=False)
async def welcome_quickstart() -> RedirectResponse:
    return RedirectResponse("/docs/quickstart.html")


class RegistrationOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_key: str
    tenant_id: UUID
    tier: Literal["free"]
    decisions_per_month: int
    spaces: int


def enforce_rate_limit(request: Request) -> JSONResponse | None:
    """A live store enforces the shared window in the async authentication middleware."""
    from jm_hosted.storage.postgres import PostgresStore
    if isinstance(request.app.state.store, PostgresStore):
        return None
    address = request.client.host if request.client is not None else "unknown"
    now = monotonic()
    with request.app.state.registration_lock:
        attempts: dict[str, list[float]] = request.app.state.registration_attempts
        for key, values in list(attempts.items()):
            kept = [value for value in values if now - value < _WINDOW_SECONDS]
            if kept:
                attempts[key] = kept
            else:
                del attempts[key]
        recent = attempts.setdefault(address, [])
        if len(recent) >= _MAX_ATTEMPTS:
            retry_after = max(1, ceil(_WINDOW_SECONDS - (now - recent[0])))
            return limited("Registration rate limit exceeded", "registration_limit", retry_after, "registration")
        recent.append(now)
    return None


async def _email_registered(request: Request, email: str) -> bool:
    store = request.app.state.store
    if store is None:
        raise HTTPException(503, "Database is unavailable")
    async with store.sessions() as session:
        existing = (await session.execute(select(tenants.c.id).where(
            func.lower(tenants.c.email) == email).limit(1))).scalar_one_or_none()
    return existing is not None


def _welcome(email: str, masked: str, tenant: str) -> None:
    try:
        send_welcome(email, masked, tenant)
    except Exception:
        logging.getLogger(__name__).warning("Welcome email delivery failed")


@router.post("/register", status_code=201, response_model=RegistrationOut)
async def register(payload: EmailIn, request: Request, response: Response, background: BackgroundTasks) -> RegistrationOut:
    if await _email_registered(request, payload.email):
        raise HTTPException(409, "email already registered")
    try:
        tenant_id, token = await provision_owner(request, payload.email, False, key_prefix="jm_sk_")
    except IntegrityError:
        raise HTTPException(409, "email already registered") from None
    response.headers["Cache-Control"] = "no-store"
    background.add_task(_welcome, payload.email, token[:10] + "…" + token[-4:], tenant_id)
    free = tier("free")
    assert free.decision_limit is not None and free.max_spaces is not None
    return RegistrationOut(api_key=token, tenant_id=UUID(tenant_id), tier="free",
                           decisions_per_month=free.decision_limit, spaces=free.max_spaces)
