"""Exercise durable publication, source revocation, status and worker operations."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from threading import Event
from time import monotonic, sleep
from typing import Any

import pytest
from sqlalchemy import create_engine, delete, select, update

from jm_hosted import brain_engine, brain_scans
from jm_hosted.db.models import brain_jobs, brain_sources, expertise_scans
from jm_hosted.timing import server_now
from tests.test_brain_engine import queued_pilot as queued_pilot, submit
from tests.test_expertise_policy import Desk, expertise_desk as expertise_desk
from tests.test_expertise_scan import Pilot, configure_pilot


def engine_call(p: Pilot, method: str) -> Any:
    portal = p.d.client.portal
    assert portal
    return portal.call(getattr(p.d.state.brain_engine, method))


def enqueue(p: Pilot) -> str:
    engine_call(p, "stop")
    reply = submit(p, p.body())
    assert reply.status_code == 202, reply.text
    return str(reply.json()["scan_id"])


def status(p: Pilot, sid: str) -> Any:
    return p.d.client.get(
        p.d.base + "/expertise/scans/" + sid + "/status", headers=p.d.headers
    )


def finished(p: Pilot, sid: str) -> dict[str, Any]:
    deadline = monotonic() + 10
    while monotonic() < deadline:
        reply = status(p, sid)
        assert reply.is_success, reply.text
        data = dict(reply.json())
        if data["status"] in ("done", "failed"):
            return data
        sleep(0.05)
    pytest.fail("Scan did not finish")


@contextmanager
def paused(p: Pilot, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    started, resume = Event(), Event()
    prepare = brain_scans.prepare_preview

    async def hold(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = await prepare(*args, **kwargs)
        started.set()
        assert await asyncio.to_thread(resume.wait, 15)
        return result

    monkeypatch.setattr(brain_scans, "prepare_preview", hold)
    sid = enqueue(p)
    engine_call(p, "start")
    try:
        assert started.wait(10)
        yield sid
    finally:
        resume.set()
        engine_call(p, "stop")


def test_async_scan_enqueues_job(queued_pilot: Pilot) -> None:
    p = queued_pilot
    sid = enqueue(p)
    assert status(p, sid).json() == {"status": "queued", "scan_id": sid}
    envelope = p.stored()[0]["payload"]
    assert envelope["ct"] and p.d.eid not in str(envelope)


def test_worker_runs_extractor_and_validates(queued_pilot: Pilot) -> None:
    p = queued_pilot
    result = p.scan(p.body(p.row(40, "percent"), p.row(2)))
    assert [i["factors"] for i in result["items"]] == [{"risk": 0.4}, {}]
    assert [i["actionable"] for i in result["items"]] == [
        False,
        False,
    ]  # source quality floor


def test_worker_stores_encrypted_preview(queued_pilot: Pilot) -> None:
    p = queued_pilot
    preview = p.scan()
    row = p.stored()[0]
    assert row["payload"]["ct"] and preview["items"][0]["candidate_id"] not in str(
        row["payload"]
    )
    assert p.d.url
    db = create_engine(p.d.url)
    try:
        with db.connect() as conn:
            assert conn.scalar(select(brain_sources.c.id)) is None
    finally:
        db.dispose()


def test_erasure_during_scan_discards_results(
    queued_pilot: Pilot, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = queued_pilot
    with paused(p, monkeypatch) as sid:
        assert (
            p.d.client.delete(
                "/v1/entities/" + p.d.eid, headers=p.d.headers
            ).status_code
            == 204
        )
    assert status(p, sid).status_code in (404, 410)
    assert all(row["payload"] is None for row in p.stored())


def test_revoked_source_prevents_publish(
    queued_pilot: Pilot, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = queued_pilot
    with paused(p, monkeypatch) as sid:
        url = p.d.base + "/expertise/policy"
        policy = p.d.client.get(url, headers=p.d.headers).json()
        reply = p.d.client.put(
            url, headers=p.d.headers, json={**policy, "source_refs": []}
        )
        assert reply.is_success, reply.text
    assert status(p, sid).status_code in (404, 410)


def test_scan_status_polling(
    queued_pilot: Pilot, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = queued_pilot
    with paused(p, monkeypatch) as sid:
        assert status(p, sid).json()["status"] == "running"
    result = finished(p, sid)
    assert result["status"] == "done" and result["items"][0]["actionable"]
    assert "snapshot" not in result["items"][0]


def test_sync_fallback_when_engine_disabled(desk: Desk) -> None:
    p = configure_pilot(desk)
    assert not desk.state.settings.brain_engine_enabled
    scan = p.scan()
    assert status(p, scan["scan_id"]).json()["items"] == scan["items"]


def test_restart_recovery_reverifies_source(queued_pilot: Pilot) -> None:
    p = queued_pilot
    sid = enqueue(p)
    assert p.d.url and p.d.client.portal
    queue = p.d.state.brain_engine.queue
    assert p.d.client.portal.call(queue.claim, 3, 1)["id"] == sid
    db = create_engine(p.d.url)
    try:
        with db.begin() as conn:
            conn.execute(
                update(brain_jobs)
                .filter_by(id=sid)
                .values(heartbeat_at=server_now() - timedelta(minutes=2))
            )
            conn.execute(delete(brain_sources).filter_by(id=sid))
        engine_call(p, "start")
        # A recovered local attempt observes missing source and terminates without extraction.
        with db.begin() as conn:
            conn.execute(
                update(brain_jobs).filter_by(id=sid).values(run_at=server_now())
            )
        engine_call(p, "wake")
        result = finished(p, sid)
        assert result["status"] == "failed" and result["reason"] == "source_unavailable"
    finally:
        db.dispose()


def test_health_deep_includes_engine_status(queued_pilot: Pilot) -> None:
    p = queued_pilot
    reply = p.d.client.get("/health/deep", headers=p.d.headers)
    assert reply.status_code == 200, reply.text
    metrics = reply.json()["brain_engine"]
    assert all(metrics[k] >= 0 for k in ("running_jobs", "queue_depth", "stale_count"))
    assert metrics["last_heartbeat"]


def test_scheduler_dedup_no_duplicate_cleanup(queued_pilot: Pilot, monkeypatch: pytest.MonkeyPatch) -> None:
    p = queued_pilot
    p.scan()
    engine_call(p, "stop")
    assert p.d.url
    db = create_engine(p.d.url)
    try:
        with db.begin() as conn:
            conn.execute(
                update(expertise_scans).values(
                    expires_at=server_now() - timedelta(minutes=1)
                )
            )
        minute = server_now()
        monkeypatch.setattr(brain_engine, "server_now", lambda: minute)
        engine_call(p, "_schedule")
        engine_call(p, "_schedule")
        with db.connect() as conn:
            ids = conn.scalars(
                select(brain_jobs.c.id).filter_by(job_type="cleanup_stale_hints")
            ).all()
            assert len(ids) == 1
    finally:
        db.dispose()
