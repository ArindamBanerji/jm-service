# R9 expertise rollout qualification

## Decision

**Proceed to a staged deterministic canary after applying migration 050.** The release gate requires zero application SQL against queue tables when `BRAIN_ENGINE_ENABLED=false`, including reads, cleanup, and billing. R8 used durable worker leases for synchronous external extraction and queried the queue during retention. The initial gate reproduced those calls.

Synchronous requests now reserve and replay the ordinary tenant/space-scoped scan record and consume its existing daily capacity. They resolve registered credentials and check consent before each external call and again before publication. The monthly worker budget applies to queued work. A rollback leaves existing jobs pending. Status and replay use the ordinary scan record and do not start a worker.

Migration `050_scan_envelopes` moves live pending encrypted documents into their existing scan rows. The source marker required by the worker remains in the queue. Expiry, source revocation, and erasure can now clear the document through pre-R4 cleanup while workers are disabled. Job metadata and completed archives resume their own maintenance on re-enable. Tenant deletion relies on existing database foreign-key cascades for queue tables.

## Local acceptance evidence

| Check | Evidence |
|---|---|
| Deterministic life cycle | The deterministic extractor was available through its built-in registration and processed an enrolled text source through a durable job. An owner selected an actionable candidate by distance. Human confirmation returned `learned=false`. Primary gate, recipient transfer preview, transfer readiness, primary receipt window and rankings for cold and established subjects matched the pre-hint snapshots. Five qualifying primary finals graduated the cold subject. Replaying the hint returned a historical 409. |
| Tenant separation | Two tenants registered the same extractor name with different credentials. Only A consumed a scan slot. B could read neither A's preview nor its extractor health and could not ingest A's candidate. Erasure removed A's tenant and tenant-scoped rows. B subsequently completed a scan with its own credential. The transport used synthetic responses. |
| Enabled operation | Requests with `Prefer: respond-async` returned scoped scan IDs. The worker published candidates. The deep health endpoint reported its heartbeat. The scheduler completed both cleanup and archive jobs against backdated records. |
| Rollback and resume | A registered job was held pending across shutdown and startup with the flag off. A replay returned the queued scan without dispatch. A fresh inline scan completed. The pending job retained zero attempts, then completed after the engine was re-enabled. |
| Operator workspace and demo | Chromium checked source provenance, weight and primary placement, graduation via the real verify API and historical replay, and the guided review and deferral flow. For the polling flow, a disposable SQLite worker held its real lease until the browser read the running status. The demo read actual queued, running and completed responses. |
| TB-1 | 80/80 passed in 191.27 seconds with `--fast` against a disposable loopback PostgreSQL service. |

Qualification caught a rollback defect in which replay could execute a queued job while workers were disabled. The synchronous path now returns the existing pending scan ID. The demo can submit an enrolled source and poll its scoped status URL. The combined app supports the `Prefer` header on allowed-origin preflights.

## Verification results

| Suite | Result |
|---|---|
| Two end-to-end cases | Both passed on SQLite and on PostgreSQL. |
| Three independent rollout cases | 3 passed. The SQL listener covered startup, scope creation, builtin and external scans, retention, and entity, space and tenant deletion. The rollback drill also checked pending-preview polling and encrypted source expiry. |
| Expert-panel Playwright file | 14 passed, including all four R9 cases. The retry case recovered from a simulated HTTP 503 while reading an actual worker result. |
| Combined-app route and CORS checks | 8 passed. |
| Withdrawal recovery delegated to the root suite | 5 passed. |
| Full hosted regression | The full invocation reported 1,737 passed, one failed, and one delegated skip. The failed purge audit expected explicit row counts from paused queue tables. After covering both flag settings, all 29 purge, operations, and rollout cases passed. Matching results against the final 1,740 collected IDs yields 1,739 distinct passes and one delegated skip. |
| Static checks | Mypy passed on all 20 changed Python files. The frontend production build and whitespace checks passed. Alembic reported one head, `050_scan_envelopes`. |

The purge test seeds every product table and restores a backup taken before deletion. It now verifies all surviving rows in both flag settings. The paused audit reports counts for the tables it explicitly deletes. The enabled audit also reports queue counts. A preliminary run under concurrent local load had two intermittent assertions and timed out in a PostgreSQL stress test. All three cases passed during the subsequent full invocation. That pytest process stayed alive after printing its final summary. The finished worker was stopped so the harness could tear down its service and database.

## Staged rollout

1. The JM release operator owns the rollout and rollback decision. Drain old worker processes and pause admissions for the data migration. Upgrade to revision `050_scan_envelopes` before starting the new application with background workers disabled. Rerun the disabled-mode SQL gate. Older worker binaries read the encrypted source from its previous location.
2. Enroll one synthetic staging tenant and one deterministic calibration. Compare primary rankings, gate state, and transfer readiness before and after hint review. Verify an established control stays unaffected.
3. Enable the queue on an isolated canary deployment. Check queue depth, running and stale counts, and last heartbeat on deep health. Confirm that scoped polling, erasure during work, and rollback preserve their acceptance results before expanding traffic.
4. Approve webhook and LLM registrations separately. Validate the recipient, credential binding, consent, held-out calibration and dispatch budget for each. Pause external admission on a budget discrepancy, stale publication, failed erasure or missing heartbeat. Reconcile ambiguous dispatches before retrying.
5. Before claiming expert benefit, evaluate independently verified cold-start subjects on held-out sources. Record sample sizes, comparison groups and uncertainty. This qualification measured functional behavior with synthetic subjects. It did not estimate a live accuracy lift.

No production deployment or external provider qualification was performed in this run.
