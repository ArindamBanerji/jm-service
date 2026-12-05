"""Ten request/second hosted workload with receipt-bound sandbox outcomes."""
from __future__ import annotations

import asyncio
import csv
import json
import os
import random
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import httpx
from jm_sdk import JMClient

from load_tests.config import LoadConfig, space_axes


FIELDS = ("timestamp_ms", "tenant_id", "space_id", "request_type", "latency_ms",
          "status_code", "receipt_id", "error", "webhook_delivery_lag_ms")
SHAPES = (("A", (5, 5, 7)), ("B", (3, 3, 5)), ("C", (2, 4, 6)))


def choose_request_type(rng: random.Random) -> str:
    """Select score, read, or verify with probabilities 70/20/10."""
    draw = rng.random()
    return "score" if draw < .7 else "read" if draw < .9 else "verify"


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    """Write the stable result schema, including an empty webhook lag column."""
    with path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def _utc_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def _safe_error(exc: Exception) -> str:
    # SDK response bodies can echo input. Never put credentials or payloads in artifacts.
    return f"{type(exc).__name__}: HTTP {exc.status}" if hasattr(exc, "status") else type(exc).__name__


def _atomic_json(path: Path, value: Any) -> None:
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps(value, indent=2, default=str), encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _builder(config: LoadConfig, label: str) -> tuple[str, str]:
    entry = config.builder_tenants.get(label) or config.builder_tenants.get(label.lower())
    if not isinstance(entry, dict):
        raise ValueError(f"Preflight: {label} requires preactivated Builder credentials in builder_tenants")
    tenant_id = entry.get("tenant_id")
    key = entry.get("owner_key") or entry.get("api_key")
    if not tenant_id or not key:
        raise ValueError(f"Preflight: {label} needs tenant_id and owner_key (or api_key)")
    return tenant_id, key


