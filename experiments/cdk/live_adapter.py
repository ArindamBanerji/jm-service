"""Server-side synthetic appointment demo. Only the configured tenant and space may be used."""

from __future__ import annotations

import asyncio
import json
import math
import os
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import partial
from time import monotonic
from typing import Annotated, Any, Literal, TypeVar
from uuid import UUID

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from jm_sdk import JMClient
from jm_sdk.errors import JMError, JMRateLimitError
from jm_hosted.models import GateView, SpacePage, SpaceCreate, Verification
from experiments.cdk.appointment_contract import FACTORS, LEGACY_FACTORS, Service, repair_type_value
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

Dealer = Literal["honda_dallas", "bmw_scottsdale", "rural_chevy", "ford_midsize", "new_toyota"]
Outcome = Literal["show", "no_show"]
ACTIONS = ("morning", "afternoon", "next_day")
Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False, strict=True)]
T = TypeVar("T")


class ScoreInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    dealer: Dealer
    service: Service
    factors: dict[str, Unit] = Field(min_length=6, max_length=6)

    @property
    def reference_id(self) -> str:
        # A synthetic reference alphabet keeps random identifiers distinct from customer phone numbers.
        return "appointment_" + self.request_id.hex.translate(
            str.maketrans("0123456789abcdef", "abcdefghijklmnop")
        )

    @model_validator(mode="after")
    def check_factors(self) -> ScoreInput:
        if set(self.factors) != set(FACTORS):
            raise ValueError("Expected the six demo appointment factors")
        if self.factors["repair_order_type"] != repair_type_value(self.service):
            raise ValueError("Repair order type must match the selected service")
        return self


class VerifyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    receipt_id: UUID
    outcome: Outcome


@dataclass
class Receipt:
    score: ScoreInput
    action: str
    revision: int
    before: float | None
    category: str
    wire_factors: dict[str, float]
    outcome: Outcome | None = None
    observed_at: datetime | None = None
    verified: Verification | None = None
    result: dict[str, Any] | None = None


@dataclass(frozen=True)
class Config:
    space: UUID
    tenant: str
    policy: str
    key_id: str
    signing_key: Ed25519PrivateKey


class HostedDemo(JMClient):
    """Use the SDK transport and the installed hosted types for evidence-aware responses."""

    @staticmethod
    def normalize_retry_after(response: httpx.Response) -> None:
        """The SDK accepts delta seconds. Normalize the HTTP-date form before it reads headers."""
        raw = response.headers.get("Retry-After")
        if response.status_code != 429 or not raw:
            return
        try:
            deadline = parsedate_to_datetime(raw)
            seconds = (deadline - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, OverflowError, TypeError):
            return
        response.headers["Retry-After"] = str(max(0, math.ceil(seconds)))

    def space_axes(self, space: UUID) -> SpaceCreate:
        params = {"limit": "100"}
        while True:
            page = SpacePage.model_validate(self._http.request("GET", "/v1/spaces", params=params))
            for item in page.items:
                if item.id == space:
                    return item.config
            if not page.next_cursor:
                raise JMError("Demo space unavailable")
            params["cursor"] = page.next_cursor

    def verify_demo(self, cfg: Config, receipt_id: UUID, record: Receipt) -> Verification:
        assert record.observed_at is not None and record.outcome is not None
        stamp = record.observed_at.isoformat(timespec="microseconds")
        evidence_id = "attendance_" + receipt_id.hex
        envelope: dict[str, Any] = {
            "key_id": cfg.key_id,
            "state": "success" if record.outcome == "show" else "ambiguous",
            "successful_action": record.action if record.outcome == "show" else None,
        }
        claims = dict(
            envelope,
            protocol="jm-evidence-v1",
            tenant_id=cfg.tenant,
            space_id=str(cfg.space),
            receipt_id=str(receipt_id),
            reference_id=record.score.reference_id,
            oracle_policy=cfg.policy,
            evidence_id=evidence_id,
            observed_at=stamp,
            executed_action=record.action,
        )
        message = json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("ascii")
        envelope["signature"] = cfg.signing_key.sign(message).hex()
        body = dict(
            receipt_id=str(receipt_id),
            evidence_id=evidence_id,
            observed_at=stamp,
            executed_action=record.action,
            factors=record.wire_factors,
            signed_evidence=envelope,
        )
        return Verification.model_validate(
            self._http.request("POST", f"/v1/spaces/{cfg.space}/verify", json=body)
        )

    def gate_demo(self, space: UUID) -> GateView:
        return GateView.model_validate(self._http.request("GET", f"/v1/spaces/{space}/gate"))


def fallback(
    step: str,
    reason: str,
    status: int = 503,
    delay: int | None = None,
    verified: Verification | None = None,
) -> JSONResponse:
    body: dict[str, Any] = dict(replay=True, last_step=step, reason=reason)
    if verified is not None:
        body.update(verdict=verified.verdict, learned=verified.learned, gate=verified.gate.status)
    return JSONResponse(
        body, status_code=status, headers={"Retry-After": str(delay)} if delay is not None else None
    )


