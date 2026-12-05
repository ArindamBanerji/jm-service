"""Environment configuration for live load runs."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class LoadConfig:
    base_url: str = "http://localhost:8000"
    operator_key: str = ""
    duration_minutes: float = 30.0
    webhook_port: int = 9999
    webhook_url: str = ""
    sandbox_evidence_file: Path | None = None
    builder_tenants: dict[str, dict[str, str]] = field(default_factory=dict)
    result_dir: Path = Path(__file__).resolve().parent / "results"
    request_timeout: float = 10.0
    audit_database_url: str = ""

    @classmethod
    def from_env(cls) -> LoadConfig:
        raw = os.environ.get("JM_LOAD_TEST_BUILDER_TENANTS", "{}")
        parsed: Any = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("JM_LOAD_TEST_BUILDER_TENANTS must be a JSON object")
        duration = float(os.environ.get("JM_LOAD_TEST_DURATION", "30"))
        port = int(os.environ.get("JM_LOAD_TEST_WEBHOOK_PORT", "9999"))
        if duration <= 0 or not 1 <= port <= 65535:
            raise ValueError("duration and webhook port must be positive")
        evidence = os.environ.get("JM_LOAD_TEST_EVIDENCE_FILE", "")
        return cls(
            base_url=os.environ.get("JM_LOAD_TEST_URL", "http://localhost:8000").rstrip("/"),
            operator_key=os.environ.get("JM_LOAD_TEST_KEY", ""),
            duration_minutes=duration,
            webhook_port=port,
            webhook_url=os.environ.get("JM_LOAD_TEST_WEBHOOK_URL", ""),
            sandbox_evidence_file=Path(evidence) if evidence else None,
            builder_tenants=parsed,
            result_dir=Path(os.environ.get("JM_LOAD_TEST_RESULTS_DIR", str(Path(__file__).resolve().parent / "results"))),
            request_timeout=float(os.environ.get("JM_LOAD_TEST_TIMEOUT", "10")),
            audit_database_url=os.environ.get("JM_LOAD_TEST_AUDIT_DATABASE_URL", ""),
        )


def space_axes(shape: tuple[int, int, int]) -> tuple[list[str], list[str], list[str]]:
    categories, actions, factors = shape
    if min(shape) < 1:
        raise ValueError("space dimensions must be positive")
    return ([f"category_{n}" for n in range(categories)],
            [f"action_{n}" for n in range(actions)],
            [f"factor_{n}" for n in range(factors)])
