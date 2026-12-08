# SWEEP-JM · Hosted scale, correctness and performance audit

**Revision `aa372b7` · 59 findings · 8 P1 · 36 P2 · 15 P3.**

## Scope and verification

Reviewed all 74 source/template files under `jm-service/hosted/jm_hosted/` and `jm-service/hosted/migrations/`, including package initializers. The routers declare 33 method/path operations. Alembic has 16 linked revisions, numbered 000–015. Consulted the combined entry point, shared auth/PII/billing implementations, route contracts and relevant tests to distinguish deployment behavior from development fixtures. C19 and C20 had no outstanding blocker for this audit.

**Evidence limits.** Findings describe the checked-out implementation. The supplied Railway sizing and traffic are planning assumptions. This review did not inspect production ingress, database settings, row counts, plans, lock waits or throughput. The tests below are acceptance criteria for fixes. In this sweep only migration diagnostics were executed, on private disposable SQLite files. Application code and deployed data were unchanged.

### Checks that constrain the findings

- **Transactions and races.** Score checks for replay again under the tenant fence and has a unique space/request constraint. Verify locks the space before checking replay. SQLAlchemy’s PostgreSQL `with_for_update(key_share=True)` without `read=True` requests FOR NO KEY UPDATE. It serializes same-space verifiers. Unique receipt/evidence and partial unique final-label indexes add protection. A database exception inside the session transaction rolls it back. No ordinary same-receipt double increment was established. Middleware admission and transaction-time revocation are distinct.
- **Auth and boundaries.** Protected production routes derive tenant identity through DB authentication. Fixture keys require development and absence of a store. Operator routes check a separate configured credential, billing ingress checks a provider signature, and the receipt report is explicitly available to all authenticated tiers. Do not classify the documented free JEV report as a bypass. Revocation and recovery-token expiry exist. Ordinary API keys have revoked_at but no expires_at or stated lifetime in the contract. Tenant IDs are checked on scoped reads. Rate windows for regular keys and the three public auth routes are database-backed. The separate signup route is process-local.
- **Capacity and hot indexes.** Primary/unique indexes cover key hash, tenant/space IDs, (space_id, request_key), receipt/evidence, subscription/transaction IDs and monthly tenant usage. Ledger seeks use ledger_snapshot and ledger_page with limit+1 before payload joins. Audit head uses (tenant_id, seq). Space names are unique only when active. Hook listings use (space_id, id). Delivery expiry, time-only rate cleanup, email normalization, log substring searches and category windows are exceptions detailed above. Historical erasure also performs child-FK lookups (ledger receipt/observation, delivery observation, and legacy batch cancellation); inspect their plans before adding secondary indexes to write-heavy tables.
- **Scoring edges.** The zero-verification gate returns CLOSED before calculating theta. No paired JEV returns null accuracies. Soft-deleted spaces are filtered in DB reads and score rechecks deletion under the fence. A verification outside the category window remains a durable final but cannot update the centroid. In-memory maps and their full scans belong to development fixtures. The production exceptions are the registration map and logging buffers.
- **Billing.** Signed provider event IDs are unique and processing rechecks processed_at under a row lock. Score counters do not submit per-decision charges under the current flat plans. A duplicate webhook and a second remote checkout are different failure modes. Local cancellation alone cannot prove a provider charge was reversed. No real payment or provider request was made.
- **Startup and migrations.** The entrypoint runs DLJ migration, hosted Alembic upgrade, then synchronous startup erasure replay before serving. Alembic uses NullPool and an in-transaction advisory migration lock on PostgreSQL. Revision 007 also locks the source tables during ledger backfill. Revisions 008 and 011 perform schema/plan changes and 012 backfills JSON; size maintenance windows on a staging snapshot. The replay must still protect a restored backup. Source inspection does not establish current boot seconds.
- **Migration diagnostics.** Ran every revision forward individually, every downgrade individually to base, then a fresh upgrade to head on empty SQLite. All completed. A populated 015 → 011 → 015 SQLite diagnostic separately confirmed finding 32: the space policy returned as reported, while an observation with reported JSON acquired an attested source column. Revision 013 intentionally rejects downgrade with deleted spaces. Revision 011 intentionally collapses legacy scale variants on downgrade. Revision 000 intentionally leaves the namespace. Do not promise lossless rollback. PostgreSQL-specific DDL, lock ordering, triggers and populated rollback remain staging verification items.

## Next steps and fix prompts

**8 P1, 36 P2, 15 P3 (59 total).** Schedule the first three prompts as pilot blockers. Keep the later prompts separate so that financial state, migration compatibility and request-path changes each have an independently reviewable regression suite. Within each prompt fix correctness before optimizing. Estimates count distinct new regression or performance cases, allowing one case to cover multiple findings.

| Fix prompt | Finding IDs | Estimated new tests |
|---|---|---:|
| 1. Score/verify, analytics and month initialization | 01–04 | 8 |
| 2. Background log writer and worker polling | 05–07 | 7 |
| 3. Billing reconciliation watermark | 08 | 3 |
| 4. Storage, scoring, authentication and fleet capacity | 09–17, 28, 29, 33–36, 38–41, 44, 46, 54, 56, 57 | 22 |
| 5. Checkout and subscription state machine | 18–22, 25, 26, 49, 52, 55, 58 | 15 |
| 6. Worker, drain operations and retention | 27, 30, 31, 37, 45, 50, 51 | 10 |
| 7. Purge, recovery and migration compatibility | 23, 24, 32, 42, 43, 47, 48, 53, 59 | 12 |
| **Total** | **7 prompts** | **77** |

For capacity sign-off, benchmark the combined entry point on staging with both a hot single space and many independent rooftops, including delayed verifies and background logging. Compare short and mature histories at the same arrival rate. Capture p50/p95/p99, throughput, rows read per request, CPU, resident memory, pool wait, PostgreSQL lock waits, WAL volume and oldest undelivered event. Verify one receipt per idempotency key, one final per receipt, exact monthly counters and a continuous audit chain alongside latency. There is no measured safe requests-per-minute figure from this review.

## Findings

### FINDING-JM-01: Every new score and verification reads lifetime finals

**SEVERITY:** P1

