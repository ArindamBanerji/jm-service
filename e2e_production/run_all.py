"""Run all production smoke suites sequentially from the repository root."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    suites = ["test_dlj_smoke.py", "test_jm_api.py", "test_jm_billing.py"]
    failures = 0
    for suite in suites:
        print(f"\n{'#' * 60}\nRunning {suite}\n{'#' * 60}", flush=True)
        result = subprocess.run([sys.executable, str(root / "e2e_production" / suite)], cwd=root,
                                check=False)
        failures += result.returncode != 0
    print(f"\n{failures}/{len(suites)} suites failed")
    return int(failures > 0)


if __name__ == "__main__":
    sys.exit(main())
