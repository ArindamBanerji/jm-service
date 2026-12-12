"""Server-side Trmeric demo. Run uvicorn experiments.trmeric.live_adapter:app --port 8040."""

from __future__ import annotations

import logging
import os
import ssl
import sys
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import partial
from threading import RLock
from typing import Annotated, Any, AsyncIterator
from uuid import UUID, uuid4

import httpx
import numpy as np
from fastapi import APIRouter, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from graph_attention_engine.hosted import JMClient
from graph_attention_engine.hosted.errors import JMValidationError
from pydantic import BaseModel, ConfigDict, Field, model_validator

from experiments.trmeric import eval_harness as h
from experiments.trmeric.demo_data import Portfolio, Row

SLOTS = ["rank_one", "rank_two", "rank_three", "rank_four"]
SPACE = "trmeric-portfolio-demo-v1"
log = logging.getLogger(__name__)


class ScoreBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enterprise: str
    initiative_id: str
    factors: dict[
        str, Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)]
    ]

    @model_validator(mode="after")
    def axes(self) -> ScoreBody:
        if set(self.factors) != set(h.FACTORS):
            raise ValueError("Supply all six named portfolio factors")
        return self


class VerifyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    receipt_id: UUID
    executed_action: str


def bucket(enterprise: str, category: str) -> str:
    return f"{enterprise}_{category}"


def make_client() -> JMClient:
    client = JMClient(base_url=os.getenv("TRMERIC_JM_URL") or h.BASE_URL, timeout=8, max_retries=1)
    if sys.platform == "win32":
        # The SDK has no TLS context parameter. Use Windows' trusted issuers
        # on this client's transport only, preserving its auth and timeout.
        original = client._http.client
        try:
            client._http.client = httpx.Client(
                base_url=original.base_url,
                headers=original.headers,
                timeout=original.timeout,
                verify=ssl.create_default_context(),
            )
        finally:
            original.close()
    return client