class Adapter:
    def __init__(self, config: Config | None, client: HostedDemo | None) -> None:
        self.config = config
        self.client = client
        self.slot = asyncio.Semaphore(1)
        self.receipts: OrderedDict[UUID, Receipt] = OrderedDict()
        self.available_at = 0.0
        self.axes: SpaceCreate | None = None

    async def call(self, operation: Callable[[], T]) -> T:
        for attempt in range(2):
            task = asyncio.create_task(asyncio.to_thread(operation))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                # A synchronous SDK call owns the slot until its transport has finished.
                await asyncio.gather(task, return_exceptions=True)
                raise
            except JMRateLimitError as error:
                delay = error.retry_after_seconds
                delay = delay if delay is not None and math.isfinite(delay) else 60.0
                self.available_at = monotonic() + max(0.0, delay)
                if attempt or delay > 1:
                    raise
                await asyncio.sleep(max(0.0, delay))
        raise AssertionError("retry budget exhausted")

    async def centroid(self, category: str, action: str, revision: int, factor: str) -> float | None:
        """Read the attendance coordinate only for a co-located, matching demo revision."""
        from jm_hosted.main import app as hosted
        from jm_hosted.db.models import spaces
        from sqlalchemy import select
        from sqlalchemy.exc import SQLAlchemyError

        cfg, store = self.config, hosted.state.store
        if cfg is None:
            return None
        if hosted.state.in_memory:
            with hosted.state.write_lock:
                key = (cfg.tenant, cfg.space)
                space = hosted.state.spaces.get(key)
                scorer = hosted.state.scorers.get(key)
                if space is None or scorer is None or space.revision != revision:
                    return None
                config = space.config
                return float(
                    scorer.mu[
                        config.categories.index(category),
                        config.actions.index(action),
                        config.factors.index(factor),
                    ]
                )
        if store is None:
            return None
        c = spaces.c
        try:
            async with asyncio.timeout(2), store.sessions() as session:
                row = (
                    await session.execute(
                        select(c.config, c.tensor).where(
                            c.id == str(cfg.space),
                            c.tenant_id == cfg.tenant,
                            c.deleted_at.is_(None),
                            c.revision == revision,
                        )
                    )
                ).first()
                if row is None:
                    return None
                axes, tensor = row
                ci = axes["categories"].index(category)
                ai = axes["actions"].index(action)
                fi = axes["factors"].index(factor)
                return float(tensor[(ci * len(axes["actions"]) + ai) * len(axes["factors"]) + fi])
        except (TimeoutError, SQLAlchemyError, KeyError, ValueError, IndexError, TypeError):
            return None

    async def exchange(self, payload: ScoreInput | VerifyInput) -> JSONResponse:
        cfg, client = self.config, self.client
        step = "ready" if isinstance(payload, ScoreInput) else "scored"
        if cfg is None or client is None:
            return fallback(step, "Live demo is unconfigured.")
        if self.slot.locked():
            return fallback(step, "Another appointment is in progress.", delay=1)
        record = None
        if isinstance(payload, VerifyInput):
            record = self.receipts.get(payload.receipt_id)
            if record is None:
                return fallback("ready", "Demo receipt expired or unavailable.", 404)
            if record.outcome and record.outcome != payload.outcome:
                return fallback(step, "This receipt already has an attendance outcome.", 409)
            if record.result is not None:
                return JSONResponse(record.result)
            if record.verified is not None:
                step = "verified"
        if self.available_at > monotonic():
            return fallback(
                step,
                "Demo quota is cooling down.",
                429,
                math.ceil(self.available_at - monotonic()),
                record.verified if record else None,
            )
        async with self.slot:
            start = monotonic()
            try:
                if isinstance(payload, ScoreInput):
                    if self.axes is None:
                        self.axes = await self.call(partial(client.space_axes, cfg.space))
                    axes = self.axes
                    names = {
                        name: name if name in axes.factors else LEGACY_FACTORS[name] for name in FACTORS
                    }
                    wire_factors = {names[name]: value for name, value in payload.factors.items()}
                    if set(wire_factors) != set(axes.factors):
                        return fallback(step, "Live space factors differ from the demo contract.")
                    category = f"{payload.dealer}__{payload.service}"
                    if category not in axes.categories:
                        # Older spaces share one assessment bucket for specialist repairs.
                        bucket = {"express_maintenance": "oil_change", "recall_campaign": "recall"}.get(
                            payload.service, "diagnostic"
                        )
                        category = f"{payload.dealer}__{bucket}"
                    if category not in axes.categories:
                        return fallback(step, "This rooftop has no matching live service bucket.")
                    score = await self.call(
                        partial(
                            client.score,
                            cfg.space,
                            category,
                            wire_factors,
                            {"reference_id": payload.reference_id},
                            idempotency_key=payload.request_id,
                        )
                    )
                    step = "scored"
                    if score.category != category or score.action not in ACTIONS:
                        return fallback(step, "Live space axes differ from the demo contract.")
                    if score.receipt_id not in self.receipts:
                        before = await self.centroid(
                            category, score.action, score.revision, names["prior_show_rate"]
                        )
                        self.receipts[score.receipt_id] = Receipt(
                            payload, score.action, score.revision, before, category, wire_factors
                        )
                        if len(self.receipts) > 512:
                            self.receipts.popitem(last=False)
                    return JSONResponse(
                        dict(
                            replay=False,
                            last_step=step,
                            receipt_id=str(score.receipt_id),
                            action=score.action,
                            category=category,
                            confidence=score.confidence,
                            revision=score.revision,
                            ranked=[r.model_dump() for r in score.ranked],
                            elapsed_ms=round((monotonic() - start) * 1000, 1),
                        )
                    )
                rid = payload.receipt_id
                assert record is not None
                record.outcome = payload.outcome
                record.observed_at = record.observed_at or datetime.now(timezone.utc)
                result = record.verified
                if result is None:
                    result = await self.call(partial(client.verify_demo, cfg, rid, record))
                    record.verified = result
                step = "verified"
                gates = await self.call(partial(client.gate_demo, cfg.space))
                gate = next((g for g in gates.categories if g.category == record.category), None)
                if gate is None:
                    return fallback(step, "Category gate unavailable.", verified=result)
                factor = (
                    "prior_show_rate"
                    if "prior_show_rate" in record.wire_factors
                    else LEGACY_FACTORS["prior_show_rate"]
                )
                after = await self.centroid(record.category, record.action, result.revision, factor)
                before = record.before if result.revision == record.revision + int(result.learned) else None
                record.result = dict(
                    replay=False,
                    last_step="gate",
                    verdict=result.verdict,
                    learned=result.learned,
                    gate=gate.status,
                    before=before,
                    after=after,
                    revision=result.revision,
                    elapsed_ms=round((monotonic() - start) * 1000, 1),
                )
                return JSONResponse(record.result)
            except JMRateLimitError:
                return fallback(
                    step,
                    "Hosted request budget reached.",
                    429,
                    max(0, math.ceil(self.available_at - monotonic())),
                    record.verified if record else None,
                )
            except (JMError, TimeoutError, ConnectionError, ValidationError):
                return fallback(
                    step,
                    "Hosted request could not be confirmed.",
                    verified=record.verified if record else None,
                )