**FILE:** [hosted/jm_hosted/storage/flows.py:158](../../hosted/jm_hosted/storage/flows.py#L158)

**EVIDENCE:** `observations.c.verdict != "NO_LABEL"))).all()` — The 100-row decision window is bounded, but the verdict join covers the entire space at 155–159 and 282–288. Work and transferred rows per request grow with history, even for a different category.

**FIX:** Join finals to a top-100 category receipt subquery. Project just the gate inputs, using receipt IDs for membership.

**TEST:** On a mature multi-category space, assert at most 100 joined receipts for both operations and identical gate, revision and replay results.

### FINDING-JM-02: Gate status materializes a space’s entire decision history

**SEVERITY:** P1

**FILE:** [hosted/jm_hosted/storage/flows.py:101](../../hosted/jm_hosted/storage/flows.py#L101)

**EVIDENCE:** `decisions.c.space_id == str(space_id)))).mappings().all()` — The endpoint fetches complete decision rows and final observations, then sorts the history again for each category. A compact response can require a large allocation.

**FIX:** Use indexed top-100 lookups per configured category in one query, with a consistent snapshot for gate and revision.

**TEST:** Compare sparse, empty and mature categories to the reference gate. Assert bounded rows and process memory.

### FINDING-JM-03: Lifetime JEV analytics copies both fact tables into Python

**SEVERITY:** P1

**FILE:** [hosted/jm_hosted/routers/jev.py:27](../../hosted/jm_hosted/routers/jev.py#L27)

**EVIDENCE:** `decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id)))).mappings().all()` — Both handlers use this function. Every call transfers full rows including JSON and factors, then measure_jev builds another list and dictionary. Separate reads can reflect different commits.

**FIX:** Aggregate counts and cold/live hits in the database under a single statement snapshot. Maintain transactionally updated totals if that scan exceeds the report budget.

**TEST:** Compare aggregate values for zero, no-label and mixed outcomes. Measure memory and DB reads at increasing history sizes.

### FINDING-JM-04: First verification of a month can downgrade a paid tenant

**SEVERITY:** P1

**FILE:** [hosted/jm_hosted/storage/flows.py:346](../../hosted/jm_hosted/storage/flows.py#L346)

**EVIDENCE:** `plan="free", scored=0, verified=1, unit_usd=0))` — When a final creates the monthly row, it hardcodes Free. current_plan subsequently uses that newest row as entitlement, so later scores may continue with Free limits.

**FIX:** Resolve the effective plan under the tenant fence before creating the period and share that initializer between score, verify and billing.

**TEST:** Carry a paid tenant across UTC month-end. Verify before the first score and assert plan, quota and counters including a concurrent score.

### FINDING-JM-05: Slow log writes can exhaust memory and compete with API connections

**SEVERITY:** P1

**FILE:** [hosted/jm_hosted/logging_handler.py:57](../../hosted/jm_hosted/logging_handler.py#L57)

**EVIDENCE:** `task = self._loop.create_task(self._write(rows))` — Each flush starts another task with a detached list. The buffer, number of tasks and callbacks scheduled above the threshold have no cap. The timer itself schedules work quickly, but stalled writers retain records and use the request pool.

**FIX:** Use a bounded queue and one drain task with bounded batches, a drop counter, coalesced wakeup and a shutdown deadline. Keep logger failures silent to callers.

**TEST:** Delay the DB while emitting from multiple threads. Assert limits on rows, tasks, pool checkouts and shutdown latency.

### FINDING-JM-06: An unhandled delivery or database error exits the entire worker

**SEVERITY:** P1

**FILE:** [hosted/jm_hosted/worker.py:128](../../hosted/jm_hosted/worker.py#L128)

**EVIDENCE:** `await run_once(store, gateway)` — The top-level loop has no recovery around run_once. InvalidToken during decrypt and transient SQL exceptions escape. A single failure interrupts both billing reconciliation and deliveries until restart.

**FIX:** Classify terminal per-delivery errors and persist them with the attempt fence. Roll back transient failures and restart polling with bounded backoff.

**TEST:** Use a corrupt stored ciphertext and a temporary DB outage. A subsequent unrelated event and delivery must finish.

### FINDING-JM-07: Unresolvable billing events can starve the pending queue

**SEVERITY:** P1

**FILE:** [hosted/jm_hosted/worker.py:29](../../hosted/jm_hosted/worker.py#L29)

**EVIDENCE:** `.where(billing_events.c.processed_at.is_(None)).order_by(billing_events.c.received_at).limit(100))).scalars().all()` — Only the oldest 100 are selected. process_event has deferred returns without changing eligibility, including missing subscriber bindings. A full page of such events prevents later reconciliation in the worker.

**FIX:** Persist next_attempt_at, attempts and a terminal review state. Lease due events and index the pending subset by due time and ID.

**TEST:** Seed more than one page of deferred and valid callbacks. Verify forward progress, redelivery deduplication and visible terminal states.

### FINDING-JM-08: Every billing event reads the entire processed provider journal under lock

**SEVERITY:** P1

**FILE:** [hosted/jm_hosted/billing/paddle.py:197](../../hosted/jm_hosted/billing/paddle.py#L197)

**EVIDENCE:** `billing_events.c.processed_at.is_not(None), billing_events.c.provider_event_id != event_id))).scalars().all()` — The loop decodes historical payloads across all customers while holding account and tenant locks. Processing a growing event stream incurs quadratic cumulative work.

**FIX:** Persist typed provider object IDs and monotonic event watermarks. Compare or advance a single indexed row inside the event transaction.

**TEST:** Replay a mixed backlog at increasing history sizes. Assert bounded rows read and correct treatment of stale and equal-time events.

### FINDING-JM-09: Sparse category windows lack their ordering index

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/storage/flows.py:154](../../hosted/jm_hosted/storage/flows.py#L154)

**EVIDENCE:** `.order_by(decisions.c.scored_at.desc(), decisions.c.receipt_id.desc()).limit(100))).mappings().all()` — The decisions_page index begins with space, then time, with no category. Retrieving 100 rare-category receipts can scan most of a busy space.

**FIX:** Add a migration for (space_id, category, scored_at DESC, receipt_id DESC). Retain existing indexes used by other readers.

**TEST:** Use staging EXPLAIN (ANALYZE, BUFFERS) on skewed category data and compare returned order and reads.

### FINDING-JM-10: Score holds a tenant-wide fence across repeated billing and audit queries

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/storage/flows.py:169](../../hosted/jm_hosted/storage/flows.py#L169)

**EVIDENCE:** `await session.execute(select(tenants.c.id).where(tenants.c.id == tenant).with_for_update())` — The commit tail serializes all spaces of the same tenant through plan lookup, quota reads, counter updates and audit. Verify also locks its space early at 229–231 and holds it through fan-out.

**FIX:** Shorten the fenced tail with a conditional usage upsert, reuse already-read account data and append audit rows as a batch. Preserve exact quota, serial revisions and ledger ordering.

**TEST:** Run hot-tenant and many-tenant mixes. Record lock waits, transactions per second and p95 at identical concurrency. Assert quota and hash-chain integrity.

### FINDING-JM-11: Scoring reconstructs two scorers and verifies a full checkpoint on the event loop

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/storage/flows.py:151](../../hosted/jm_hosted/storage/flows.py#L151)

**EVIDENCE:** `cold = score_factors(build_scorer(config), factors, config.categories.index(payload.category))[0].action` — Each fresh score builds/restores the live scorer, serializes state for HMAC and builds a second cold scorer. Full space selects also deserialize cold tensors. Cost grows with model size.

**FIX:** Project the required columns and cache immutable validated cold state and checked snapshots by tenant, space and revision. Keep mutable scorer state isolated.

**TEST:** Compare ranks and integrity failures with cache on/off and across concurrent revisions. Measure loop delay at maximum supported dimensions.

### FINDING-JM-12: Verification enqueues webhooks one insert per subscriber

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/storage/flows.py:356](../../hosted/jm_hosted/storage/flows.py#L356)

**EVIDENCE:** `await session.execute(insert(deliveries).values(` — The transaction reads all active configs including secrets, filters events in Python and issues one write per matching hook while holding locks.

**FIX:** Use an INSERT-SELECT or batched insert projecting only matching hook IDs. Set a documented per-space subscription budget.

**TEST:** Measure SQL count for zero, one and many hooks. Verify exactly one delivery per matching hook and observation on replay.

### FINDING-JM-13: Authenticated rate limiting serializes on the key row for every request

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/storage/postgres.py:227](../../hosted/jm_hosted/storage/postgres.py#L227)

**EVIDENCE:** `await session.execute(select(api_keys.c.id).where(api_keys.c.id == key_id).with_for_update())` — The limiter locks the key, then reads/locks the time bucket, then inserts or updates. This consumes multiple round trips even for unrelated minutes.

**FIX:** Use an atomic bounded upsert on (key_id, minute) and preserve revocation/erasure ordering. Handle a key disappearing between auth and admission.

**TEST:** Run concurrent requests through two app instances at the boundary, including revocation. Assert exactly the allowed count.

### FINDING-JM-14: API-key rate buckets accumulate and public bucket cleanup scans by a nonleading key

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/worker.py:25](../../hosted/jm_hosted/worker.py#L25)

**EVIDENCE:** `await session.execute(delete(public_rate_windows).where(` — The worker deletes public windows only. The two primary keys end in minute, so neither supports a time-leading expiry scan.

**FIX:** Index expiry time and prune both window tables in bounded batches. Keep current and in-flight windows intact.

**TEST:** Advance simulated time across multiple days. Check both tables stay bounded and budgets survive concurrent cleanup.

### FINDING-JM-15: Signup limits reset per replica and sweep all recent peer addresses

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/routers/register.py:40](../../hosted/jm_hosted/routers/register.py#L40)

**EVIDENCE:** `for key, values in list(attempts.items()):` — The process-local dictionary is scanned under a synchronous lock on each request. Replica count changes the effective hourly budget.

**FIX:** Use a shared expiring sliding window keyed by a peppered peer identifier, preserving the five-attempt hourly contract.

**TEST:** Distribute attempts across workers, restart one and verify one shared window and consistent Retry-After.

### FINDING-JM-16: Every authenticated key lookup holds a product DB connection while checking the journal

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/storage/postgres.py:207](../../hosted/jm_hosted/storage/postgres.py#L207)

**EVIDENCE:** `if row is not None and self.journal is not None and await self.journal.requested(str(row["tenant_id"])):` — Middleware separately fetches allowlist, plan and rate allowance. A slow independent journal can tie up product connections before the request reaches scoring.

**FIX:** Release product reads before the journal check, combine principal/account policy reads, and preserve fail-closed erasure semantics. Instrument each pool's wait time.

**TEST:** Inject journal delay and confirm bounded product checkout time, no erased tenant admission and fewer policy queries.

### FINDING-JM-17: Connection budgets multiply across API, worker and journal engines

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/storage/postgres.py:41](../../hosted/jm_hosted/storage/postgres.py#L41)

**EVIDENCE:** `pool_options = {"pool_size": pool_size, "max_overflow": 5}` — The product engine permits 20 pooled plus five overflow connections by default per process. The separate journal uses driver/pool defaults. A shared Railway PostgreSQL also serves DLJ. The deployed limit is unknown.

**FIX:** Configure per-role pool sizes, overflow, acquisition deadlines and journal budget. Sum them across peak replicas and leave capacity for DLJ and maintenance.

**TEST:** At the intended replica count, measure peak server sessions, checkout wait and controlled failure when the configured budget is reached.

### FINDING-JM-18: Concurrent checkout can create multiple provider transactions for one intent

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/routers/admin.py:286](../../hosted/jm_hosted/routers/admin.py#L286)

**EVIDENCE:** `transaction_id, url = await gateway.create_checkout(customer_id, str(tenant_id), plan)` — External customer and checkout creation precede the tenant lock. The later check compares only pending plan. Concurrent requests and a crash after provider success can leave duplicate customers, payable links or orphan transactions.

**FIX:** Reserve a durable unique checkout operation before network I/O. Reuse the provider operation identifier or reconcile an ambiguous result before retry. Supersede obsolete links on plan changes.

**TEST:** Race two requests and inject a crash after provider acceptance. Verify one usable checkout and reconciliation across cancellation.

### FINDING-JM-19: Canceled accounts retain the subscription ID that blocks new paid checkout

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/billing/paddle.py:247](../../hosted/jm_hosted/billing/paddle.py#L247)

**EVIDENCE:** `await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)` — Cancellation leaves paddle_subscription_id set. The plan route rejects new paid requests whenever an ID exists, and portal access also treats an ID as a current subscription.

**FIX:** Separate historical IDs from current subscription state and permit a fresh intent after terminal cancellation. Scope late events to their original subscription.

**TEST:** Cancel, re-subscribe and deliver an old cancellation again. Verify the replacement subscription and entitlement remain active.

### FINDING-JM-20: Changing a pending checkout to Free can strand the account

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/routers/admin.py:251](../../hosted/jm_hosted/routers/admin.py#L251)

**EVIDENCE:** `when = None if status == "pending_checkout" else effective` — For Free, status inherits pending_checkout, so effective_at stays null. The resulting pending Free plan cannot use checkout and current_plan ignores it.

**FIX:** Model withdrawal of a pending paid change explicitly. Restore the existing entitlement and reconcile any already-issued checkout before accepting another.

**TEST:** Request Pro, withdraw before payment, deliver a late callback and verify stable Free state and no accidental activation.

### FINDING-JM-21: Local downgrade can diverge from the paid provider subscription

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/routers/admin.py:252](../../hosted/jm_hosted/routers/admin.py#L252)

**EVIDENCE:** `await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == str(tenant_id))` — A paid tenant can schedule Free locally without changing or confirming its provider subscription. Continued recurring billing and local entitlement can disagree.

**FIX:** Route active paid downgrades through a confirmed provider cancellation/change with a recorded effective date. Keep pending state until reconciled.

**TEST:** Mock a paid renewal crossing a Free request. Reconcile callback order, effective entitlement and provider billing state.

### FINDING-JM-22: Payment failure handling does not require an active matching subscription

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/billing/paddle.py:242](../../hosted/jm_hosted/billing/paddle.py#L242)

**EVIDENCE:** `if subscription_id == account["paddle_subscription_id"]:` — An absent subscription can compare equal to an unset account ID. A delayed transaction-family failure can also supersede newer subscription-family state because stale checks compare families separately.

**FIX:** Require an explicit verified active subscription for payment-state transitions. Reconcile cross-family events using authoritative subscription state and a watermark.

**TEST:** Cover an unbound transaction, renewal recovery and a delayed failure after cancellation, including duplicate provider IDs.

### FINDING-JM-23: Every tombstone replay scans the global provider journal while blocking intake

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/storage/purge.py:47](../../hosted/jm_hosted/storage/purge.py#L47)

**EVIDENCE:** `rows = (await session.execute(page.order_by(billing_events.c.provider_event_id).limit(256))).all()` — run_queue enumerates completed requests on restore/startup. Each erase pages all billing events under SHARE ROW EXCLUSIVE, even for a tenant absent from the restored database. At scale restart work grows with tombstones times events.

**FIX:** Maintain an indexed durable event-to-binding lookup and page the journal queue. Keep the independent tombstones and restore fence intact. Serialize simultaneous restore replays.

**TEST:** Restore many completed tombstones and unrelated provider events. Verify complete erasure, intake exclusion and bounded rows examined per tombstone.

### FINDING-JM-24: Erasure can delete a referenced cancellation event before its billing batch

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/storage/purge.py:52](../../hosted/jm_hosted/storage/purge.py#L52)

**EVIDENCE:** `removed = await session.execute(delete(billing_events).where(billing_events.c.provider_event_id.in_(matches)))` — billing_batches.cancellation_event_id references billing_events without ON DELETE. Matching provider events are deleted before reverse-FK traversal removes the tenant’s batches.

**FIX:** Materialize the target event IDs first, delete dependent tenant batches safely, then delete verified matching events within the same fenced transaction.

**TEST:** Populate a legacy canceled batch carrying a real FK and an unrelated tenant. Purge twice and verify isolation and journal completion.

### FINDING-JM-25: Paid feature checks use month snapshots and omit past-due policy

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/routers/jev.py:55](../../hosted/jm_hosted/routers/jev.py#L55)

**EVIDENCE:** `plan = usage["plan"]` — JEV and webhook access use the current usage row when present. The ledger separately checks account status and effective changes. Middleware also takes the usage-row shortcut.

**FIX:** Share an effective entitlement resolver for protected features and request budgets. Preserve the intentionally free aggregate report and access to disable egress.

**TEST:** Exercise paid, past due, effective downgrade and month rollover across ledger, JEV, hooks, usage and rate budgets.

### FINDING-JM-26: Downgraded customers cannot disable existing webhook delivery

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/routers/webhooks.py:146](../../hosted/jm_hosted/routers/webhooks.py#L146)

**EVIDENCE:** `await _space_exists(request, tenant, space_id)` — Delete and patch require full paid access. The worker checks hook.active without consulting subscription status, so a former subscriber can keep receiving deliveries but lose the ability to stop them.

**FIX:** Permit tenant owners to deactivate/delete on any plan. Define whether downgrade should pause delivery and apply that rule in the worker.

**TEST:** Downgrade with an active subscription and pending delivery, then deactivate and verify subsequent dispatch ceases.

### FINDING-JM-27: One slow webhook queue delays both billing and later deliveries

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/worker.py:74](../../hosted/jm_hosted/worker.py#L74)

**EVIDENCE:** `for _ in range(100):` — deliver_due sends sequentially, up to 100 network calls, before main sleeps another 60 seconds. A single worker’s sustained ceiling is below 100 deliveries/minute even before network delay.

**FIX:** Separate billing and delivery schedules, use bounded concurrent lease workers and a reusable HTTP client with explicit DNS and send deadlines.

**TEST:** Inject slow destinations beside fast ones. Measure delivery age and billing lag and verify lease fencing with two workers.

### FINDING-JM-28: Combined deployment loses the monthly-quota exception handler

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/main.py:66](../../hosted/jm_hosted/main.py#L66)

**EVIDENCE:** `@app.exception_handler(ScoreLimitExceeded)` — The custom 429 handler is registered on the standalone FastAPI app. combined_app includes the routers directly and installs only its validation handler; ScoreLimitExceeded is an ordinary Exception.

**FIX:** Register the same quota handler on the combined app. Replace the non-routed upgrade URL in billing/metering.py with a supported destination including the mount prefix.

**TEST:** Check quota exhaustion via the normal combined route and standalone route, response schema, URL and no extra charge.

### FINDING-JM-29: PII screening does not cover all persisted identifier fields

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/routers/spaces.py:18](../../hosted/jm_hosted/routers/spaces.py#L18)

**EVIDENCE:** `if validate_no_pii({"name": payload.name, "categories": payload.categories, "actions": payload.actions, "factors": payload.factors}):` — Space validation omits oracle_policy. Verification accepts evidence_id as free-form Name and persists it. Score reference screening uses pattern recognition and cannot establish that an opaque-looking token is deidentified.

**FIX:** Apply field-specific opaque ID rules to evidence and policy identifiers and bind reference issuance to pseudonymous IDs. Review log intake separately. Keep error messages value-free.

**TEST:** Use approved synthetic privacy fixtures across all stored fields and confirm accepted legacy machine IDs remain compatible.

### FINDING-JM-30: Drain admission and individual log data have no application size budget

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/routers/admin.py:90](../../hosted/jm_hosted/routers/admin.py#L90)

**EVIDENCE:** `rows.append({"severity": entry.severity, "message": entry.message,` — The drain builds the complete parsed batch plus another list of mappings and stores arbitrary raw fields. Ingress isolation is assumed in the design and is not established by the handler.

**FIX:** Enforce trusted ingress at deployment, cap request bytes before parsing and bound batch count/field sizes. Apply a retention-safe allowlist or redaction to raw payloads.

**TEST:** Verify the deployed routing policy by configuration review and test authorized representative batches and size-limit responses without writes on rejection.

### FINDING-JM-31: Log search can scan and return large raw payloads

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/routers/admin.py:120](../../hosted/jm_hosted/routers/admin.py#L120)

**EVIDENCE:** `query = query.where(log_entries.c.message.ilike(f"%{search}%"))` — A descending time index does not accelerate arbitrary message substring searches. LIMIT bounds returned rows only. Filtered no-match searches can traverse all retained data.

**FIX:** Bound query horizon, project summaries by default, paginate details and evaluate a trigram index plus severity/service and time indexes against real query plans.

**TEST:** Check selective, broad and no-match filters with large raw records. Compare bytes and buffer reads.

### FINDING-JM-32: A downgrade and re-upgrade can relabel reported observations as attested

**SEVERITY:** P2

**FILE:** [hosted/migrations/versions/012_evidence_policy.py:32](../../hosted/migrations/versions/012_evidence_policy.py#L32)

**EVIDENCE:** `server_default=sa.text("'attested'")))` — Downgrade preserves source in response JSON but removes the column. Upgrade adds the column with an attested default and skips JSON already carrying a source. Space-level attested_only policy is also lost on rollback.

**FIX:** Restore column values from preserved JSON before serving queries. Preserve space policy in a rollback-safe field or refuse rollback when the policy would be lost.

**TEST:** Round-trip mixed reported/attested data and attested-only spaces on both DBs. Compare column, JSON, computed gate and enforcement.

### FINDING-JM-33: High-volume categories can permanently miss delayed feedback

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/storage/flows.py:295](../../hosted/jm_hosted/storage/flows.py#L295)

**EVIDENCE:** `learned = verdict != "NO_LABEL" and row in window_rows and current_gate.status == "OPEN"` — Eligibility requires the receipt to be among the latest 100 issued decisions. A valid outcome arriving days later can be final and counted yet never train. CDK’s 30-day CRM window makes this a product-scale limitation.

**FIX:** Define separate evidence-time eligibility for delayed-label surfaces, with explicit stale-policy rules and audit reasons. Preserve the conservative default until validated.

**TEST:** Score at realistic rooftop rates, mature labels 30 days later and verify documented coverage, update eligibility and conservation.

### FINDING-JM-34: Recovery and revocation acquire locks in opposite orders

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/routers/auth.py:119](../../hosted/jm_hosted/routers/auth.py#L119)

**EVIDENCE:** `api_keys.c.tenant_id == tenant_id, api_keys.c.revoked_at.is_(None))` — Recovery locks tenant then keys. PostgresStore.revoke_key updates a key first and audit_append then locks tenant. Overlapping operations may deadlock and one transaction aborts.

**FIX:** Acquire the tenant fence before modifying keys in every writer including create/revoke. Batch the recovery audit append without changing chain order.

**TEST:** Coordinate concurrent recovery, create and revoke transactions on PostgreSQL. Assert no deadlock, correct active keys and complete audit history.

### FINDING-JM-35: Case-insensitive account lookup has neither a matching index nor a uniqueness guarantee

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/storage/postgres.py:152](../../hosted/jm_hosted/storage/postgres.py#L152)

**EVIDENCE:** `func.lower(tenants.c.email) == email).with_for_update())).scalar_one_or_none()` — Self-serve registration and recovery compare lower(email), but operator provisioning accepts an unnormalized string and the unique constraint is on raw email. Mixed-case duplicates make single-row lookup ambiguous.

**FIX:** Canonicalize all provisioning paths, resolve existing collisions explicitly, then enforce a unique expression index or canonical-email column.

**TEST:** Exercise mixed-case historic accounts and concurrent provisioning. Verify one unambiguous account and indexed lookup.

### FINDING-JM-36: Space deletion and erasure use conflicting lock orders

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/storage/postgres.py:272](../../hosted/jm_hosted/storage/postgres.py#L272)

**EVIDENCE:** `spaces.c.id == space_id, spaces.c.deleted_at.is_(None)).with_for_update(key_share=True))` — Delete/verify reserve the space before locking the tenant for audit. Erasure locks the tenant then removes dependent rows and the space. A transaction admitted before the tombstone can overlap purge.

**FIX:** Document and enforce one lock hierarchy for tenant lifecycle and space writers, or use a tenant lifecycle fence with shared admission/exclusive erasure. Retry only idempotent deadlock victims.

**TEST:** Overlap an admitted write and deletion with erasure on PostgreSQL. Verify no failed or partial purge, no surviving keys and correct replay.

### FINDING-JM-37: An invalid webhook secret can disable the delivery loop after startup

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/worker.py:49](../../hosted/jm_hosted/worker.py#L49)

**EVIDENCE:** `secret = _hook_fernet().decrypt(bytes(row["secret_ciphertext"]))` — API creation checks encryption configuration, but the worker either silently skips every delivery when the key is absent or decrypts with a single current key. Rotation cannot read old ciphertext.

**FIX:** Validate worker configuration before readiness and support versioned decrypt keys with re-encryption. Isolate malformed records from other deliveries.

**TEST:** Rotate with queued deliveries, restart with a missing key and verify actionable readiness plus uninterrupted healthy delivery.

### FINDING-JM-38: Space and webhook lists have no usable continuation

**SEVERITY:** P3

**FILE:** [hosted/jm_hosted/storage/flows.py:91](../../hosted/jm_hosted/storage/flows.py#L91)

**EVIDENCE:** `for row in rows[:limit]], next_cursor=None)` — Space listing fetches every full space then slices. Webhook listing limits SQL but ignores its accepted cursor and always returns null. Later entries cannot be traversed with small page sizes.

**FIX:** Use tenant/space-scoped keyset cursors, limit+1 and projections omitting checkpoints and encrypted secrets.

**TEST:** Walk three pages with a small page size and verify completeness, isolation and stable order.

### FINDING-JM-39: Audit verification materializes a tenant’s entire chain

**SEVERITY:** P3

**FILE:** [hosted/jm_hosted/safety/audit.py:43](../../hosted/jm_hosted/safety/audit.py#L43)

**EVIDENCE:** `.order_by(audit_operations.c.seq))).mappings().all()` — entries retrieves every remaining row and creates a second list of AuditRecords. Retrospective verification will grow with every score and verification.

**FIX:** Verify keyset pages against a captured terminal sequence and carry the digest across pages.

**TEST:** Verify a long chain with a boundary corruption and concurrent appends. Measure peak memory.

### FINDING-JM-40: Signed verification parses the entire tenant key registry per call

**SEVERITY:** P3

**FILE:** [hosted/jm_hosted/scoring/evidence.py:60](../../hosted/jm_hosted/scoring/evidence.py#L60)

**EVIDENCE:** `registry = json.loads(os.environ.get("JM_EVIDENCE_PUBLIC_KEYS", ""))` — Every signed verification parses the environment JSON and constructs a cryptographic key. A 9,000-dealer registry also makes per-replica configuration and rotation unwieldy.

**FIX:** Parse and validate immutable key registries once per version, or use a scoped key service with bounded cache and explicit rotation.

**TEST:** Compare verification cost across registry sizes and exercise a dual-key rotation.

### FINDING-JM-41: Read-only usage reporting competes for the write fence

**SEVERITY:** P3

**FILE:** [hosted/jm_hosted/routers/admin.py:224](../../hosted/jm_hosted/routers/admin.py#L224)

**EVIDENCE:** `await session.execute(select(tenants.c.id).where(tenants.c.id == str(tenant_id)).with_for_update())` — The tenant usage view issues FOR UPDATE to produce a summary. This blocks scores and other tenant changes while separately reading plan, usage and space count.

**FIX:** Use a single read-only statement or a consistent snapshot without row locks.

**TEST:** Run dashboard polling during scoring and check consistent counts and absence of tenant lock contention.

### FINDING-JM-42: Historical migrations depend on current application metadata

**SEVERITY:** P3

**FILE:** [hosted/migrations/schema.py:11](../../hosted/migrations/schema.py#L11)

**EVIDENCE:** `source = metadata.tables[name]` — Several old revisions read live Table objects with hand-maintained exclusions. A future column or index can change an old revision or duplicate a later operation.

**FIX:** Freeze the definitions consumed by historical revisions and schema-diff old snapshots against clean installs.

**TEST:** Upgrade archived revision fixtures and a clean database. Compare indexes, constraints, defaults and triggers.

### FINDING-JM-43: First boot creates the namespace before taking the migration fence

**SEVERITY:** P3

**FILE:** [hosted/migrations/env.py:36](../../hosted/migrations/env.py#L36)

**EVIDENCE:** `connection.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS jm")` — Concurrent brand-new replicas can race in CREATE SCHEMA IF NOT EXISTS before advisory serialization; journal initialize also uses check-then-create.

**FIX:** Lock on a fixed database/namespace identity before first DDL. Serialize first-time journal provisioning separately.

**TEST:** Start two first boots against pristine product and journal databases, then verify both reach the same head.

### FINDING-JM-44: One dealer-group tenant cannot provision fleet-sized spaces on any current tier

**SEVERITY:** P3

**FILE:** [hosted/jm_hosted/billing/tiers.py:26](../../hosted/jm_hosted/billing/tiers.py#L26)

**EVIDENCE:** `"scale": Entitlement(4900, 250_000, 25, "PADDLE_SCALE_PRICE_ID"),` — Scale allows 25 active spaces and 250,000 scores/month. Thousands of sustained scores/minute exceed that quota quickly. Feasibility depends on tenant topology and the fraction of calls that are scores.

**FIX:** Agree dealer isolation/topology and introduce explicit enterprise entitlements where required, preserving atomic limits per tenant.

**TEST:** Model peak and monthly volume independently and verify enterprise caps alongside unchanged retail tiers.

### FINDING-JM-45: Dropped log writes are invisible and shutdown has no time budget

**SEVERITY:** P3

**FILE:** [hosted/jm_hosted/logging_handler.py:69](../../hosted/jm_hosted/logging_handler.py#L69)

**EVIDENCE:** `except Exception:` — Silent failure preserves request availability, but there is no counter for discarded rows. aclose waits for all outstanding tasks; plain close schedules asynchronously and cannot guarantee persistence once the loop stops.

**FIX:** Count dropped records outside the logger, expose last successful flush and bound awaited application shutdown. Document synchronous close semantics.

**TEST:** Fail writes and stall one flush during shutdown; verify bounded exit and accurate loss telemetry.

### FINDING-JM-46: Master-key rotation has no read-old/write-new checkpoint path

**SEVERITY:** P3

**FILE:** [hosted/jm_hosted/scoring/checkpoint.py:34](../../hosted/jm_hosted/scoring/checkpoint.py#L34)

**EVIDENCE:** `if not hmac.compare_digest(mac(state, tenant_id, space_id, secret), expected_mac):` — Checkpoint MAC validation and ZDR commitments derive from the current master secret. Existing version fields do not select an older configured secret, so naive rotation invalidates retained state.

**FIX:** Persist a key identifier, retain a verification keyring and re-sign checkpoints during controlled rotation. Preserve old commitments for eligible replay.

**TEST:** Rotate between issuance, restart and verification. Verify both old and new records and reject incorrect keys.

### FINDING-JM-47: Exact-head readiness complicates rolling migration deployments

**SEVERITY:** P3

**FILE:** [hosted/jm_hosted/routers/health.py:28](../../hosted/jm_hosted/routers/health.py#L28)

**EVIDENCE:** `if revision != "015_log_drain":` — A new migration makes an otherwise compatible old replica unhealthy immediately. The expected revision is duplicated in source.

**FIX:** Define a tested compatibility window or explicitly stage single-version cutovers. Preserve fail-closed behavior for incompatible schemas.

**TEST:** Exercise old and new binaries across supported migration states and verify readiness during rollout.

### FINDING-JM-48: Alembic autogeneration sees only tenant-owned metadata

**SEVERITY:** P3

**FILE:** [hosted/migrations/env.py:19](../../hosted/migrations/env.py#L19)

**EVIDENCE:** `target_metadata = metadata` — log_entries and public_rate_windows belong to separate metadata objects. Schema comparison against metadata alone may propose dropping them.

**FIX:** Supply all owned MetaData collections to autogeneration and restrict comparisons to JM-owned tables/schema.

**TEST:** Generate a dry schema diff at head and assert neither operational table is scheduled for removal.

### FINDING-JM-49: Early subscription-created callbacks can be permanently acknowledged without a binding

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/billing/paddle.py:211](../../hosted/jm_hosted/billing/paddle.py#L211)

**EVIDENCE:** `if (intent is not None and intent["customer_id"] == data.get("customer_id")` — If the local checkout intent does not yet exist, the created branch skips binding and falls through to processed_at. Activation then waits for an intent with a subscription ID that may never be set.

**FIX:** Treat a plausible missing intent as a deferred dependency, reconcile by transaction/customer ID, and close it explicitly if unrelated.

**TEST:** Deliver subscription-created before committing its local intent, then activate. Verify eventual correct binding and a bounded retry history.

### FINDING-JM-50: Delivery maintenance scans historical queues every worker cycle

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/worker.py:67](../../hosted/jm_hosted/worker.py#L67)

**EVIDENCE:** `await session.execute(update(deliveries).where(` — The pending/due index supports pending dispatch, but abandoned sends are selected by lease_until, and bulk cancellation by hook and state can rewrite an unbounded backlog in one transaction.

**FIX:** Add a partial lease-expiry index and process cancellation/terminal transitions in bounded skip-locked pages. Retire old terminal deliveries per policy.

**TEST:** Measure claim and cleanup plans with a large delivered history and a deactivated high-volume hook.

### FINDING-JM-51: Retention depends entirely on ongoing inserts

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/logging_handler.py:67](../../hosted/jm_hosted/logging_handler.py#L67)

**EVIDENCE:** `await session.execute(delete(log_entries).where(log_entries.c.id.in_(old_ids)))` — Both ingestion paths delete at most 1,000 expired rows per write. With no new logs cleanup stops; after bursts a small trickle may never catch up promptly. Concurrent flushes can contend over the same oldest rows.

**FIX:** Run scheduled bounded cleanup against a database-clock cutoff until a work budget is exhausted, using a single cleaner or skip-locked batches. Monitor oldest retained timestamp.

**TEST:** Advance past 30 days with no new writes and separately test burst backlog plus concurrent inserts.

### FINDING-JM-52: Emailed signup has a delivery gap after the key commits

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/routers/auth.py:59](../../hosted/jm_hosted/routers/auth.py#L59)

**EVIDENCE:** `tenant_id, key_id, created = await store.register_free(payload.email, hash_key(key, request.app.state.settings.key_pepper))` — The key exists before email delivery. A crash leaves an undisclosed active key; a retry sees an active owner and will not send a key. Explicit send failures do revoke it.

**FIX:** Use a durable enrollment/delivery state and an expiring single-use activation flow, with retry-safe reconciliation and no plaintext API keys in durable logs.

**TEST:** Simulate interruption after commit and before delivery, then retry and verify the mailbox owner can finish signup exactly once.

### FINDING-JM-53: Startup can silently initialize an empty replacement erasure journal

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/storage/erasure.py:111](../../hosted/jm_hosted/storage/erasure.py#L111)

**EVIDENCE:** `await conn.run_sync(schema.create_all)` — initialize uses create_all, and startup calls initialize before replay. First SQLite boot only warns. A lost or misdirected journal can therefore appear to be a valid empty queue when restoring product data.

**FIX:** Separate explicit first provisioning from normal replay and bind a durable journal identity to the deployment. Verify it before readiness and retain a deliberate bootstrap procedure.

**TEST:** Prepare a nonempty product fixture and change the journal identity. Startup must hold readiness until the correct journal is restored.

### FINDING-JM-54: Space creation validates expensive scorer state before checking the owner role

**SEVERITY:** P3

**FILE:** [hosted/jm_hosted/routers/spaces.py:21](../../hosted/jm_hosted/routers/spaces.py#L21)

**EVIDENCE:** `build_scorer(payload)` — The prior list has no model-level length cap and duplicate/shape checks run before owner authorization. Successful creation builds the scorer a second time in flows.

**FIX:** Check the role before scorer construction, cap prior length to supported dimensions at admission, and reuse the validated scorer during creation.

**TEST:** Count scorer constructions on denied and accepted requests and verify oversized priors fail within a bounded memory budget.

### FINDING-JM-55: Billing intake buffers the entire body before signature and schema checks

**SEVERITY:** P3

**FILE:** [hosted/jm_hosted/routers/billing.py:16](../../hosted/jm_hosted/routers/billing.py#L16)

**EVIDENCE:** `raw = await request.body()` — The signature requires the original bytes, but the app provides no byte ceiling here. belongs_to_jm runs before ingest validates nested structure and assumes mappings.

**FIX:** Enforce a streaming byte ceiling, preserve the exact signed bytes and validate nested callback structure before catalog filtering.

**TEST:** Use authorized synthetic provider fixtures at size and schema boundaries. Require stable 4xx responses with no insert on rejection.

### FINDING-JM-56: Malformed operator credentials can produce a server error

**SEVERITY:** P3

**FILE:** [hosted/jm_hosted/routers/admin.py:72](../../hosted/jm_hosted/routers/admin.py#L72)

**EVIDENCE:** `if not expected or not hmac.compare_digest(given, f"Bearer {expected}"):` — The string form of compare_digest requires ASCII, while inbound headers may contain other bytes. All three operator checks should apply one credential parsing rule.

**FIX:** Use a common guarded bytes comparison and map malformed authorization to the normal denial response.

**TEST:** Run the same malformed-credential contract tests for all operator checks without logging header contents.

### FINDING-JM-57: Equivalent observation times can conflict on verification retry

**SEVERITY:** P3

**FILE:** [hosted/jm_hosted/storage/flows.py:248](../../hosted/jm_hosted/storage/flows.py#L248)

**EVIDENCE:** `request_fields = payload.model_dump(mode="json", exclude={"factors", "signed_evidence"})` — Verify hashes the request timestamp representation and evidence.observed_at.isoformat(). Equal instants expressed with different offsets can have different digests.

**FIX:** Define canonical replay semantics, normalize verify timestamps to UTC before hashing and support old digests when reading older observations.

**TEST:** Verify a receipt with two equivalent timezone representations and check identical replay behavior for existing and newly written evidence.

### FINDING-JM-58: Provider diagnostics are persisted verbatim in the application log drain

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/routers/admin.py:289](../../hosted/jm_hosted/routers/admin.py#L289)

**EVIDENCE:** `_log.error("Paddle checkout failed: %s", details)` — paddle_error_details includes free-text detail and field messages. The billing logger records this structure here and in the gateway, and C20 persists the formatted record. Those messages are provider-controlled and can contain customer inputs.

**FIX:** Allowlist provider code, request ID, field name and HTTP status for logs and client responses. Redact values before formatting and deduplicate the two log sites.

**TEST:** Use a synthetic provider error containing a privacy sentinel. Assert the sentinel never reaches logs, log_entries or the API response.

### FINDING-JM-59: First-boot product/journal separation checks only the default namespace

**SEVERITY:** P2

**FILE:** [hosted/jm_hosted/storage/erasure.py:104](../../hosted/jm_hosted/storage/erasure.py#L104)

**EVIDENCE:** `if await conn.run_sync(lambda sync: inspect(sync).has_table("tenants")):` — PostgreSQL inspection checks for tenants without naming the jm schema. URL comparison uses host strings, so two connection aliases for the same database can pass the string check while product tables live under jm.

**FIX:** Verify physical database identity and explicitly check the product schema when initializing the independent journal. Preserve separate restore domains.

**TEST:** Use two aliases to the same disposable database with product tables under jm and separately two genuinely independent journals. Assert only valid separation passes.

## File coverage

Paths below are relative to `jm-service/hosted/`. The list records all files inspected. Cross-file findings are indexed at the primary evidence location above. Generated interpreter caches are excluded.

| File | Lines at audit revision | Primary finding IDs |
|---|---:|---|
| `jm_hosted/__init__.py` | 1 | — |
| `jm_hosted/auth.py` | 19 | — |
| `jm_hosted/billing/__init__.py` | 1 | — |
| `jm_hosted/billing/metering.py` | 43 | — |
| `jm_hosted/billing/paddle.py` | 264 | 08, 19, 22, 49 |
| `jm_hosted/billing/tiers.py` | 53 | 44 |
| `jm_hosted/common/__init__.py` | 1 | — |
| `jm_hosted/common/pii_validator.py` | 4 | — |
| `jm_hosted/config.py` | 62 | — |
| `jm_hosted/db/__init__.py` | 1 | — |
| `jm_hosted/db/models.py` | 204 | — |
| `jm_hosted/email.py` | 34 | — |
| `jm_hosted/logging_handler.py` | 92 | 05, 45, 51 |
| `jm_hosted/main.py` | 120 | 28 |
| `jm_hosted/middleware/__init__.py` | 1 | — |
| `jm_hosted/middleware/auth.py` | 75 | — |
| `jm_hosted/models.py` | 158 | — |
| `jm_hosted/purge.py` | 79 | — |
| `jm_hosted/routers/__init__.py` | 1 | — |
| `jm_hosted/routers/admin.py` | 314 | 18, 20, 21, 30, 31, 41, 56, 58 |
| `jm_hosted/routers/auth.py` | 130 | 34, 52 |
| `jm_hosted/routers/billing.py` | 35 | 55 |
| `jm_hosted/routers/compat.py` | 35 | — |
| `jm_hosted/routers/gate.py` | 30 | — |
| `jm_hosted/routers/health.py` | 32 | 47 |
| `jm_hosted/routers/jev.py` | 68 | 03, 25 |
| `jm_hosted/routers/ledger.py` | 144 | — |
| `jm_hosted/routers/register.py` | 76 | 15 |
| `jm_hosted/routers/score.py` | 65 | — |
| `jm_hosted/routers/spaces.py` | 60 | 29, 54 |
| `jm_hosted/routers/tenants.py` | 6 | — |
| `jm_hosted/routers/usage.py` | 30 | — |
| `jm_hosted/routers/verify.py` | 101 | — |
| `jm_hosted/routers/webhooks.py` | 161 | 26 |
| `jm_hosted/safety/__init__.py` | 1 | — |
| `jm_hosted/safety/audit.py` | 67 | 39 |
| `jm_hosted/safety/zdr.py` | 52 | — |
| `jm_hosted/scoring/__init__.py` | 1 | — |
| `jm_hosted/scoring/checkpoint.py` | 53 | 46 |
| `jm_hosted/scoring/evidence.py` | 125 | 40 |
| `jm_hosted/scoring/gate.py` | 62 | — |
| `jm_hosted/scoring/jev_measure.py` | 43 | — |
| `jm_hosted/scoring/oracle.py` | 50 | — |
| `jm_hosted/scoring/scorer_wrapper.py` | 40 | — |
| `jm_hosted/storage/__init__.py` | 1 | — |
| `jm_hosted/storage/database_url.py` | 30 | — |
| `jm_hosted/storage/erasure.py` | 147 | 53, 59 |
| `jm_hosted/storage/flows.py` | 360 | 01, 02, 04, 09, 10, 11, 12, 33, 38, 57 |
| `jm_hosted/storage/postgres.py` | 320 | 13, 16, 17, 35, 36 |
| `jm_hosted/storage/purge.py` | 75 | 23, 24 |
| `jm_hosted/storage/schema.py` | 17 | — |
| `jm_hosted/webhook_destination.py` | 22 | — |
| `jm_hosted/worker.py` | 135 | 06, 07, 14, 27, 37, 50 |
| `migrations/__init__.py` | 1 | — |
| `migrations/env.py` | 62 | 43, 48 |
| `migrations/schema.py` | 49 | 42 |
| `migrations/script.py.mako` | 18 | — |
| `migrations/versions/000_jm_schema.py` | 19 | — |
| `migrations/versions/001_spaces.py` | 10 | — |
| `migrations/versions/002_decisions.py` | 9 | — |
| `migrations/versions/003_webhooks.py` | 8 | — |
| `migrations/versions/004_usage.py` | 12 | — |
| `migrations/versions/005_data_safety.py` | 24 | — |
| `migrations/versions/006_checkout_intents.py` | 14 | — |
| `migrations/versions/007_ledger_snapshot.py` | 60 | — |
| `migrations/versions/008_billing_guardrails.py` | 37 | — |
| `migrations/versions/009_ledger_advisory_fence.py` | 51 | — |
| `migrations/versions/010_self_serve_auth.py` | 26 | — |
| `migrations/versions/011_c6_plans.py` | 57 | — |
| `migrations/versions/012_evidence_policy.py` | 58 | 32 |
| `migrations/versions/013_space_deletion.py` | 35 | — |
| `migrations/versions/014_ip_allowlist.py` | 19 | — |
| `migrations/versions/015_log_drain.py` | 24 | — |
| `migrations/versions/__init__.py` | 1 | — |
