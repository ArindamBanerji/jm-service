"""Live JM adapter for the Score & Watch Hugging Face demo."""

from __future__ import annotations

import hashlib
import logging
import os
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from functools import partial
from threading import RLock
from typing import Any, AsyncIterator, Callable
from uuid import UUID, uuid4

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from gae import ProfileScorer, build_profile_scorer
from jm_sdk import JMClient
from pydantic import BaseModel, ConfigDict, Field


ROOT = Path(__file__).resolve().parents[3]
DATA_PATH = ROOT / "synthetic_clinical_200.json"
REPLAY_PATH = ROOT / "experiments" / "je-demo" / "replay_data.json"
FRONTEND_DIST = Path(__file__).resolve().parent / "frontend" / "dist"
LOG = logging.getLogger("je-demo")
CATEGORIES = ("abdominal", "chest_pain", "neurological", "respiratory")
ACTIONS = ("discharge", "monitor", "escalate", "refer_specialist")
FACTORS = tuple(f"factor_{index}" for index in range(6))
SPACE_PREFIX = "je-demo-"


def _read_json(path: Path) -> Any:
    import json

    return json.loads(path.read_text(encoding="utf-8"))


def _case_order() -> list[dict[str, Any]]:
    replay = _read_json(REPLAY_PATH)
    clinical = {row["id"]: row for row in _read_json(DATA_PATH)}
    cases: list[dict[str, Any]] = []
    for row in replay["decisions"]:
        source = clinical[row["source_case_id"]]
        cases.append(
            {
                "case_index": int(row["decision"]) - 1,
                "case_id": int(row["case_id"]),
                "source_case_id": row["source_case_id"],
                "category": source["category"],
                "category_name": row["category_name"],
                "description": row["description"],
                "factors": [float(value) for value in source["gt_factors"]],
                "ground_truth_action": row["ground_truth_action"],
                "replay": row,
            }
        )
    return cases


CASES = _case_order()


def _centroids() -> dict[str, dict[str, list[float]]]:
    sums: defaultdict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0] * len(FACTORS))
    counts: defaultdict[tuple[str, str], int] = defaultdict(int)
    for case in _read_json(DATA_PATH):
        key = (case["category"], case["physician_action"])
        for index, value in enumerate(case["gt_factors"]):
            sums[key][index] += float(value)
        counts[key] += 1
    result: dict[str, dict[str, list[float]]] = {}
    category_means: dict[str, list[float]] = {}
    for category in CATEGORIES:
        rows = [case for case in _read_json(DATA_PATH) if case["category"] == category]
        category_means[category] = [
            sum(float(row["gt_factors"][i]) for row in rows) / len(rows)
            for i in range(len(FACTORS))
        ]
    for category in CATEGORIES:
        result[category] = {}
        for action in ACTIONS:
            key = (category, action)
            if counts[key]:
                result[category][action] = [value / counts[key] for value in sums[key]]
            else:
                result[category][action] = category_means[category]
    return result


CENTROIDS = _centroids()


def _new_frozen_scorer() -> ProfileScorer:
    scorer = build_profile_scorer(
        list(CATEGORIES),
        list(ACTIONS),
        deepcopy(CENTROIDS),
        n_factors=len(FACTORS),
        factors=list(FACTORS),
        load_backend=False,
    )
    scorer.freeze()
    return scorer


def make_client() -> JMClient:
    return JMClient(
        api_key=os.getenv("JM_API_KEY"),
        base_url=os.getenv("JM_BASE_URL", "https://dlj.dakshineshwari.net/jm"),
        timeout=8,
        max_retries=1,
    )


class InitInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    space_id: str = Field(min_length=1, max_length=80)
    case_index: int = Field(ge=0, lt=60)


class VerifyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    space_id: str = Field(min_length=1, max_length=80)
    case_index: int = Field(ge=0, lt=60)
    decision_id: str = Field(min_length=1, max_length=120)


class ResetInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    space_id: str | None = Field(default=None, max_length=80)


