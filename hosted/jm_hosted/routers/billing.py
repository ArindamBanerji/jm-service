"""Paddle-signed event intake; processing follows durable acknowledgment."""
from __future__ import annotations

from datetime import datetime
from typing import Any
import json
import os
import logging
from fastapi import APIRouter, BackgroundTasks, HTTPException
from jm_hosted._typing import Request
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
    datetime.fromisoformat(event["occurred_at"].replace("Z", "+00:00"))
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
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_EVENT_BYTES:
            raise HTTPException(413, "Paddle event exceeds size limit")
        body.extend(chunk)
    raw = bytes(body)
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
