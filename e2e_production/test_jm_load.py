"""JM Production Load Test — sustained concurrent scoring against live Railway.

Measures: latency (p50/p95/p99), error rate, throughput under load.
Does NOT use mocks — every request hits the live server.

Requires: JM_API_KEY, OPERATOR_TOKEN env vars.
Run from repo root: python e2e_production/test_jm_load.py

Configurable via env:
  LOAD_CONCURRENCY  — parallel workers (default: 5)
  LOAD_DURATION_S   — seconds to run (default: 30)
  LOAD_TIER         — tier to test at: free/pro/scale (default: pro)
"""
import asyncio
import os
import statistics
import sys
import time
from dataclasses import dataclass, field
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx


@dataclass
class LoadResult:
    total: int = 0
    success: int = 0
    errors: int = 0
    quota_hits: int = 0
    latencies_ms: list[float] = field(default_factory=list)
    error_details: list[str] = field(default_factory=list)


BASE_URL = os.environ.get("PROD_BASE_URL", "https://dlj.dakshineshwari.net").rstrip("/")
JM_URL = f"{BASE_URL}/jm"
API_KEY = os.environ.get("JM_API_KEY", "")
OPERATOR_TOKEN = os.environ.get("OPERATOR_TOKEN", "")
CONCURRENCY = int(os.environ.get("LOAD_CONCURRENCY", "5"))
DURATION_S = int(os.environ.get("LOAD_DURATION_S", "30"))
TIER = os.environ.get("LOAD_TIER", "pro")


async def setup_tier(client: httpx.AsyncClient, tenant_id: str, plan: str) -> bool:
    """Set tier via operator endpoint."""
    r = await client.post(
        f"{JM_URL}/v1/admin/set-tier",
        json={"tenant_id": tenant_id, "plan": plan},
        headers={"Authorization": f"Bearer {OPERATOR_TOKEN}",
                 "Content-Type": "application/json"},
        timeout=15,
    )
    return r.status_code == 200


async def get_space(client: httpx.AsyncClient) -> dict | None:
    """Get the first space's config."""
    r = await client.get(
        f"{JM_URL}/v1/spaces",
        headers={"Authorization": f"Bearer {API_KEY}"},
        timeout=15,
    )
    if r.status_code == 200:
        items = r.json().get("items", [])
        if items:
            return items[0]
    return None


async def score_once(client: httpx.AsyncClient, space_id: str,
                     category: str, factors: list[str]) -> tuple[float, str]:
    """Score one decision, return (latency_ms, status)."""
    idempotency_key = str(uuid4())
    body = {
        "category": category,
        "factors": {f: 0.5 for f in factors},
        "reference": {"reference_id": f"load-{uuid4().hex[:8]}"},
    }
    start = time.perf_counter()
    try:
        r = await client.post(
            f"{JM_URL}/v1/spaces/{space_id}/score",
            json=body,
            headers={"Authorization": f"Bearer {API_KEY}",
                     "Content-Type": "application/json",
                     "Idempotency-Key": idempotency_key},
            timeout=15,
        )
        elapsed = (time.perf_counter() - start) * 1000
        if r.status_code in (200, 201):
            return elapsed, "ok"
        elif r.status_code == 409:
            return elapsed, "quota"
        elif r.status_code == 429:
            return elapsed, "rate_limited"
        else:
            return elapsed, f"http_{r.status_code}"
    except Exception as e:
        elapsed = (time.perf_counter() - start) * 1000
        return elapsed, f"error:{type(e).__name__}"


async def worker(worker_id: int, client: httpx.AsyncClient,
                 space_id: str, category: str, factors: list[str],
                 result: LoadResult, stop_event: asyncio.Event):
    """Continuously score until stop_event is set."""
    while not stop_event.is_set():
        latency, status = await score_once(client, space_id, category, factors)
        result.total += 1
        if status == "ok":
            result.success += 1
            result.latencies_ms.append(latency)
        elif status == "quota":
            result.quota_hits += 1
        elif status == "rate_limited":
            result.errors += 1
            result.error_details.append(f"worker-{worker_id}: rate_limited")
            await asyncio.sleep(1)  # back off on rate limit
        else:
            result.errors += 1
            if len(result.error_details) < 20:
                result.error_details.append(f"worker-{worker_id}: {status} ({latency:.0f}ms)")
        # Small jitter to avoid thundering herd
        await asyncio.sleep(0.01)


