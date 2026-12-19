"""Start a disposable loopback Uvicorn deployment and inspect its first receipt.

Run with --postgres to exercise the jm schema on the local test cluster (port 5433).
"""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from unittest.mock import patch
from uuid import uuid4

import httpx
import uvicorn
from sqlalchemy import create_engine, text

HOSTED = Path(__file__).resolve().parents[1]


@contextmanager
def database(directory, postgres):
    if not postgres:
        yield "sqlite:///" + (directory / "product.db").as_posix()
        return
    admin = create_engine(
        "postgresql+psycopg2://postgres:postgres@localhost:5433/postgres", isolation_level="AUTOCOMMIT"
    )
    name = "jm_rl_probe_" + uuid4().hex
    with admin.connect() as conn:
        conn.exec_driver_sql(f"CREATE DATABASE {name}")
        try:
            yield admin.url.set(database=name, drivername="postgresql").render_as_string(
                hide_password=False
            )
        finally:
            conn.exec_driver_sql(f"DROP DATABASE {name}")
    admin.dispose()


def probe(client, db_url, postgres, pairs, recreate=False):
    account = client.post("/register", json={"email": f"{uuid4()}@example.test"})
    account.raise_for_status()
    tenant = account.json()["tenant_id"]
    client.headers["Authorization"] = "Bearer " + account.json()["api_key"]
    if recreate:
        previous = exercise_space(client, tenant, db_url, postgres, 1)
        client.delete(f"/v1/spaces/{previous}").raise_for_status()
    exercise_space(client, tenant, db_url, postgres, pairs)


def exercise_space(client, tenant, db_url, postgres, pairs):
    actions = ["escalate", "monitor", "discharge"]
    factors = ["vitals", "history", "presentation", "acuity", "resources", "risk"]
    space = client.post(
        "/v1/spaces",
        json={
            "name": "RL Test",
            "categories": actions,
            "actions": actions,
            "factors": factors,
            "oracle_policy": "nearest",
        },
    )
    space.raise_for_status()
    sid = space.json()["id"]
    path = f"/v1/spaces/{sid}"
    engine = create_engine(db_url)
    prefix = "jm." if postgres else ""
    query = text(
        f"SELECT tenant_id, space_id, receipt_id, scored_at, reference_id, action "
        f"FROM {prefix}decisions WHERE receipt_id=:rid"
    )
    try:
        for i in range(pairs):
            score = client.post(
                path + "/score",
                headers={"Idempotency-Key": str(uuid4())},
                json={
                    "category": "escalate",
                    "reference": {"reference_id": f"rl-probe-{i}"},
                    "factors": {
                        f: round(0.2 + ((7 * i + j) % 10) * 0.06, 2) for j, f in enumerate(factors)
                    },
                },
            )
            print("score", score.status_code, score.text, flush=True)
            score.raise_for_status()
            rid = score.json()["receipt_id"]
            if i == 0:
                time.sleep(2)
            with engine.connect() as conn:
                row = conn.execute(query, {"rid": rid}).mappings().one_or_none()
            print("verify lookup", (tenant, sid, rid), "stored row", row, flush=True)
            payload = {
                "receipt_id": rid,
                "executed_action": score.json()["action"],
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "evidence_id": f"evi-probe-{i}",
            }
            verified = client.post(path + "/verify", json=payload)
            print("verify", payload, verified.status_code, verified.text, flush=True)
            with engine.connect() as conn:
                finals = conn.execute(
                    text(f"SELECT evidence_id, verdict FROM {prefix}observations " "WHERE receipt_id=:rid"),
                    {"rid": rid},
                ).all()
                if not verified.is_success:
                    scope = (
                        conn.execute(
                            text(
                                f"SELECT config, evidence_policy FROM {prefix}spaces "
                                "WHERE tenant_id=:tenant AND id=:sid"
                            ),
                            {"tenant": tenant, "sid": sid},
                        )
                        .mappings()
                        .one_or_none()
                    )
                    print(
                        "space for verify",
                        scope,
                        "server response time",
                        verified.headers.get("date"),
                        "retry after",
                        verified.headers.get("retry-after"),
                    )
            print("stored observations", finals, flush=True)
            actual = tuple(str(row[k]) for k in ("tenant_id", "space_id", "receipt_id")) if row else None
            if actual != (tenant, sid, rid):
                raise RuntimeError(
                    f"Receipt lookup mismatch: expected {(tenant, sid, rid)}, found {actual}"
                )
            verified.raise_for_status()
            assert finals == [(payload["evidence_id"], "CONFIRM")], finals
        print(f"{pairs}/{pairs} receipts verified and committed", flush=True)
    finally:
        engine.dispose()
    return sid


def run(postgres=False, pairs=1, recreate=False):
    with TemporaryDirectory() as tmp, database(Path(tmp), postgres) as url:
        env = dict(
            os.environ,
            DATABASE_URL=url,
            JM_DB_SCHEMA="jm",
            JM_ENV="production",
            JM_PURGE_JOURNAL_URL="sqlite:///" + (Path(tmp) / "journal.db").as_posix(),
            **{
                k: secrets.token_hex(32)
                for k in ("KEY_PEPPER", "OPERATOR_TOKEN", "CURSOR_SIGNING_KEY", "ZDR_MASTER_KEY")
            },
        )
        for args in (["alembic", "upgrade", "head"], ["jm_hosted.purge", "init-journal"]):
            subprocess.run([sys.executable, "-m", *args], cwd=HOSTED, env=env, check=True)
        with socket.socket() as sock, patch.dict(os.environ, env), patch.object(
            sys, "path", [str(HOSTED), *sys.path]
        ):
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config("jm_hosted.main:app", access_log=False))
            worker = Thread(target=server.run, kwargs={"sockets": [sock]})
            worker.start()
            try:
                for _ in range(300):
                    if server.started:
                        break
                    if not worker.is_alive():
                        raise RuntimeError("Uvicorn exited during startup")
                    time.sleep(0.1)
                else:
                    raise RuntimeError("Uvicorn readiness timeout")
                with httpx.Client(
                    base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=30
                ) as client:
                    client.get("/health").raise_for_status()
                    probe(client, url, postgres, pairs, recreate)
            finally:
                server.should_exit = True
                worker.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres", action="store_true")
    parser.add_argument("--recreate", action="store_true", help="First score and verify in a space, then delete it and reuse its owner key.")
    parser.add_argument("--pairs", type=int, choices=range(1, 26), default=1, metavar="1..25")
    args = parser.parse_args()
    run(args.postgres, args.pairs, args.recreate)
