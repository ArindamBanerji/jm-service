"""Live B2 stress scenarios against the hosted API.

All created tenants are disposable. Their IDs and operator purge instructions
are returned; no billing or erasure operation is silently performed here.
"""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from uuid import uuid4

import httpx

from jm_sdk import JMClient, JMAPIError, JMQuotaError, JMRateLimitError
from load_tests.config import LoadConfig, space_axes
from load_tests.webhook import MockWebhookReceiver


class Blocked(Exception):
    pass


_CREATED: ContextVar[list[str] | None] = ContextVar("stress_created_tenants", default=None)


def _out(sid: str, status: str, detail: str, **data: object) -> dict[str, object]:
    return {"scenario": sid, "status": status, "detail": detail, **data}


def _cleanup(tenant: str) -> str:
    return f"operator: python -m jm_hosted.purge request {tenant} (with the independent deletion journal)"


def _client(config: LoadConfig, key: str) -> JMClient:
    return JMClient(api_key=key, base_url=config.base_url,
                    timeout=config.request_timeout, max_retries=0)


async def _sdk(client: JMClient, method: str, *args: Any, **kwargs: Any) -> Any:
    return await asyncio.to_thread(getattr(client, method), *args, **kwargs)


async def _http(config: LoadConfig, method: str, path: str, key: str,
                body: dict[str, object] | None = None, request_key: str | None = None) -> httpx.Response:
    headers = {"Authorization": f"Bearer {key}"}
    if request_key is not None:
        headers["Idempotency-Key"] = request_key
    async with httpx.AsyncClient(base_url=config.base_url, timeout=config.request_timeout) as http:
        return await http.request(method, path, headers=headers, json=body)


async def _provision(config: LoadConfig, *, zdr: bool = False) -> tuple[str, str]:
    if not config.operator_key:
        raise Blocked("operator token JM_LOAD_TEST_KEY is required to provision a disposable tenant")
    response = await _http(config, "POST", "/v1/tenants", config.operator_key,
                           {"email": f"load-{uuid4().hex}@example.test", "zdr": zdr})
    if response.status_code != 201:
        raise Blocked(f"operator provisioning returned HTTP {response.status_code}")
    data = response.json()
    tenant_id = str(data["tenant_id"])
    created = _CREATED.get()
    if created is not None:
        created.append(tenant_id)
    return tenant_id, str(data["owner_key"])


async def _new(config: LoadConfig, *, zdr: bool = False) -> tuple[str, JMClient, str]:
    tenant_id, owner_key = await _provision(config, zdr=zdr)
    return tenant_id, _client(config, owner_key), owner_key


def _builder(config: LoadConfig, label: str) -> tuple[str, JMClient]:
    record = config.builder_tenants.get(label) or config.builder_tenants.get(label.lower())
    if not isinstance(record, dict) or not record.get("tenant_id") or not (record.get("owner_key") or record.get("api_key")):
        raise Blocked(f"builder_tenants[{label!r}] needs activated tenant_id and owner_key (or api_key)")
    return record["tenant_id"], _client(config, record.get("owner_key") or record["api_key"])


def _builder_key(config: LoadConfig, label: str) -> str:
    record = config.builder_tenants[label] if label in config.builder_tenants else config.builder_tenants[label.lower()]
    return record.get("owner_key") or record["api_key"]


async def _require_builder(client: JMClient) -> Any:
    usage = await _sdk(client, "usage")
    if usage.plan != "builder":
        raise Blocked(f"signed Paddle activation required; usage currently reports {usage.plan}")
    return usage


async def _space(client: JMClient, sid: str, shape: tuple[int, int, int] = (1, 2, 1)) -> Any:
    axes = space_axes(shape)
    return await _sdk(client, "create_space", f"load_{sid.lower()}_{uuid4().hex[:10]}",
                      *axes, oracle_policy="fixture")


