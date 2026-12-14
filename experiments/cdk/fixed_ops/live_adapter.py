"""Replay-first adapter for the CDK fixed-operations demo.

The browser never receives JM credentials.  Replay is deliberately the default;
live calls are opt-in and use an injected client so the adapter is easy to test.
"""
from __future__ import annotations

import hashlib
import os
import asyncio
from collections import deque
from datetime import datetime, timezone
from queue import Empty, Full, Queue
from threading import Event, RLock
from typing import Any, Protocol
from uuid import UUID, NAMESPACE_URL, uuid5

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from starlette.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from jm_sdk.errors import JMConnectionError, JMTimeoutError, JMServerError, JMError
from jm_sdk import JMClient

from .contracts import ACTIONS, CATEGORIES, FACTORS, Scenario, Vector
from .evidence import load_envelopes


class ScoringClient(Protocol):
    def score(self, **kwargs: Any) -> dict[str, Any]: ...
    def verify(self, **kwargs: Any) -> dict[str, Any]: ...


class HostedScoringClient:
    """Thin SDK bridge used only when live mode is explicitly enabled."""

    def __init__(self) -> None:
        self.client = JMClient(api_key=os.environ["JM_API_KEY"], base_url=os.getenv("JM_BASE_URL"))
        self.spaces: dict[str, UUID] = {}
        self.lock = RLock()

    def probe(self) -> None:
        self.client.list_spaces(limit=1)

    def space(self, kind: str) -> UUID:
        with self.lock:
            if kind in self.spaces:
                return self.spaces[kind]
            variable = "CDK_DEMO_SPACE_ID" if kind == "attendance" else "CDK_ACCEPTANCE_SPACE_ID"
            pinned = os.getenv(variable)
            name = f"cdk-fixed-ops-{kind}"
            cursor = None
            while True:
                page = self.client.list_spaces(cursor=cursor)
                for item in page.items:
                    if (str(item.id) == pinned if pinned else item.config.name == name):
                        if (item.config.factors != list(FACTORS[kind]) or
                                item.config.actions != list(ACTIONS[kind]) or
                                not set(CATEGORIES).issubset(item.config.categories)):
                            raise HTTPException(409, "incompatible JM space axes")
                        self.spaces[kind] = item.id
                        return item.id
                cursor = page.next_cursor
                if not cursor:
                    break
            if pinned:
                raise HTTPException(503, "configured JM space unavailable")
            created = self.client.create_space(name, list(CATEGORIES), list(ACTIONS[kind]), list(FACTORS[kind]))
            self.spaces[kind] = created.id
            return created.id

    def score(self, **kwargs: Any) -> dict[str, Any]:
        factors = dict(zip(FACTORS[kwargs["kind"]], kwargs["factors"], strict=True))
        key = uuid5(NAMESPACE_URL, str(kwargs["idempotency_key"]))
        result = self.client.score(
            self.space(kwargs["kind"]), kwargs["category"], factors,
            {"reference_id": str(kwargs["case_id"])[:64]}, idempotency_key=key,
        )
        return result.model_dump(mode="json")

    def verify(self, **kwargs: Any) -> dict[str, Any]:
        result = self.client.verify(
            self.space(kwargs["kind"]), kwargs["receipt_id"], kwargs["outcome_ref"],
            kwargs["observed_at"], kwargs["executed_action"],
        )
        return result.model_dump(mode="json")


class ScoreInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Scenario
    store: str = Field(min_length=1, max_length=120)
    kind: str = Field(pattern="^(attendance|acceptance)$")
    category: str
    case_id: str = Field(min_length=1, max_length=160)
    idempotency_key: str = Field(min_length=1, max_length=240)
    factors: Vector


class VerifyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    receipt_id: str = Field(min_length=1, max_length=240)
    executed_action: str = Field(min_length=1, max_length=80)
    outcome_ref: str = Field(min_length=1, max_length=240)
    idempotency_key: str = Field(min_length=1, max_length=240)