async def run_load_test():
    if not API_KEY:
        print("ERROR: Set JM_API_KEY")
        sys.exit(1)
    if not OPERATOR_TOKEN:
        print("ERROR: Set OPERATOR_TOKEN")
        sys.exit(1)

    print(f"\n{'='*60}")
    print(f"JM Production Load Test")
    print(f"Target: {JM_URL}")
    print(f"Concurrency: {CONCURRENCY} workers")
    print(f"Duration: {DURATION_S}s")
    print(f"Tier: {TIER}")
    print(f"{'='*60}\n")

    async with httpx.AsyncClient(timeout=15) as client:
        # --- Setup ---
        print("=== Setup ===")

        # Get tenant_id
        r = await client.get(f"{JM_URL}/v1/usage",
                             headers={"Authorization": f"Bearer {API_KEY}"})
        if r.status_code != 200:
            print(f"  ✗ Usage endpoint failed: {r.status_code}")
            sys.exit(1)
        tenant_id = r.json().get("tenant_id")
        initial_plan = r.json().get("plan")
        initial_scored = r.json().get("scored", 0)
        print(f"  ✓ Tenant: {tenant_id[:8]}...")
        print(f"  ✓ Current plan: {initial_plan}, scored: {initial_scored}")

        # Set tier for load test
        if TIER != initial_plan:
            if await setup_tier(client, tenant_id, TIER):
                print(f"  ✓ Set tier to {TIER}")
            else:
                print(f"  ✗ Failed to set tier to {TIER}")
                sys.exit(1)

        # Get space config
        space = await get_space(client)
        if not space:
            print("  ✗ No space found")
            sys.exit(1)
        space_id = space["id"]
        config = space["config"]
        category = config["categories"][0]
        factors = config["factors"]
        print(f"  ✓ Space: {space_id[:8]}... ({len(factors)} factors)")

        # --- Run load ---
        print(f"\n=== Running {CONCURRENCY} workers for {DURATION_S}s ===")
        result = LoadResult()
        stop_event = asyncio.Event()

        workers = [
            asyncio.create_task(
                worker(i, client, space_id, category, factors, result, stop_event)
            )
            for i in range(CONCURRENCY)
        ]

        start_time = time.perf_counter()

        # Progress updates every 5s
        elapsed = 0
        while elapsed < DURATION_S:
            await asyncio.sleep(min(5, DURATION_S - elapsed))
            elapsed = time.perf_counter() - start_time
            rps = result.success / elapsed if elapsed > 0 else 0
            print(f"  [{elapsed:.0f}s] {result.total} req, {result.success} ok, "
                  f"{result.errors} err, {result.quota_hits} quota, "
                  f"{rps:.1f} rps")

        stop_event.set()
        await asyncio.gather(*workers, return_exceptions=True)
        total_time = time.perf_counter() - start_time

        # --- Results ---
        print(f"\n{'='*60}")
        print(f"RESULTS")
        print(f"{'='*60}")
        print(f"  Duration:     {total_time:.1f}s")
        print(f"  Total:        {result.total} requests")
        print(f"  Success:      {result.success}")
        print(f"  Errors:       {result.errors}")
        print(f"  Quota hits:   {result.quota_hits}")
        print(f"  Throughput:   {result.success / total_time:.1f} rps")

        if result.latencies_ms:
            sorted_lat = sorted(result.latencies_ms)
            print(f"  Latency p50:  {sorted_lat[len(sorted_lat)//2]:.0f}ms")
            p95_idx = int(len(sorted_lat) * 0.95)
            print(f"  Latency p95:  {sorted_lat[p95_idx]:.0f}ms")
            p99_idx = int(len(sorted_lat) * 0.99)
            print(f"  Latency p99:  {sorted_lat[p99_idx]:.0f}ms")
            print(f"  Latency max:  {max(sorted_lat):.0f}ms")
            print(f"  Latency mean: {statistics.mean(sorted_lat):.0f}ms")

        if result.error_details:
            print(f"\n  Errors (first 10):")
            for e in result.error_details[:10]:
                print(f"    ✗ {e}")

        # --- Verify usage increased ---
        print(f"\n=== Post-load verification ===")
        r = await client.get(f"{JM_URL}/v1/usage",
                             headers={"Authorization": f"Bearer {API_KEY}"})
        if r.status_code == 200:
            final_scored = r.json().get("scored", 0)
            delta = final_scored - initial_scored
            print(f"  ✓ Scored delta: {delta} (started {initial_scored}, now {final_scored})")
            if delta >= result.success:
                print(f"  ✓ All {result.success} scores recorded in usage")
            else:
                print(f"  ⚠ Usage delta {delta} < success count {result.success} "
                      f"(may need a moment to settle)")

        # --- Restore tier ---
        if TIER != initial_plan:
            if await setup_tier(client, tenant_id, initial_plan):
                print(f"  ✓ Restored tier to {initial_plan}")
            else:
                print(f"  ✗ Failed to restore tier")

        # --- Pass/Fail ---
        error_rate = result.errors / result.total if result.total > 0 else 0
        p95 = sorted_lat[p95_idx] if result.latencies_ms else 0

        print(f"\n{'='*60}")
        if error_rate > 0.05:
            print(f"FAIL: error rate {error_rate:.1%} exceeds 5% threshold")
            sys.exit(1)
        elif p95 > 2000:
            print(f"FAIL: p95 latency {p95:.0f}ms exceeds 2000ms threshold")
            sys.exit(1)
        elif result.success == 0:
            print(f"FAIL: zero successful requests")
            sys.exit(1)
        else:
            print(f"PASS: {result.success} ok, {error_rate:.1%} errors, "
                  f"p95={p95:.0f}ms, {result.success/total_time:.1f} rps")
        print(f"{'='*60}")


if __name__ == "__main__":
    asyncio.run(run_load_test())
