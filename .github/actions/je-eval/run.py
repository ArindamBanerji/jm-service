"""Docker-action adapter around the repository's je-eval CLI."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any


def _output_path() -> Path:
    return Path(os.environ.get("GITHUB_OUTPUT", "/tmp/je-eval-output"))


def _write_outputs(payload: dict[str, Any]) -> None:
    values = {
        "delta": payload.get("delta", ""),
        "accuracy": payload.get("accuracy", ""),
        "drift": payload.get("drift", ""),
        "passed": str(bool(payload.get("passed", False))).lower(),
    }
    output = _output_path()
    with output.open("a", encoding="utf-8") as handle:
        for key, value in values.items():
            handle.write(f"{key}={value}\n")


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    values = {raw[index].lstrip("-").replace("-", "_"): raw[index + 1]
              for index in range(0, len(raw) - 1, 2)}
    workspace = Path(os.environ.get("GITHUB_WORKSPACE", "/github/workspace"))
    sys.path.insert(0, str(workspace / "hosted"))
    from jm_hosted.cli.eval_gate import main as eval_main

    os.environ["JM_API_KEY"] = values.get("api_key", os.environ.get("JM_API_KEY", ""))
    args = ["--csv", str(workspace / values["csv_path"]), "--agent-name", values["agent_name"],
            "--min-delta", values.get("min_delta", "5.0"),
            "--min-accuracy", values.get("min_accuracy", "0.6"),
            "--max-drift", values.get("max_drift", "0.15"), "--json"]
    from io import StringIO
    from contextlib import redirect_stdout
    buffer = StringIO()
    with redirect_stdout(buffer):
        code = eval_main(args)
    output = buffer.getvalue()
    print(output, end="")
    try:
        payload = json.loads(output.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        payload = {"passed": False}
    _write_outputs(payload)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