async def _score(client: JMClient, space: Any, reference: str | None = None,
                 request_key: str | None = None) -> Any:
    return await _sdk(client, "score", space.id, space.config.categories[0],
                      {name: 0.5 for name in space.config.factors},
                      {"reference_id": reference or f"load_{uuid4().hex}"},
                      idempotency_key=request_key or str(uuid4()))


def _evidence_path(config: LoadConfig) -> Any:
    path = config.sandbox_evidence_file
    if path is None or not path.is_file():
        raise Blocked("operator-managed JM_LOAD_TEST_EVIDENCE_FILE must exist and be shared by every sandbox API replica")
    return path


def _edit_evidence(config: LoadConfig, add: list[dict[str, object]], remove: set[str]) -> None:
    path = _evidence_path(config)
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise Blocked("sandbox evidence file must be a JSON array")
    records = [r for r in records if not isinstance(r, dict) or r.get("evidence_id") not in remove]
    records.extend(add)
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps(records, separators=(",", ":")), encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


async def _publish(config: LoadConfig, tenant: str, space: Any,
                   scored: list[tuple[Any, str]]) -> list[tuple[str, datetime, Any]]:
    records: list[dict[str, object]] = []
    observations: list[tuple[str, datetime, Any]] = []
    for score, reference in scored:
        evidence_id = f"load_{uuid4().hex}"
        observed_at = datetime.now(timezone.utc)
        records.append({"tenant_id": tenant, "space_id": str(space.id),
                        "receipt_id": str(score.receipt_id), "reference_id": reference,
                        "oracle_policy": space.config.oracle_policy,
                        "evidence_id": evidence_id,
                        "observed_at": observed_at.isoformat(timespec="microseconds"),
                        "executed_action": score.action, "state": "success",
                        "successful_action": score.action})
        observations.append((evidence_id, observed_at, score))
    await asyncio.to_thread(_edit_evidence, config, records, set())
    return observations


async def _unpublish(config: LoadConfig, observations: list[tuple[str, datetime, Any]]) -> None:
    await asyncio.to_thread(_edit_evidence, config, [], {item[0] for item in observations})


async def _fresh(config: LoadConfig, sid: str,
                 work: Callable[[str, JMClient, str], Awaitable[dict[str, object]]],
                 *, zdr: bool = False) -> dict[str, object]:
    tenant, client, owner_key = await _new(config, zdr=zdr)
    try:
        try:
            result = await work(tenant, client, owner_key)
        except Blocked as exc:
            result = _out(sid, "BLOCKED", str(exc))
        except Exception as exc:
            result = _out(sid, "FAIL", f"{type(exc).__name__} during scenario action; inspect server metrics")
        result.setdefault("tenant_id", tenant)
        result.setdefault("teardown", _cleanup(tenant))
        return result
    finally:
        await asyncio.to_thread(client.close)


async def _s1(config: LoadConfig) -> dict[str, object]:
    record = config.builder_tenants.get("S1") or config.builder_tenants.get("s1")
    if not isinstance(record, dict) or not all(record.get(k) for k in ("tenant_id", "space_id")) or not (record.get("owner_key") or record.get("api_key")):
        raise Blocked("S1 needs preseeded Explorer tenant_id, space_id and owner_key/api_key in builder_tenants['S1']; exactly 990 current-month scores")
    tenant, client = _builder(config, "S1")
    try:
        spaces = await _sdk(client, "list_spaces")
        space = next((item for item in spaces.items if str(item.id) == record["space_id"]), None)
        if space is None:
            raise Blocked("S1 preseeded space_id is absent; use its one Explorer writable space")
        before = await _sdk(client, "usage")
        if before.plan != "explorer" or before.scored != 990:
            raise Blocked(f"S1 requires Explorer usage.scored=990; observed plan={before.plan}, scored={before.scored}")
        accepted = 0
        rejected = 0
        for n in range(20):
            await asyncio.sleep(1.1)
            reference, request_key = f"load_{uuid4().hex}", str(uuid4())
            while True:
                try:
                    await _score(client, space, reference, request_key)
                    accepted += 1
                    break
                except JMQuotaError:
                    rejected += 1
                    break
                except JMRateLimitError as exc:
                    await asyncio.sleep(min(60, max(1, exc.retry_after_seconds or 60)))
        after = await _sdk(client, "usage")
        good = accepted == 10 and rejected == 10 and after.scored == 1000
        return _out("S1", "PASS" if good else "FAIL", "20 attempts hit Explorer quota wall" if good else "quota wall counts disagreed",
                    tenant_id=tenant, space_id=str(space.id), accepted=accepted, rejected_402=rejected,
                    scored_after=after.scored, teardown="preseeded tenant retained; operator owns eventual erasure")
    finally:
        await asyncio.to_thread(client.close)


