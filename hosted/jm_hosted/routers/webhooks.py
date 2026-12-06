"""Webhook subscription management with encrypted signing secrets."""
from __future__ import annotations

import asyncio
from typing import cast
from datetime import datetime, timezone
from uuid import UUID, uuid4

from cryptography.fernet import Fernet
from dakshineshwari_common.egress import no_egress
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import delete, select, update

from jm_hosted.auth import require_role, tenant_id
from jm_hosted.billing.tiers import tier
from jm_hosted.db.models import spaces, webhook_configs
from jm_hosted.models import Hook, HookCreated, HookIn, HookPage, HookPatch, PageQuery
from jm_hosted.webhook_destination import public_destination

router = APIRouter()


def _fernet(request: Request) -> Fernet:
    configured = request.app.state.hook_encryption_key
    if not configured:
        raise HTTPException(503, "Webhook encryption key unavailable")
    try:
        key = configured.encode() if isinstance(configured, str) else configured
        return Fernet(key)
    except (ValueError, TypeError):
        raise HTTPException(503, "Webhook encryption key invalid") from None


async def _validate_destination(url: str) -> None:
    if no_egress():
        raise HTTPException(503, "Outbound webhooks disabled")
    try:
        async with asyncio.timeout(5):
            await asyncio.to_thread(public_destination, url)
    except OSError:
        raise HTTPException(422, "Webhook destination could not be resolved") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def _hook(record: dict[str, object]) -> Hook:
    return Hook.model_validate({"id": record["id"], "url": record["url"],
                                "events": set(cast(set[str], record["events"])), "active": record["active"]})


async def _full_access(request: Request, tenant: str) -> None:
    if request.app.state.store is not None:
        require_role(request, {"owner"})
        usage = await request.app.state.store.usage(tenant, datetime.now(timezone.utc).date().replace(day=1))
        if usage is not None:
            plan = usage["plan"]
        else:
            from jm_hosted.billing.metering import current_plan
            async with request.app.state.store.sessions() as session:
                plan = await current_plan(session, tenant, datetime.now(timezone.utc))
        if plan == "free":
            raise HTTPException(403, "Full analytics requires an eligible plan")


async def _space_exists(request: Request, tenant: str, space_id: UUID) -> None:
    if request.app.state.store is not None:
        async with request.app.state.store.sessions() as session:
            found = await session.execute(select(spaces.c.id).where(spaces.c.deleted_at.is_(None), spaces.c.tenant_id == tenant,
                                                                    spaces.c.id == str(space_id)))
            if found.scalar_one_or_none() is None:
                raise HTTPException(404, "Space not found")
    elif (tenant, space_id) not in request.app.state.spaces:
        raise HTTPException(404, "Space not found")


@router.post("/spaces/{space_id}/webhooks", response_model=HookCreated, status_code=201)
async def create_webhook(space_id: UUID, payload: HookIn, request: Request,
                         tenant: str = Depends(tenant_id)) -> HookCreated:  # type: ignore[type-arg]
    await _full_access(request, tenant)
    await _space_exists(request, tenant, space_id)
    cipher = _fernet(request)
    await _validate_destination(str(payload.url))
    hook_id = uuid4()
    secret = Fernet.generate_key()
    encrypted = cipher.encrypt(secret)
    if request.app.state.store is not None:
        async with request.app.state.store.space_write() as session:
            if not await session.scalar(select(spaces.c.id).where(spaces.c.tenant_id == tenant,
                    spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None)).with_for_update(read=True)):
                raise HTTPException(404, "Space not found")
            await session.execute(webhook_configs.insert().values(id=str(hook_id), space_id=str(space_id),
                url=str(payload.url), secret_ciphertext=encrypted, events=sorted(payload.events), active=True))
    else:
        request.app.state.webhooks[(tenant, space_id, hook_id)] = {
            "id": hook_id, "url": str(payload.url), "events": set(payload.events), "active": True,
            "secret_ciphertext": encrypted,
        }
    return HookCreated(id=hook_id, url=payload.url, events=payload.events, active=True,
                       signing_secret=secret.decode())


@router.get("/spaces/{space_id}/webhooks", response_model=HookPage)
async def list_webhooks(space_id: UUID, request: Request, query: PageQuery = Depends(),
                        tenant: str = Depends(tenant_id)) -> HookPage:  # type: ignore[type-arg]
    await _full_access(request, tenant)
    await _space_exists(request, tenant, space_id)
    if request.app.state.store is not None:
        async with request.app.state.store.sessions() as session:
            rows = (await session.execute(select(webhook_configs).join(spaces, spaces.c.id == webhook_configs.c.space_id)
                .where(spaces.c.deleted_at.is_(None), spaces.c.tenant_id == tenant, webhook_configs.c.space_id == str(space_id))
                .order_by(webhook_configs.c.id).limit(query.limit))).mappings().all()
        items = [_hook({"id": row["id"], "url": row["url"], "events": row["events"], "active": row["active"]}) for row in rows]
    else:
        records = sorted((v for (owner, space, _), v in request.app.state.webhooks.items()
                          if owner == tenant and space == space_id), key=lambda r: str(r["id"]))
        items = [_hook(record) for record in records[:query.limit]]
    return HookPage(items=items, next_cursor=None)


@router.patch("/spaces/{space_id}/webhooks/{hook_id}", response_model=Hook)
async def patch_webhook(space_id: UUID, hook_id: UUID, payload: HookPatch, request: Request,
                        tenant: str = Depends(tenant_id)) -> Hook:  # type: ignore[type-arg]
    await _full_access(request, tenant)
    await _space_exists(request, tenant, space_id)
    if request.app.state.store is not None:
        async with request.app.state.store.space_write() as session:
            owned_space = select(spaces.c.id).where(spaces.c.id == str(space_id),
                                                    spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None)).with_for_update(read=True)
            row = (await session.execute(update(webhook_configs).where(
                webhook_configs.c.id == str(hook_id), webhook_configs.c.space_id.in_(owned_space)
            ).values(active=payload.active).returning(*webhook_configs.c))).mappings().first()
            if row is None:
                raise HTTPException(404, "Webhook not found")
        return _hook({"id": row["id"], "url": row["url"], "events": row["events"], "active": row["active"]})
    record = request.app.state.webhooks.get((tenant, space_id, hook_id))
    if record is None:
        raise HTTPException(404, "Webhook not found")
    record["active"] = payload.active
    return _hook(record)


@router.delete("/spaces/{space_id}/webhooks/{hook_id}", response_model=Hook)
async def delete_webhook(space_id: UUID, hook_id: UUID, request: Request,
                         tenant: str = Depends(tenant_id)) -> Hook:  # type: ignore[type-arg]
    await _full_access(request, tenant)
    await _space_exists(request, tenant, space_id)
    if request.app.state.store is not None:
        async with request.app.state.store.space_write() as session:
            owned_space = select(spaces.c.id).where(spaces.c.id == str(space_id),
                                                    spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None)).with_for_update(read=True)
            row = (await session.execute(update(webhook_configs).where(
                webhook_configs.c.id == str(hook_id), webhook_configs.c.space_id.in_(owned_space)
            ).values(active=False).returning(*webhook_configs.c))).mappings().first()
            if row is None:
                raise HTTPException(404, "Webhook not found")
        return _hook({"id": row["id"], "url": row["url"], "events": row["events"], "active": row["active"]})
    record = request.app.state.webhooks.get((tenant, space_id, hook_id))
    if record is None:
        raise HTTPException(404, "Webhook not found")
    record["active"] = False
    return _hook(record)
