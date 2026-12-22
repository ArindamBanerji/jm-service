"""Durable scan admission, authorized source retrieval and lease-fenced publication."""

from __future__ import annotations

import asyncio
from datetime import timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import insert, select, update

from jm_hosted._typing import Request
from jm_hosted.billing.metering import usage_snapshot
from jm_hosted.db.models import (
    brain_jobs as jobs,
    brain_scan_keys as keys,
    brain_sources as sources,
    expertise_scans as scans,
)
from jm_hosted.middleware.errors import RateLimited
from jm_hosted.routers.expertise_scan import approved, page, prepare_preview, resolve_adapter, unpack
from jm_hosted.safety.entity_keys import open_sealed, seal
from jm_hosted.scoring.expertise_extraction import Bundle, ScanInput, split_units
from jm_hosted.scoring.external_adapters import Plugin
from jm_hosted.storage.brain_queue import BrainQueue, Job, reserve_budget
from jm_hosted.storage.expertise_intake import Intake, digest, transaction
from jm_hosted.timing import server_now


def context_hash(tx: Intake, bundle: Bundle | None) -> str:
    return digest(
        [
            tx.policy.revision,
            tx.space.revision,
            tx.space.config.model_dump(mode="json"),
            bundle.calibration_record() if bundle else None,
        ]
    )


def source_hash(content: dict[str, Any], sid: UUID, extractor: str) -> str:
    return digest([content["input"], content["source_kind"], extractor, str(sid)])


async def reserve_scan(tx: Intake, source: ScanInput, key: UUID) -> str:
    session = tx.session
    if session is None:
        raise HTTPException(503, "Queued scans require durable storage")
    now = server_now()
    scope = tx.scope
    bundle = approved(tx, source)
    adapter = await resolve_adapter(tx, source, bundle)
    content = source.model_dump(mode="json")
    content_hash = source_hash(content, tx.space.id, source.extractor)
    input_digest = digest([content["input"], source.source_kind])
    context = context_hash(tx, bundle)
    fingerprint = digest(content)
    # The space write lock serializes reservations and aliases for this scope.
    alias = await session.scalar(select(keys.c.scan_id).filter_by(**scope, request_key=str(key)))
    previous = await tx.first(scans, **({"id": alias} if alias else {"request_key": str(key)}))
    if previous:
        if previous["digest"] != fingerprint:
            raise HTTPException(409, "Conflicting scan replay")
        if previous["status"] == "expired" or previous["expires_at"].replace(tzinfo=timezone.utc) <= now:
            raise HTTPException(410, "Scan preview expired")
        return str(previous["id"])
    equivalent = (
        select(jobs)
        .filter_by(**scope, source_ref=str(source.source_ref), source_version=source.source_version)
        .where(jobs.c.expires_at > now)
    )
    scan_id = None
    for row in (await session.execute(equivalent)).mappings():
        # Source version binds content regardless of the selected adapter.
        if row["input_digest"] != input_digest:
            raise HTTPException(409, "Source content changed; submit a new source version")
        if (
            row["source_hash"] == content_hash
            and row["context_hash"] == context
            and (row["status"] != "failed" or row["payload"].get("dispatched_calls", 0) > 0)
        ):
            scan_id = str(row["id"])
            break
    if not scan_id:
        if await tx.count(scans, day=now.date()) >= 20:
            raise RateLimited(
                "Daily scan capacity reached", 86400 - (now.hour * 3600 + now.minute * 60 + now.second)
            )
        policy = await usage_snapshot(session, tx.tenant, now)
        if policy.account_status == "past_due":
            raise HTTPException(402, "Account past due")
        period = now.date().replace(day=1)
        tier = tx.request.app.state.settings.brain_scan_tiers.get(tx.tenant, policy.plan)
        await reserve_budget(session, tx.tenant, period, tier, units=2 if adapter.info.kind == "llm" else 1)
        scan_id = str(uuid4())
        expiry = now + timedelta(minutes=15)
        await tx.put(
            scans,
            dict(
                id=scan_id,
                request_key=str(key),
                digest=fingerprint,
                day=now.date(),
                status="pending",
                expires_at=expiry,
                payload=None,
            ),
        )
        await BrainQueue.insert_job(
            session,
            tx.tenant,
            "scan",
            scan_id,
            3,
            3,
            scan_id=scan_id,
            space_id=str(tx.space.id),
            source_hash=content_hash,
            input_digest=input_digest,
            context_hash=context,
            source_ref=str(source.source_ref),
            source_version=source.source_version,
            adapter=adapter.info.kind,
            expires_at=expiry,
            period=period,
        )
        envelope = seal(
            {"source": content, "owner": str(tx.request.state.key_id)}, tx.tenant, "brain.source:" + scan_id
        )
        await session.execute(
            insert(sources).values(id=scan_id, **scope, expires_at=expiry, envelope=envelope)
        )
    await session.execute(insert(keys).values(**scope, request_key=str(key), scan_id=scan_id))
    return scan_id