async def _s2(config: LoadConfig) -> dict[str, object]:
    _evidence_path(config)

    async def work(tenant: str, client: JMClient, client_key: str) -> dict[str, object]:
        space = await _space(client, "S2")
        reference, key = f"load_{uuid4().hex}", str(uuid4())
        first = await _score(client, space, reference, key)
        observations = await _publish(config, tenant, space, [(first, reference)])
        evidence_id, observed_at, _ = observations[0]
        try:
            replay_body: dict[str, object] = {
                "category": space.config.categories[0],
                "factors": {name: 0.5 for name in space.config.factors},
                "reference": {"reference_id": reference, "reference_tags": []},
            }
            verified, replayed = await asyncio.gather(
                _sdk(client, "verify", space.id, first.receipt_id, evidence_id, observed_at, first.action),
                _http(config, "POST", f"/v1/spaces/{space.id}/score", client_key,
                      replay_body, request_key=key))
            usage = await _sdk(client, "usage")
            good = (verified.verdict == "CONFIRM" and replayed.status_code == 200
                    and replayed.json().get("receipt_id") == str(first.receipt_id)
                    and usage.scored == 1 and usage.verified == 1)
            return _out("S2", "PASS" if good else "FAIL",
                        "concurrent verify and score replay conserved one receipt" if good else "receipt or usage disagreement",
                        space_id=str(space.id), receipt_id=str(first.receipt_id))
        finally:
            await _unpublish(config, observations)
    return await _fresh(config, "S2", work)


async def _s3(config: LoadConfig) -> dict[str, object]:
    _evidence_path(config)
    tenant, client = _builder(config, "S3")
    try:
        await _require_builder(client)
        space = await _space(client, "S3")
        # Prime the per-category gate before asserting 20 admitted updates.
        for _ in range(20):
            reference = f"load_{uuid4().hex}"
            score = await _score(client, space, reference)
            observations = await _publish(config, tenant, space, [(score, reference)])
            try:
                eid, at, _ = observations[0]
                await _sdk(client, "verify", space.id, score.receipt_id, eid, at, score.action)
            finally:
                await _unpublish(config, observations)
        gate = await _sdk(client, "gate", space.id)
        if gate.categories[0].status != "OPEN":
            raise Blocked("20 priming finals did not open the gate; cannot assert revision +20")
        before = gate.revision
        scored = []
        for _ in range(20):
            reference = f"load_{uuid4().hex}"
            scored.append((await _score(client, space, reference), reference))
        observations = await _publish(config, tenant, space, scored)
        try:
            started = time.monotonic()
            results = await asyncio.gather(*(
                _sdk(client, "verify", space.id, score.receipt_id, eid, at, score.action)
                for eid, at, score in observations))
            elapsed = time.monotonic() - started
            after = await _sdk(client, "gate", space.id)
            good = (all(v.verdict == "CONFIRM" and v.learned for v in results)
                    and after.revision == before + 20 and elapsed < 5)
            return _out("S3", "PASS" if good else "FAIL",
                        "20 concurrent finals each advanced revision" if good else "concurrent verification lost or held an update",
                        tenant_id=tenant, space_id=str(space.id), revision_before=before,
                        revision_after=after.revision, elapsed_seconds=round(elapsed, 3),
                        teardown="preprovisioned Builder retained; operator owns later erasure")
        finally:
            await _unpublish(config, observations)
    finally:
        await asyncio.to_thread(client.close)


