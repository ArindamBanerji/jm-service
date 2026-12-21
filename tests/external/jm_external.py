"""Production HTTP fixtures. Credentials are supplied only through the environment."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from itertools import count
import os
import re
import time
from typing import Any
from uuid import NAMESPACE_URL, uuid5

import httpx
import pytest

BASE = os.getenv("JM_TEST_BASE_URL", "https://dlj.dakshineshwari.net/jm").rstrip("/")
RUN = time.time_ns()
sequence = count(1)
Data = dict[str, Any]


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def identifier(kind: str) -> str:
    return f"{kind}-{next(sequence):06d}"


def secret(slot: str) -> str:
    if BASE != "https://dlj.dakshineshwari.net/jm":
        raise ValueError("External production tests require the Railway JM base URL")
    value = os.environ[slot].removeprefix("Bearer ").strip()
    if not value or (
        slot.startswith("JM_TEST_KEY_")
        and value == os.getenv("JM_DEMO_KEY", "").removeprefix("Bearer ").strip()
    ):
        raise ValueError("A distinct dedicated tenant credential is required")
    return value


def response_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.reason_phrase
    detail = {
        k: body[k]
        for k in (
            "error",
            "detail",
            "field",
            "stage",
            "retry_after",
            "message",
            "request_id",
        )
        if k in body
    }
    return re.sub(r"(?:jm_sk_|rlwy_proj_)[\w-]+", "[redacted]", str(detail))[:450]


class JM:
    def __init__(self, key: str, label: str):
        self.label = label
        self.http = httpx.Client(
            base_url=BASE + "/", timeout=60, headers={"Authorization": "Bearer " + key}
        )

    def call(
        self,
        method: str,
        path: str,
        data: Data | None = None,
        status: int = 200,
        *,
        unavailable: tuple[int, str] | None = None,
    ) -> Any:
        # UUID wire format with a run-specific counter. Retries retain the operation key.
        name = f"{RUN}/idem-{self.label}-{next(sequence):04d}"
        headers = {"Idempotency-Key": str(uuid5(NAMESPACE_URL, name))}
        for attempt in range(3):
            response = self.http.request(
                method, path.lstrip("/"), json=data, headers=headers
            )
            if response.status_code == 429 and status != 429 and attempt < 2:
                body = response.json()
                delay = int(body.get("retry_after", 0))
                if body.get("error") == "rate_limited" and 0 < delay <= 61:
                    time.sleep(delay + 0.1)
                    continue
            break
        if (
            unavailable
            and response.status_code == unavailable[0]
            and response.json().get("detail") == unavailable[1]
        ):
            pytest.skip(f"{self.label}: HTTP {response.status_code} {unavailable[1]}")
        assert (
            response.status_code == status
        ), f"{self.label} {method} {path}: HTTP {response.status_code} {response_detail(response)}"
        return response.json() if response.content else None

    @contextmanager
    def space(self, **settings: Any) -> Iterator[str]:
        config = dict(
            name=identifier("ext-space"),
            categories=["routine", "urgent"],
            actions=["accept", "hold"],
            factors=["risk"],
            prior=[0.0, 1.0, 0.0, 1.0],
            oracle_policy="nearest",
        )
        config.update(settings)
        row = self.call("POST", "v1/spaces", config, 201)
        try:
            yield str(row["id"])
        finally:
            self.call("DELETE", "v1/spaces/" + row["id"], status=204)

    def read(self, sid: str, path: str) -> Any:
        return self.call("GET", f"v1/spaces/{sid}/{path}")

    def score(
        self,
        sid: str,
        risk: float = 0.45,
        category: str = "routine",
        ref: str | None = None,
        day: str | None = None,
        agent: str | None = None,
    ) -> Data:
        body: Data = dict(
            reference={"reference_id": ref or identifier("ref")},
            category=category,
            factors={"risk": risk},
        )
        if day is not None:
            body["as_of"] = day
        if agent is not None:
            body["agent_id"] = agent
        result: Data = self.call(
            "POST", "v1/score" if day else f"v1/spaces/{sid}/score", body, 201
        )
        return result

    def verify(self, sid: str, receipt: Data, correct: bool = True) -> Data:
        action = receipt.get("action") or receipt["recommended_action"]
        result: Data = self.call(
            "POST",
            f"v1/spaces/{sid}/verify",
            dict(
                receipt_id=receipt["receipt_id"],
                observed_at=stamp(),
                evidence_id=identifier("evi"),
                executed_action=action if correct else other(action),
            ),
        )
        return result

    def earn(self, sid: str, n: int = 20) -> Data:
        last: Data = {}
        for _ in range(n):
            last = self.verify(sid, self.score(sid, 0.1))
        return last

    def correct(
        self, sid: str, receipt: Data, status: int = 200, action: str | None = None
    ) -> Data:
        result: Data = self.call(
            "POST",
            f"v1/spaces/{sid}/feedback",
            dict(
                receipt_id=receipt["receipt_id"],
                correct_action=action or other(receipt["action"]),
                queue_review=True,
            ),
            status,
        )
        return result

    def gate(self, sid: str, category: str = "routine") -> Data:
        return next(
            row
            for row in self.read(sid, "gate")["categories"]
            if row["category"] == category
        )

    def link(self, src: str, dst: str, status: int = 201, field: str = "risk") -> Data:
        result: Data = self.call(
            "POST",
            f"v1/spaces/{src}/chain",
            dict(target_space_id=dst, factor_mapping={field: "risk"}),
            status,
        )
        return result


def other(action: str) -> str:
    return "hold" if action == "accept" else "accept"
