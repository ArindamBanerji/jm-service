"""Paddle-signed event intake; processing follows durable acknowledgment."""
from __future__ import annotations

import json
import os
import logging
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from dakshineshwari_common.billing.paddle import ingest, verify_signature
from jm_hosted.billing.paddle import belongs_to_jm, process_event_safely

router = APIRouter()
_log = logging.getLogger("jm_hosted.billing")

@router.post("/billing/events")
async def events(request: Request, tasks: BackgroundTasks) -> dict[str, bool]:  # type: ignore[type-arg]
    raw = await request.body()
    if not verify_signature(raw, request.headers.get("Paddle-Signature"), os.environ.get("PADDLE_WEBHOOK_SECRET", "")):
        raise HTTPException(400, "Invalid Paddle signature")
    try:
        event = json.loads(raw)
        if not isinstance(event, dict):
            raise ValueError("Event is not an object")
        if not belongs_to_jm(event):
            _log.debug("ignoring event for unknown product")
            return {"ok": True}
        store = request.app.state.store
        if store is None:
            raise HTTPException(503, "Database unavailable")
        inserted = await ingest(store, event)
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(400, "Invalid Paddle event") from None
    if inserted:
        tasks.add_task(process_event_safely, store, event["event_id"],
                       getattr(request.app.state, "paddle_gateway", None))
    return {"ok": True}