async def run_sustained(config: LoadConfig) -> Path:
    """Run a paced workload and return the CSV path; write its JSON sidecar."""
    if config.duration_minutes <= 0 or config.request_timeout <= 0:
        raise ValueError("Preflight: duration_minutes and request_timeout must be positive")
    if config.sandbox_evidence_file is None:
        raise ValueError("Preflight: sandbox_evidence_file is required for receipt-bound verification")
    evidence_path = config.sandbox_evidence_file.resolve()
    if not evidence_path.is_file():
        raise ValueError(f"Preflight: sandbox evidence file does not exist: {evidence_path}")
    try:
        evidence_records = json.loads(evidence_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Preflight: sandbox evidence file must contain a JSON array") from exc
    if not isinstance(evidence_records, list):
        raise ValueError("Preflight: sandbox evidence file must contain a JSON array")
    builders = {label: _builder(config, label) for label in ("T4", "T5")}
    if builders["T4"][0] == builders["T5"][0]:
        raise ValueError("Preflight: T4 and T5 must be different Builder tenants")
    if not config.operator_key:
        raise ValueError("Preflight: operator_key is required to provision T1/T2/T3 Explorer tenants")

    config.result_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    csv_path = config.result_dir / f"sustained_{stamp}_{uuid4().hex[:8]}.csv"
    summary_path = csv_path.with_suffix(".summary.json")
    manifest: dict[str, Any] = {"provisioned_tenants": [], "workload_tenants": [],
                                "spaces": [], "webhooks": [], "cleanup": [],
                                "explorer_writable_space": "A (first scored space)"}
    summary: dict[str, Any] = {"usage": {}, "tenants": {}, "manifest": manifest,
                               "paid_outbox_reconciliation": "UNVERIFIED"}
    clients: dict[str, JMClient] = {}
    tenants: dict[str, tuple[str, str]] = {}
    spaces: dict[str, list[str]] = {}
    shape_by_space: dict[str, tuple[int, int, int]] = {}
    pending: dict[str, deque[tuple[str, str, str, str]]] = {}
    fixture_lock = asyncio.Lock()
    added_evidence_ids: set[str] = set()
    tasks: set[asyncio.Task[None]] = set()

    async def outbox_count(tenant_id: str, month: Any) -> int | None:
        if not config.audit_database_url:
            return None
        dsn = config.audit_database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
        connection = await asyncpg.connect(dsn=dsn, timeout=config.request_timeout)
        try:
            return int(await connection.fetchval(
                "SELECT count(*) FROM meter_outbox WHERE tenant_id = $1 AND month = $2",
                UUID(tenant_id), month))
        finally:
            await connection.close()
    workload_started: float | None = None

    async def usage_snapshot(label: str, phase: str) -> None:
        try:
            view = await asyncio.to_thread(clients[label].usage)
            summary["usage"].setdefault(label, {})[phase] = {
                "tenant_id": tenants[label][0], "plan": view.plan, "scored": view.scored,
                "month": view.month.isoformat(), "timestamp_ms": _utc_ms()}
            summary["tenants"][tenants[label][0]]["end_scored"] = view.scored
            if view.plan == "builder" and config.audit_database_url:
                try:
                    end_outbox = await outbox_count(tenants[label][0], view.month)
                    start_outbox = summary["tenants"][tenants[label][0]].get("start_outbox")
                    if isinstance(end_outbox, int) and isinstance(start_outbox, int):
                        summary["tenants"][tenants[label][0]]["outbox_delta"] = end_outbox - start_outbox
                except Exception as exc:
                    summary["tenants"][tenants[label][0]]["outbox_error"] = type(exc).__name__
        except Exception as exc:
            summary["usage"].setdefault(label, {})[phase] = {"error": _safe_error(exc)}

    try:
        for label, (_, key) in builders.items():
            probe = JMClient(api_key=key, base_url=config.base_url,
                             timeout=config.request_timeout, max_retries=0)
            try:
                plan = (await asyncio.to_thread(probe.usage)).plan
            finally:
                await asyncio.to_thread(probe.close)
            if plan != "builder":
                raise ValueError(f"Preflight: {label} reports {plan}; preactivated Builder required")
        async with httpx.AsyncClient(base_url=config.base_url, timeout=config.request_timeout) as http:
            # Operator provisioning creates Explorer accounts. T4/T5 are existing
            # activated Builder accounts supplied by the operator.
            for n in range(1, 4):
                email = f"jm-load-{stamp.lower()}-{uuid4().hex[:12]}-t{n}@example.test"
                response = await http.post("/v1/tenants", headers={"Authorization": f"Bearer {config.operator_key}"},
                                           json={"email": email, "zdr": False})
                response.raise_for_status()
                data = response.json()
                tenant_id, key = data["tenant_id"], data["owner_key"]
                manifest["provisioned_tenants"].append({"label": f"T{n}", "tenant_id": tenant_id,
                                                         "email": email, "used": True})
                manifest["cleanup"].append({"resource": "tenant", "tenant_id": tenant_id,
                                            "action": "operator purge after review"})
                tenants[f"T{n}"] = (tenant_id, key)
            tenants.update(builders)
            if len({item[0] for item in tenants.values()}) != 5:
                raise ValueError("Preflight: workload tenant IDs must be unique")
            for label, (tenant_id, key) in tenants.items():
                clients[label] = JMClient(api_key=key, base_url=config.base_url,
                                          timeout=config.request_timeout, max_retries=0)
                view = await asyncio.to_thread(clients[label].usage)
                expected = "builder" if label in builders else "explorer"
                if view.plan != expected:
                    raise ValueError(f"Preflight: {label} reports {view.plan}, expected {expected}")
                summary["usage"][label] = {"start": {"tenant_id": tenant_id, "plan": view.plan,
                    "scored": view.scored, "month": view.month.isoformat(), "timestamp_ms": _utc_ms()}}
                summary["tenants"][tenant_id] = {"plan": view.plan,
                    "start_scored": view.scored, "end_scored": None}
                manifest["workload_tenants"].append({"label": label, "tenant_id": tenant_id,
                                                      "plan": view.plan})
                spaces[label] = []
                for shape_name, shape in SHAPES:
                    axes = space_axes(shape)
                    name = f"load-{stamp.lower()}-{uuid4().hex[:8]}-{label.lower()}-{shape_name.lower()}"
                    space = await asyncio.to_thread(clients[label].create_space, name, *axes,
                                                     oracle_policy="default")
                    sid = str(space.id)
                    spaces[label].append(sid)
                    shape_by_space[sid] = shape
                    manifest["spaces"].append({"tenant_id": tenant_id, "space_id": sid,
                                                "name": name, "shape": shape_name,
                                                "writable": label in builders or shape_name == "A"})
                    manifest["cleanup"].append({"resource": "space", "tenant_id": tenant_id,
                                                "space_id": sid, "action": "review then remove"})
                if config.webhook_url and label in builders:
                    sid = spaces[label][0]
                    hook = await http.post(f"/v1/spaces/{sid}/webhooks",
                        headers={"Authorization": f"Bearer {key}"},
                        json={"url": config.webhook_url, "events": ["CONFIRM", "OVERRIDE"]})
                    hook.raise_for_status()
                    hook_id = hook.json()["id"]
                    manifest["webhooks"].append({"tenant_id": tenant_id, "space_id": sid,
                                                 "webhook_id": hook_id})
                    manifest["cleanup"].append({"resource": "webhook", "tenant_id": tenant_id,
                        "space_id": sid, "webhook_id": hook_id, "action": "disable"})
                pending[label] = deque()
                # Prime one receipt before measuring the workload so an early
                # verification slot always has a receipt-bound outcome.
                seed_space = spaces[label][0]
                seed_reference = f"r_{uuid4().hex}"
                seed = await asyncio.to_thread(clients[label].score, seed_space, "category_0",
                    {f"factor_{n}": 0.5 for n in range(shape_by_space[seed_space][2])},
                    {"reference_id": seed_reference})
                pending[label].append((seed_space, str(seed.receipt_id), seed_reference, seed.action))
                seed_usage = await asyncio.to_thread(clients[label].usage)
                summary["tenants"][tenant_id]["start_scored"] = seed_usage.scored
                summary["usage"][label]["start"]["scored"] = seed_usage.scored
                if label in builders and config.audit_database_url:
                    try:
                        summary["tenants"][tenant_id]["start_outbox"] = await outbox_count(tenant_id, seed_usage.month)
                    except Exception as exc:
                        summary["tenants"][tenant_id]["outbox_error"] = type(exc).__name__

            rng = random.Random()
            semaphore = asyncio.Semaphore(100)
            with csv_path.open("w", newline="", encoding="utf-8") as output:
                writer = csv.DictWriter(output, fieldnames=FIELDS)
                writer.writeheader()

                async def request(label: str, kind: str) -> None:
                    async with semaphore:
                        tenant_id = tenants[label][0]
                        sid = rng.choice(spaces[label]) if label in builders else spaces[label][0]
                        receipt_id = ""
                        status = 200
                        error = ""
                        timestamp_ms = _utc_ms()
                        started = time.perf_counter()
                        try:
                            if kind == "score":
                                reference_id = f"r_{uuid4().hex}"
                                factors = {f"factor_{n}": rng.random()
                                           for n in range(shape_by_space[sid][2])}
                                result = await asyncio.to_thread(clients[label].score, sid, "category_0",
                                    factors,
                                    {"reference_id": reference_id})
                                receipt_id = str(result.receipt_id)
                                status = 201
                                pending[label].append((sid, receipt_id, reference_id, result.action))
                            elif kind == "verify":
                                if not pending[label]:
                                    raise RuntimeError("no scored receipt available")
                                sid, receipt_id, reference_id, action = pending[label].popleft()
                                evidence_id = f"e_{uuid4().hex}"
                                observed = datetime.now(timezone.utc)
                                record = {"tenant_id": tenant_id, "space_id": sid,
                                    "receipt_id": receipt_id, "reference_id": reference_id,
                                    "oracle_policy": "default", "evidence_id": evidence_id,
                                    "observed_at": observed.isoformat(), "executed_action": action,
                                    "state": "success", "successful_action": action}
                                async with fixture_lock:
                                    evidence_records.append(record)
                                    await asyncio.to_thread(_atomic_json, evidence_path, evidence_records)
                                    added_evidence_ids.add(evidence_id)
                                await asyncio.to_thread(clients[label].verify, sid, receipt_id, evidence_id,
                                                        observed, action)
                            else:
                                operation = rng.choice(("gate", "jev", "usage"))
                                await asyncio.to_thread(getattr(clients[label], operation),
                                                        *(() if operation == "usage" else (sid,)))
                        except Exception as exc:
                            status = getattr(exc, "status", 0)
                            error = _safe_error(exc)
                        writer.writerow({"timestamp_ms": timestamp_ms, "tenant_id": tenant_id,
                            "space_id": sid, "request_type": kind,
                            "latency_ms": round((time.perf_counter() - started) * 1000, 3),
                            "status_code": status, "receipt_id": receipt_id, "error": error,
                            "webhook_delivery_lag_ms": ""})
                        output.flush()

                duration = config.duration_minutes * 60
                workload_started = time.perf_counter()
                deadline = workload_started + duration
                slot = 0
                # Explorer's monthly score quota is 1,000. Weight paid tenants
                # heavily so a default 30-minute run remains within that limit.
                labels = ("T1", "T2", "T3") + ("T4",) * 6 + ("T5",) * 6
                batch: list[str] = []
                while time.perf_counter() < deadline:
                    target = workload_started + slot / 10
                    delay = target - time.perf_counter()
                    if delay > 0:
                        await asyncio.sleep(delay)
                    if time.perf_counter() >= deadline:
                        break
                    if not batch:
                        batch = ["score"] * 7 + ["read"] * 2 + ["verify"]
                        rng.shuffle(batch)
                    task = asyncio.create_task(request(labels[slot % len(labels)], batch.pop()))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
                    slot += 1
                if tasks:
                    await asyncio.gather(*tasks)
                summary["duration_seconds"] = round(time.perf_counter() - workload_started, 3)
            return csv_path
    finally:
        if tasks:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        if added_evidence_ids:
            try:
                async with fixture_lock:
                    current = json.loads(evidence_path.read_text(encoding="utf-8"))
                    if not isinstance(current, list):
                        raise ValueError("sandbox evidence file changed format")
                    remaining = [record for record in current
                                 if not isinstance(record, dict)
                                 or record.get("evidence_id") not in added_evidence_ids]
                    await asyncio.to_thread(_atomic_json, evidence_path, remaining)
                    summary["evidence_cleanup"] = len(current) - len(remaining)
            except Exception as exc:
                summary["evidence_cleanup_error"] = type(exc).__name__
        if workload_started is not None and "duration_seconds" not in summary:
            summary["duration_seconds"] = round(time.perf_counter() - workload_started, 3)
        if clients:
            await asyncio.gather(*(usage_snapshot(label, "end") for label in clients))
            await asyncio.gather(*(asyncio.to_thread(client.close) for client in clients.values()))
        summary["completed_at_ms"] = _utc_ms()
        _atomic_json(summary_path, summary)
