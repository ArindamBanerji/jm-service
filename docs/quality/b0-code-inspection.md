# B0 Code Inspection — Score/Verify Path Analysis
Date: 2026-12-04

## Results

Paths below are relative to the repository root. This is a read-only code inspection; runtime concurrency and load were not tested.

| # | Question | Answer | Evidence | Severity |
|---|---|---|---|---|
| Q1 | Score write lock? | **YES.** The database score path locks the tenant and space rows before scoring. | `hosted/jm_hosted/routers/score.py:20-24`; `hosted/jm_hosted/storage/flows.py:114-119` | **P1** |
| Q2 | First-of-month row? | **(b)** Get the current UTC-month row; insert it with `scored=1` if missing, before inserting the metering row. | `hosted/jm_hosted/storage/flows.py:142-153,198-208`; `hosted/jm_hosted/db/models.py:132-133` | OK |
| Q3 | Pool max_size? | **Unconfigured/default.** The engine call passes no `pool_size`, `max_overflow`, or asyncpg `max_size`; `config.py` has no pool setting. | `hosted/jm_hosted/storage/postgres.py:23-26`; `hosted/jm_hosted/config.py:5-12` | **P2** |
| Q4 | Verify FOR UPDATE? | **YES.** In one transaction it locks `tenants` first, then `spaces`; a learned verdict updates the space checkpoint and revision. | `hosted/jm_hosted/routers/verify.py:24-28`; `hosted/jm_hosted/storage/flows.py:215-218,277-302` | OK |
| Q5 | Concurrent idempotency? | **Returns 200 by serialization, without catching `IntegrityError`.** The second request waits on the tenant lock, then finds the first decision, checks the digest, and marks replay; middleware changes 201 to 200. The unique constraint is a final guard. | `hosted/jm_hosted/storage/flows.py:114-119,134-141,192-197`; `hosted/jm_hosted/main.py:77-82`; `hosted/jm_hosted/db/models.py:60` | OK under the current lock scheme |
| Q6 | Cursor watermark? | **Watermark present, unlocked.** The first page obtains the maximum committed ledger sequence and last sort key in one SQL statement; later pages use the signed sequence bound. No space lock or serializable transaction is shown. | `hosted/jm_hosted/routers/ledger.py:105-125,147-152`; `hosted/jm_hosted/routers/ledger.py:46-60` | OK for the current serialized per-space writers; reassess with Q1 fix |
| Q7 | Month-close lock? | **Locked.** `seal_month` takes the tenant `FOR UPDATE` lock before reading meter rows and inserting the batch; score takes the same tenant lock before writing usage and meter rows. The batch amount is calculated from `meter_outbox`, not directly from `monthly_usage.scored`. | `hosted/jm_hosted/billing/metering.py:26-32,52-68`; `hosted/jm_hosted/storage/flows.py:114-115,198-208` | OK |
| Q8 | Worker backpressure? | **(a) YES** `SKIP LOCKED`; **(b) YES** five scheduled retries, then `dead_letter`; **(c) NO** max queue depth or queue rate limit in this path (100 sends per run); **(d) YES** 30-second lease and expired-lease reclamation. | `hosted/jm_hosted/worker.py:70-71,95-126,137-149,162-164` | OK |

## P1 Findings (must fix before load test)

1. **Scoring serializes writes by tenant and space.** `hosted/jm_hosted/storage/flows.py:114-119` locks both rows with `FOR UPDATE` before checkpoint reads, scoring, and usage writes. Remove the space write lock from the score path and redesign the tenant quota/usage synchronization so independent scores can proceed concurrently while remaining correct. The current tenant lock also serializes scores across spaces. Once removed, preserve the idempotent replay guarantee at `hosted/jm_hosted/storage/flows.py:134-141,192-197` with a conflict-safe insert/re-read path and recheck ledger snapshot ordering.

## P2 Findings (fix before launch)

1. **Connection pool capacity is implicit.** `hosted/jm_hosted/storage/postgres.py:23-26` creates the async engine without pool settings, and `hosted/jm_hosted/config.py:5-12` exposes none. Add environment-configurable pool capacity and overflow settings, then size them against API and worker concurrency and the database connection budget.

## Follow-up dependency

The Q5 and Q6 conclusions rely on the current score/verify lock ordering. Reassess both when fixing Q1: `hosted/jm_hosted/storage/flows.py:114-119,134-141` and `hosted/jm_hosted/routers/ledger.py:109-125`.
