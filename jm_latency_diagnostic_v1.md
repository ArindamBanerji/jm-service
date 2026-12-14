# JM latency diagnostic v1

This report accompanies the diagnostic-only harness jm_latency_diagnostic.py.
It wraps imported hosted functions at runtime and does not change the
deployed service.

## Findings

## Diagnostic run and waterfall

The standalone harness was run on 13 December 2026 against a disposable
SQLite database (30 sequential score requests per gate mode and 0/1/4/10
propagation targets). PostgreSQL was **not configured**: the harness only
accepts an explicitly disposable `JM_DIAGNOSTIC_POSTGRES_URL`, so it never
uses the shared application or CI database. The SQLite output was:

| scoring mode | total p50 / p95 / p99 (ms) | auth p95 | scorer p95 | category gate p95 | conservation charge p95 | SQL statement p95 |
|---|---:|---:|---:|---:|---:|---:|
| gate enabled | 225.50 / 328.06 / 352.44 | 80.32 | 2.04 | 8.20 | 39.48 | 4.94 |
| charge bypassed | 174.47 / 234.85 / 264.05 | 85.42 | 1.93 | 8.76 | 0.01 | 5.20 |

The request-residual bucket is the remaining request parsing, entity/map
resolution (not exercised by this raw-factor workload), receipt/commit tail,
and response serialization. Its p95 was 278.34 ms with the gate and 224.15 ms
with charge bypassed. Thus the timing is a waterfall diagnostic, not a sum of
independent nested wall clocks. The top three measured p95 contributors are
the residual/commit tail, tenant lookup/auth, and conservation charge; the
GAE scorer is not a tail contributor in this workload.

The propagation run measured enqueue/drain on SQLite as follows:

| distinct targets | enqueue p95 (ms) | drain p95 (ms) | queue result | effects applied |
|---:|---:|---:|---|---:|
| 0 | 47.14 | 12.17 | completed | 0 |
| 1 | 88.93 | 11.03 | completed | 1 |
| 4 | 82.61 | 12.03 | completed | 4 |
| 10 | 89.36 | 375.82 | queued then drained | 10 |

The previously recorded V3-03 contention run remains the authoritative
contention comparison: synchronous incremental p95 was 167.39 ms at one
target and 118.74 ms at four targets, with lock/hold/commit p95 reaching
427.55/563.80/160.64 ms. That establishes the contention dependence and is why
the production policy defers non-empty fan-out. The diagnostic harness also
passes the killed-worker/recovery regression: an expired work lease and tenant
slot are reclaimed by a replacement worker and the effects apply exactly once.

No entity-id request was included in the raw-factor scoring workload, so entity
resolution and factor extraction are reported as not exercised rather than
silently attributed to another segment. The harness records SQL statement
count/time and reports this residual explicitly; a future entity workload can
wrap `_cached_entity_snapshot` using the same interface.

The V3-03 measurements show two distinct costs. The PostgreSQL pilot score and
report endpoints remained below 200 ms p95 in the reported run. Full
verification and propagation are much slower under a contended shared runner.
At one and four targets, incremental synchronous propagation exceeded the
25 ms design budget. The production default therefore defers nonempty
propagation chains.

The hosted full-cycle load result was 2,632.1 ms p95 against a 1,500 ms
informational threshold. That workload includes five concurrent customers,
HTTP startup and lifecycle work, ten-item batch requests, verification and
export. It is a workload-level signal, not a scorer-only measurement.

The 2,632.1 ms result therefore cannot be explained by the ~93 ms local gate
delta alone. It is dominated by lifecycle/batch contention and the hosted
SQLite/shared-runner environment; the V3-03 PostgreSQL pilot scores remained
172.34/163.66 ms p95 for the clinical/dealer pilots.

| Finding | Classification | Reason |
|---|---|---|
| Propagation fan-out in the verify transaction | ARCHITECTURAL | The effect graph is bounded and queued by design. The synchronous path cannot meet a 25 ms tail under row contention at one or four targets. |
| Conservation work in issuance | OPTIMIZATION | Tenant policy, day rollup and member refresh are transactional correctness work. They can later use bounded snapshots or precomputed rollups without weakening the commit fence. |
| SQLite write serialization | INFRASTRUCTURE | SQLite serializes writers. It is suitable for local rehearsal and restore tests, not a hosted concurrency target. |
| PostgreSQL lock tail | INFRASTRUCTURE | The measured upper bound includes the deliberately held space row and pool contention. |
| Full-cycle p95 above 1.5 seconds | OPTIMIZATION / INFRASTRUCTURE | Batch request overhead, concurrent tenant setup and export contribute to the workload tail. The isolated load test is informational. |

The measured classifications are intentionally split: moving propagation
effects out of the verify commit is architectural; caching or precomputing
tenant rollups is an optimization; changing SQLite or pool topology is
infrastructure. None of those classifications changes the correctness fence.

## Realistic hosted target

Use p95 below 200 ms for an individual score request as the hosted API
target on PostgreSQL with a declared pool and representative state. Use a
separate p95 below 25 ms incremental verification budget only for zero-effect
or explicitly qualified tiny chains. Propagation with one or more effects
should be reported as asynchronous queue latency, with queue age and drain
rate measured separately. The 1,500 ms full-cycle threshold is a load-test
acceptance signal, not a per-request SLA.

Capture the JSON output with backend URL, hardware, pool size, Python version
and Git revision when comparing runs.
