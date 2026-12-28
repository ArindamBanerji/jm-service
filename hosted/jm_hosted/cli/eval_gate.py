"""Run a CSV evaluation and enforce the CI/CD Judgment Evals gate.

The command deliberately uses the public HTTP contracts rather than importing
application internals.  That makes the same command useful from a checkout,
CI, or a separately installed runner.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4


class EvalGateError(RuntimeError):
    """An operational error that prevents the gate from being evaluated."""


class ApiError(EvalGateError):
    """An HTTP or API-contract error."""


@dataclass(frozen=True)
class EvalRow:
    reference_id: str
    category: str
    factors: dict[str, float]
    ground_truth: str
    entity_id: str | None = None


class EvalClient:
    """Small JSON client; its request method is intentionally easy to fake in tests."""

    def __init__(self, base_url: str, api_key: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def request(self, method: str, path: str, body: Mapping[str, Any] | None = None,
                headers: Mapping[str, str] | None = None) -> Any:
        request_headers = {"Accept": "application/json", "Authorization": f"Bearer {self.api_key}"}
        if body is not None:
            request_headers["Content-Type"] = "application/json"
        if headers:
            request_headers.update(headers)
        request = Request(
            f"{self.base_url}{path}",
            data=json.dumps(body).encode("utf-8") if body is not None else None,
            headers=request_headers,
            method=method.upper(),
        )
        try:
            with urlopen(request, timeout=120) as response:  # noqa: S310 - configured API URL
                payload = response.read().decode("utf-8")
        except (HTTPError, URLError, TimeoutError) as exc:
            detail = getattr(exc, "reason", str(exc))
            raise ApiError(f"{method.upper()} {path} failed: {detail}") from exc
        if not payload:
            return {}
        try:
            return json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ApiError(f"{method.upper()} {path} returned invalid JSON") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="je-eval",
        description="Run a JM evaluation suite and enforce a JEV/drift quality gate.",
    )
    parser.add_argument("--agent-name", help="Eval-agent name to reuse or create")
    parser.add_argument("--space-name", help="Direct space name when no agent is supplied")
    parser.add_argument("--csv", required=True, help="CSV with reference_id, category, factors, ground_truth")
    parser.add_argument("--min-delta", type=float, default=5.0)
    parser.add_argument("--min-accuracy", type=float, default=0.6)
    parser.add_argument("--max-drift", type=float, default=0.15)
    parser.add_argument("--json", action="store_true", dest="json_output", help="Emit machine-readable JSON")
    return parser


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def _read_csv(path: str) -> list[EvalRow]:
    try:
        handle = Path(path).open(newline="", encoding="utf-8")
    except OSError as exc:
        raise EvalGateError(f"Cannot read CSV {path}: {exc}") from exc
    with handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise EvalGateError("CSV must include a header row")
        names = {name.strip() for name in reader.fieldnames if name}
        required = {"reference_id", "category", "ground_truth"}
        missing = sorted(required - names)
        if missing:
            raise EvalGateError(f"CSV is missing required columns: {', '.join(missing)}")
        reserved = required | {"entity_id", "reference", "reference_tags"}
        factor_names = [name for name in reader.fieldnames if name and name not in reserved]
        if not factor_names:
            raise EvalGateError("CSV must contain at least one numeric factor column")
        rows: list[EvalRow] = []
        for line_number, raw in enumerate(reader, start=2):
            try:
                reference_id = (raw.get("reference_id") or raw.get("reference") or "").strip()
                category = (raw.get("category") or "").strip()
                ground_truth = (raw.get("ground_truth") or "").strip()
                if not reference_id or not category or not ground_truth:
                    raise ValueError("reference_id, category, and ground_truth are required")
                factors = {name: float(raw[name]) for name in factor_names}
                entity_id = (raw.get("entity_id") or "").strip() or None
            except (TypeError, ValueError) as exc:
                raise EvalGateError(f"Invalid CSV row {line_number}: {exc}") from exc
            rows.append(EvalRow(reference_id, category, factors, ground_truth, entity_id))
    if not rows:
        raise EvalGateError("CSV contains no evaluation rows")
    return rows


def _as_list(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, list):
        raise ApiError("API response was expected to be a JSON list")
    return [item for item in value if isinstance(item, Mapping)]


def _find_agent(client: EvalClient, name: str) -> Mapping[str, Any] | None:
    agents = _as_list(client.request("GET", "/v1/eval-agents"))
    return next((agent for agent in agents if agent.get("name") == name and agent.get("is_active", True)), None)


def _space_config(rows: Sequence[EvalRow], name: str) -> dict[str, Any]:
    categories = list(dict.fromkeys(row.category for row in rows))
    actions = list(dict.fromkeys(row.ground_truth for row in rows))
    if len(actions) == 1:
        actions.append("other")
    factors = list(rows[0].factors)
    return {
        "name": name,
        "categories": categories,
        "actions": actions,
        "factors": factors,
        "oracle_policy": "reported",
    }


def _resolve_space(client: EvalClient, args: argparse.Namespace,
                   rows: Sequence[EvalRow]) -> tuple[str, str | None, str]:
    """Return (space_id, agent_id, display_name), creating only when necessary."""
    if args.agent_name:
        agent = _find_agent(client, args.agent_name)
        if agent is None:
            payload = {
                # The registry's name is the stable agent identity.  The
                # optional space name is only meaningful for direct spaces;
                # eval-agent provisioning owns its generated space name.
                **_space_config(rows, args.agent_name),
                "version": "ci",
                "owner": "ci",
                "deployment_env": "ci",
                "description": "Space created by the je-eval CI/CD gate",
            }
            agent = client.request("POST", "/v1/eval-agents", payload)
        try:
            return str(agent["space_id"]), str(agent["agent_id"]), str(agent.get("name", args.agent_name))
        except KeyError as exc:
            raise ApiError("Eval-agent response did not include agent_id and space_id") from exc

    name = args.space_name or f"je-eval-{Path(args.csv).stem}"
    spaces = client.request("GET", "/v1/spaces")
    items = spaces.get("items", []) if isinstance(spaces, Mapping) else spaces
    if isinstance(items, list):
        match = next((item for item in items if isinstance(item, Mapping)
                      and item.get("config", {}).get("name") == name), None)
        if match is not None and match.get("id"):
            return str(match["id"]), None, name
    created = client.request("POST", "/v1/spaces", _space_config(rows, name))
    if not isinstance(created, Mapping) or not created.get("id"):
        raise ApiError("Space creation response did not include id")
    return str(created["id"]), None, name


def _score_path(space_id: str, agent_id: str | None) -> str:
    return f"/v1/eval-agents/{agent_id}/score" if agent_id else f"/v1/spaces/{space_id}/score"


def _verify_path(space_id: str, agent_id: str | None) -> str:
    return f"/v1/eval-agents/{agent_id}/verify" if agent_id else f"/v1/spaces/{space_id}/verify"


def _run_loop(client: EvalClient, rows: Sequence[EvalRow], space_id: str,
              agent_id: str | None) -> tuple[int, int]:
    correct = 0
    for index, row in enumerate(rows):
        score_body: dict[str, Any] = {
            "reference": {"reference_id": row.reference_id},
            "category": row.category,
            "factors": row.factors,
        }
        if row.entity_id is not None:
            score_body["entity_id"] = row.entity_id
        score = client.request(
            "POST", _score_path(space_id, agent_id), score_body,
            {"Idempotency-Key": str(uuid4())},
        )
        if not isinstance(score, Mapping) or not score.get("receipt_id") or not score.get("action"):
            raise ApiError("Score response did not include receipt_id and action")
        predicted = str(score["action"])
        correct += int(predicted == row.ground_truth)
        verify_body = {
            "receipt_id": str(score["receipt_id"]),
            "evidence_id": f"je-eval-{index}-{uuid4().hex[:12]}",
            "executed_action": row.ground_truth,
            # Generate this after scoring.  A cold CI/API start can take longer
            # than one second, so a single batch timestamp could precede a later
            # receipt and be rejected by the receipt-bound verification contract.
            "observed_at": (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat(),
        }
        client.request("POST", _verify_path(space_id, agent_id), verify_body)
    return len(rows), correct


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ApiError(f"JEV response did not include numeric {name}")
    return float(value)


def _drift_value(payload: Any) -> float:
    if not isinstance(payload, Mapping):
        raise ApiError("Drift response was not a JSON object")
    for key in ("drift", "psi", "drift_score"):
        if key in payload:
            return _number(payload[key], key)
    raise ApiError("Drift response did not include drift or psi")


def _evaluate(client: EvalClient, args: argparse.Namespace) -> dict[str, Any]:
    rows = _read_csv(args.csv)
    space_id, agent_id, name = _resolve_space(client, args, rows)
    total, correct = _run_loop(client, rows, space_id, agent_id)
    jev = client.request("GET", f"/v1/spaces/{space_id}/jev")
    if not isinstance(jev, Mapping):
        raise ApiError("JEV response was not a JSON object")
    raw_delta = _number(jev.get("delta"), "delta")
    # The hosted contract stores accuracy deltas as a fraction (0.12), while
    # the CI flag and human-facing JEV reports use percentage points (+12.0).
    # Accept an already-point-valued response as well for compatible gateways.
    delta = raw_delta * 100 if abs(raw_delta) <= 1 else raw_delta
    drift = _drift_value(client.request("GET", f"/v1/spaces/{space_id}/drift"))
    accuracy = correct / total
    gates = {
        "delta": {"passed": delta >= args.min_delta, "actual": delta, "required": args.min_delta,
                   "operator": ">="},
        "accuracy": {"passed": accuracy >= args.min_accuracy, "actual": accuracy,
                      "required": args.min_accuracy, "operator": ">="},
        "drift": {"passed": drift <= args.max_drift, "actual": drift, "required": args.max_drift,
                   "operator": "<="},
    }
    failed = [name for name, gate in gates.items() if not gate["passed"]]
    return {
        "passed": not failed,
        "agent_name": args.agent_name,
        "space_name": name,
        "space_id": space_id,
        "total_scored": total,
        "correct": correct,
        "accuracy": accuracy,
        "delta": delta,
        "drift": drift,
        "thresholds": {"min_delta": args.min_delta, "min_accuracy": args.min_accuracy, "max_drift": args.max_drift},
        "gates": gates,
        "failed_gates": failed,
    }


def _emit(result: Mapping[str, Any], json_output: bool) -> None:
    if json_output:
        print(json.dumps(result, sort_keys=True))
        return
    status = "PASS" if result.get("passed") else "FAIL"
    print(f"{status}: accuracy={result['accuracy']:.3f} delta={result['delta']:.3f} drift={result['drift']:.3f}")
    if result.get("failed_gates"):
        print("Failed gates: " + ", ".join(result["failed_gates"]))


def main(argv: Sequence[str] | None = None, *, client: EvalClient | None = None) -> int:
    args = parse_args(argv)
    try:
        api_key = os.environ.get("JM_API_KEY", "")
        if not api_key:
            raise EvalGateError("JM_API_KEY is required")
        result = _evaluate(client or EvalClient(os.environ.get("JM_BASE_URL", "http://localhost:8000"), api_key), args)
    except EvalGateError as exc:
        error = {"passed": False, "error": str(exc), "error_type": type(exc).__name__}
        if args.json_output:
            print(json.dumps(error, sort_keys=True))
        else:
            print(f"je-eval error: {exc}", file=sys.stderr)
        return 2
    _emit(result, args.json_output)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
