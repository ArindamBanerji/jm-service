#!/usr/bin/env python3
"""
Diagnose PostgreSQL connection pool flakiness under concurrent test load. (v2)

Runs against the local PostgreSQL instance and reports:
  1. Max concurrent connections the server allows vs current usage
  2. SSL handshake success rate under burst load
  3. Connection open/close latency percentiles
  4. Whether the flakes correlate with connection count near max

Usage:
  python diagnose_pg_pool.py --dsn "postgresql://user:pass@localhost:5433/dbname"
  python diagnose_pg_pool.py --dsn "postgresql://user:pass@localhost:5433/dbname" --fix

The --fix flag prints recommended postgresql.conf and asyncpg pool changes.
"""

import argparse
import asyncio
import ssl
import time
import statistics
import sys

try:
    import asyncpg
except ImportError:
    print("ERROR: asyncpg not installed. Run: pip install asyncpg")
    sys.exit(1)


async def get_server_config(dsn: str) -> dict:
    """Read key PostgreSQL settings."""
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch("""
            SELECT name, setting, unit
            FROM pg_settings
            WHERE name IN (
                'max_connections',
                'superuser_reserved_connections',
                'ssl',
                'ssl_renegotiation_limit',
                'statement_timeout',
                'idle_in_transaction_session_timeout',
                'tcp_keepalives_idle',
                'tcp_keepalives_interval',
                'tcp_keepalives_count',
                'shared_buffers',
                'work_mem'
            )
            ORDER BY name
        """)
        config = {r["name"]: (r["setting"], r["unit"]) for r in rows}

        # Current connection count
        row = await conn.fetchrow("""
            SELECT count(*) as total,
                   count(*) FILTER (WHERE state = 'active') as active,
                   count(*) FILTER (WHERE state = 'idle') as idle,
                   count(*) FILTER (WHERE state = 'idle in transaction') as idle_in_tx
            FROM pg_stat_activity
            WHERE backend_type = 'client backend'
        """)
        config["_connections"] = dict(row)
        return config
    finally:
        await conn.close()


async def test_burst_connections(dsn: str, count: int, use_ssl: bool) -> dict:
    """Open `count` connections as fast as possible and measure failures."""
    counts = {"success": 0, "ssl_error": 0, "refused": 0, "timeout": 0, "other": 0}
    latencies = []
    errors = []
    lock = asyncio.Lock()

    ssl_ctx = ssl.create_default_context() if use_ssl else None
    if ssl_ctx:
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE

    gate = asyncio.Event()  # all tasks wait, then fire together

    async def try_connect(i: int):
        await gate.wait()
        t0 = time.monotonic()
        category = "other"
        latency = None
        error_msg = None
        try:
            conn = await asyncio.wait_for(
                asyncpg.connect(dsn, ssl=ssl_ctx if use_ssl else "prefer"),
                timeout=10.0,
            )
            latency = time.monotonic() - t0
            category = "success"
            await conn.close()
        except asyncio.TimeoutError:
            category = "timeout"
        except OSError as e:
            err = str(e).lower()
            if "ssl" in err or "handshake" in err:
                category = "ssl_error"
            elif "refused" in err or "reset" in err:
                category = "refused"
            else:
                category = "other"
                error_msg = f"[{i}] OSError: {e}"
        except asyncpg.exceptions.TooManyConnectionsError:
            category = "refused"
        except Exception as e:
            category = "other"
            error_msg = f"[{i}] {type(e).__name__}: {e}"

        async with lock:
            counts[category] += 1
            if latency is not None:
                latencies.append(latency)
            if error_msg:
                errors.append(error_msg)

    tasks = [asyncio.create_task(try_connect(i)) for i in range(count)]
    await asyncio.sleep(0.05)  # let all tasks reach gate.wait()
    gate.set()  # true simultaneous burst
    await asyncio.gather(*tasks)

    return {**counts, "latencies": latencies, "_errors": errors}


