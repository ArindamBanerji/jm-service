from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from demo_host import serve

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
from fixtures.common import Api


@pytest.fixture(scope="session")
def live():
    with serve() as target:
        yield target


@pytest.fixture(scope="session")
def api(live):
    client = Api(*live)
    yield client
    client.http.close()


@pytest.fixture(scope="session")
def cli(live):
    url, key = live

    def invoke(script, *args, cwd=DEMO, base=url):
        return subprocess.run([sys.executable, str(DEMO / script), "--base", base, *map(str, args)],
                              cwd=cwd, env={**os.environ, "JM_API_KEY": key}, text=True,
                              capture_output=True, timeout=240)

    return invoke


@pytest.fixture(scope="session")
def report(cli, tmp_path_factory):
    dest = tmp_path_factory.mktemp("report") / "test_report.json"
    result = cli("scenario_runner.py", "--output", dest)
    value = json.loads(dest.read_text(encoding="utf-8"))
    assert result.returncode == 0, {k: v.get("error") for k, v in value["scenarios"].items()}
    return value
