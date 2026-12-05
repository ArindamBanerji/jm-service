# Phase B consolidation sweep — 2026-12-05

## Scope and baseline

B0 was expected to fail and did; B0-FIX, B1, B2, B3 simulated-webhook, B4 and B5 are recorded as PASS in `docs/session_state.md`. The earlier B3 live Paddle sandbox attempt remains a separate FAIL. The pre-edit hosted/common baseline was **275 passed, 4 skipped, 0 failed**; hosted mypy found no errors in 49 files.

## Findings

| Finding | Severity | Source | Status / evidence |
|---|---|---|---|
| Score held a space row lock while computing | P1 | B0 | **Fixed in B0-FIX.** `hosted/jm_hosted/storage/flows.py:138` reads the checkpoint without a row lock; tenant lock is delayed until the commit tail at line 189. Verification still locks the space at line 272. B1 C6 checks score progress during a held verification lock. |
| PostgreSQL pool used a small default | P2 | B0 | **Fixed in B0-FIX.** `hosted/jm_hosted/storage/postgres.py:29` defaults to pool 20 plus 5 overflow. B1 C11 tests a restricted pool. |
| Active subscription update did not clear past-due status | P1 | B3 | **Fixed in B3.** `hosted/jm_hosted/billing/paddle.py:295` matches the subscription and base price before restoring active status and writing an audit operation; B3 B7 verifies scoring resumes. |
| Billing processing could fail with no diagnostic | P2 | This sweep | **Fixed.** `process_event_safely` now warns with event ID and error type; `submit_batch` warns with tenant/batch IDs and error type before quarantining. The warnings exclude exception messages and payloads. Two focused tests cover the behavior. |

## Invariants checked

- No space `FOR UPDATE` on the score read path; verification keeps its space lock. Tenant commit-tail locking remains intentional for quota, usage and audit consistency.
- Cancellation freezes paid writes, seals and submits charges before switching to canceled/Explorer status. Money calculations in metering use `Decimal` and integer cents. The B3 tests cover local ordering and carry, not Paddle's real acceptance of a charge after cancellation.
- No `_StoreProxy` or temporary fix marker remains in hosted Python code. Search for literal credentials found Bearer header construction and comparison, not embedded API keys. The score and space routers invoke the shared PII validator.
- Alembic reports a single linear head, `010_self_serve_auth`. Revisions 001–010 each define `upgrade` and `downgrade`; readiness expects 010.
- Concurrency, billing, recovery, and security each have executable tests. The suite runs against local PostgreSQL for B1/B3/B4/B5 integration cases.

## Validation limits carried into Phase C

The live billing item is an existing launch blocker. The remaining items are P3 coverage and future-maintenance follow-ups; they did not fail the current hosted suite or migration chain.

- **Live billing cutover remains blocked.** `docs/session_state.md` records A3 live Paddle cancellation acceptance as unverified, and the earlier B3 sandbox run as FAIL. The simulated B3 gate does not establish provider behavior. A provider-backed cancellation/charge flow must pass before live billing is enabled.
- B2's 30-minute sustained workload, paid webhook delivery load, and long retry/dead-letter path were not executed. Only S2, S8 and S12 ran live locally; the remaining load scenarios need the configured Phase C environment.
- B4 restore is a logical table snapshot/reinsert rehearsal, not a physical backup restore; populated migration rollback was exercised through 007→006, not all 001–010 edges.
- B3's 1,000-receipt reconciliation checks exact row and amount arithmetic after shifting meter rows into a prior month; it does not exercise a natural month boundary at that volume. B5's foreign-tenant denial assertion covers `gate`, while other protected endpoints rely on their own tests and scoped queries rather than that stress test.
- Historical migrations create tables from current ORM metadata (`hosted/migrations/schema.py`), with exclusions for later columns. The current chain passes, but future model changes could alter historical DDL; freeze migration definitions before the next schema change.

**Phase B local code/test baseline:** complete. **Phase C validation:** ready to begin. **Production launch:** blocked on live billing and remaining environment-backed load/recovery evidence.

## Final verification

- Hosted/common: **276 passed, 4 skipped, 0 failed** with `--timeout=180` (baseline: 275 passed, 4 skipped). The new test is the payload-safe deferred-event warning; the existing lost-reply test now checks the quarantine warning.
- `python -m mypy jm_hosted/ --config-file pyproject.toml`: **clean**, 49 source files.
- Alembic `heads` and `history`: one head at 010, no revision gap.
