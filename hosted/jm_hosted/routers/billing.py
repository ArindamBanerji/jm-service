"""Paddle-signed event intake; processing follows durable acknowledgment."""
from __future__ import annotations

from jm_hosted.timing import parse_timestamp
from typing import Any
import json
import os
import logging
from typing import Literal
from uuid import UUID
from fastapi import Depends
from pydantic import BaseModel
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.billing.feature_gate import canonical
from jm_hosted.routers import admin
from fastapi import APIRouter, BackgroundTasks, HTTPException
from jm_hosted._typing import Request
from jm_hosted.middleware.body import BodyReader
from dakshineshwari_common.billing.paddle import ingest, verify_signature
from jm_hosted.billing.paddle import belongs_to_jm, process_event_safely

MAX_EVENT_BYTES = 1024 * 1024
router = APIRouter()
_log = logging.getLogger("jm_hosted.billing")

def _validate_event(event: object) -> dict[str, Any]:
    if not isinstance(event, dict) or not isinstance(event.get("data"), dict):
        raise ValueError("Invalid event")
    if any(not isinstance(event.get(field), str) or not event[field]
           for field in ("event_id", "event_type", "occurred_at")):
        raise ValueError("Missing event identity")
    parse_timestamp(event["occurred_at"])
    data = event["data"]
    def mapping(parent: dict[str, Any], name: str) -> dict[str, Any]:
        field = parent.get(name)
        if field is None:
            return {}
        if not isinstance(field, dict):
            raise ValueError("Invalid event object")
        return field

    def check_strings(parent: dict[str, Any], *names: str) -> None:
        if any(parent.get(name) is not None and not isinstance(parent[name], str) for name in names):
            raise ValueError("Invalid event field")

    check_strings(data, "id", "subscription_id", "transaction_id", "customer_id", "status")
    check_strings(mapping(data, "custom_data"), "tenant_id", "batch_id", "checkout_operation_id")
    check_strings(mapping(data, "checkout"), "url")
    change = mapping(data, "scheduled_change")
    if change.get("action") == "cancel":
        if not isinstance(change.get("effective_at"), str):
            raise ValueError("Missing cancellation date")
        parse_timestamp(change["effective_at"])
    items = data.get("items", [])
    if not isinstance(items, list):
        raise ValueError("Invalid event items")
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Invalid event item")
        price = mapping(item, "price")
        check_strings(item, "price_id", "product_id")
        check_strings(price, "id", "product_id")
        check_strings(mapping(price, "product"), "id")
    return event


@router.post("/billing/events")
async def events(request: Request, tasks: BackgroundTasks) -> dict[str, bool]:
    raw = await BodyReader.read(request, limit=MAX_EVENT_BYTES, detail="Paddle event exceeds size limit")
    if not verify_signature(raw, request.headers.get("Paddle-Signature"), os.environ.get("PADDLE_WEBHOOK_SECRET", "")):
        raise HTTPException(400, "Invalid Paddle signature")
    try:
        event = _validate_event(json.loads(raw))
        if not belongs_to_jm(event):
            _log.debug("ignoring event for unknown product")
            return {"ok": True}
        store = request.app.state.store
        if store is None:
            raise HTTPException(503, "Database unavailable")
        inserted = await ingest(store, event)
    except (ValueError, RecursionError):
        raise HTTPException(400, "Invalid Paddle event") from None
    if inserted:
        tasks.add_task(process_event_safely, store, event["event_id"],
                       getattr(request.app.state, "paddle_gateway", None))
    return {"ok": True}


class CheckoutRequest(BaseModel):
    tier: Literal["starter", "pro", "business"]


@router.post("/billing/checkout")
async def upgrade_checkout(payload: CheckoutRequest, request: Request,
                           tenant: str = Depends(tenant_id)) -> dict[str, str | None]:
    """Open a tenant-bound checkout; signed provider events activate paid access."""
    require_role(request, {"owner"})
    if canonical(getattr(request.state, "plan", "free")) == payload.tier:
        return {"checkout_url": None, "message": "Already on this plan"}
    if not os.environ.get("PADDLE_" + payload.tier.upper() + "_PRICE_ID"):
        return {"checkout_url": None, "message": "Contact sales"}
    if request.app.state.store is None:
        raise HTTPException(503, "Billing storage unavailable")
    tid = UUID(tenant)
    from sqlalchemy import select
    from jm_hosted.db.models import billing_accounts
    async with request.app.state.store.sessions() as session:
        subscribed = await session.scalar(select(billing_accounts.c.paddle_subscription_id).filter_by(tenant_id=tenant))
    if subscribed:
        portal = await admin.portal(tid, request)
        return {"checkout_url": portal["portal_url"]}
    await admin.change_plan(tid, admin.PlanChange(plan=payload.tier), request)
    result = await admin.issue_checkout(tid, request, expected_plan=payload.tier)
    public_token = os.getenv("PADDLE_CLIENT_SIDE_TOKEN", "")
    if public_token.startswith(("test_", "live_")) and result.get("transaction_id"):
        return {"checkout_url": result["checkout_url"], "transaction_id": result["transaction_id"],
                "client_side_token": public_token}
    return {"checkout_url": result["checkout_url"]}
