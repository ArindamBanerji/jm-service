"""Exercise the server command selected by the hosted production launcher."""
import os
from pathlib import Path
import socket
import subprocess
import time

import httpx
import pytest
from sqlalchemy import create_engine

from jm_hosted import purge


@pytest.mark.skipif(
    os.environ.get("JM_RUN_SERVICE_INTEGRATION") != "1",
    reason="requires an isolated uvicorn subprocess for service telemetry coverage",
)
def test_uvicorn_logs_refused_readiness_without_raw_target(
    migrated_url: str, api_environment: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JM_DB_SCHEMA", "jm")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        monkeypatch.setenv("PORT", str(port))
        monkeypatch.setenv("JM_PURGE_JOURNAL_URL", f"sqlite:///{(tmp_path / 'journal.db').as_posix()}")
        assert purge.main(["init-journal"]) == 0
        argv: list[str] = []

        def capture_command(_: str, args: list[str]) -> None:
            argv.extend(args)
            raise SystemExit(0)

        monkeypatch.setattr(purge.os, "execv", capture_command)
        with pytest.raises(SystemExit, match="0"):
            purge.main(["start-api"])

        argv[argv.index("--host") + 1] = "127.0.0.1"
        argv.extend(["--limit-max-requests", "3"])
        listener.close()
        log = tmp_path / "server.log"
        with log.open("wb") as output:
            server = subprocess.Popen(argv, stdout=output, stderr=subprocess.STDOUT)
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10, trust_env=False) as api:
                    deadline = time.monotonic() + 45
                    while True:
                        try:
                            response = api.get("/health")
                            break
                        except httpx.ConnectError:
                            if server.poll() is not None or time.monotonic() >= deadline:
                                pytest.fail("Uvicorn did not start: " + log.read_text(errors="replace"))
                            time.sleep(0.05)
                    assert response.status_code == 200, response.text
                    # Lose schema readiness only after the serving process is healthy.
                    engine = create_engine(migrated_url)
                    try:
                        with engine.begin() as connection:
                            connection.exec_driver_sql("UPDATE alembic_version SET version_num = 'stale'")
                    finally:
                        engine.dispose()
                    response = api.get("/health?private-query-marker")
                    assert response.status_code == 503 and response.json()["error"] == "schema_revision_mismatch"
                    assert api.get("/private-path-marker").status_code == 401
                assert server.wait(timeout=15) == 0
            finally:
                if server.poll() is None:
                    server.terminate()
                    server.wait(timeout=15)

    logs = log.read_text(errors="replace")
    events = [line for line in logs.splitlines() if "request_complete" in line]
    assert len(events) == 3, logs
    assert all(field in events[0] for field in ("/health", "GET", "200")), events
    assert all(field in events[1] for field in ("/health", "GET", "503")), events
    assert all(field in events[2] for field in ("unmatched", "GET", "401")), events
    assert "private-query-marker" not in logs and "private-path-marker" not in logs