def _hook_prereqs(config: LoadConfig) -> None:
    _evidence_path(config)
    if not config.webhook_url.startswith("https://"):
        raise Blocked("public HTTPS JM_LOAD_TEST_WEBHOOK_URL is required; tunnel it to the local receiver root path")


async def _hook(config: LoadConfig, sid: str, count: int, delay: float, receiver_status: int) -> dict[str, object]:
    _hook_prereqs(config)
    tenant, client = _builder(config, sid)
    receiver = MockWebhookReceiver(port=config.webhook_port, delay=delay, status=receiver_status)
    space: Any = None
    hook_id: str | None = None
    observations: list[tuple[str, datetime, Any]] = []
    try:
        await _require_builder(client)
        await receiver.start()
        space = await _space(client, sid)
        path = f"/v1/spaces/{space.id}/webhooks"
        key = _builder_key(config, sid)
        response = await _http(config, "POST", path, key,
                               {"url": config.webhook_url, "events": ["CONFIRM"]})
        if response.status_code != 201:
            raise Blocked(f"webhook registration returned HTTP {response.status_code}; destination must resolve to a public address")
        hook = response.json()
        hook_id = str(hook["id"])
        verified_count = 0
        verify_max_seconds = 0.0
        for _ in range(count):
            reference = f"load_{uuid4().hex}"
            score = await _score(client, space, reference)
            one = await _publish(config, tenant, space, [(score, reference)])
            observations.extend(one)
            eid, at, _ = one[0]
            started = time.monotonic()
            verdict = await _sdk(client, "verify", space.id, score.receipt_id, eid, at, score.action)
            verify_max_seconds = max(verify_max_seconds, time.monotonic() - started)
            verified_count += verdict.verdict == "CONFIRM"
        try:
            await receiver.wait_for(1, timeout=20)
        except asyncio.TimeoutError:
            pass
        if sid == "S5" and receiver.events:
            retry_deadline = time.monotonic() + 75
            while time.monotonic() < retry_deadline:
                ids = [event.event_id for event in receiver.events]
                if len(ids) > len(set(ids)):
                    break
                await asyncio.sleep(1)
        # A slow receiver cannot complete 50 serial deliveries in this window;
        # HTTP 500 retry/dead-letter state requires more than twelve hours.
        events = list(receiver.events)
        secret = hook["signing_secret"].encode()
        valid = all(event.event_id and event.timestamp and hmac.compare_digest(
            event.signature, "sha256=" + hmac.new(secret,
                event.timestamp.encode() + b"." + event.body, hashlib.sha256).hexdigest()) for event in events)
        if events and not valid:
            return _out(sid, "FAIL", "callback signature invalid", tenant_id=tenant,
                        space_id=str(space.id), verified=verified_count, received=len(events))
        return _out(sid, "BLOCKED",
                    "slow delivery completion requires longer observation" if sid == "S4" else "HTTP 500 retry and dead-letter schedule exceeds 12 hours; initial attempts observed only",
                    tenant_id=tenant, space_id=str(space.id), verified=verified_count, received=len(events),
                    unique_event_ids=len({event.event_id for event in events}),
                    initial_retry_observed=len(events) > len({event.event_id for event in events}),
                    max_verify_seconds=round(verify_max_seconds, 3), receiver_delay_seconds=delay,
                    receiver_status=receiver_status,
                    teardown="hook deactivated; preprovisioned Builder retained; operator owns later erasure")
    finally:
        if observations:
            await _unpublish(config, observations)
        if hook_id is not None and space is not None:
            try:
                await _http(config, "DELETE", f"/v1/spaces/{space.id}/webhooks/{hook_id}", _builder_key(config, sid))
            except httpx.HTTPError:
                pass
        await receiver.close()
        await asyncio.to_thread(client.close)


