"""Public Free registration and mailbox-based key recovery."""
from __future__ import annotations

import hmac
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import cast
from uuid import uuid4

from dakshineshwari_common.auth import hash_key
from dakshineshwari_common.egress import no_egress
from fastapi import APIRouter, BackgroundTasks, HTTPException, Response
from jm_hosted._typing import Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, insert, select, update

from jm_hosted.db.models import api_keys, tenants
from jm_hosted.email import send_recovery_token, send_registration_key
from jm_hosted.safety.audit import append as audit_append
from jm_hosted.storage.postgres import PostgresStore

router = APIRouter()
_log = logging.getLogger("jm_hosted.auth")
_RECOVERY_MESSAGE = "Recovery email sent"


class EmailIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=200)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        email = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise ValueError("Invalid email address")
        return email


class ConfirmIn(EmailIn):
    token: str = Field(min_length=1, max_length=256)


def _store(request: Request) -> PostgresStore:
    store = request.app.state.store
    if store is None:
        raise HTTPException(503, "Database is unavailable")
    return cast(PostgresStore, store)


@router.post("/auth/register", status_code=201)
async def register(payload: EmailIn, request: Request, response: Response) -> dict[str, str]:
    if no_egress() or not os.environ.get("RESEND_API_KEY"):
        raise HTTPException(503, "Email delivery unavailable")
    key = secrets.token_urlsafe(32)
    store = _store(request)
    tenant_id, key_id, created = await store.register_free(payload.email, hash_key(key, request.app.state.settings.key_pepper))
    if key_id is None:
        response.status_code = 200
        return {"tenant_id": tenant_id, "message": "Account already exists; use recovery if needed"}
    if not await send_registration_key(payload.email, key):
        _log.warning("Registration email delivery failed")
        raise HTTPException(503, "Email delivery unavailable")
    if not await store.activate_registration(tenant_id, key_id):
        raise HTTPException(409, "Registration superseded or expired")
    if not created:
        response.status_code = 200
    return {"tenant_id": tenant_id, "message": "API key sent to email"}


@router.post("/auth/recover")
async def recover(payload: EmailIn, request: Request, background: BackgroundTasks) -> dict[str, str]:
    store = _store(request)
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    recipient: str | None = None
    async with store.sessions.begin() as session:
        row = (await session.execute(select(tenants.c.id, tenants.c.email).where(
            func.lower(tenants.c.email) == payload.email).with_for_update())).first()
        if row is not None:
            if store.journal is None or not await store.journal.requested(str(row.id)):
                await session.execute(update(tenants).where(tenants.c.id == row.id)
                    .values(recovery_token_hash=hash_key(token, request.app.state.settings.key_pepper),
                            recovery_token_expires=now + timedelta(minutes=15)))
                recipient = str(row.email)
    if recipient is not None:
        background.add_task(_deliver_recovery, recipient, token)
    return {"message": _RECOVERY_MESSAGE}


async def _deliver_recovery(recipient: str, token: str) -> None:
    if not await send_recovery_token(recipient, token):
        _log.warning("Recovery email delivery failed")


@router.post("/auth/recover/confirm")
async def confirm_recovery(payload: ConfirmIn, request: Request) -> dict[str, str]:
    store = _store(request)
    digest = hash_key(payload.token, request.app.state.settings.key_pepper)
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    key = secrets.token_urlsafe(32)
    key_id = str(uuid4())
    async with store.sessions.begin() as session:
        row = (await session.execute(select(tenants.c.id, tenants.c.recovery_token_hash,
            tenants.c.recovery_token_expires).where(func.lower(tenants.c.email) == payload.email)
            .with_for_update())).first()
        if row is None or row.recovery_token_hash is None or row.recovery_token_expires is None:
            raise HTTPException(400, "Invalid or expired recovery token")
        expiry = row.recovery_token_expires
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry <= now or not hmac.compare_digest(row.recovery_token_hash, digest):
            raise HTTPException(400, "Invalid or expired recovery token")
        tenant_id = str(row.id)
        if store.journal is not None and await store.journal.requested(tenant_id):
            raise HTTPException(400, "Invalid or expired recovery token")
        old_ids = (await session.execute(select(api_keys.c.id).where(
            api_keys.c.tenant_id == tenant_id, api_keys.c.revoked_at.is_(None))
            .with_for_update())).scalars().all()
        await session.execute(update(api_keys).where(api_keys.c.tenant_id == tenant_id,
            api_keys.c.revoked_at.is_(None)).values(revoked_at=now))
        for old_id in old_ids:
            await audit_append(session, tenant_id, "KEY_REVOKE", object_id=str(old_id))
        await session.execute(insert(api_keys).values(id=key_id, tenant_id=tenant_id,
            key_hash=hash_key(key, request.app.state.settings.key_pepper), role="owner"))
        await audit_append(session, tenant_id, "KEY_CREATE", object_id=key_id)
        await session.execute(update(tenants).where(tenants.c.id == tenant_id)
            .values(recovery_token_hash=None, recovery_token_expires=None))
    return {"tenant_id": tenant_id, "api_key": key}