class Session:
    def __init__(self, space_id: str, client: JMClient | None, live: bool) -> None:
        self.space_id = space_id
        self.client = client
        self.live = live
        self.frozen = _new_frozen_scorer()
        self.scores: dict[int, dict[str, Any]] = {}
        self.verified: set[int] = set()
        self.gate = "CLOSED"
        self.lock = RLock()

    @property
    def mode(self) -> str:
        return "live" if self.live else "replay"

    def close(self) -> None:
        if self.client is not None:
            self.client.close()

    def case(self, index: int) -> dict[str, Any]:
        if not 0 <= index < len(CASES):
            raise HTTPException(422, "case_index must be between 0 and 59")
        case = CASES[index]
        return {key: case[key] for key in ("case_index", "case_id", "source_case_id", "category", "category_name", "description")}

    def _replay_score(self, index: int) -> dict[str, Any]:
        row = CASES[index]["replay"]
        return {
            "decision_id": f"replay-{self.space_id}-{index}",
            "jm_recommendation": row["learning_recommendation"],
            "frozen_recommendation": row["frozen_recommendation"],
            "ground_truth": row["ground_truth_action"],
            "mode": "replay",
        }

    def _accuracies(self) -> tuple[float | None, float | None]:
        if not self.scores:
            return None, None
        frozen = sum(bool(row["frozen_correct"]) for row in self.scores.values()) / len(self.scores)
        jm = sum(bool(row["jm_correct"]) for row in self.scores.values()) / len(self.scores)
        return frozen, jm

    def _score_live(self, index: int) -> dict[str, Any]:
        assert self.client is not None
        case = CASES[index]
        result = self.client.score(
            self.space_id,
            case["category"],
            dict(zip(FACTORS, case["factors"], strict=True)),
            {"reference_id": f"je-case-{index}"},
        )
        return {
            "decision_id": str(result.receipt_id),
            "jm_recommendation": result.action,
            "frozen_recommendation": None,
            "ground_truth": case["ground_truth_action"],
            "mode": "live",
        }

    def score(self, index: int) -> dict[str, Any]:
        with self.lock:
            if index in self.scores:
                return self._response(index)
            case = CASES[index]
            if self.live and self.client is not None:
                try:
                    result = self._score_live(index)
                except Exception as exc:
                    LOG.warning("JM score unavailable (%s); switching session to replay", type(exc).__name__)
                    self.live = False
                    result = self._replay_score(index)
            else:
                result = self._replay_score(index)
            frozen_result = self.frozen.score(np.asarray(case["factors"], dtype=np.float64), category_index=CATEGORIES.index(case["category"]))
            frozen_action = ACTIONS[frozen_result.action_index]
            # Replay is the deterministic, precomputed development cohort. Keep
            # both arms identical to replay_data.json when JM is unavailable;
            # the in-process scorer remains active for live comparisons.
            if result["mode"] == "replay":
                frozen_action = case["replay"]["frozen_recommendation"]
            result["frozen_recommendation"] = frozen_action
            result["frozen_correct"] = frozen_action == result["ground_truth"]
            result["jm_correct"] = result["jm_recommendation"] == result["ground_truth"]
            result["case_index"] = index
            self.scores[index] = result
            return self._response(index)

    def _response(self, index: int) -> dict[str, Any]:
        result = self.scores[index]
        frozen_accuracy, jm_accuracy = self._accuracies()
        return {
            "case_index": index,
            "decision_id": result["decision_id"],
            "jm_recommendation": result["jm_recommendation"],
            "frozen_recommendation": result["frozen_recommendation"],
            "ground_truth": result["ground_truth"],
            "jm_correct": result["jm_correct"],
            "frozen_correct": result["frozen_correct"],
            "jm_accuracy": jm_accuracy,
            "frozen_accuracy": frozen_accuracy,
            "scored_count": len(self.scores),
            "verified_count": len(self.verified),
            "mode": self.mode,
        }

    def verify(self, index: int, decision_id: str) -> dict[str, Any]:
        with self.lock:
            if index not in self.scores:
                raise HTTPException(409, "Score the case before verifying it")
            result = self.scores[index]
            if result["decision_id"] != decision_id:
                raise HTTPException(409, "decision_id does not match the scored case")
            if index not in self.verified and result["mode"] == "live" and self.client is not None:
                try:
                    self.client.verify(
                        self.space_id,
                        UUID(decision_id),
                        f"je-case-{index}-outcome",
                        datetime.now(timezone.utc),
                        result["ground_truth"],
                        factors=dict(zip(FACTORS, CASES[index]["factors"], strict=True)),
                    )
                except Exception as exc:
                    LOG.warning("JM verify unavailable (%s); switching session to replay", type(exc).__name__)
                    self.live = False
            self.verified.add(index)
            _, jm_accuracy = self._accuracies()
            if self.live and self.client is not None:
                try:
                    gate_view = self.client.gate(self.space_id)
                    self.gate = "OPEN" if gate_view.categories and all(g.status == "OPEN" for g in gate_view.categories) else "CLOSED"
                except Exception as exc:
                    LOG.warning("JM gate unavailable (%s); using local status", type(exc).__name__)
                    self.live = False
            if len(self.verified) >= 20:
                self.gate = "OPEN" if jm_accuracy is not None and jm_accuracy >= 0.65 else "CLOSED"
            return {
                "mode": self.mode,
                "gate": self.gate,
                "verified_count": len(self.verified),
                "accuracy": jm_accuracy,
                "conservation": "Passing" if self.gate == "OPEN" else "Needs more evidence" if len(self.verified) >= 20 else f"{20 - len(self.verified)} until verified",
            }


