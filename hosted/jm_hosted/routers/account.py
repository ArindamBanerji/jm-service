"""Owner account operations."""
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from dakshineshwari_common.auth import hash_key
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import insert, select, update

from jm_hosted._typing import Request
from jm_hosted.auth import _token, require_role, tenant_id
from jm_hosted.db.models import api_keys, tenants
from jm_hosted.retention import retention_status
from jm_hosted.routers.auth import _store
from jm_hosted.safety.audit import append

router = APIRouter(prefix="/account")


@router.post("/rotate-key")
async def rotate_key(request: Request, response: Response, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner"})
    store = _store(request)
    pepper = request.app.state.settings.key_pepper
    key_id = request.state.key_id
    digest = hash_key(_token(request), pepper)
    replacement = "jm_sk_" + secrets.token_urlsafe(32)
    async with store.space_write(tenant) as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == tenant).with_for_update())
        expires = datetime.now(timezone.utc) + timedelta(hours=24)
        rotated = await session.scalar(update(api_keys).where(
            api_keys.c.id == key_id, api_keys.c.tenant_id == tenant, api_keys.c.key_hash == digest,
            api_keys.c.role == "owner", api_keys.c.revoked_at.is_(None), api_keys.c.rotation_expires_at.is_(None)
        ).values(key_hash=hash_key(replacement, pepper)).returning(api_keys.c.id))
        if rotated is None:
            raise HTTPException(409, "Use the current key to rotate.")
        await session.execute(insert(api_keys).values(id=str(uuid4()), tenant_id=tenant, role="owner",
            key_hash=digest, rotation_parent_id=key_id, rotation_expires_at=expires))
        await session.execute(update(tenants).where(tenants.c.id == tenant)
                              .values(old_key_hash=digest, old_key_expires_at=expires))
        await append(session, tenant, "KEY_CREATE", object_id=key_id)
    response.headers["Cache-Control"] = "no-store"
    return {"api_key": replacement, "old_key_expires_at": expires}


@router.get("/retention")
async def retention(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner"})
    now = datetime.now(timezone.utc)
    async with _store(request).sessions() as session:
        data = await retention_status(session, tenant, now)
        parent = api_keys.alias("parent_key")
        expiry = await session.scalar(select(api_keys.c.rotation_expires_at).join(parent,
            (api_keys.c.rotation_parent_id == parent.c.id) & (parent.c.tenant_id == tenant) & parent.c.revoked_at.is_(None))
            .where(api_keys.c.tenant_id == tenant, api_keys.c.revoked_at.is_(None),
                   api_keys.c.rotation_expires_at > now).order_by(api_keys.c.rotation_expires_at.desc()).limit(1))
    data["old_key_expires_at"] = expiry.replace(tzinfo=timezone.utc) if expiry and expiry.tzinfo is None else expiry
    return data
