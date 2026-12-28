"""Contract tests for the je-eval CI/CD gate."""
from __future__ import annotations

import json
import os
import sys
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Any, Mapping

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "hosted"))
from jm_hosted.cli.eval_gate import ApiError, EvalClient, main, parse_args  # noqa: E402


class FakeClient(EvalClient):
    def __init__(self, *, delta: float = 0.07, drift: float = 0.1,
                 agents: list[Mapping[str, Any]] | None = None) -> None:
        super().__init__("https://example.test", "test-key")
        self.delta = delta
        self.drift = drift
        self.agents = agents or []
        self.calls: list[tuple[str, str, Mapping[str, Any] | None]] = []
        self.score_count = 0

    def request(self, method: str, path: str, body: Mapping[str, Any] | None = None,
                headers: Mapping[str, str] | None = None) -> Any:
        self.calls.append((method, path, body))
        if method == "GET" and path == "/v1/eval-agents":
            return self.agents
        if method == "POST" and path == "/v1/eval-agents":
            return {"agent_id": "agent-new", "space_id": "space-new", "name": body["name"]}
        if method == "GET" and path == "/v1/spaces":
            return {"items": []}
        if method == "POST" and path == "/v1/spaces":
            return {"id": "space-direct"}
        if method == "POST" and path.endswith("/score"):
            self.score_count += 1
            return {"receipt_id": f"receipt-{self.score_count}", "action": body["ground_truth"] if "ground_truth" in body else "approve"}
        if method == "POST" and path.endswith("/verify"):
            return {"learned": True}
        if method == "GET" and path.endswith("/jev"):
            return {"delta": self.delta}
        if method == "GET" and path.endswith("/drift"):
            return {"psi": self.drift}
        raise AssertionError(f"unexpected call: {method} {path}")


@pytest.fixture(autouse=True)
def api_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JM_API_KEY", "test-key")
    monkeypatch.setenv("JM_BASE_URL", "https://example.test")


@pytest.fixture
def csv_file(tmp_path: Path) -> Path:
    path = tmp_path / "eval.csv"
    path.write_text("reference_id,category,factor_1,factor_2,ground_truth\n"
                    "r-1,claims,0.2,0.8,approve\n"
                    "r-2,claims,0.7,0.4,approve\n", encoding="utf-8")
    return path


def run_json(client: FakeClient, csv_file: Path, *extra: str) -> tuple[int, dict[str, Any]]:
    output = StringIO()
    with redirect_stdout(output):
        code = main(["--agent-name", "ci-agent", "--csv", str(csv_file), "--json", *extra], client=client)
    return code, json.loads(output.getvalue())


def test_cli_parses_all_flags_correctly() -> None:
    args = parse_args(["--agent-name", "a", "--space-name", "s", "--csv", "x.csv",
                       "--min-delta", "8", "--min-accuracy", "0.8", "--max-drift", "0.2", "--json"])
    assert (args.agent_name, args.space_name, args.csv, args.min_delta) == ("a", "s", "x.csv", 8.0)
    assert (args.min_accuracy, args.max_drift, args.json_output) == (0.8, 0.2, True)


def test_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0


def test_missing_csv_exits_two() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--agent-name", "a"])
    assert exc.value.code == 2


def test_gate_passes(csv_file: Path) -> None:
    code, result = run_json(FakeClient(), csv_file)
    assert code == 0 and result["passed"] is True
    assert result["failed_gates"] == []


def test_gate_fails_on_low_delta(csv_file: Path) -> None:
    code, result = run_json(FakeClient(delta=0.0499), csv_file)
    assert code == 1 and result["failed_gates"] == ["delta"]


def test_gate_fails_on_low_accuracy(csv_file: Path) -> None:
    client = FakeClient()
    # The fake returns approve for both rows; make one expected action differ.
    csv_file.write_text("reference_id,category,factor_1,ground_truth\nr-1,c,0.1,approve\nr-2,c,0.2,reject\n", encoding="utf-8")
    code, result = run_json(client, csv_file, "--min-accuracy", "0.75")
    assert code == 1 and result["failed_gates"] == ["accuracy"]


def test_gate_fails_on_high_drift(csv_file: Path) -> None:
    code, result = run_json(FakeClient(drift=0.151), csv_file)
    assert code == 1 and result["failed_gates"] == ["drift"]


def test_gate_shows_all_failed_criteria(csv_file: Path) -> None:
    csv_file.write_text("reference_id,category,factor_1,ground_truth\nr-1,c,0.1,reject\nr-2,c,0.2,reject\n", encoding="utf-8")
    code, result = run_json(FakeClient(delta=0.01, drift=0.9), csv_file, "--min-accuracy", "0.75")
    assert code == 1
    assert set(result["failed_gates"]) == {"delta", "accuracy", "drift"}


def test_json_output_is_valid(csv_file: Path) -> None:
    code, result = run_json(FakeClient(), csv_file)
    assert code == 0
    assert result["accuracy"] == 1.0 and isinstance(result["gates"], dict)


def test_reuses_existing_eval_agent(csv_file: Path) -> None:
    client = FakeClient(agents=[{"agent_id": "agent-old", "space_id": "space-old", "name": "ci-agent", "is_active": True}])
    code, result = run_json(client, csv_file)
    assert code == 0 and result["space_id"] == "space-old"
    assert not any(method == "POST" and path == "/v1/eval-agents" for method, path, _ in client.calls)
    assert any("/v1/eval-agents/agent-old/score" == path for _, path, _ in client.calls)


def test_creates_new_agent_and_space(csv_file: Path) -> None:
    client = FakeClient()
    code, result = run_json(client, csv_file)
    assert code == 0 and result["space_id"] == "space-new"
    registration = next(body for method, path, body in client.calls if method == "POST" and path == "/v1/eval-agents")
    assert registration["name"] == "ci-agent" and registration["version"] == "ci"


def test_jev_error_exits_two(csv_file: Path) -> None:
    class BrokenJev(FakeClient):
        def request(self, method: str, path: str, body: Mapping[str, Any] | None = None,
                    headers: Mapping[str, str] | None = None) -> Any:
            if method == "GET" and path.endswith("/jev"):
                raise ApiError("JEV unavailable")
            return super().request(method, path, body, headers)

    output = StringIO()
    with redirect_stdout(output):
        code = main(["--agent-name", "ci-agent", "--csv", str(csv_file), "--json"], client=BrokenJev())
    assert code == 2
    assert json.loads(output.getvalue())["error"] == "JEV unavailable"

