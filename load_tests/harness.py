"""Run live sustained or stress workloads using the jm-sdk client."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from load_tests.analysis import analyze
from load_tests.config import LoadConfig


async def ready(config: LoadConfig) -> None:
    async with httpx.AsyncClient(timeout=config.request_timeout) as client:
        response = await client.get(f"{config.base_url}/health")
    response.raise_for_status()
    if response.json().get("status") != "ok":
        raise RuntimeError("jm-service health is not ready")


async def run(command: str, selected: list[str] | None = None,
              config: LoadConfig | None = None) -> dict[str, Any]:
    settings = config or LoadConfig.from_env()
    await ready(settings)
    if command == "sustained":
        from load_tests.scenarios.sustained import run_sustained

        path = await run_sustained(settings)
        sidecar = path.with_suffix(".summary.json")
        summary = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else {}
        return {"csv": str(path), "analysis": analyze(path, summary)}
    if command == "stress":
        from load_tests.scenarios.stress import run_stress

        return {"scenarios": await run_stress(settings, selected or [])}
    raise ValueError(f"Unknown command: {command}")


def main() -> int:
    parser = argparse.ArgumentParser(description="jm-service live load harness")
    parser.add_argument("command", choices=("sustained", "stress"))
    parser.add_argument("--scenarios", default="", help="Comma-separated S1..S12 (stress only)")
    args = parser.parse_args()
    try:
        result = asyncio.run(run(args.command, [item for item in args.scenarios.split(",") if item]))
    except (httpx.HTTPError, OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"status": "BLOCKED", "reason": str(exc)}))
        return 2
    print(json.dumps(result, indent=2, default=str))
    if args.command == "sustained":
        return 1 if "FAIL" in result["analysis"]["checks"].values() else 0
    statuses = {item.get("status") for item in result["scenarios"]}
    if "FAIL" in statuses:
        return 1
    return 2 if "BLOCKED" in statuses else 0


if __name__ == "__main__":
    raise SystemExit(main())