def from_env() -> Adapter:
    try:
        cfg = Config(
            UUID(os.environ["CDK_DEMO_SPACE_ID"]),
            os.environ["CDK_DEMO_TENANT_ID"],
            os.environ.get("CDK_DEMO_POLICY", "cdk-attendance"),
            os.environ.get("CDK_DEMO_KEY_ID", "demo"),
            Ed25519PrivateKey.from_private_bytes(
                bytes.fromhex(os.environ["CDK_DEMO_EVIDENCE_PRIVATE_KEY"])
            ),
        )
        key = os.environ["CDK_DEMO_API_KEY"].strip()
        if not key or not cfg.tenant:
            raise ValueError("Missing demo credentials")
        client = HostedDemo(
            api_key=key,
            base_url=os.environ.get("CDK_DEMO_JM_URL")
            or "http://127.0.0.1:" + os.getenv("PORT", "8000") + "/jm",
            timeout=3,
            max_retries=0,
        )
        client._http.client.event_hooks["response"].append(client.normalize_retry_after)
        return Adapter(cfg, client)
    except (KeyError, ValueError):
        return Adapter(None, None)


def create_app(adapter: Adapter | None = None, origin: str | None = None) -> CORSMiddleware:
    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    state = adapter or from_env()
    allowed = origin or os.getenv("CDK_DEMO_FRONTEND_ORIGIN") or "https://rgi.dakshineshwari.net"
    router = APIRouter(prefix="/cdk/live")

    async def dispatch(request: Request, payload: ScoreInput | VerifyInput) -> JSONResponse:
        if request.headers.get("origin") not in (None, allowed):
            return fallback("ready", "Origin unavailable.", 403)
        return await state.exchange(payload)

    @api.exception_handler(RequestValidationError)
    async def invalid(_: Request, __: RequestValidationError) -> JSONResponse:
        return fallback("ready", "Invalid demo fields.", 422)

    @router.post("/score")
    async def score(payload: ScoreInput, request: Request) -> JSONResponse:
        return await dispatch(request, payload)

    @router.post("/verify")
    async def verify(payload: VerifyInput, request: Request) -> JSONResponse:
        return await dispatch(request, payload)

    api.include_router(router)
    return CORSMiddleware(
        api, allow_origins=[allowed], allow_methods=["POST"], allow_headers=["Content-Type"]
    )


app = create_app()
