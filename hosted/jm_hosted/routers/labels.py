"""Image-label correctness and expert cold start for spaces using the dlj oracle policy."""

from __future__ import annotations

import asyncio
import base64
import binascii
from collections import Counter
from collections.abc import Callable, Coroutine
from dataclasses import replace
from datetime import datetime, timezone
import sqlite3
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.routing import APIRoute
import numpy as np
from pydantic import Field
from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response
from starlette.types import Message

from jm_hosted._typing import Request
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.contracts import ReferenceId, SpaceName
from jm_hosted.db.models import decisions, gold_decisions, observations, spaces
from jm_hosted.embeddings import EmbeddingStore, Example, MAX_IMAGE_BYTES, SIMULATED_EMBEDDING
from jm_hosted.feedback import reviews
from jm_hosted.models import SpaceCreate, Unit, Wire
from jm_hosted.scoring.epochs import active_epoch
from jm_hosted.scoring.oracle import Decision

MAX_ENCODED_BATCH = 16 * 1024 * 1024
MAX_BODY = MAX_ENCODED_BATCH + 2 * 1024 * 1024


class LabelRoute(APIRoute):
    """Limit streamed bodies before FastAPI buffers JSON, including chunked uploads."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def limited(request: Request) -> Response:
            received = 0

            async def receive() -> Message:
                nonlocal received
                message = await request.receive()
                received += len(message.get("body", b""))
                if received > MAX_BODY:
                    raise HTTPException(413, "Label request exceeds 18 MiB")
                return message

            return await handle(Request(request.scope, receive))

        return limited


router = APIRouter(prefix="/spaces/{space_id}", route_class=LabelRoute)
ImageData = Annotated[str, Field(max_length=4 * ((MAX_IMAGE_BYTES + 2) // 3))]


class GoldLabel(Wire):
    reference_id: ReferenceId
    category: SpaceName
    label: SpaceName | None = None
    factors: dict[SpaceName, Unit]
    quality: Annotated[float, Field(strict=True, ge=1, le=1, allow_inf_nan=False)] = 1.0
    image_data: ImageData | None = None


class GoldBatch(Wire):
    labels: list[GoldLabel] = Field(min_length=1, max_length=100)


class Detect(Wire):
    reference_id: ReferenceId
    label: SpaceName
    category: SpaceName
    image_data: ImageData | None = None


class DetectionResult(Wire):
    mislabel_risk: Unit | None
    distance_to_prototype: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None
    knn_agreement: Unit | None
    nearest_labels: list[str]
    recommendation: Literal["likely_correct", "review_recommended", "likely_mislabel"] | None
    reason: Literal["insufficient_gold_labels", "image_unavailable"] | None = None
    simulated_embedding: bool


class ColdStart(Wire):
    is_cold: bool
    gold_count: int
    gold_needed: int
    categories_seeded: list[str]
    categories_unseeded: list[str]
    recommendation: str


class UploadResult(Wire):
    uploaded: int
    is_gold: bool
    receipt_ids: list[UUID]
    prototype_categories: list[str]


async def _scope(request: Request, tenant: str, sid: UUID) -> SpaceCreate:
    require_role(request, {"owner", "verifier"})
    cfg = SpaceCreate.model_validate(await reviews.config(request, tenant, sid))
    if cfg.oracle_policy != "dlj":
        raise HTTPException(409, "This space uses a different oracle policy")
    return cfg


async def _image(request: Request, encoded: str | None, zdr: bool) -> bytes | None:
    if encoded is None:
        return None
    if zdr:
        raise HTTPException(403, "Image embeddings require data retention")
    try:
        image = base64.b64decode(encoded, validate=True)
        result = await request.app.state.embedding_store.compute(image)
        return bytes(result.tobytes())
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(422, "Invalid or oversized base64 image") from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(503, "Embedding cache unavailable") from exc


async def _zdr(request: Request, tenant: str) -> bool:
    store = request.app.state.store
    if store is None:
        return tenant in request.app.state.zdr_tenants
    row = await store.tenant(tenant)
    if row is None:
        raise HTTPException(404, "Tenant not found")
    return bool(row["zdr"])


def _scope_where(table: Any, tenant: str, sid: UUID) -> tuple[Any, Any]:
    return table.c.tenant_id == tenant, table.c.space_id == str(sid)


async def _lock_space(db: AsyncSession, tenant: str, sid: UUID) -> None:
    found = await db.scalar(
        select(spaces.c.id)
        .where(spaces.c.tenant_id == tenant, spaces.c.id == str(sid), spaces.c.deleted_at.is_(None))
        .with_for_update()
    )
    if found is None:
        raise HTTPException(404, "Space not found")


def _memory_examples(
    request: Request, tenant: str, sid: UUID, categories: set[str] | None = None
) -> list[Example]:
    state = request.app.state
    rows = [
        Example(
            d.reference_id,
            d.category,
            d.recommended_action,
            np.frombuffer(d.label_embedding, "<f4"),
            d.receipt_id,
        )
        for d in state.gold_decisions.get((tenant, sid), {}).values()
        if d.label_embedding is not None and (categories is None or d.category in categories)
    ]
    for (rid, _), saved in state.observations.items():
        d = state.decisions.get(rid)
        outcome = saved["response"]
        if (
            d is not None
            and d.tenant == tenant
            and d.space_id == sid
            and d.label_embedding is not None
            and (categories is None or d.category in categories)
            and outcome.verdict != "NO_LABEL"
            and outcome.resolved_action is not None
        ):
            rows.append(
                Example(
                    d.reference_id,
                    d.category,
                    outcome.resolved_action,
                    np.frombuffer(d.label_embedding, "<f4"),
                    d.receipt_id,
                )
            )
    return rows


async def _db_examples(
    db: AsyncSession, tenant: str, sid: UUID, categories: set[str] | None = None
) -> list[Example]:
    g, d, o = gold_decisions.c, decisions.c, observations.c
    gold = select(g.reference_id, g.category, g.label, g.embedding, g.receipt_id).where(
        *_scope_where(gold_decisions, tenant, sid), g.embedding.is_not(None)
    )
    verified = (
        select(d.reference_id, d.category, o.resolved_action, d.label_embedding, d.receipt_id)
        .select_from(decisions.join(observations, d.receipt_id == o.receipt_id))
        .where(
            *_scope_where(decisions, tenant, sid),
            d.label_embedding.is_not(None),
            o.verdict != "NO_LABEL",
            o.resolved_action.is_not(None),
        )
    )
    if categories is not None:
        gold = gold.where(g.category.in_(categories))
        verified = verified.where(d.category.in_(categories))
    return [
        Example(ref, category, label, np.frombuffer(blob, "<f4"), UUID(str(rid)))
        for ref, category, label, blob, rid in await db.execute(gold.union_all(verified))
    ]


@router.post("/gold-labels", status_code=201, response_model=UploadResult)
async def upload_gold(
    space_id: UUID, batch: GoldBatch, request: Request, tenant: str = Depends(tenant_id)
) -> dict[str, Any]:
    cfg = await _scope(request, tenant, space_id)
    if cfg.evidence_policy == "attested_only":
        raise HTTPException(409, "This space requires signed evidence")
    refs = {item.reference_id for item in batch.labels}
    affected = {item.category for item in batch.labels if item.image_data is not None}
    if len(refs) != len(batch.labels):
        raise HTTPException(409, "Duplicate reference_id in batch")
    if sum(len(item.image_data or "") for item in batch.labels) > MAX_ENCODED_BATCH:
        raise HTTPException(413, "Batch exceeds 16 MiB of encoded images")
    for item in batch.labels:
        if item.category not in cfg.categories or set(item.factors) != set(cfg.factors):
            raise HTTPException(422, "Unknown category or factor schema")
    state = request.app.state
    zdr = await _zdr(request, tenant)
    prepared = []
    for item in batch.labels:
        blob = await _image(request, item.image_data, zdr)
        prepared.append(
            Decision(
                tenant,
                space_id,
                uuid4(),
                item.reference_id,
                datetime.now(timezone.utc),
                item.category,
                () if zdr else tuple(item.factors[f] for f in cfg.factors),
                item.label or item.category,
                item.label or item.category,
                1.0,
                tenant_zdr=zdr,
                is_gold=True,
                label_embedding=blob,
            )
        )
    if state.store is None:
        with state.write_lock:
            if (tenant, space_id) not in state.spaces:
                raise HTTPException(404, "Space not found")
            by_ref = state.gold_decisions.setdefault((tenant, space_id), {})
            if refs.intersection(by_ref) or any(
                d.tenant == tenant and d.space_id == space_id and d.reference_id in refs
                for d in state.decisions.values()
            ):
                raise HTTPException(409, "Reference already exists in this space")
            current = state.entity_epochs.active(tenant, space_id)
            by_ref.update(
                {d.reference_id: replace(d, epoch=current.epoch if current else 0) for d in prepared}
            )
            state.finals.update({d.receipt_id: "CONFIRM" for d in prepared})
            examples = _memory_examples(request, tenant, space_id, affected) if affected else []
    else:
        async with state.store.space_write(tenant) as db:
            await _lock_space(db, tenant, space_id)
            for table in (gold_decisions, decisions):
                if await db.scalar(
                    select(table.c.receipt_id)
                    .where(*_scope_where(table, tenant, space_id), table.c.reference_id.in_(refs))
                    .limit(1)
                ):
                    raise HTTPException(409, "Reference already exists in this space")
            epoch = await active_epoch(db, str(space_id))
            await db.execute(
                insert(gold_decisions),
                [
                    dict(
                        receipt_id=str(d.receipt_id),
                        tenant_id=tenant,
                        space_id=str(space_id),
                        reference_id=d.reference_id,
                        category=d.category,
                        label=d.recommended_action,
                        factors=None if zdr else list(d.factors),
                        embedding=d.label_embedding,
                        scored_at=d.scored_at,
                        is_gold=True,
                        epoch=epoch["epoch"] if epoch else 0,
                        quality=1.0,
                    )
                    for d in prepared
                ],
            )
            examples = await _db_examples(db, tenant, space_id, affected) if affected else []
    index: EmbeddingStore = await asyncio.to_thread(
        state.embedding_store.snapshot, str(space_id), examples
    )
    return {
        "uploaded": len(prepared),
        "is_gold": True,
        "receipt_ids": [d.receipt_id for d in prepared],
        "prototype_categories": sorted(category for _, category in index.prototypes),
    }


@router.get("/cold-start", response_model=ColdStart)
async def cold_start(
    space_id: UUID, request: Request, tenant: str = Depends(tenant_id)
) -> dict[str, Any]:
    cfg = await _scope(request, tenant, space_id)
    state = request.app.state
    if state.store is None:
        with state.write_lock:
            counts = Counter(
                d.category for d in state.gold_decisions.get((tenant, space_id), {}).values()
            )
    else:
        async with state.store.sessions() as db:
            result = await db.execute(
                select(gold_decisions.c.category, func.count())
                .where(*_scope_where(gold_decisions, tenant, space_id))
                .group_by(gold_decisions.c.category)
            )
            counts = Counter({category: count for category, count in result})
    total = sum(counts.values())
    needed = max(0, 100 - total)
    return {
        "is_cold": needed > 0,
        "gold_count": total,
        "gold_needed": needed,
        "categories_seeded": [c for c in cfg.categories if c in counts],
        "categories_unseeded": [c for c in cfg.categories if c not in counts],
        "recommendation": f"Upload {needed} more expert labels."
        if needed
        else "Gold-label cold start complete.",
    }


def recommendation(risk: float) -> str:
    return "likely_mislabel" if risk > 0.8 else "review_recommended" if risk > 0.5 else "likely_correct"


def _bind(existing: bytes | None, supplied: bytes | None) -> bytes | None:
    if existing is not None and supplied is not None and existing != supplied:
        raise HTTPException(409, "Different image already bound to this reference")
    return supplied if supplied is not None else existing


async def _detection_data(
    request: Request, tenant: str, sid: UUID, query: Detect, blob: bytes | None
) -> tuple[int, bytes | None, list[Example]]:
    state = request.app.state
    if state.store is None:
        with state.write_lock:
            if (tenant, sid) not in state.spaces:
                raise HTTPException(404, "Space not found")
            gold = state.gold_decisions.get((tenant, sid), {})
            ref = gold.get(query.reference_id)
            matches = [
                d
                for d in state.decisions.values()
                if d.tenant == tenant
                and d.space_id == sid
                and d.category == query.category
                and d.reference_id == query.reference_id
            ]
            if ref is not None and ref.category == query.category:
                blob = _bind(ref.label_embedding, blob)
            for d in matches:
                blob = _bind(d.label_embedding, blob)
            if blob is not None:
                if ref is not None and ref.category == query.category and ref.label_embedding is None:
                    gold[query.reference_id] = replace(ref, label_embedding=blob)
                for d in matches:
                    if d.label_embedding is None:
                        state.decisions[d.receipt_id] = replace(d, label_embedding=blob)
            count = sum(
                d.category == query.category and d.label_embedding is not None for d in gold.values()
            )
            return (
                count,
                blob,
                _memory_examples(request, tenant, sid) if count >= 5 and blob is not None else [],
            )
    async with state.store.space_write(tenant) as db:
        await _lock_space(db, tenant, sid)
        bindings = []
        for table, column in (
            (gold_decisions, gold_decisions.c.embedding),
            (decisions, decisions.c.label_embedding),
        ):
            match = (
                *_scope_where(table, tenant, sid),
                table.c.category == query.category,
                table.c.reference_id == query.reference_id,
            )
            for existing in (await db.scalars(select(column).where(*match))).all():
                blob = _bind(existing, blob)
            bindings.append((table, match, column))
        if blob is not None:
            for table, match, column in bindings:
                await db.execute(update(table).where(*match, column.is_(None)).values({column: blob}))
        count = await db.scalar(
            select(func.count())
            .select_from(gold_decisions)
            .where(
                *_scope_where(gold_decisions, tenant, sid),
                gold_decisions.c.category == query.category,
                gold_decisions.c.embedding.is_not(None),
            )
        )
        return (
            int(count or 0),
            blob,
            await _db_examples(db, tenant, sid) if count and count >= 5 and blob is not None else [],
        )


@router.post("/mislabel/detect", response_model=DetectionResult, response_model_exclude_unset=True)
async def detect(
    space_id: UUID, query: Detect, request: Request, tenant: str = Depends(tenant_id)
) -> dict[str, Any]:
    cfg = await _scope(request, tenant, space_id)
    if query.category not in cfg.categories:
        raise HTTPException(422, "Unknown category")
    blob = await _image(request, query.image_data, await _zdr(request, tenant))
    count, blob, examples = await _detection_data(request, tenant, space_id, query, blob)
    empty: dict[str, Any] = {
        "mislabel_risk": None,
        "distance_to_prototype": None,
        "knn_agreement": None,
        "nearest_labels": [],
        "recommendation": None,
        "simulated_embedding": SIMULATED_EMBEDDING,
    }
    if count < 5:
        return {**empty, "reason": "insufficient_gold_labels"}
    if blob is None:
        return {**empty, "reason": "image_unavailable"}
    # Hold out the query reference even when a reviewer is evaluating an existing gold receipt.
    training = [row for row in examples if row.reference != query.reference_id]
    index: EmbeddingStore = await asyncio.to_thread(
        request.app.state.embedding_store.snapshot, str(space_id), training
    )
    embedding = np.frombuffer(blob, dtype="<f4")
    measured = await asyncio.to_thread(
        index.measure, embedding, str(space_id), query.category, query.label
    )
    if measured is None:
        return {**empty, "reason": "insufficient_gold_labels"}
    return {
        **measured,
        "recommendation": recommendation(measured["mislabel_risk"]),
        "simulated_embedding": SIMULATED_EMBEDDING,
    }
