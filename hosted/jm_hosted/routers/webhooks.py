"""Webhook subscription management with encrypted signing secrets."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import httpx
from typing import cast
from uuid import UUID, uuid4

from cryptography.fernet import Fernet
from dakshineshwari_common.egress import no_egress
from fastapi import APIRouter, Depends, HTTPException
from jm_hosted._typing import Request
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.billing.feature_gate import access_plan
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.db.models import spaces, webhook_configs
from jm_hosted.models import Hook, HookCreated, HookIn, HookPage, HookPatch, PageQuery
from jm_hosted.safety.hook_keys import wrap
from jm_hosted.webhook_destination import public_destination

router = APIRouter()


def _wrapping_key(request: Request) -> bytes:
    configured = request.app.state.hook_encryption_key
    if not configured:
        raise HTTPException(503, "Webhook encryption key unavailable")
    try:
        key = configured.encode() if isinstance(configured, str) else configured
        Fernet(key)
        return bytes(key)
    except (ValueError, TypeError):
        raise HTTPException(503, "Webhook encryption key invalid") from None


async def _validate_destination(url: str) -> None:
    if no_egress():
        raise HTTPException(503, "Outbound webhooks disabled")
    try:
        async with asyncio.timeout(5):
            await asyncio.to_thread(public_destination, url)
    except (OSError, TimeoutError):
        raise HTTPException(422, "Webhook destination could not be resolved") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def _hook(record: dict[str, object]) -> Hook:
    return Hook.model_validate({"id": record["id"], "url": record["url"],
                                "events": set(cast(set[str], record["events"])), "active": record["active"]})


async def _full_access(request: Request, tenant: str) -> None:
    if request.app.state.store is not None:
        require_role(request, {"owner"})
        if request.state.account_status == "past_due":
            raise HTTPException(402, "Account past due")
        if access_plan(request) == "free":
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


async def _reserve_hook(session: AsyncSession, tenant: str, space_id: UUID, hook_id: UUID) -> None:
    if not await session.scalar(select(spaces.c.id).where(spaces.c.tenant_id == tenant,
            spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None)).with_for_update()):
        raise HTTPException(404, "Space not found")
    active = await session.scalar(select(func.count()).select_from(webhook_configs).where(
        webhook_configs.c.space_id == str(space_id), webhook_configs.c.active.is_(True),
        webhook_configs.c.id != str(hook_id)))
    if active is not None and active >= 100:
        raise HTTPException(409, "Active webhook limit reached")


@router.post("/spaces/{space_id}/webhooks", response_model=HookCreated, status_code=201)
async def create_webhook(space_id: UUID, payload: HookIn, request: Request,
                         tenant: str = Depends(tenant_id)) -> HookCreated:
    await _full_access(request, tenant)
    await _space_exists(request, tenant, space_id)
    key = _wrapping_key(request)
    await _validate_destination(str(payload.url))
    hook_id = uuid4()
    secret = Fernet.generate_key()
    encrypted = wrap(key, tenant, secret)
    if request.app.state.store is not None:
        async with request.app.state.store.space_write(tenant) as session:
            await _reserve_hook(session, tenant, space_id, hook_id)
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
                        tenant: str = Depends(tenant_id)) -> HookPage:
    await _full_access(request, tenant)
    await _space_exists(request, tenant, space_id)
    try:
        after = UUID(query.cursor) if query.cursor is not None else None
    except ValueError:
        raise HTTPException(400, "Invalid cursor") from None
    if request.app.state.store is not None:
        columns = webhook_configs.c
        statement = select(columns.id, columns.url, columns.events, columns.active).join(
            spaces, spaces.c.id == columns.space_id).where(spaces.c.deleted_at.is_(None),
                spaces.c.tenant_id == tenant, columns.space_id == str(space_id))
        if after is not None:
            statement = statement.where(columns.id > str(after))
        async with request.app.state.store.sessions() as session:
            rows = (await session.execute(statement.order_by(columns.id).limit(query.limit + 1))).mappings()
            items = [_hook(dict(row)) for row in rows]
    else:
        records = sorted((v for (owner, space, hook), v in request.app.state.webhooks.items()
                          if owner == tenant and space == space_id and (after is None or hook > after)),
                         key=lambda r: str(r["id"]))
        items = [_hook(record) for record in records[:query.limit + 1]]
    cursor = str(items[query.limit - 1].id) if len(items) > query.limit else None
    return HookPage(items=items[:query.limit], next_cursor=cursor)


@router.patch("/spaces/{space_id}/webhooks/{hook_id}", response_model=Hook)
async def patch_webhook(space_id: UUID, hook_id: UUID, payload: HookPatch, request: Request,
                        tenant: str = Depends(tenant_id)) -> Hook:
    if payload.active:
        await _full_access(request, tenant)
    elif request.app.state.store is not None:
        require_role(request, {"owner"})
    await _space_exists(request, tenant, space_id)
    if request.app.state.store is not None:
        async with request.app.state.store.space_write(tenant) as session:
            if payload.active:
                await _reserve_hook(session, tenant, space_id, hook_id)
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
                         tenant: str = Depends(tenant_id)) -> Hook:
    if request.app.state.store is not None:
        require_role(request, {"owner"})
    await _space_exists(request, tenant, space_id)
    if request.app.state.store is not None:
        async with request.app.state.store.space_write(tenant) as session:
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


@router.post("/spaces/{space_id}/webhooks/{hook_id}/test")
async def test_delivery(space_id: UUID, hook_id: UUID, request: Request,
                        tenant: str = Depends(tenant_id)) -> dict[str, int]:
    """Send a signed test event to the registered destination using the worker transport."""
    from jm_hosted.worker import _send

    require_role(request, {"owner"})
    await _full_access(request, tenant)
    await _space_exists(request, tenant, space_id)
    if no_egress():
        raise HTTPException(503, "Outbound webhooks disabled")
    if request.app.state.store is None:
        hook = request.app.state.webhooks.get((tenant, space_id, hook_id))
    else:
        async with request.app.state.store.sessions() as session:
            hook = (await session.execute(select(webhook_configs.c.url, webhook_configs.c.secret_ciphertext,
                webhook_configs.c.active).where(webhook_configs.c.space_id == str(space_id),
                webhook_configs.c.id == str(hook_id)))).mappings().first()
    if not hook or not hook["active"]:
        raise HTTPException(404, "Active webhook not found")
    row = dict(hook, tenant_id=tenant, id=str(uuid4()), payload={"event": "webhook.test", "space_id": str(space_id)})
    try:
        async with asyncio.timeout(8):
            code = await _send(row, datetime.now(timezone.utc).isoformat())
    except (OSError, ValueError, TimeoutError, httpx.HTTPError):
        raise HTTPException(502, "Webhook delivery failed") from None
    return {"status_code": code}