class FixedOpsAdapter:
    """Small stateful adapter with deterministic replay and optional live mode."""

    def __init__(self, *, replay: bool = True, client: ScoringClient | None = None) -> None:
        self.replay = replay
        self.client = client
        if not replay and self.client is None and os.getenv("JM_API_KEY"):
            self.client = HostedScoringClient()
        self._receipts: dict[str, dict[str, Any]] = {}
        self._verifications: dict[str, dict[str, Any]] = {}
        self._spaces: dict[str, dict[str, Any]] = {}
        self._events: deque[dict[str, Any]] = deque(maxlen=1000)
        self._connections: dict[int, tuple[str, str, Queue[dict[str, Any]], Event]] = {}
        self._event_lock = RLock()
        self._write_lock = RLock()
        self._request_digests: dict[tuple[str, str], bytes] = {}
        self._observations: dict[str, datetime] = {}
        self._sequence = 0
        self.evidence = load_envelopes()

    @property
    def latest_sequence(self) -> int:
        return self._sequence

    def _record_event(self, event_type: str, scenario: str, store: str, category: str, **payload: Any) -> None:
        with self._event_lock:
            self._sequence += 1
            event = {
                "type": event_type,
                "sequence": self._sequence,
                "scenario": scenario,
                "store": store,
                "category": category,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "payload": payload,
            }
            # Keep the typed payload nested for forward compatibility, while
            # exposing the small event-specific fields at the wire level for
            # lightweight WebSocket consumers.
            event.update(payload)
            self._events.append(event)
            for event_scenario, event_store, queue, overflow in self._connections.values():
                if event_scenario == scenario and event_store == store:
                    try:
                        queue.put_nowait(event)
                    except Full:
                        overflow.set()

    def _replay_gate_rows(self, scenario: Scenario, kind: str, store: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        envelope = self.evidence["experiments"][scenario]
        result = envelope["result"]
        policy = result.get("policy") or envelope.get("pinned_inputs", {}).get("policy", {})
        measured = result.get("measured", {})
        states: dict[str, Any] = {}
        if scenario == "CDK-08":
            stores = measured.get("stores", {}).get("value", [])
            if stores:
                states = next((row["gate"] for row in stores if store in (row["store"], row["alias"])), {})
        elif scenario == "CDK-11":
            checkpoints = measured.get("checkpoints", {}).get("value", [])
            states = checkpoints[-1].get("gate", {}) if checkpoints else {}
        for category in CATEGORIES:
            if scenario == "CDK-09":
                track = measured["tracks"]["value"][category]
                states = next(row for row in track if row["day"] == 11)
            status = states.get("state", "CLOSED")
            rows.append({
                "category": category,
                "status": status if status in {"OPEN", "CLOSED"} else "CLOSED",
                "verified_count": int(states.get("verified", 0)),
                "accuracy": states.get("accuracy"),
                "threshold": float(policy.get("threshold", 0.75)),
                "last_transition": int(states.get("last_transition", 0)),
                "kind": kind,
            })
        return rows

    def gates(self, scenario: Scenario, store: str, kind: str = "attendance") -> dict[str, Any]:
        return {"schema_version": "fixed-ops/1", "scenario": scenario, "store": store,
                "mode": "replay", "rows": self._replay_gate_rows(scenario, kind, store)}

    def factor_ranking(self, scenario: Scenario, store: str) -> dict[str, Any]:
        factors = FACTORS["acceptance" if scenario == "CDK-11" else "attendance"]
        rows = [{"factor": factor, "strength": 0.0, "support": 0} for factor in factors]
        unavailable = True
        if scenario == "CDK-08":
            stores = self.evidence["experiments"][scenario]["result"].get("measured", {}).get("stores", {}).get("value", [])
            selected = next((item for item in stores if item.get("store") == store or item.get("alias") == store), None)
            if selected:
                rows = [{"factor": item["factor"], "strength": item["strength"], "support": item["support"]}
                        for item in selected.get("factor_importance", [])]
                unavailable = False
        return {"schema_version": "fixed-ops/1", "scenario": scenario, "store": store,
                "factors": rows, "unavailable": unavailable, "source": "D01-D04 result envelope"}

    def ledger(self, store: str, period: str, category: str | None = None,
               cursor: str | None = None, limit: int = 15) -> dict[str, Any]:
        if store != "callahan/central" or period != "2026-12":
            raise HTTPException(404, "no ledger fixture for this store and period")
        if not 1 <= limit <= 100:
            raise HTTPException(status_code=422, detail="limit must be between 1 and 100")
        try:
            offset = max(0, int(cursor or "0"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="cursor must be an integer") from exc
        raw = self.evidence["experiments"]["CDK-10"]["result"].get("measured", {}).get("rows", {}).get("value", [])
        selected = [row for row in raw if category is None or row.get("category") == category]
        page = selected[offset:offset + limit]
        rows = [{
            "receipt_id": row.get("receipt"), "date": row.get("date"), "category": row.get("category"),
            "action": row.get("action"), "verification_state": row.get("verification"),
            "outcome": row.get("outcome"), "gross_cents": row.get("gross_cents", 0),
            "fee_cents": row.get("fee_cents", 0), "net_cents": row.get("net_cents", 0),
            "attribution_method": row.get("attribution"),
        } for row in page]
        next_cursor = str(offset + limit) if offset + limit < len(selected) else None
        result = self.evidence["experiments"]["CDK-10"]["result"]
        catalog = result.get("catalog", {})
        metric = lambda name, default: catalog.get(name, {}).get("value", default)
        return {"schema_version": "fixed-ops/1", "store": store, "period": period,
                "cursor": next_cursor, "rows": rows, "summary": {
                    "total_eligible": int(metric("eligible", 0)),
                    "holdout_count": int(metric("holdout", 0)),
                    "scored_count": int(metric("scored", 0)),
                    "total_gross": int(metric("gross_cents", 0)),
                    "total_fee": int(metric("fee_cents", 0)),
                    "total_net": int(metric("net_cents", 0)),
                }}

    def snapshot(self) -> dict[str, Any]:
        return {"schema_version": "fixed-ops/1", "active_spaces": list(self._spaces.values()),
                "receipt_count": len(self._receipts), "verification_count": len(self._verifications),
                "latest_sequence": self.latest_sequence, "mode": "replay" if self.replay else "live"}

    def get_or_create_space(self, name: str = "cdk-fixed-ops") -> dict[str, Any]:
        if name not in self._spaces:
            self._spaces[name] = {
                "name": name,
                "categories": list(CATEGORIES),
                "attendance_actions": list(ACTIONS["attendance"]),
                "acceptance_actions": list(ACTIONS["acceptance"]),
                "attendance_factors": list(FACTORS["attendance"]),
                "acceptance_factors": list(FACTORS["acceptance"]),
            }
        return self._spaces[name]

    @staticmethod
    def _oracle(scenario: str, kind: str) -> str:
        if kind == "acceptance" or scenario == "CDK-11":
            return "stage_parts_now" if scenario == "CDK-11" else ACTIONS["acceptance"][0]
        return "offer_better_slot" if scenario == "CDK-06" else "extra_confirm"

    def score(self, request: ScoreInput) -> dict[str, Any]:
        with self._write_lock:
            return self._score(request)

    def _bind_request_key(self, request: ScoreInput | VerifyInput) -> None:
        key = (type(request).__name__, request.idempotency_key)
        digest = hashlib.sha256(request.model_dump_json().encode()).digest()
        if self._request_digests.setdefault(key, digest) != digest:
            raise HTTPException(409, "idempotency key already bound to a different request")

    def _score(self, request: ScoreInput) -> dict[str, Any]:
        if request.category not in CATEGORIES:
            raise HTTPException(status_code=422, detail="unknown category")
        expected_kind = "acceptance" if request.scenario == "CDK-11" else "attendance"
        if request.kind != expected_kind:
            raise HTTPException(status_code=422, detail="scenario and decision type disagree")
        self.get_or_create_space()
        self._bind_request_key(request)
        key = request.idempotency_key
        if key in self._receipts:
            return self._receipts[key]
        result = None
        if not self.replay and self.client is not None:
            try:
                result = self.client.score(
                    scenario=request.scenario, store=request.store, kind=request.kind,
                    category=request.category, case_id=request.case_id, factors=request.factors,
                    idempotency_key=key,
                )
            except (JMConnectionError, JMTimeoutError, JMServerError):
                pass  # Return a separate replay receipt for this request.
        if result is not None:
            receipt_id = result.get("receipt_id") or result.get("id")
            recommended = result.get("action") or result.get("recommended")
            # The upstream response is copied without credentials or request headers.
            response = {"mode": "live", "replay": False, "result": result,
                        "scenario": request.scenario, "store": request.store,
                        "category": request.category, "receipt_id": receipt_id,
                        "recommended": recommended, "oracle_action": recommended,
                        "gate": result.get("gate", "CLOSED")}
            self._receipts[key] = response
            self._record_event("score", request.scenario, request.store, request.category,
                               receipt_id=receipt_id, recommended=recommended)
            return response
        digest = hashlib.sha256(f"{request.scenario}|{request.store}|{request.case_id}|{key}".encode()).hexdigest()
        actions = ACTIONS[request.kind]
        oracle = self._oracle(request.scenario, request.kind)
        measured = self.evidence["experiments"][request.scenario]["result"]["measured"]
        if request.scenario == "CDK-06":
            bookings = measured["same_booking"]["value"]
            sample = next((r for r in bookings if r["case_id"] == request.case_id), bookings[0])
            oracle = sample["seeded"]["action"]
        elif request.scenario == "CDK-11":
            aliases = measured["aliases"]["value"]
            sample = next((r for r in aliases if r["flag"] == request.case_id), aliases[0])
            oracle = sample["action"]
        ranked = [{"action": action, "confidence": round(1 / len(actions), 6)} for action in actions]
        response = {
            "mode": "replay", "replay": True, "receipt_id": "replay-" + digest,
            "scenario": request.scenario, "store": request.store, "category": request.category,
            "recommended": oracle, "oracle_action": oracle, "ranked": ranked,
            "gate": "CLOSED", "factors": list(request.factors), "source": "D01-D04 fixed-ops envelope",
        }
        self._receipts[key] = response
        self._record_event("score", request.scenario, request.store, request.category,
                           receipt_id=response["receipt_id"], recommended=oracle)
        return response

    def verify(self, request: VerifyInput) -> dict[str, Any]:
        with self._write_lock:
            return self._verify(request)

    def _verify(self, request: VerifyInput) -> dict[str, Any]:
        receipt = next((r for r in self._receipts.values() if r.get("receipt_id") == request.receipt_id), None)
        if receipt is None:
            raise HTTPException(status_code=404, detail="receipt not found")
        kind = "acceptance" if receipt["scenario"] == "CDK-11" else "attendance"
        if request.executed_action not in ACTIONS[kind]:
            raise HTTPException(422, "unknown executed action")
        self._bind_request_key(request)
        if request.idempotency_key in self._verifications:
            return self._verifications[request.idempotency_key]
        oracle = receipt.get("oracle_action")
        verdict = "CONFIRM" if request.executed_action == oracle else "OVERRIDE"
        response = {
            "mode": receipt.get("mode", "replay"), "replay": receipt.get("replay", True),
            "receipt_id": request.receipt_id, "verdict": verdict, "learned": verdict == "CONFIRM",
            "gate": receipt.get("gate", "CLOSED"), "outcome_ref": request.outcome_ref,
        }
        if receipt["mode"] == "live" and self.client is not None:
            try:
                upstream = self.client.verify(
                    observed_at=self._observations.setdefault(request.idempotency_key, datetime.now(timezone.utc)),
                    **request.model_dump(), kind=kind,
                )
            except (JMConnectionError, JMTimeoutError, JMServerError) as exc:
                raise HTTPException(503, "JM verification pending") from exc
            verdict = upstream["verdict"]
            response.update(verdict=verdict, learned=upstream["learned"], gate=upstream.get("gate", receipt["gate"]))
        self._verifications[request.idempotency_key] = response
        self._record_event("verify", str(receipt.get("scenario", "CDK-06")), str(receipt.get("store", "unknown")),
                           str(receipt.get("category", "maintenance")), receipt_id=request.receipt_id,
                           verdict=verdict, gate=response["gate"])
        self._record_event("gate", str(receipt.get("scenario", "CDK-06")), str(receipt.get("store", "unknown")),
                           str(receipt.get("category", "maintenance")), status=response["gate"])
        return response

    def warmup(self, scenario: Scenario = "CDK-06") -> dict[str, Any]:
        kind = "acceptance" if scenario == "CDK-11" else "attendance"
        if isinstance(self.client, HostedScoringClient) and not self.replay:
            try:
                return {"mode": "live", "scenario": scenario, "replay": False,
                        "space_id": str(self.client.space(kind))}
            except (JMConnectionError, JMTimeoutError, JMServerError):
                pass
        self.get_or_create_space()
        baseline = self.evidence["experiments"]["CDK-06"]["result"]["catalog"]["group_attendance_rate"]
        return {"mode": "replay", "scenario": scenario, "replay": True, "accuracy": baseline["value"],
                "metric": "modeled fleet attendance baseline", "source": baseline["source"]}

    def health(self) -> dict[str, str]:
        status = "disabled" if self.replay else "unconfigured"
        if not self.replay and isinstance(self.client, HostedScoringClient):
            try:
                self.client.probe()
                status = "reachable"
            except JMError:
                status = "unavailable"
        return {"adapter": "ok", "jm": status}


def create_app(adapter: FixedOpsAdapter | None = None) -> CORSMiddleware:
    service = adapter or FixedOpsAdapter(replay=os.getenv("REPLAY", "true").lower() != "false")
    app = FastAPI(title="CDK Fixed Operations Adapter")
    origin = os.getenv("CDK_FRONTEND_ORIGIN", "http://localhost:4173")
    if origin == "*":
        raise ValueError("CDK_FRONTEND_ORIGIN must be an explicit origin")

    app.get("/cdk/live/fixed-ops/health")(service.health)

    @app.post("/cdk/live/fixed-ops/score")
    def score(request: ScoreInput) -> dict[str, Any]:
        return service.score(request)

    @app.post("/cdk/live/fixed-ops/verify")
    def verify(request: VerifyInput) -> dict[str, Any]:
        return service.verify(request)

    @app.post("/cdk/live/fixed-ops/warmup")
    def warmup(scenario: Scenario = "CDK-06") -> dict[str, Any]:
        return service.warmup(scenario)

    @app.get("/cdk/live/fixed-ops/spaces")
    def spaces() -> dict[str, Any]:
        return {"spaces": list(service._spaces.values())}

    @app.get("/cdk/live/fixed-ops/gates")
    def gates(scenario: Scenario, store: str = Query(min_length=1, max_length=120),
              kind: str = Query("attendance", pattern="^(attendance|acceptance)$")) -> dict[str, Any]:
        expected = "acceptance" if scenario == "CDK-11" else "attendance"
        if kind != expected:
            raise HTTPException(status_code=422, detail="scenario and decision type disagree")
        return service.gates(scenario, store, kind)

    @app.get("/cdk/live/fixed-ops/factor-ranking")
    def factor_ranking(scenario: Scenario, store: str = Query(min_length=1, max_length=120)) -> dict[str, Any]:
        return service.factor_ranking(scenario, store)

    @app.get("/cdk/live/fixed-ops/ledger")
    def ledger(store: str = Query(min_length=1, max_length=120), period: str = Query(min_length=1, max_length=20),
               category: str | None = None, cursor: str | None = None,
               limit: int = Query(15, ge=1, le=100)) -> dict[str, Any]:
        return service.ledger(store, period, category, cursor, limit)

    @app.get("/cdk/live/fixed-ops/snapshot")
    def snapshot() -> dict[str, Any]:
        return service.snapshot()

    @app.websocket("/cdk/live/fixed-ops/events")
    async def events(websocket: WebSocket) -> None:
        allowed = os.getenv("CDK_FRONTEND_ORIGIN", "http://localhost:4173")
        if websocket.headers.get("origin") != allowed:
            await websocket.close(code=4001)
            return
        await websocket.accept()
        connection_id = id(websocket)
        try:
            try:
                initial = await websocket.receive_json()
                if not isinstance(initial, dict):
                    raise ValueError
                scenario = initial.get("scenario")
                store = initial.get("store")
                last_sequence = int(initial.get("last_sequence", 0) or 0)
                if scenario not in {"CDK-06", "CDK-08", "CDK-09", "CDK-10", "CDK-11"} or not isinstance(store, str) or not store.strip() or last_sequence < 0:
                    raise ValueError
            except (ValueError, TypeError, KeyError, WebSocketDisconnect):
                await websocket.close(code=4001)
                return
            queue: Queue[dict[str, Any]] = Queue(maxsize=1000)
            overflow = Event()
            with service._event_lock:
                sequence = service.latest_sequence
                oldest = service._events[0]["sequence"] if service._events else sequence + 1
                expired = last_sequence < oldest - 1 or last_sequence > sequence
                missed = [event for event in service._events if event["sequence"] > last_sequence
                          and event["scenario"] == scenario and event["store"] == store]
                if not expired:
                    service._connections[connection_id] = (scenario, store, queue, overflow)
            if expired:
                await websocket.send_json({"type": "snapshot_required", "latest_sequence": sequence})
                await websocket.close(code=4002)
                return
            await websocket.send_json({"type": "accepted", "scenario": scenario, "store": store, "sequence": sequence})
            for event in missed:
                await websocket.send_json(event)
            while True:
                try:
                    message = await asyncio.wait_for(websocket.receive(), timeout=0.05)
                    if message["type"] == "websocket.disconnect":
                        return
                except asyncio.TimeoutError:
                    pass
                if overflow.is_set():
                    await websocket.send_json({"type": "snapshot_required", "latest_sequence": service.latest_sequence})
                    await websocket.close(code=4002)
                    return
                while True:
                    try:
                        await websocket.send_json(queue.get_nowait())
                    except Empty:
                        break
        except (WebSocketDisconnect, RuntimeError):
            return
        finally:
            with service._event_lock:
                service._connections.pop(connection_id, None)

    return CORSMiddleware(app, allow_origins=[origin], allow_methods=["GET", "POST"], allow_headers=["Content-Type"])


app = create_app()

