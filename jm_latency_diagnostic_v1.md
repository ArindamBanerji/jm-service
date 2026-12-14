# JM latency diagnostic v1

Date: 2026-12-13 · Commit: `89ea7e1` · Diagnostic-only runtime wrappers; no
hosted production files were changed.

## Scope and limitations

The standalone harness ran against a disposable SQLite database with 30
sequential raw-factor score requests per conservation mode, a separate
30-request entity-id workload, propagation fan-outs of 0/1/4/10, five
simultaneous four-target finalizations, five queued ten-target chains, and an
expired-worker-lease recovery. PostgreSQL was not available in this run:
`JM_DIAGNOSTIC_POSTGRES_URL` was not configured, and the harness refuses to
probe a shared or remote database. The historical V3-03 qualification remains
the only PostgreSQL comparison: clinical/dealer score p95 172.34/163.66 ms;
SQLite pilot p95 315.93/318.67 ms. Those are not the same workload.

Segment timers are nested hosted-function timers. Their p95 values are
independent contributions and must not be arithmetically added to the measured
request p95. The residual is the non-attributed lower bound after subtracting
the aligned timers; zero p50 means nested instrumentation consumed the whole
observed request, not that parsing took zero time.

## Scoring waterfall

Raw factors, conservation enabled; values are p50 / p95 / p99 milliseconds:

```text
tenant lookup + auth              45.97 / 64.09 / 69.87
factor extraction / map compile    0.10 /  0.17 /  0.19
GAE scorer.score                   0.75 /  1.79 /  2.06
category gate                      3.23 /  5.73 /  7.98
tenant conservation charge        14.79 / 24.18 / 33.23
receipt creation + DB write       78.35 /115.58 /146.38
unattributed residual              0.00 /  2.54 /  5.78
measured total                   139.36 /186.40 /219.68
```

Raw factors, conservation disabled, measured total: **130.90 / 149.35 /
159.02 ms**. Its charge and category-gate timers were 0.00 / 0.00 / 0.00 ms.
The enabled-minus-disabled p95 delta was **37.05 ms** in this run; the direct
gate components were 24.18 ms charge plus 5.73 ms category-window p95. This
difference is contention-sensitive and should not be treated as a stable
causal estimate from one 30-request sample.

Entity-id workload, conservation enabled, measured total: **182.19 / 250.10 /
262.28 ms**. Entity resolution was **5.75 / 12.43 / 12.84 ms**. The other
important p95 segments were receipt/DB **161.33 ms**, tenant lookup/auth
**64.86 ms**, rate-limit DB write **38.31 ms**, conservation charge **29.75
ms**, category gate **7.37 ms**, and scorer **2.14 ms**.

Top three p95 contributors in the raw enabled run were:

1. Receipt creation + DB write: 115.58 ms.
2. Tenant lookup + authentication: 64.09 ms.
3. Rate-limit DB write: 38.27 ms.

SQL cursor execution itself was only **1.40 / 4.00 / 6.69 ms** per statement
in the raw enabled run. The larger receipt transaction timer includes waiting
between statements and transaction/commit behavior; this is the relevant
SQLite writer-serialization signal, not the cursor-execution percentile.

## Propagation scaling

Each row is one diagnostic shape, so the p50/p95/p99 fields are the observed
single-shape sample rather than a statistically meaningful distribution:

| Targets | Enqueue ms | Drain ms | Completion ms | Page p95 ms | Per-target ms | Result |
|---:|---:|---:|---:|---:|---:|---|
| 0 | 19.30 | 4.75 | 49.94 | 0.00 | 0.00 | completed |
| 1 | 42.94 | 4.47 | 76.55 | 16.25 | 16.25 | completed |
| 4 | 54.45 | 4.83 | 85.27 | 24.13 | 6.03 | completed |
| 10 | 217.83 | 124.46 | 372.22 | 37.14 | 3.71 | queued then drained |

The five-way concurrent four-target run completed all five chains with no
errors; latency was **266.95 / 349.09 / 349.09 ms**, with queue depth zero
because four-target chains use the qualified synchronous path in this fixture.
The sustained five-chain, ten-target run reached queue depth **5**, applied
50 effects, and drained at **54.71 effects/second** after **362.43 ms** of
enqueue work and **913.95 ms** of drain work.

The enqueue itself is already above the 25 ms incremental budget at one and
four targets in this SQLite probe. Under the five-way contention run, the
dominant cost is the foreground transaction/DB path, not the scorer. Ten
targets move work to the queue, where worker processing and SQLite write
serialization dominate completion time.

## Worker recovery

The recovery probe claimed a queued five-target chain, expired its work and
tenant-slot leases to model a killed worker, reclaimed it with a replacement
worker, and applied all five effects exactly once. Recovery took **286.45 ms**
in this SQLite run. Queued work is therefore recoverable after worker loss;
it is not silently discarded.

## Classifications

| Finding | Classification | Evidence |
|---|---|---|
| Synchronous fan-out misses 25 ms under contention | ARCHITECTURAL | Five-way four-target contention reached 349.09 ms p95; V3-03 already defers larger chains. |
| Receipt/commit transaction dominates scoring | OPTIMIZATION + INFRASTRUCTURE | Receipt transaction p95 115.58 ms raw and 161.33 ms entity; SQLite cursor execution is much smaller. |
| Conservation gate adds measurable per-issuance work | OPTIMIZATION | Direct charge/category components were about 29.91 ms p95; no cache layer was observed. |
| SQLite write serialization | INFRASTRUCTURE | Transaction tails are much larger than individual SQL execution and vary sharply between runs. |
| Queue drains after worker loss | ACCEPTABLE | Replacement claim recovered and applied all five effects exactly once. |
| Full-cycle p95 2,632.1 ms vs 1,500 ms | INFRASTRUCTURE / OPTIMIZATION | V3-03 measured this as a workload-level result; it includes concurrent setup, batches, verification and export, not only scorer time. |

## Conclusion and target

The latency is primarily in tenant admission/rate-limit and receipt/commit
transactions, with entity resolution adding a smaller cost. The GAE scorer is
not the bottleneck. Propagation is architectural once synchronous fan-out is
contended; queueing is the correct production boundary, while transaction
batching, rollups, rate-limit persistence and PostgreSQL pool/lock tuning are
optimization or infrastructure work.

A realistic hosted target is **p95 <200 ms for an individual PostgreSQL score
request** with representative state and a declared pool. Treat propagation as
an asynchronous queue-age/drain SLA. Keep the 25 ms target only for a
qualified zero-effect or tiny synchronous path, and treat the 1,500 ms
full-cycle threshold as a workload acceptance signal rather than a per-request
API SLA.
