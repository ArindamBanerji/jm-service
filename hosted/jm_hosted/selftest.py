"""Exercise the public scoring lifecycle in a disposable diagnostic space."""
from __future__ import annotations

import asyncio
import logging
import secrets
from copy import copy
from time import perf_counter
from uuid import UUID, uuid4

import httpx

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker
from dakshineshwari_common.auth import hash_key
from jm_hosted.config import Settings
from jm_hosted.storage.postgres import PostgresStore


class ProbeFailure(RuntimeError):
    def __init__(self, step: str, status: int):
        super().__init__(f"JM readiness failed during {step} (HTTP {status})")
        self.step = step
        self.status = status


def _expect(response: httpx.Response, expected: int, step: str) -> None:
    if response.status_code != expected:
        raise ProbeFailure(step, response.status_code)


async def score_probe(store: PostgresStore | None, settings: Settings) -> dict[str, float]:
    from jm_hosted.main import create_app

    if store is None:
        return await _exercise(create_app(in_memory=True, settings=settings), {"X-API-Key": "demo-owner-a"})

    # All repository commits release savepoints on this one connection.
    # Closing the connection rolls back the tenant, keys, quota and receipt
    # even if scoring fails or the process exits before DELETE.
    async with store.engine.connect() as conn:
        if store.engine.dialect.name == "sqlite":
            await conn.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            await conn.begin()
        scoped = copy(store)
        scoped.sessions = async_sessionmaker(conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
        token = secrets.token_urlsafe(32)
        await scoped.provision_tenant(f"{uuid4()}@example.invalid", False, hash_key(token, settings.key_pepper))
        return await _exercise(create_app(store=scoped, settings=settings), {"Authorization": f"Bearer {token}"})


async def _exercise(app: FastAPI, headers: dict[str, str]) -> dict[str, float]:
    timings = {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://probe",
                                 headers=headers) as client:
        start = perf_counter()
        created = await client.post("/v1/spaces", json={"name": "readiness", "categories": ["test"],
            "actions": ["go", "wait"], "factors": ["weight"], "oracle_policy": "readiness"})
        _expect(created, 201, "create")
        path = "/v1/spaces/" + str(UUID(created.json()["id"]))
        timings["create_ms"] = (perf_counter() - start) * 1000
        try:
            start = perf_counter()
            scored = await client.post(path + "/score", headers={"Idempotency-Key": str(uuid4())},
                json={"reference": {"reference_id": "readiness"}, "category": "test", "factors": {"weight": 0.5}})
            _expect(scored, 201, "score")
            result = scored.json()
            UUID(result["receipt_id"])
            if result["action"] not in {"go", "wait"} or len(result["ranked"]) != 2:
                raise RuntimeError("Invalid scorer result")
            timings["score_ms"] = (perf_counter() - start) * 1000
        finally:
            start = perf_counter()
            _expect(await client.delete(path), 204, "delete")
            timings["delete_ms"] = (perf_counter() - start) * 1000
    return timings


async def startup_probe() -> None:
    settings = Settings()
    store = PostgresStore(settings.database_url, settings=settings)
    try:
        await score_probe(store, settings)
    finally:
        await store.close()


def startup_check() -> int:
    try:
        asyncio.run(startup_probe())
    except ProbeFailure as exc:
        logging.getLogger(__name__).error("%s", exc)
        return 1
    except Exception as exc:
        # Database exceptions can render SQL parameters and connection details.
        logging.getLogger(__name__).error("JM startup scoring check failed (%s)", type(exc).__name__)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(startup_check())
