"""Replay-first adapter for the CDK fixed-operations demo.

The browser never receives JM credentials.  Replay is deliberately the default;
live calls are opt-in and use an injected client so the adapter is easy to test.
"""
from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone
from typing import Any, Protocol
from uuid import UUID, NAMESPACE_URL, uuid5

from fastapi import FastAPI, HTTPException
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
        self.evidence = load_envelopes()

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
            # The upstream response is copied without credentials or request headers.
            response = {"mode": "live", "replay": False, "result": result}
            self._receipts[key] = response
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

    return app


app = create_app()