class Demo:
    def __init__(self) -> None:
        self.data = Portfolio()
        self.lock = RLock()
        self.client: JMClient | None = None
        self.space_id: str | None = None
        self.live = False
        self.receipts: OrderedDict[str, Row] = OrderedDict()
        self.latest: dict[str, Row] = {}
        self.live_gates: dict[str, str] = {}

    def start(self) -> None:
        if os.getenv("TRMERIC_REPLAY") == "1" or not os.getenv("JM_API_KEY"):
            return
        try:
            self.client = make_client()
            cats = [bucket(e, c) for e in h.ENTERPRISES for c in h.ACTIONS]
            prior = (
                np.stack(
                    [
                        self.data.model.centroids[e, c]
                        for e in h.ENTERPRISES
                        for c in h.ACTIONS
                    ]
                )
                .ravel()
                .tolist()
            )
            space = next(
                (s for s in self.client.list_spaces().items if s.config.name == SPACE),
                None,
            )
            if space is None:
                space = self.client.create_space(
                    SPACE,
                    cats,
                    SLOTS,
                    list(h.FACTORS),
                    oracle_policy="reported",
                    prior=prior,
                )
            elif (
                space.config.categories != cats
                or space.config.actions != SLOTS
                or space.config.factors != list(h.FACTORS)
                or space.config.prior != prior
                or space.config.oracle_policy != "reported"
            ):
                raise ValueError("Existing demo space has incompatible axes or prior")
            self.space_id = str(space.id)
            gates = self.client.gate(self.space_id).categories
            self.live_gates = {g.category: g.status for g in gates}
            # Resume an interrupted warm-up within each independent category.
            already = {g.category: g.verified for g in gates}
            for row in self.data.warm:
                key = bucket(row["enterprise"], row["category"])
                if already.get(key, 0):
                    already[key] -= 1
                    continue
                scored = self.client.score(
                    self.space_id,
                    key,
                    row["factors"],
                    {"reference_id": f"warm-{row['id']}"},
                )
                result = self.hosted_verify(
                    str(scored.receipt_id),
                    row["category"],
                    row["oracle_action"],
                    {"observed_at": datetime.now(timezone.utc)},
                )
                self.live_gates[key] = result.gate.status
            self.live = True
        except Exception as exc:
            log.warning(
                "JM startup unavailable (%s); using recorded portfolio",
                type(exc).__name__,
            )

    def hosted_verify(self, rid: str, category: str, action: str, record: Row) -> Any:
        assert self.client is not None and self.space_id is not None
        # Canonical UUID suffix and stable observation time make retries idempotent.
        args = (self.space_id, rid, f"trmeric_{rid}")
        slot = SLOTS[h.ACTIONS[category].index(action)]
        try:
            return self.client.verify(*args, record["observed_at"], slot)
        except JMValidationError as exc:
            if exc.body != {"detail": "Observation time is invalid"}:
                raise
        time.sleep(1.1)
        clock = self.client._http.client.get(
            "/health", params={"clock": time.time_ns()}
        )
        clock.raise_for_status()
        record["observed_at"] = parsedate_to_datetime(clock.headers["Date"])
        return self.client.verify(*args, record["observed_at"], slot)

    def require_enterprise(self, name: str) -> None:
        if name not in h.ENTERPRISES:
            raise HTTPException(404, "Unknown enterprise")

    def conservation(self, name: str) -> Row:
        self.require_enterprise(name)
        if self.live:
            return {
                "enterprise": name,
                "source": "Hosted JM",
                "categories": {
                    c: self.live_gates.get(bucket(name, c), "CLOSED") for c in h.ACTIONS
                },
            }
        source = (
            "EX-4 pre-stall gates"
            if name == "NovaTech"
            else "EX-1 held-out evidence, seed 42"
        )
        return {
            "enterprise": name,
            "source": source,
            "categories": self.data.gates[name],
        }

    def enterprises(self) -> list[Row]:
        result = []
        with self.lock:
            for name in h.ENTERPRISES:
                rows = [r for r in self.data.rows.values() if r["enterprise"] == name]
                gates = self.conservation(name)
                first = rows[0]
                score = self.latest.get(first["id"]) or self.replay(first)
                result.append(
                    dict(
                        name=name,
                        count=len(rows),
                        gate_status=gates["categories"],
                        gate_source=gates["source"],
                        top_factor=next((rank["factor"] for rank in self.data.ranks.get(name, [])), "Unavailable"),
                        accuracy=self.data.accuracy[name],
                        tango=dict(
                            confidence=score["confidence"],
                            gate=gates["categories"][first["category"]],
                            initiative=first["label"],
                            mode=score["mode"],
                        ),
                    )
                )
        return result

    def replay(self, row: Row) -> Row:
        p = self.data.model.predict(row)
        return {
            "action": p.action,
            "confidence": p.confidence,
            "probabilities": dict(zip(h.ACTIONS[row["category"]], p.probabilities)),
            "mode": "replay",
        }

    def score(self, body: ScoreBody) -> Row:
        row = self.data.rows.get(body.initiative_id)
        if not row or row["enterprise"] != body.enterprise:
            raise HTTPException(
                404, "Initiative does not belong to the selected enterprise"
            )
        row = dict(row, factors=body.factors)
        c = row["category"]
        rid = str(uuid4())
        result = self.replay(row)
        if self.live and self.client and self.space_id:
            try:
                s = self.client.score(
                    self.space_id,
                    bucket(body.enterprise, c),
                    body.factors,
                    {"reference_id": row["id"]},
                )
                result = {
                    "action": h.ACTIONS[c][SLOTS.index(s.action)],
                    "confidence": s.confidence,
                    "mode": "live",
                    "probabilities": {
                        h.ACTIONS[c][SLOTS.index(entry.action)]: entry.probability
                        for entry in s.ranked
                    },
                }
                rid = str(s.receipt_id)
            except Exception as exc:
                log.warning(
                    "JM scoring unavailable (%s); switching to replay",
                    type(exc).__name__,
                )
                self.live = False
        result["receipt_id"] = rid
        self.receipts[rid] = {"row": row, "score": result}
        if len(self.receipts) > 2048:
            self.receipts.popitem(last=False)
        self.latest[row["id"]] = {
            k: result[k] for k in ("action", "confidence", "mode", "probabilities")
        }
        self.latest[row["id"]]["factors"] = body.factors
        return result

    def verify(self, body: VerifyBody) -> Row:
        rid = str(body.receipt_id)
        receipt = self.receipts.get(rid)
        if receipt is None:
            raise HTTPException(404, "Unknown or expired demo receipt")
        row = receipt["row"]
        c, e = row["category"], row["enterprise"]
        actions = h.ACTIONS[c]
        if body.executed_action not in actions:
            raise HTTPException(422, "Action is ineligible for this category")
        if (
            receipt.setdefault("executed_action", body.executed_action)
            != body.executed_action
        ):
            raise HTTPException(
                409, "A different action has been submitted for this receipt"
            )
        if "verification" in receipt:
            return dict(receipt["verification"])
        mode = receipt["score"]["mode"]
        if mode == "live":
            receipt.setdefault("observed_at", datetime.now(timezone.utc))
            try:
                v = self.hosted_verify(rid, c, body.executed_action, receipt)
            except Exception as exc:
                raise HTTPException(
                    503, "JM verification unavailable. Retry this receipt."
                ) from exc
            self.live_gates[bucket(e, c)] = v.gate.status
            result = dict(
                verified=True,
                mode=mode,
                learned=v.learned,
                revision=v.revision,
                centroid_delta=None,
            )
        else:
            # Illustrate one local update without changing the recorded replay for other viewers.
            scorer = deepcopy(self.data.model.spaces[e, c])
            actual = actions.index(body.executed_action)
            predicted = actions.index(receipt["score"]["action"])
            before = scorer.mu[0].copy()
            scorer.update(
                h.vector(row), 0, predicted, predicted == actual, gt_action_index=actual
            )
            shift = scorer.mu[0] - before
            result = dict(
                verified=True,
                mode=mode,
                learned=bool(np.any(shift)),
                revision=None,
                centroid_delta=float(np.linalg.norm(shift)),
                before=before[actual].tolist(),
                after=scorer.mu[0, actual].tolist(),
            )
        receipt["verification"] = result
        return result


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        demo = Demo()
        demo.start()
        application.state.demo = demo
        try:
            yield
        finally:
            if demo.client:
                demo.client.close()

    app = FastAPI(title="Trmeric portfolio demo", lifespan=lifespan)
    app.add_middleware(partial(GZipMiddleware, minimum_size=1024))

    if origin := os.getenv("TRMERIC_FRONTEND_ORIGIN"):
        app.add_middleware(partial(CORSMiddleware, allow_origins=[origin],
                                   allow_methods=["GET", "POST"], allow_headers=["Content-Type"]))
    routes = APIRouter()

    def state() -> Demo:
        return app.state.demo

    @routes.get("/health")
    def health() -> Row:
        d = state()
        return dict(
            status="ok",
            mode="live" if d.live else "replay",
            jm_available=d.live,
            space_id=d.space_id if d.live else None,
            enterprises_loaded=len(h.ENTERPRISES),
        )

    @routes.get("/enterprises")
    def enterprises() -> list[Row]:
        d = state()
        return d.enterprises()

    @routes.get("/enterprises/{name}/initiatives")
    def initiatives(
        name: str,
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=150)] = 25,
    ) -> Row:
        d = state()
        d.require_enterprise(name)
        rows = [r for r in d.data.rows.values() if r["enterprise"] == name]
        with d.lock:
            items = [
                {k: r[k] for k in ("id", "label", "category", "factors", "text")}
                | (d.latest.get(r["id"]) or d.replay(r))
                for r in rows[offset : offset + limit]
            ]
        return dict(
            total=len(rows),
            offset=offset,
            items=items,
            factors=h.FACTORS,
            actions=h.ACTIONS,
        )

    @routes.post("/score")
    def score(body: ScoreBody) -> Row:
        with state().lock:
            return state().score(body)

    @routes.post("/verify")
    def verify(body: VerifyBody) -> Row:
        with state().lock:
            return state().verify(body)

    @routes.get("/conservation/{name}")
    def conservation(name: str) -> Row:
        return state().conservation(name)

    @routes.get("/factor-importance/{name}")
    def importance(name: str) -> Row:
        state().require_enterprise(name)
        return {
            "enterprise": name,
            "source": "EX-2",
            "ranking": state().data.ranks[name],
        }

    @routes.get("/propagation/simulate")
    def simulate(stalled_initiative_id: str | None = None) -> Row:
        result = state().data.stall
        if (
            stalled_initiative_id is not None
            and stalled_initiative_id != result["root"]["id"]
        ):
            raise HTTPException(422, "EX-4 simulates the SAP migration root")
        return result

    @routes.get("/transfer/comparison")
    def transfer() -> Row:
        return {"source": "EX-5", "series": state().data.transfer}

    @routes.get("/experiments/summary")
    def summary() -> Row:
        return state().data.summary

    app.include_router(routes, prefix="/trmeric/api")
    app.include_router(routes, prefix="/api", include_in_schema=False)
    return app


app = create_app()
