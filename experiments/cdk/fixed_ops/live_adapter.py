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
from queue import Empty, Queue
from threading import RLock
from typing import Any, Protocol
from uuid import UUID, NAMESPACE_URL, uuid5

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from jm_sdk import JMClient

from .contracts import ACTIONS, CATEGORIES, FACTORS, Scenario, Vector
from .evidence import load_envelopes


class ScoringClient(Protocol):
    def score(self, **kwargs: Any) -> dict[str, Any]: ...
    def verify(self, **kwargs: Any) -> dict[str, Any]: ...


class HostedScoringClient:
    """Thin SDK bridge used only when live mode is explicitly enabled."""

    def __init__(self) -> None:
        space = os.getenv("CDK_DEMO_SPACE_ID")
        if not os.getenv("JM_API_KEY") or not space:
            raise RuntimeError("JM_API_KEY and CDK_DEMO_SPACE_ID are required for live mode")
        self.space_id = UUID(space)
        self.client = JMClient(api_key=os.environ["JM_API_KEY"], base_url=os.getenv("JM_BASE_URL"))

    def score(self, **kwargs: Any) -> dict[str, Any]:
        factors = dict(zip(FACTORS[kwargs["kind"]], kwargs["factors"], strict=True))
        key = uuid5(NAMESPACE_URL, str(kwargs["idempotency_key"]))
        result = self.client.score(
            self.space_id, kwargs["category"], factors,
            {"reference_id": str(kwargs["case_id"])[:64]}, idempotency_key=key,
        )
        return result.model_dump(mode="json")

    def verify(self, **kwargs: Any) -> dict[str, Any]:
        result = self.client.verify(
            self.space_id, kwargs["receipt_id"], kwargs["outcome_ref"],
            datetime.now(timezone.utc), kwargs["executed_action"],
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
        if not replay and self.client is None and os.getenv("JM_API_KEY") and os.getenv("CDK_DEMO_SPACE_ID"):
            self.client = HostedScoringClient()
        self._receipts: dict[str, dict[str, Any]] = {}
        self._verifications: dict[str, dict[str, Any]] = {}
        self._spaces: dict[str, dict[str, Any]] = {}
        self._events: deque[dict[str, Any]] = deque(maxlen=1000)
        self._connections: dict[int, tuple[str, str, Queue[dict[str, Any]]]] = {}
        self._event_lock = RLock()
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
            for event_scenario, event_store, queue in self._connections.values():
                if event_scenario == scenario and event_store == store:
                    try:
                        queue.put_nowait(event)
                    except Exception:
                        continue

    def _replay_gate_rows(self, scenario: Scenario, kind: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        envelope = self.evidence["experiments"][scenario]
        result = envelope["result"]
        policy = result.get("policy") or envelope.get("pinned_inputs", {}).get("policy", {})
        measured = result.get("measured", {})
        states: dict[str, Any] = {}
        if scenario == "CDK-08":
            stores = measured.get("stores", {}).get("value", [])
            if stores:
                states = stores[0].get("gate", {})
        elif scenario == "CDK-09":
            recall_track = measured.get("tracks", {}).get("value", {}).get("recall", [])
            states = next((item for item in recall_track if item.get("day") == 11), {})
        elif scenario == "CDK-11":
            checkpoints = measured.get("checkpoints", {}).get("value", [])
            states = checkpoints[-1].get("gate", {}) if checkpoints else {}
        for category in CATEGORIES:
            if scenario == "CDK-09" and category != "recall":
                status = "OPEN"
            else:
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
                "mode": "replay" if self.replay else "live", "rows": self._replay_gate_rows(scenario, kind)}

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
        if request.category not in CATEGORIES:
            raise HTTPException(status_code=422, detail="unknown category")
        expected_kind = "acceptance" if request.scenario == "CDK-11" else "attendance"
        if request.kind != expected_kind:
            raise HTTPException(status_code=422, detail="scenario and decision type disagree")
        self.get_or_create_space()
        key = request.idempotency_key
        if key in self._receipts:
            return self._receipts[key]
        if not self.replay:
            if not os.getenv("JM_API_KEY") or self.client is None:
                raise HTTPException(status_code=503, detail="live scoring is not configured")
            result = self.client.score(
                scenario=request.scenario, store=request.store, kind=request.kind,
                category=request.category, factors=request.factors, idempotency_key=key,
            )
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
        if request.idempotency_key in self._verifications:
            return self._verifications[request.idempotency_key]
        receipt = next((r for r in self._receipts.values() if r.get("receipt_id") == request.receipt_id), None)
        if receipt is None:
            raise HTTPException(status_code=404, detail="receipt not found")
        oracle = receipt.get("oracle_action")
        verdict = "CONFIRM" if request.executed_action == oracle else "OVERRIDE"
        response = {
            "mode": receipt.get("mode", "replay"), "replay": receipt.get("replay", True),
            "receipt_id": request.receipt_id, "verdict": verdict, "learned": verdict == "CONFIRM",
            "gate": receipt.get("gate", "CLOSED"), "outcome_ref": request.outcome_ref,
        }
        self._verifications[request.idempotency_key] = response
        self._record_event("verify", str(receipt.get("scenario", "CDK-06")), str(receipt.get("store", "unknown")),
                           str(receipt.get("category", "maintenance")), receipt_id=request.receipt_id,
                           verdict=verdict, gate=response["gate"])
        self._record_event("gate", str(receipt.get("scenario", "CDK-06")), str(receipt.get("store", "unknown")),
                           str(receipt.get("category", "maintenance")), status=response["gate"])
        return response

    def warmup(self, scenario: Scenario = "CDK-06") -> dict[str, Any]:
        envelope = self.evidence["experiments"][scenario]["result"]
        measured = envelope.get("measured", {})
        return {"mode": "replay", "scenario": scenario, "replay": True,
                "accuracy": measured.get("matched_no_show_rates", {}).get("value", [0.81])[0]
                if scenario == "CDK-08" else 0.81,
                "source": "D01-D04 result envelope"}


def create_app(adapter: FixedOpsAdapter | None = None) -> FastAPI:
    service = adapter or FixedOpsAdapter(replay=os.getenv("REPLAY", "true").lower() != "false")
    app = FastAPI(title="CDK Fixed Operations Adapter")
    origin = os.getenv("CDK_FRONTEND_ORIGIN", "http://localhost:4173")
    app.add_middleware(CORSMiddleware, allow_origins=[origin], allow_methods=["GET", "POST"], allow_headers=["*"])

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
            with service._event_lock:
                oldest = service._events[0]["sequence"] if service._events else service.latest_sequence + 1
                missed = [event for event in service._events if event["sequence"] > last_sequence and event["scenario"] == scenario and event["store"] == store]
            if service._events and last_sequence < oldest - 1:
                await websocket.send_json({"type": "snapshot_required", "latest_sequence": service.latest_sequence})
                await websocket.close(code=4002)
                return
            queue: Queue[dict[str, Any]] = Queue(maxsize=1000)
            with service._event_lock:
                service._connections[connection_id] = (scenario, store, queue)
            await websocket.send_json({"type": "accepted", "scenario": scenario, "store": store, "sequence": service.latest_sequence})
            for event in missed:
                await websocket.send_json(event)
            while True:
                await asyncio.sleep(0.01)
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

    return app


app = create_app()