async def test_pool_churn(dsn: str, pool_size: int, iterations: int) -> dict:
    """Simulate test-fixture churn: acquire, run a trivial query, release."""
    pool = await asyncpg.create_pool(dsn, min_size=2, max_size=pool_size,
                                      command_timeout=10.0)
    success = 0
    error = 0
    latencies = []
    errors = []
    lock = asyncio.Lock()

    async def churn(i: int):
        nonlocal success, error
        t0 = time.monotonic()
        try:
            async with pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
            async with lock:
                latencies.append(time.monotonic() - t0)
                success += 1
        except Exception as e:
            async with lock:
                error += 1
                errors.append(f"[{i}] {type(e).__name__}: {e}")

    # Run in waves of pool_size to simulate parallel test fixtures
    for wave in range(0, iterations, pool_size):
        batch = [churn(wave + j) for j in range(min(pool_size, iterations - wave))]
        await asyncio.gather(*batch)

    await pool.close()
    return {"success": success, "error": error, "latencies": latencies, "_errors": errors}


def print_latency_stats(latencies: list, label: str):
    if not latencies:
        print(f"  {label}: no successful connections")
        return
    p50 = statistics.median(latencies)
    p95 = sorted(latencies)[int(len(latencies) * 0.95)] if len(latencies) >= 20 else max(latencies)
    p99 = sorted(latencies)[int(len(latencies) * 0.99)] if len(latencies) >= 100 else max(latencies)
    print(f"  {label}: p50={p50*1000:.0f}ms  p95={p95*1000:.0f}ms  p99={p99*1000:.0f}ms  n={len(latencies)}")


def print_recommendations(config: dict, burst: dict, churn: dict):
    print("\n" + "=" * 60)
    print("RECOMMENDATIONS")
    print("=" * 60)

    max_conn = int(config.get("max_connections", ("100",))[0])
    current = config.get("_connections", {}).get("total", 0)
    ssl_on = config.get("ssl", ("off",))[0] == "on"

    # 1. max_connections
    if max_conn < 200:
        print(f"\n1. INCREASE max_connections (currently {max_conn})")
        print(f"   Current usage: {current} connections")
        print(f"   Test suites open 20-40 connections for parallel fixtures.")
        print(f"   FIX: In postgresql.conf:")
        print(f"     max_connections = 200")
        print(f"   Then: sudo service postgresql restart (or in WSL2: pg_ctl restart)")
    else:
        print(f"\n1. max_connections OK ({max_conn}, {current} in use)")

    # 2. SSL
    ssl_errors = burst.get("ssl_error", 0)
    if ssl_errors > 0:
        print(f"\n2. SSL HANDSHAKE FAILURES: {ssl_errors} of {sum(v for k,v in burst.items() if k != 'latencies' and k != '_errors' and isinstance(v, int))}")
        print(f"   The SSL renegotiation under burst is the likely root cause.")
        print(f"   FIX options (pick one):")
        print(f"     a) In postgresql.conf: ssl = off  (dev only, not production)")
        print(f"     b) In postgresql.conf: ssl_renegotiation_limit = 0  (disable renego)")
        print(f"     c) In test conftest.py: use dsn without sslmode=require")
    elif ssl_on:
        print(f"\n2. SSL is on but no handshake failures under burst — not the bottleneck")
    else:
        print(f"\n2. SSL is off — not a factor")

    # 3. Connection refused / too many
    refused = burst.get("refused", 0)
    if refused > 0:
        print(f"\n3. CONNECTION REFUSED: {refused} times")
        print(f"   Server hit max_connections during burst.")
        print(f"   FIX: Increase max_connections (see #1) or reduce test parallelism.")

    # 4. Pool churn
    churn_errors = churn.get("error", 0)
    if churn_errors > 0:
        print(f"\n4. POOL CHURN ERRORS: {churn_errors} of {churn['success'] + churn['error']}")
        print(f"   Test fixtures are churning connections faster than the pool recycles.")
        print(f"   FIX: In conftest.py pool setup:")
        print(f"     min_size=5, max_size=20, max_inactive_connection_lifetime=30")
    else:
        print(f"\n4. Pool churn OK — no errors in {churn['success']} iterations")

    # 5. Timeout tuning
    timeout_count = burst.get("timeout", 0)
    if timeout_count > 0:
        print(f"\n5. TIMEOUTS: {timeout_count} connections took >10s to open")
        print(f"   FIX: In postgresql.conf:")
        print(f"     tcp_keepalives_idle = 60")
        print(f"     tcp_keepalives_interval = 10")
        print(f"     tcp_keepalives_count = 3")

    # Summary
    print(f"\n{'=' * 60}")
    total_issues = ssl_errors + refused + timeout_count + churn_errors
    if total_issues == 0:
        print("No issues found under simulated test load.")
        print("The flakes may be timing-dependent — rerun under actual pytest load.")
    else:
        print(f"Found {total_issues} issues. Apply the fixes above, restart PostgreSQL,")
        print(f"then rerun: python diagnose_pg_pool.py --dsn <dsn>")