async def submit_scan(
    request: Request, tenant: str, sid: UUID, source: ScanInput, key: UUID
) -> dict[str, Any] | JSONResponse:
    engine = getattr(request.app.state, "brain_engine", None)
    if engine is None:
        raise HTTPException(503, "BrainEngine is unavailable")
    async with transaction(request, tenant, sid, billing=True) as tx:
        scan_id = await reserve_scan(tx, source, key)
    engine.wake()
    deadline = asyncio.get_running_loop().time() + 30
    async_requested = "respond-async" in {
        p.strip() for p in request.headers.get("prefer", "").lower().split(",")
    }
    while True:
        async with transaction(request, tenant, sid) as tx:
            row = await tx.first(scans, id=scan_id)
            if not row:
                raise HTTPException(410, "Scan unavailable")
            if row["status"] != "pending":
                return await page(tx, unpack(tx, row), 100, None)
        if async_requested or asyncio.get_running_loop().time() >= deadline:
            location = request.url.path.rsplit("/", 1)[0] + "/scans/" + scan_id
            return JSONResponse(
                {"scan_id": scan_id, "status": "queued"},
                status_code=202,
                headers={"Location": location, "Retry-After": "2"},
            )
        await asyncio.sleep(0.25)


async def inline_registered_scan(request: Request, tenant: str, sid: UUID, source: ScanInput,
                                 key: UUID) -> dict[str, Any]:
    """Drive only this request's durable lease when background workers are disabled."""
    from jm_hosted.brain_engine import BrainEngine

    if request.app.state.store is None:
        raise HTTPException(503, "Registered extraction requires durable budgets")
    queue = BrainQueue(request.app.state.store)
    engine = BrainEngine(request.app, queue)
    async with transaction(request, tenant, sid, billing=True) as tx:
        scan_id = await reserve_scan(tx, source, key)
        row = await tx.first(scans, id=scan_id)
        if row and row["status"] != "pending":
            return await page(tx, unpack(tx, row), 100, None)
    await queue.recover(engine.stale_threshold)
    job = await queue.claim(engine.max_concurrent, engine.max_concurrent_per_tenant, only_id=scan_id)
    if job:
        await engine.run_inline(job)
    async with transaction(request, tenant, sid) as tx:
        row = await tx.first(scans, id=scan_id)
        if not row:
            raise HTTPException(410, "Scan unavailable")
        if row["status"] == "pending":
            raise HTTPException(503, "Scan capacity busy; retry with the same key", headers={"Retry-After": "2"})
        return await page(tx, unpack(tx, row), 100, None)


async def execute_scan(app: FastAPI, queue: BrainQueue, job: Job, stale_seconds: float) -> None:
    tenant, sid, scan_id = str(job["tenant_id"]), UUID(str(job["space_id"])), str(job["id"])
    async with queue.store.sessions() as session:
        encrypted = await session.scalar(
            select(sources.c.envelope)
            .filter_by(tenant_id=tenant, space_id=str(sid), id=scan_id)
            .where(sources.c.expires_at > server_now())
        )
    if not encrypted:
        raise HTTPException(410, "Source expired")
    saved = open_sealed(encrypted, tenant, "brain.source:" + scan_id)
    source = ScanInput.model_validate(saved["source"])
    if job["payload"] != {
        "scan_id": scan_id,
        "source_hash": source_hash(saved["source"], sid, source.extractor),
    }:
        raise HTTPException(409, "Source reference changed")
    request = Request(
        {
            "type": "http",
            "app": app,
            "headers": [],
            "state": {"tenant_id": tenant, "key_id": saved["owner"], "key_role": "owner"},
        }
    )
    async with transaction(request, tenant, sid) as tx:
        bundle = approved(tx, source)
        row = await tx.first(scans, id=scan_id)
        if (
            not row
            or row["status"] != "pending"
            or not tx.session
            or job["context_hash"] != context_hash(tx, bundle)
            or not await tx.session.scalar(select(jobs.c.id).where(queue.owned(job, stale_seconds)))
        ):
            raise HTTPException(409, "Scan no longer authorized")
        adapter = await resolve_adapter(tx, source, bundle)
        revision, factors = tx.policy.revision, tx.space.config.factors
    dispatched = 0

    async def authorize_dispatch() -> None:
        nonlocal dispatched
        async with transaction(request, tenant, sid) as current:
            active_bundle = approved(current, source)
            if (not current.session or context_hash(current, active_bundle) != job["context_hash"]
                    or not await current.session.scalar(select(jobs.c.id).where(queue.owned(job, stale_seconds)))
                    or not await current.first(sources, id=scan_id)
                    or job["expires_at"].replace(tzinfo=timezone.utc) <= server_now()):
                raise HTTPException(409, "Scan is no longer authorized")
            await resolve_adapter(current, source, active_bundle)
            dispatched += 1
            reserved = 2 if job["adapter"] == "llm" else 1
            if dispatched > reserved or not await current.session.scalar(
                update(jobs).where(queue.owned(job, stale_seconds))
                .values(payload={**job["payload"], "dispatched_calls": dispatched})
                .returning(jobs.c.id)
            ):
                raise HTTPException(409, "Dispatch reservation unavailable")

    if isinstance(adapter, Plugin):
        adapter.authorize_dispatch = authorize_dispatch
    data = await prepare_preview(
        request, tenant, sid, source, split_units(source), factors, revision, bundle, row, adapter
    )
    async with transaction(request, tenant, sid) as tx:
        current = await tx.first(scans, id=scan_id)
        if (
            not current
            or current["status"] != "pending"
            or not tx.session
            or current["expires_at"].replace(tzinfo=timezone.utc) <= server_now()
            or context_hash(tx, approved(tx, source)) != job["context_hash"]
        ):
            raise HTTPException(409, "Scan is no longer publishable")
        await resolve_adapter(tx, source, approved(tx, source))
        if not await tx.first(sources, id=scan_id):
            raise HTTPException(410, "Source unavailable")
        if await queue.finish(tx.session, job, stale_seconds):
            await tx.put(
                scans,
                {**current, "status": "ready", "payload": seal(data, tenant, "expertise.scan:" + scan_id)},
                existing=True,
            )