class SessionStore:
    def __init__(self, client_factory: Callable[[], Any] = make_client) -> None:
        self.client_factory = client_factory
        self.sessions: dict[str, Session] = {}
        self.lock = RLock()

    def _create_live(self) -> Session | None:
        if not os.getenv("JM_API_KEY"):
            return None
        client = self.client_factory()
        name = f"{SPACE_PREFIX}{uuid4().hex[:8]}"
        prior = [value for category in CATEGORIES for action in ACTIONS for value in CENTROIDS[category][action]]
        space = client.create_space(name, list(CATEGORIES), list(ACTIONS), list(FACTORS), oracle_policy="reported", prior=prior)
        return Session(str(space.id), client, True)

    def create(self) -> Session:
        with self.lock:
            try:
                session = self._create_live()
            except Exception as exc:
                LOG.warning("JM init unavailable (%s); switching session to replay", type(exc).__name__)
                session = None
            if session is None:
                session = Session(f"replay-{uuid4().hex}", None, False)
            self.sessions[session.space_id] = session
            return session

    def get(self, space_id: str) -> Session:
        with self.lock:
            session = self.sessions.get(space_id)
        if session is None:
            raise HTTPException(404, "Unknown or expired demo session")
        return session

    def reset(self, space_id: str | None) -> Session:
        with self.lock:
            old = self.sessions.pop(space_id, None) if space_id else None
        if old is not None:
            if old.live and old.client is not None:
                try:
                    old.client._http.request("DELETE", f"/v1/spaces/{old.space_id}", allow_empty=True)
                except Exception as exc:
                    LOG.warning("JM space deletion failed (%s)", type(exc).__name__)
            old.close()
        return self.create()


def _safe_uuid(space_id: str) -> str:
    if space_id.startswith("replay-"):
        return space_id
    try:
        return str(UUID(space_id))
    except ValueError as exc:
        raise HTTPException(422, "space_id must be a UUID or replay session ID") from exc


def _case_response(session: Session) -> dict[str, Any]:
    return {"space_id": session.space_id, "mode": session.mode, "case": session.case(0)}


def create_app(client_factory: Callable[[], Any] = make_client) -> FastAPI:
    store = SessionStore(client_factory)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        yield
        with store.lock:
            sessions = list(store.sessions.values())
            store.sessions.clear()
        for session in sessions:
            session.close()

    app = FastAPI(title="JE Score & Watch live demo", lifespan=lifespan)
    origin = os.getenv("JE_FRONTEND_ORIGIN")
    if origin:
        app.add_middleware(partial(CORSMiddleware, allow_origins=[origin], allow_methods=["GET", "POST"], allow_headers=["Content-Type"]))

    @app.post("/api/init")
    def init(_: InitInput | None = None) -> dict[str, Any]:
        return _case_response(store.create())

    @app.post("/api/score")
    def score(body: CaseInput) -> dict[str, Any]:
        session = store.get(_safe_uuid(body.space_id))
        return {**session.case(body.case_index), **session.score(body.case_index)}

    @app.post("/api/verify")
    def verify(body: VerifyInput) -> dict[str, Any]:
        session = store.get(_safe_uuid(body.space_id))
        result = session.verify(body.case_index, body.decision_id)
        if body.case_index + 1 < len(CASES):
            result["next_case"] = session.case(body.case_index + 1)
        return result

    @app.get("/api/status/{space_id}")
    def status(space_id: str) -> dict[str, Any]:
        session = store.get(_safe_uuid(space_id))
        _, accuracy = session._accuracies()
        if session.live and session.client is not None:
            try:
                gate_view = session.client.gate(session.space_id)
                session.gate = "OPEN" if gate_view.categories and all(g.status == "OPEN" for g in gate_view.categories) else "CLOSED"
            except Exception as exc:
                LOG.warning("JM status unavailable (%s); switching session to replay", type(exc).__name__)
                session.live = False
        return {"space_id": session.space_id, "mode": session.mode, "gate": session.gate, "verified_count": len(session.verified), "accuracy": accuracy}

    @app.post("/api/reset")
    def reset(body: ResetInput | None = None) -> dict[str, Any]:
        return _case_response(store.reset(_safe_uuid(body.space_id) if body and body.space_id else None))

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        if not os.getenv("JM_API_KEY"):
            return {"jm_reachable": False, "latency_ms": 0.0, "mode": "replay"}
        started = time.perf_counter()
        client: JMClient | None = None
        try:
            client = store.client_factory()
            if client is None:
                raise RuntimeError("JM client unavailable")
            client.list_spaces(limit=1)
            return {"jm_reachable": True, "latency_ms": round((time.perf_counter() - started) * 1000, 2), "mode": "live"}
        except Exception as exc:
            LOG.warning("JM health unavailable (%s); reporting replay", type(exc).__name__)
            return {"jm_reachable": False, "latency_ms": round((time.perf_counter() - started) * 1000, 2), "mode": "replay"}
        finally:
            if client is not None:
                client.close()

    if FRONTEND_DIST.exists():
        @app.get("/{path:path}", include_in_schema=False)
        def frontend(path: str) -> FileResponse:
            requested = (FRONTEND_DIST / path).resolve()
            if requested.is_file() and FRONTEND_DIST.resolve() in requested.parents:
                return FileResponse(requested)
            return FileResponse(FRONTEND_DIST / "index.html")

    return app


app = create_app()