async def main():
    parser = argparse.ArgumentParser(description="Diagnose PostgreSQL connection pool flakiness")
    parser.add_argument("--dsn", default=None,
                        help="PostgreSQL DSN (default: reads DATABASE_URL env var, "
                             "or builds from PG_HOST/PG_PORT/PG_DB/PG_USER/PG_PASSWORD)")
    parser.add_argument("--burst", type=int, default=50, help="Connections to open simultaneously (default 50)")
    parser.add_argument("--churn", type=int, default=200, help="Pool acquire/release iterations (default 200)")
    parser.add_argument("--pool-size", type=int, default=20, help="Pool size for churn test (default 20)")
    parser.add_argument("--fix", action="store_true", help="Print fix recommendations")
    args = parser.parse_args()

    # Resolve DSN: explicit > DATABASE_URL > PG_* components
    import os
    dsn = args.dsn
    if not dsn:
        dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        host = os.environ.get("PG_HOST", "localhost")
        port = os.environ.get("PG_PORT", "5433")
        db = os.environ.get("PG_DB", os.environ.get("POSTGRES_DB", "jm_service"))
        user = os.environ.get("PG_USER", os.environ.get("POSTGRES_USER", "postgres"))
        pw = os.environ.get("PG_PASSWORD", os.environ.get("POSTGRES_PASSWORD", ""))
        dsn = f"postgresql://{user}:{pw}@{host}:{port}/{db}"
    args.dsn = dsn

    print("=" * 60)
    print("PostgreSQL Connection Pool Diagnostics")
    print("=" * 60)
    # Mask password in printed DSN
    import re
    safe_dsn = re.sub(r'://([^:]+):([^@]+)@', r'://\1:****@', dsn)
    print(f"DSN: {safe_dsn}")

    # Step 1: Server config
    print("\n--- Server Configuration ---")
    try:
        config = await get_server_config(args.dsn)
    except Exception as e:
        print(f"ERROR: Cannot connect to PostgreSQL: {e}")
        sys.exit(1)

    conns = config.pop("_connections")
    for name, (val, unit) in sorted(config.items()):
        print(f"  {name}: {val} {unit or ''}")
    print(f"  current connections: {conns['total']} (active={conns['active']}, idle={conns['idle']}, idle_in_tx={conns['idle_in_tx']})")

    ssl_on = config.get("ssl", ("off",))[0] == "on"

    # Step 2: Burst test
    print(f"\n--- Burst Test ({args.burst} simultaneous connections) ---")
    burst = await test_burst_connections(args.dsn, args.burst, use_ssl=ssl_on)
    print(f"  success: {burst['success']}")
    print(f"  ssl_error: {burst['ssl_error']}")
    print(f"  refused: {burst['refused']}")
    print(f"  timeout: {burst['timeout']}")
    print(f"  other: {burst['other']}")
    if burst["_errors"]:
        for e in burst["_errors"][:5]:
            print(f"    {e}")
    print_latency_stats(burst["latencies"], "connect latency")

    # Step 3: Pool churn test
    print(f"\n--- Pool Churn Test ({args.churn} iterations, pool_size={args.pool_size}) ---")
    churn = await test_pool_churn(args.dsn, args.pool_size, args.churn)
    print(f"  success: {churn['success']}")
    print(f"  error: {churn['error']}")
    if churn["_errors"]:
        for e in churn["_errors"][:5]:
            print(f"    {e}")
    print_latency_stats(churn["latencies"], "acquire+query latency")

    # Step 4: Recommendations
    if args.fix or (burst["ssl_error"] + burst["refused"] + burst["timeout"] + churn["error"] > 0):
        print_recommendations(config, burst, churn)


if __name__ == "__main__":
    asyncio.run(main())