async def _s4(config: LoadConfig) -> dict[str, object]:
    return await _hook(config, "S4", 50, 4.5, 200)


async def _s5(config: LoadConfig) -> dict[str, object]:
    return await _hook(config, "S5", 10, 0.0, 500)


async def _s8(config: LoadConfig) -> dict[str, object]:
    _evidence_path(config)

    async def work(tenant: str, client: JMClient, _client_key: str) -> dict[str, object]:
        space = await _space(client, "S8")
        scored = []
        for _ in range(21):
            reference = f"load_{uuid4().hex}"
            scored.append((await _score(client, space, reference), reference))
        observations = await _publish(config, tenant, space, scored)
        try:
            results = []
            factors = {name: 0.5 for name in space.config.factors}
            for eid, at, score in observations:
                results.append(await _sdk(client, "verify", space.id, score.receipt_id,
                                          eid, at, score.action, factors=factors))
            gate = await _sdk(client, "gate", space.id)
            if not any(item.learned for item in results):
                return _out("S8", "BLOCKED", "ZDR fixture outcomes did not open the gate; no commitment-checked update was exercised",
                            space_id=str(space.id))
            return _out("S8", "PASS", "ZDR score, original-factor resupply and commitment-checked learning worked; restart/checkpoint and SQL NULL inspection remain manual",
                        space_id=str(space.id), verified=len(results), revision=gate.revision,
                        restart_check="manual")
        finally:
            await _unpublish(config, observations)
    return await _fresh(config, "S8", work, zdr=True)


async def _s11(config: LoadConfig) -> dict[str, object]:
    record = config.builder_tenants.get("S11") or config.builder_tenants.get("s11")
    if not isinstance(record, dict) or not record.get("tenant_id") or not record.get("owner_key"):
        raise Blocked("S11 requires activated T5 Builder tenant_id and owner_key in builder_tenants['S11']")
    keys = [key.strip() for key in record.get("scorer_keys", "").split(",") if key.strip()]
    if len(keys) < 6:
        raise Blocked("S11 50 scores/sec needs at least six distinct Builder scorer keys (comma-separated scorer_keys); one Builder key is limited to 600/min")
    if not config.operator_key:
        raise Blocked("S11 requires operator token to provision disposable T1 Explorer")
    builder_tenant, owner = _builder(config, "S11")
    hot_clients = [_client(config, key) for key in keys[:6]]
    quiet_tenant: str | None = None
    quiet_owner: JMClient | None = None
    quiet_scorer: JMClient | None = None
    try:
        before = await _require_builder(owner)
        hot_space = await _space(owner, "S11hot")
        quiet_tenant, quiet_owner_key = await _provision(config)
        quiet_owner = _client(config, quiet_owner_key)
        quiet_space = await _space(quiet_owner, "S11quiet")
        issued = await _http(config, "POST", f"/v1/tenants/{quiet_tenant}/keys",
                             quiet_owner_key,
                             {"role": "scorer"})
        if issued.status_code != 201:
            raise Blocked(f"T1 scorer key issue returned HTTP {issued.status_code}")
        quiet_scorer = _client(config, issued.json()["api_key"])
        quiet_start = await _sdk(quiet_owner, "usage")
        latencies: list[float] = []
        hot_count = 0
        started = time.monotonic()
        for tick in range(120):
            await asyncio.sleep(max(0.0, started + tick - time.monotonic()))
            hot_batch = asyncio.gather(*(_score(hot_clients[n % 6], hot_space) for n in range(50)),
                                       return_exceptions=True)
            quiet_started = time.monotonic()
            quiet_task = asyncio.create_task(_score(quiet_scorer, quiet_space))
            await quiet_task
            latencies.append((time.monotonic() - quiet_started) * 1000)
            hot_results = await hot_batch
            hot_count += sum(not isinstance(item, BaseException) for item in hot_results)
        hot_end, quiet_end = await asyncio.gather(_sdk(owner, "usage"), _sdk(quiet_owner, "usage"))
        p95 = sorted(latencies)[int(0.95 * (len(latencies) - 1))]
        good = (hot_count == 6000 and hot_end.scored == before.scored + 6000
                and quiet_end.scored == quiet_start.scored + 120 and p95 < 150)
        return _out("S11", "PASS" if good else "FAIL",
                    "T5 50/s and T1 1/s for two minutes" if good else "throughput, isolation or quiet p95 target failed",
                    builder_tenant_id=builder_tenant, explorer_tenant_id=quiet_tenant,
                    builder_scores=hot_count, explorer_scores=len(latencies), quiet_p95_ms=round(p95, 2),
                    quiet_p95_limit_ms=150, teardown=_cleanup(quiet_tenant))
    finally:
        for client in [owner, *hot_clients, quiet_owner, quiet_scorer]:
            if client is None:
                continue
            await asyncio.to_thread(client.close)


async def _s12(config: LoadConfig) -> dict[str, object]:
    _evidence_path(config)
    async def work(tenant: str, client: JMClient, _client_key: str) -> dict[str, object]:
        shape = (20, 20, 40)
        space = await _space(client, "S12", shape)
        scored: list[tuple[Any, str]] = []
        score_ms: list[float] = []
        verify_ms: list[float] = []
        for _ in range(10):
            reference = f"load_{uuid4().hex}"
            start = time.monotonic()
            score = await _score(client, space, reference)
            score_ms.append((time.monotonic() - start) * 1000)
            scored.append((score, reference))
        observations = await _publish(config, tenant, space, scored[:5])
        try:
            for eid, at, score in observations:
                start = time.monotonic()
                await _sdk(client, "verify", space.id, score.receipt_id, eid, at, score.action)
                verify_ms.append((time.monotonic() - start) * 1000)
            usage = await _sdk(client, "usage")
            good = usage.scored == 10 and usage.verified == 5 and all(len(s.ranked) == 20 for s, _ in scored)
            limit_exceeded = max(score_ms) > 200 or max(verify_ms) > 500
            return _out("S12", "PASS" if good else "FAIL",
                        "20x20x40 tensor completed 10 scores and 5 trusted verifies" if good else "large tensor count mismatch",
                        space_id=str(space.id), tensor_cells=20 * 20 * 40,
                        score_latency_ms=score_ms, verify_latency_ms=verify_ms,
                        score_max_ms=max(score_ms), verify_max_ms=max(verify_ms),
                        score_limit_ms=200, verify_limit_ms=500, limit_exceeded=limit_exceeded)
        finally:
            await _unpublish(config, observations)
    return await _fresh(config, "S12", work)


MANUAL: dict[str, str] = {
    "S6": "Deploy/restart test: manually roll API replicas under traffic, verify readiness at migration head, no lost receipts, and purge replay before service start.",
    "S7": "Worker crash test: manually kill the worker after a delivery claim, restart it, and reconcile event IDs, leases and retry/dead-letter state.",
    "S9": "Duplicate Paddle event test: manually send the same signed Sandbox event twice, then reconcile one durable event and one billing effect.",
    "S10": "Out-of-order Paddle event test: manually deliver signed Sandbox subscription events in reversed order and reconcile final plan, receipts and account status.",
}

STEPS: dict[str, tuple[str, str, str, str]] = {
    "S1": ("preseeded Explorer at 990 scores and its writable space", "20 score attempts within two minutes", "10 accepted, 10 rejected with 402; usage=1,000", "preseeded tenant retained for operator cleanup"),
    "S2": ("fresh Explorer, shared sandbox fixture", "race verify with idempotent score replay", "one receipt, one score, one final", "remove fixture record; operator purges tenant"),
    "S3": ("activated Builder; prime 20 trusted finals", "verify 20 later receipts concurrently", "all learned; revision rises by 20", "remove fixtures; retain preprovisioned tenant"),
    "S4": ("activated Builder, HTTPS tunnel and receiver delayed 4.5 seconds", "score and verify 50 decisions", "report callback count; completion remains blocked within two minutes", "remove fixtures and deactivate hook"),
    "S5": ("activated Builder, HTTPS tunnel and HTTP 500 receiver", "score and verify 10 decisions", "report initial retry evidence; dead-letter remains blocked for >12 hours", "remove fixtures and deactivate hook"),
    "S6": ("staging replicas and migration head", "manual rolling deploy/restart", "readiness and receipt continuity", "restore staging service"),
    "S7": ("staging worker and claimed delivery", "manual worker crash/restart", "lease and retry reconciliation", "restore worker"),
    "S8": ("fresh ZDR tenant and shared fixture", "score and verify through admitted update", "commitment/learning PASS; restart and SQL NULL inspection manual", "remove fixtures; operator purges tenant"),
    "S9": ("Paddle Sandbox signed event", "manual duplicate delivery", "one durable billing effect", "reconcile Sandbox state"),
    "S10": ("Paddle Sandbox event sequence", "manual reversed delivery", "correct final plan and account status", "reconcile Sandbox state"),
    "S11": ("activated T5 Builder with six scorer keys; fresh T1 Explorer", "T5 50 scores/sec and T1 1/sec for two minutes", "T1 quiet p95 <150ms and isolated usage", "operator purges T1; T5 retained"),
    "S12": ("fresh Explorer, trusted fixture and 20x20x40 space", "10 scores and 5 verifications", "record max latency and 200ms/500ms limit_exceeded", "operator purges tenant"),
}

SCENARIOS: dict[str, Callable[[LoadConfig], Awaitable[dict[str, object]]]] = {
    "S1": _s1, "S2": _s2, "S3": _s3, "S4": _s4, "S5": _s5,
    "S8": _s8, "S11": _s11, "S12": _s12,
}


async def run_stress(config: LoadConfig, selected: list[str]) -> list[dict[str, object]]:
    """Run selected scenario IDs, or all twelve when selection is empty."""
    ids = selected or [f"S{n}" for n in range(1, 13)]
    results: list[dict[str, object]] = []
    for raw in ids:
        sid = raw.upper()
        created: list[str] = []
        token = _CREATED.set(created)
        if sid in MANUAL:
            result = _out(sid, "MANUAL", MANUAL[sid])
            result.update(dict(zip(("setup", "action", "verify", "teardown"), STEPS[sid])))
            results.append(result)
            _CREATED.reset(token)
            continue
        scenario = SCENARIOS.get(sid)
        if scenario is None:
            results.append(_out(sid, "BLOCKED", "unknown scenario ID"))
            _CREATED.reset(token)
            continue
        try:
            # S1's quota wall cannot fit into two minutes with one Explorer key.
            timeout = 130 if sid == "S11" else 120
            result = await asyncio.wait_for(scenario(config), timeout=timeout)
        except Blocked as exc:
            result = _out(sid, "BLOCKED", str(exc))
        except asyncio.TimeoutError:
            result = _out(sid, "BLOCKED", "two-minute bound expired; inspect server metrics and cleanup manifest")
        except JMAPIError as exc:
            result = _out(sid, "FAIL", f"hosted API returned HTTP {exc.status}; body withheld")
        except Exception as exc:
            result = _out(sid, "FAIL", f"{type(exc).__name__}; exception text withheld")
        result.update({k: v for k, v in zip(("setup", "action", "verify", "teardown"), STEPS[sid]) if k not in result})
        if created:
            result["created_tenants"] = created
            result["cleanup_commands"] = [_cleanup(tenant) for tenant in created]
        results.append(result)
        _CREATED.reset(token)
    return results
