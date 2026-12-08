# SWEEP-DLJ · Hosted DLJ scale, correctness and performance

**73 findings at jm-service revision `aa372b7` · 10 P1 · 53 P2 · 10 P3.** The scoring and dashboard paths do work proportional to accumulated history. The outbound webhook scheduler has a throughput ceiling even with an empty network and idle database. Restore admission and payment reconciliation also need changes before increasing traffic.

## Scope and verification

Reviewed all 100 files in the requested scope, including the 78 files under `tests/`, the downloadable client, package initializers, Playwright cases, fixtures and harness documentation. The four named modules and five directories contain 17,364 lines. Also traced mounted routers, billing, the scheduler, the combined application, the scorer, the entrypoint, and root compatibility tests. The prior session recorded the JM sweep and no blocker for this read-only DLJ audit. Paths in findings are relative to `jm-service/`.

The audit used the checked-out source and local, disposable checks. The 494 passing tests are the historical C18 baseline. This sweep added zero tests and did not run the full suite, call a deployed endpoint, charge a customer or measure Railway PostgreSQL. Live storage configuration, connection headroom, cardinality distributions and edge compression remain deployment observations to collect.

| Path | Storage and behavior in this checkout |
|---|---|
| Projects, labels, retained content, predictions, accounts, Paddle receipts and outbound queue | Async SQLAlchemy on the labeling database. Production startup requires PostgreSQL. The DLJ models use the deployment's default schema. The DLJ pool allows 5 persistent plus 10 overflow connections per process. Hosted JM has a separate store in the same deployment. |
| Legacy registration, domains, score, learn and state | Synchronous SQLite at `JM_DB_PATH` even in production. These routes have a separate credential namespace. Score and learn use a database-wide writer lock. The health route checks both DBs and reports a legacy failure as degraded with HTTP 200. |
| Product erasure and consent withdrawal | Independent SQLite journals plus transactional product deletes. Tenant erasure is an offline authorized request or terminal cancellation. The exposed project consent DELETE withdraws retained content. There is no mounted DLJ tenant-wide DELETE route. Account and billing tombstones deliberately survive product erasure. |
| Auth and rate limits | Active DLJ keys are looked up in the database on requests. Project UUIDs and aliases resolve through ownership or active membership, with write-time lock and eligibility checks on the main path. Trial expiry is an entitlement decision. A valid credential can still identify an account after trial writes stop. No general cross-tenant label or analytics read was established. |
| Uploads and exports | Anonymous CSV/JSON reports reserve one of two worker slots before multipart parsing. The normal form is closed, uploads are capped at 10 MiB plus framing, and intake has a deadline. JSON media imports have a separate 20 MiB guard on matching paths. Exports spool to a temporary file and close it on normal completion, failure and stream teardown. |
| Connectors and billing delivery | Label Studio calls DLJ for setup, prediction and annotation callbacks. Configuration maps incoming task fields. This path does not dial a Label Studio endpoint. Outbound project webhooks perform timed DNS and HTTPS delivery, track leases and attempts and stop retrying terminal failures. Paddle uses HMAC, durable applied-event receipts, a tenant lock and an occurrence-time watermark with a simultaneous-cancellation rule. |
| Thin evidence | Empty distributions return no categories. Empty throughput returns zero-count days. Single-class distributions are valid. The policy engine covers configured categories with no verified evidence. Binary uncertainty, single-category kappa and the missing-engine SLA case have separate findings below. |

### Growth check

A read-only audit of the checkout included an in-memory SQLite experiment with synthetic rows. It used the default pending filter and ordering on a single populated project, the relevant model indexes and a 50-row page. It omitted the prediction exclusion, content joins, count and payload retrieval to isolate the cost of ordering.

| Pending labels | Rows returned | Approximate SQLite VM instructions | Observed plan |
|---:|---:|---:|---|
| 10,000 | 50 | 190,000 | Table scan and temporary sort |
| 100,000 | 50 | 1,901,000 | Table scan and temporary sort |
| 1,000,000 | 50 | 19,000,000 | Table scan and temporary sort |

At 1M rows, the proposed partial index on tenant, domain, confidence, score time and ID changed the plan to an ordered index search. PostgreSQL needs a separate staging measurement with realistic per-tenant skew and the full joins. For scale context, a single project containing 1M qualifying observations makes the current throughput query visit up to 1M rows per request, and a 100-item uncached prediction batch can visit 100M evidence rows before accounting for revision traversal. These are operation counts under stated inputs.

Two other local checks confirmed the single-category kappa function returns 1.0 and that SQLite cascades retained children on parent-table drop when foreign keys are enabled. The latter checked database semantics separately from the full migration.

## Next steps and fix prompts

**10 P1, 53 P2, 10 P3. Recommended scope is eight fix prompts and an estimated 105 additional tests.** P1 denotes a capacity limit, service failure or data-integrity failure under the stated conditions. P2 denotes a reproducible code-path defect or degradation. P3 denotes an improvement. The test delta is a planning estimate and includes shared fixtures and multi-case tests.

1. Protect data and payments first. Fix restore admission and bounded withdrawal (01, 02), apply upload limits consistently (55), and make checkout idempotent (32).
2. Fix scoring history replay and payer-wide lock duration together (08, 09). Both costs affect the same write transaction.
3. Remove the webhook dispatch ceiling (16) and bound the confusion and agreement dashboard allocations (22, 23).
4. Move legacy scoring off SQLite's single writer (51). Preserve credentials, existing decisions and exactly-once learning during cutover.
5. Validate on disposable PostgreSQL at 10K, 100K and 1M labels. Include concurrent tenants and multiple projects belonging to one payer. Measure p50/p95/p99 latency, errors, throttles, pool wait, database buffers, peak application memory and oldest due webhook.

Deliver the P1 changes in each prompt as a separately reviewable change, then complete the remaining findings in that file group.

| Prompt | File group and fix scope | P1 first | Remaining finding IDs | Est. tests |
|---:|---|---|---|---:|
| 1 | Restore, migrations and retention | 01, 02 | 03, 04, 05, 06, 07, 58, 68 | +13 |
| 6 | Admission, identity and project authorization | 55 | 37, 38, 39, 40, 41, 42, 43, 56, 71 | +15 |
| 5 | Billing and lifecycle notifications | 32 | 33, 34, 35, 36, 65 | +11 |
| 2 | Scoring, revisions and connector batches | 08, 09 | 10, 11, 12, 13, 14, 15, 57, 61 | +15 |
| 3 | Webhook dispatch and maintenance | 16 | 17, 18, 19, 20, 21, 59, 66 | +12 |
| 4 | Analytics, queues and query plans | 22, 23 | 24, 25, 26, 27, 28, 29, 30, 31, 63, 70 | +17 |
| 8 | Legacy storage and deployment capacity | 51 | 52, 53, 54, 62, 64, 69, 73 | +10 |
| 7 | Report processing and client delivery | — | 44, 45, 46, 47, 48, 49, 50, 60, 67, 72 | +12 |

Restore and checkout changes each need failure injection and recovery checks. Scoring, queues and analytics need PostgreSQL plan and concurrency tests with the same seeded history. Keep the release harness's existing cross-tenant, receipt replay, withdrawal, exact-quota and schema-isolation assertions throughout. For staging, record p50/p95/p99 latency, failed or throttled requests, pool wait, DB buffers, process RSS and oldest due delivery at 10K, 100K and 1M rows. An index recommendation should ship with its measured plan on a populated fixture.

## Findings

### FINDING-DLJ-01: A missing erasure journal can reopen a restored database with deleted tenants present.

**SEVERITY:** P1  
**FILE:** [db/tenant_erasure.py:121](../../db/tenant_erasure.py#L121)  
**EVIDENCE:** `logger.warning("First boot: creating erasure journal alongside existing product data")` · `conn = sqlite3.connect(path.as_uri() + "?mode=rwc", uri=True, timeout=10)` (db/withdrawal.py:44) · `tenants = db.execute("SELECT DISTINCT tenant_id FROM tenant_erasures ORDER BY tenant_id").fetchall()` (db/tenant_erasure.py:205)  
**FIX:** Require a durable provisioning marker and an independently verified journal identity or high-water mark before opening a populated restore. Reserve journal creation for an explicit first installation. Apply the same rule in the entrypoint and withdrawal journal opener.  
**TEST:** Restore a pre-erasure copy with an absent, empty and stale journal. Readiness must stay closed until the correct journal has been replayed. Also cover a legitimate first boot.

### FINDING-DLJ-02: Consent withdrawal buffers every content row, including historical inline media, in one transaction.

**SEVERITY:** P1  
**FILE:** [db/withdrawal.py:78](../../db/withdrawal.py#L78)  
**EVIDENCE:** `contents = await session.scalars(select(LabelContent).join(` · `for content in contents:` (db/withdrawal.py:80) · `content.image_url = None` (db/withdrawal.py:83)  
**FIX:** Select IDs in bounded pages, clear inline media in SQL and project only the span fields needed for scrubbing. Flush and release references per page while preserving the atomic visibility fence.  
**TEST:** Withdraw from a disposable project with many legacy media revisions. Assert a memory ceiling, complete scrubbing and no post-withdrawal disclosure.

### FINDING-DLJ-03: Startup locks all previously withdrawn projects and repeats their full scrub on every boot.

**SEVERITY:** P2  
**FILE:** [db/withdrawal.py:104](../../db/withdrawal.py#L104)  
**EVIDENCE:** `Domain.content_withdrawn_at.is_not(None), Domain.id.in_(entries.keys())` · `async with async_sessionmaker(engine, expire_on_commit=False).begin() as session:` (db/withdrawal.py:97) · `await scrub(session, project, at)` (db/withdrawal.py:113)  
**FIX:** Page journal entries and commit per project. Store a transactionally advanced scrub version in the product database so an older restore still triggers replay. Bound SQL parameter counts.  
**TEST:** Reboot after a complete scrub and after restoring a pre-scrub snapshot. Check redo work, lock duration and recovery after interruption.

### FINDING-DLJ-04: Every startup migration requests table-changing locks on label_log even after the nullability upgrade has run.

**SEVERITY:** P2  
**FILE:** [db/migrate.py:384](../../db/migrate.py#L384)  
**EVIDENCE:** `sync_connection.execute(text(f"ALTER TABLE label_log ALTER COLUMN {column} DROP NOT NULL"))` · `duplicate = sync_connection.execute(text(` (db/migrate.py:409) · `await connection.run_sync(upgrade)` (db/migrate.py:505)  
**FIX:** Gate DDL on catalog state, version completed migrations and serialize migration ownership. Run duplicate-predecessor preflight and legacy provider repair only for outstanding revisions.  
**TEST:** Boot a second instance against a current PostgreSQL schema while a label read is open. Check that the current-schema path performs no label DDL and verify an old schema still upgrades.

### FINDING-DLJ-05: SQLite's compatibility rebuild protects label_content alone. Dropping the parent can cascade retained_text deletion or fail on prediction references.

**SEVERITY:** P2  
**FILE:** [db/migrate.py:86](../../db/migrate.py#L86)  
**EVIDENCE:** `connection.execute(text("DROP TABLE label_log"))` · `"CREATE TEMP TABLE saved_label_content AS SELECT * FROM label_content")` (db/migrate.py:83) · `Uuid(as_uuid=True), ForeignKey("label_log.id", ondelete="CASCADE"), primary_key=True)` (db/models.py:139)  
**FIX:** Inventory referencing tables before rebuilding, preserve all child rows under a verified transaction and check foreign keys and row counts before completing.  
**TEST:** Upgrade populated SQLite fixtures containing retained text and prediction references through each rebuild condition. Compare payloads, counts and foreign_key_check.

### FINDING-DLJ-06: Expired and consumed signup challenges accumulate mailbox and requested-name data indefinitely.

**SEVERITY:** P2  
**FILE:** [auth.py:69](../../auth.py#L69)  
**EVIDENCE:** `session.add(SignupChallenge(` · `requested_name=payload.name,` (auth.py:71) · `expires_at=datetime.now(timezone.utc) + timedelta(minutes=30)))` (auth.py:72)  
**FIX:** Index expiry and purge expired/consumed challenges in bounded batches. Strip optional personal fields as soon as their purpose ends.  
**TEST:** Advance a fixture clock beyond expiry and cleanup. Keep a live challenge usable, remove expired mailbox data, and check paged cleanup.

### FINDING-DLJ-07: Thirty-day import receipts keep their complete result JSON indefinitely and continue matching expired request keys.

**SEVERITY:** P2  
**FILE:** [labeling_router.py:2162](../../labeling_router.py#L2162)  
**EVIDENCE:** `expires_at=now + timedelta(days=30)))` · `result_json: Mapped[dict] = mapped_column(JSON, nullable=False)` (db/models.py:162) · `return dict(receipt.result_json)` (labeling_router.py:703)  
**FIX:** Index expiry, implement bounded cleanup and define reuse semantics under the same project lock. Apply it to label and prediction import and preserve entity-level uniqueness.  
**TEST:** Exercise exact replay within the window, expiry, reuse with existing labels, and concurrent purge/import. Confirm the result blobs leave storage.

### FINDING-DLJ-08: Scoring replays verified project history to reconstruct category gates. Prediction and compatibility batches can repeat that replay for every item.

**SEVERITY:** P1  
**FILE:** [labeling_router.py:633](../../labeling_router.py#L633)  
**EVIDENCE:** `stats = await _category_stats(session, domain_id, engine.config.categories)` · `rows = await session.stream(_category_observations, {` (labeling_router.py:479) · `async for category, outcome in rows:` (labeling_router.py:483) · `scored = await _ingest(session, domain.domain_id, IngestItem(` (labeling_router.py:2096)  
**FIX:** Persist revision-aware category evidence summaries and recent gate state. First reuse the evidence snapshot within each score-only transaction, as project label import already does. Preserve replay semantics for corrections.  
**TEST:** Compare against the full ordered replay on revisions and gate transitions. Across 10K, 100K and 1M observations, verify bounded per-score work for single and 100-item prediction imports.

### FINDING-DLJ-09: Writes to unrelated projects of one payer serialize behind the tenant guard and payer row for the duration of scoring or import.

**SEVERITY:** P1  
**FILE:** [auth.py:350](../../auth.py#L350)  
**EVIDENCE:** `await lock_tenant(session, actor_tenant)` · `guard = select(TenantGuard.tenant_id).where(TenantGuard.tenant_id == tenant_id).with_for_update()` (db/tenant_lock.py:10) · `current_project = await session.get(Domain, owned, with_for_update=True,` (auth.py:354) · `await commit_write(session)` (labeling_router.py:728)  
**FIX:** Shorten the critical section. Reserve the batch quota atomically and serialize engine updates at the project or engine. Keep an entitlement generation fence for cancellation, rotation and erasure at commit.  
**TEST:** Run concurrent same-payer writes to separate projects, then a cancellation and an erasure. Assert independent progress, exact quota accounting and no writes after the fence.

### FINDING-DLJ-10: The recursive evidence query expands descendants separately for each verified predecessor. A long, repeatedly verified chain can generate quadratic intermediate rows.

**SEVERITY:** P2  
**FILE:** [db/repository.py:273](../../db/repository.py#L273)  
**EVIDENCE:** `lineage = lineage.union_all(select(` · `LabelLog.verified_at.is_not(None), LabelLog.superseded_by.is_not(None)).cte(` (db/repository.py:270) · `)).where(descendant.superseded_by.is_not(None)))` (db/repository.py:279)  
**FIX:** Maintain the effective verified revision per chain or compute one traversal per chain. Include cycle detection for restored data and update the pointer transactionally on edits and verification.  
**TEST:** Compare effective observations for verified/unverified/verified revisions and test work growth on long chains using PostgreSQL EXPLAIN.

### FINDING-DLJ-11: Connector prediction accepts any number of tasks within the byte cap and processes them under a tenant lock. The 30-second media deadline ends at intake.

**SEVERITY:** P2  
**FILE:** [label_studio.py:476](../../label_studio.py#L476)  
**EVIDENCE:** `tasks: list[dict[str, Any]]` · `await lock_tenant(session, tenant)` (label_studio.py:503) · `for item in prepared:` (label_studio.py:535) · `stats = await _category_stats(session, config.domain_id, engine.config.categories)` (label_studio.py:550)  
**FIX:** Bound task count, reject oversized work before locking and give DB processing an explicit deadline with rollback. Reuse engine and evidence reads across items and document retry behavior.  
**TEST:** Cover the maximum and the next item, timeout mid-batch, and retry of committed task IDs. Verify quota and decision counts.

### FINDING-DLJ-12: Compatibility batch ingest reports DB failures and stale writes as invalid client data, hiding retryable failures.

**SEVERITY:** P2  
**FILE:** [labeling_router.py:912](../../labeling_router.py#L912)  
**EVIDENCE:** `raise HTTPException(status_code=422, detail={"item_index": index, "error": detail}) from exc` · `except (HTTPException, SQLAlchemyError, StaleDataError, ValueError) as exc:` (labeling_router.py:899)  
**FIX:** Keep validation errors as 422, return a conflict for stale or duplicate writes, and map transient storage failure to a service error after rollback. Preserve item index without sensitive input.  
**TEST:** Inject a conflict and a transient DB failure after one successful item. Check response class and that neither batch partially commits.

### FINDING-DLJ-13: Resolving an old label takes one query per successor and never terminates on a cyclic historical chain.

**SEVERITY:** P2  
**FILE:** [labeling_router.py:1199](../../labeling_router.py#L1199)  
**EVIDENCE:** `while row.superseded_by is not None:` · `successor = await session.scalar(query.with_for_update() if lock else query)` (labeling_router.py:1203)  
**FIX:** Resolve the current head using a scoped recursive query or indexed head mapping, with cycle and missing-link handling shared by detail and update paths.  
**TEST:** Resolve a deep chain in a bounded number of round trips. Check controlled errors on synthetic inconsistent chains.

### FINDING-DLJ-14: The import replay digest omits the include_text option, so a replay with different retention intent looks like the same operation.

**SEVERITY:** P2  
**FILE:** [labeling_router.py:695](../../labeling_router.py#L695)  
**EVIDENCE:** `digest = request_digest(payload.model_dump(mode="json"))` · `retain_source = bool(include_text and consent_active(domain) and domain.content_type == "text")` (labeling_router.py:689) · `return dict(receipt.result_json)` (labeling_router.py:703)  
**FIX:** Bind the explicit request-level retention choice to the receipt digest. Handle old receipts conservatively and preserve the requirement for both request opt-in and project consent.  
**TEST:** Replay the same request key with opposite retention flags in both orders. Check a controlled conflict and that the stored content and original TTL remain correct.

### FINDING-DLJ-15: Changing the configured key for annotator aliases makes all existing keyed registries reject named scoring.

**SEVERITY:** P2  
**FILE:** [safety/preprocessor.py:180](../../safety/preprocessor.py#L180)  
**EVIDENCE:** `raise HTTPException(503, detail="Annotator alias key unavailable")` · `master = os.getenv("DLJ_ANNOTATOR_SALT_KEY") or os.getenv("WEBHOOK_ENCRYPTION_KEY")` (safety/preprocessor.py:166) · `elif keyed_salt is not None and registry.salt_reference == reference:` (safety/preprocessor.py:177)  
**FIX:** Version alias keys independently of webhook encryption. Resolve existing registry references from a retained key ring and define an explicit migration for retirement.  
**TEST:** Rotate webhook encryption and alias keys on a populated tenant. Check existing aliases stay stable and new aliases allocate once.

### FINDING-DLJ-16: One process waits for the slowest delivery in a four-claim batch, then sleeps two seconds. Even instant sends cannot sustain two deliveries per second per process.

**SEVERITY:** P1  
**FILE:** [scheduler.py:514](../../scheduler.py#L514)  
**EVIDENCE:** `await dispatch_webhooks_once()` · `WEBHOOK_SEND_LIMIT = 4` (scheduler.py:31) · `await asyncio.gather(*(_deliver_claim(claim) for claim in claims))` (scheduler.py:287) · `await asyncio.sleep(2)` (scheduler.py:512) · `await run_scheduled_tasks()` (scheduler.py:521)  
**FIX:** Use a continuously replenished bounded worker pool with independent endpoint leases. Isolate hourly maintenance from dispatch and track due depth and age. Set concurrency against the shared DB budget.  
**TEST:** Queue more arrivals than the current ceiling, with both slow and fast endpoints and a long maintenance job. Verify fast-endpoint progress and bounded recovery lag.

### FINDING-DLJ-17: Selecting due endpoints by immutable endpoint ID can starve later IDs while earlier endpoints stay continuously due.

**SEVERITY:** P2  
**FILE:** [scheduler.py:106](../../scheduler.py#L106)  
**EVIDENCE:** `due))).order_by(WebhookEndpoint.id).limit(available * 2)` · `endpoint_ids = (await session.scalars(endpoint_query)).all()` (scheduler.py:109)  
**FIX:** Choose by oldest due time or least recently served, with a stable tie-breaker and one active lease per endpoint.  
**TEST:** Keep the first four endpoints continuously backlogged and enqueue work on later endpoints. Assert bounded service delay for every endpoint.

### FINDING-DLJ-18: Every claim cycle also runs retention under the global claim lock, including an unbounded orphan-event delete.

**SEVERITY:** P2  
**FILE:** [scheduler.py:88](../../scheduler.py#L88)  
**EVIDENCE:** `await session.execute(delete(WebhookEvent).where(` · `"SELECT pg_advisory_xact_lock(hashtext('dlj-webhook-delivery-claim'))"))` (scheduler.py:67) · `final_attempt_is_old = exists(select(WebhookAttempt.delivery_id).where(` (scheduler.py:74) · `)).order_by(WebhookDelivery.id).limit(500))).all()` (scheduler.py:82)  
**FIX:** Move indexed, paged retention to its own scheduled transaction. Add event-age and delivery event_id indexes and use a terminal timestamp for every terminal state.  
**TEST:** Seed a large expired event backlog and unrelated pending sends. Verify bounded cleanup per transaction and continued claims, including attempt-less terminal rows.

### FINDING-DLJ-19: Fixed retry delays synchronize outages across endpoints. Delivery ignores a receiver's Retry-After and keeps creating new work for persistently dead endpoints.

**SEVERITY:** P2  
**FILE:** [scheduler.py:271](../../scheduler.py#L271)  
**EVIDENCE:** `seconds=WEBHOOK_RETRY_SECONDS[attempt_no - 1])` · `WEBHOOK_RETRY_SECONDS = (10, 60, 300)` (scheduler.py:32)  
**FIX:** Use bounded jitter, respect a capped Retry-After, and persist endpoint cooldown plus an explicit backlog policy. Keep the existing attempt limit and durable delivery state.  
**TEST:** Use a fake clock for a synchronized 429/503 outage. Verify retries spread out, cooldown and recovery persist, and terminal 4xx responses end the attempt sequence.

### FINDING-DLJ-20: Reapplying an unchanged webhook configuration advances its destination version and cancels outstanding deliveries.

**SEVERITY:** P2  
**FILE:** [webhook_router.py:252](../../webhook_router.py#L252)  
**EVIDENCE:** `endpoint.destination_version += 1` · `await cancel_open_deliveries(session, endpoint, old_version)` (webhook_router.py:254)  
**FIX:** Compare normalized effective settings before incrementing the version. Only cancel deliveries for a change that actually invalidates them.  
**TEST:** Repeat an identical successful patch with pending and leased work. Verify versions and work survive the retry and a real destination change still fences old sends.

### FINDING-DLJ-21: Endpoint lists and health include all inactive historical endpoints and health ranks historical attempts to return one result per endpoint.

**SEVERITY:** P2  
**FILE:** [webhook_router.py:157](../../webhook_router.py#L157)  
**EVIDENCE:** `WebhookEndpoint.created_at, WebhookEndpoint.id))).all()` · `if int(count or 0) >= 5:` (webhook_router.py:113) · `ranked = select(WebhookDelivery.id, func.row_number().over(` (webhook_router.py:158) · `endpoint.active = False` (webhook_router.py:265)  
**FIX:** Paginate configurations, separate active from archived endpoints, index project membership and keep an indexed latest-attempt pointer or query only the newest row per requested endpoint.  
**TEST:** Churn endpoints and generate a month of attempts. Check bounded results, correct latest status after rotation and a bounded query plan.

### FINDING-DLJ-22: The confusion endpoint materializes all project label revisions and predictions, plus lookup maps and pairs, on each request.

**SEVERITY:** P1  
**FILE:** [analytics_router.py:216](../../analytics_router.py#L216)  
**EVIDENCE:** `labels = list((await session.scalars(select(LabelLog).options(load_only(` · `current = {row.id: row for row in labels if row.superseded_by is None}` (analytics_router.py:219) · `predictions = list((await session.scalars(select(Prediction).options(load_only(` (analytics_router.py:221) · `Prediction.project_id == project.id))).all())` (analytics_router.py:223)  
**FIX:** Persist or derive original and current categories per root and aggregate counts in SQL. Branch early on source and retain human/prediction attribution rules.  
**TEST:** Match existing correction fixtures for each source. Measure peak RSS and rows returned for a million-label project and simultaneous dashboard requests.

### FINDING-DLJ-23: Agreement builds per-annotator observations and recomputes pair intersections for every category. The output alone grows with categories times annotators squared.

**SEVERITY:** P1  
**FILE:** [analytics_router.py:295](../../analytics_router.py#L295)  
**EVIDENCE:** `per_category = {category: _agreement_matrix(annotators, observations, category) for category in categories}` · `observations[row.annotator_id][row.source_task_id] = (row.category, action)` (analytics_router.py:287) · `if category is not None:` (analytics_router.py:264) · `all_left = [category for left, _ in by_pair.values() for category in left]` (dashboard_router.py:177)  
**FIX:** Compute pair counts from task overlaps in bounded SQL or a materialized summary. Page or select annotators and return per-category detail on demand. Apply grouped counts to dashboard_router.py:166 as well.  
**TEST:** Use sparse and dense overlap fixtures with hundreds of annotators. Bound RSS and response bytes and compare pair counts and agreement to the small fixture oracle.

### FINDING-DLJ-24: A seven-day throughput request sorts and streams the project's entire history. Lifetime annotator totals are rebuilt on each read.

**SEVERITY:** P2  
**FILE:** [analytics_router.py:154](../../analytics_router.py#L154)  
**EVIDENCE:** `or_(LabelLog.scored_at.is_not(None), LabelLog.verified_at.is_not(None)))` · `.order_by(LabelLog.annotator_id, LabelLog.scored_at, LabelLog.id).execution_options(yield_per=500))` (analytics_router.py:155) · `if first_day <= scored_day <= today:` (analytics_router.py:168) · `annotator_total[row.annotator_id] += 1` (analytics_router.py:180)  
**FIX:** Maintain daily and lifetime aggregates. Use indexed date ranges for the requested window and preserve the predecessor needed for interval calculations at the boundary.  
**TEST:** Keep the same seven recent days while increasing historical rows tenfold and hundredfold. Verify identical window results, lifetime numbers and bounded reads.

### FINDING-DLJ-25: Compounding returns one object per sample without a response cap. A window of one exposes every verified observation, and overview always includes the full sampled curve.

**SEVERITY:** P2  
**FILE:** [dashboard_router.py:211](../../dashboard_router.py#L211)  
**EVIDENCE:** `return [CurveSample(verified_count=n, accuracy=correct / n, timestamp=_utc(timestamp))` · `(c.n % window == 0) | (c.n == c.total)` (dashboard_router.py:209) · `curve = await _curve(session, domain.domain_id, 10)` (dashboard_router.py:225)  
**FIX:** Introduce a point budget or cursor for detail. Return bounded samples and final totals for overview, preserving first and last observations.  
**TEST:** Request window one with a million verified rows and an empty project. Check a bounded payload, chronological ordering and exact final accuracy.

### FINDING-DLJ-26: Next-batch scoring reads every pending row and full retained text. Its in-memory heap grows to offset plus page size.

**SEVERITY:** P2  
**FILE:** [labeling_router.py:1547](../../labeling_router.py#L1547)  
**EVIDENCE:** `if len(ranked) < offset + limit:` · `RetainedText).outerjoin(RetainedText, RetainedText.label_log_id == LabelLog.id)` (labeling_router.py:1529) · `item = NextBatchItem(id=row.label_id, media_kind="image" if row.is_image else "text",` (labeling_router.py:1539)  
**FIX:** Persist or cache ordering by engine version, page with a stable cursor, and fetch previews only for selected IDs. Preserve deterministic warmup order.  
**TEST:** Request the first and a deep page at 1M pending labels. Verify stable ranks, bounded memory and database bytes including on long text.

### FINDING-DLJ-27: The default pending queue has no index matching its filter and order. It also repeats an exact count on every page and skips growing offsets.

**SEVERITY:** P2  
**FILE:** [labeling_router.py:1176](../../labeling_router.py#L1176)  
**EVIDENCE:** `query = query.order_by(LabelLog.confidence.asc(), LabelLog.scored_at.asc(), LabelLog.id.asc())` · `Index("ix_label_log_domain_category_verified", "domain_id", "category", "verified_at"),` (db/models.py:78) · `query = query.offset(offset).limit(limit)` (labeling_router.py:1181)  
**FIX:** Add a partial index on tenant, domain, confidence, scored_at and id for current pending scored rows, then add keyset pagination. Make exact counts optional or maintain them.  
**TEST:** Compare PostgreSQL EXPLAIN (ANALYZE, BUFFERS) at 10K/100K/1M and check tied scores across pages. Preserve prediction exclusions and the existing total header for compatibility.

### FINDING-DLJ-28: Prediction list pages include full retained documents and repeat project schema per row. A list of 200 texts alone can approach 6.25 MiB before JSON escaping.

**SEVERITY:** P2  
**FILE:** [labeling_router.py:2049](../../labeling_router.py#L2049)  
**EVIDENCE:** `"origin": "prediction", "label_id": row.label_id, "text": visible_text,` · `limit: int = Query(50, ge=1, le=200),` (labeling_router.py:2329) · `"categories": config.categories, "actions": config.actions,` (labeling_router.py:2055)  
**FIX:** Introduce an explicit summary projection with consent-checked SQL previews, move shared schema to the envelope and reserve full text for detail or opt-in. Project only previews in pending as well.  
**TEST:** Use 200 near-limit texts, with mixed expiry states. Check response bytes and DB-to-app bytes for summaries and exact text on authorized detail.

### FINDING-DLJ-29: Throughput counts inherited scoring timestamps on successor revisions as additional scores. A relabel today can inflate the total for an earlier day.

**SEVERITY:** P2  
**FILE:** [analytics_router.py:169](../../analytics_router.py#L169)  
**EVIDENCE:** `daily_labels[scored_day] += 1` · `scored_at=original.scored_at,` (labeling_router.py:1100) · `scored_at=old.scored_at, source_updated_at=old.source_updated_at)` (labeling_router.py:2299)  
**FIX:** Count distinct scoring events using an immutable scoring-origin ID or an explicitly recorded score event. Count genuine first classification and subsequent verification according to their actual timestamps.  
**TEST:** Score once, relabel twice and reopen a prediction. Verify historical daily score counts, while new independent scores and legitimate verifications are counted.

### FINDING-DLJ-30: Agreement represents pairs with no overlap as zero agreement when both annotators overlap with somebody else.

**SEVERITY:** P3  
**FILE:** [analytics_router.py:268](../../analytics_router.py#L268)  
**EVIDENCE:** `if shared else 0.0)` · `shared = {item for item in shared if category in {` (analytics_router.py:265)  
**FIX:** Return a nullable cell or an accompanying overlap count. Distinguish zero agreement on shared work from absence of shared observations.  
**TEST:** Use three annotators where only adjacent pairs overlap. Confirm a real disagreement and a missing observation display differently.

### FINDING-DLJ-31: The project list reads distinct domains from matching labels just to decide whether each page entry has at least one label.

**SEVERITY:** P3  
**FILE:** [projects_router.py:184](../../projects_router.py#L184)  
**EVIDENCE:** `LabelLog.domain_id.in_([row.domain_id for row, _ in rows])).distinct())).all()) if rows else set()` · `locked = set((await session.scalars(select(LabelLog.domain_id).where(` (projects_router.py:183)  
**FIX:** Select a correlated indexed EXISTS for the at-most-200 projects and project only response fields from Domain.  
**TEST:** Compare modality_locked on empty and populated projects, and examine rows visited with a million labels under one project.

### FINDING-DLJ-32: Repeated or concurrent checkout requests create distinct provider transactions for the same intended purchase. Only one current local subscription binding is retained.

**SEVERITY:** P1  
**FILE:** [billing.py:193](../../billing.py#L193)  
**EVIDENCE:** `intent = CheckoutIntent(id=uuid4(), tenant_id=tenant, purchaser=key_id,` · `@router.get("/checkout-url")` (billing.py:144) · `response = await client.post(` (billing.py:200) · `await commit_write(session)` (billing.py:220)  
**FIX:** Make creation an idempotent purchase operation, persist a client operation key and reuse an open transaction or reconcile uncertain provider results. Use a read-only GET for retrieval.  
**TEST:** Run two concurrent identical purchases and simulate a lost provider response and a crash before local binding. Assert one payable transaction and a recoverable local intent.

### FINDING-DLJ-33: A valid purchase can become permanently unbindable if its signed notification arrives after the local intent expires.

**SEVERITY:** P2  
**FILE:** [billing.py:272](../../billing.py#L272)  
**EVIDENCE:** `if expires <= datetime.now(timezone.utc):` · `expires_at=datetime.now(timezone.utc) + timedelta(minutes=30))` (billing.py:195) · `raise HTTPException(409, "Checkout intent expired")` (billing.py:273)  
**FIX:** Validate purchase time against the intent using trusted provider data and reconcile already-paid late arrivals against the bound transaction and payer before granting entitlement.  
**TEST:** Deliver a proven in-window purchase after expiry, an out-of-window purchase and a duplicate. Only the eligible purchase activates once.

### FINDING-DLJ-34: Paddle signatures authenticate the message but never enforce signing-time freshness. Event receipts prevent reapplication of applied events, while stale deliveries can still generate audit rows.

**SEVERITY:** P2  
**FILE:** [billing.py:114](../../billing.py#L114)  
**EVIDENCE:** `return any(hmac.compare_digest(expected, signature) for signature in signatures)` · `if not re.fullmatch(r"[0-9]+", timestamp) or not signatures:` (billing.py:110) · `signed_payload = timestamp.encode() + b":" + raw_body` (billing.py:112) · `async with _billing_session() as session:` (billing.py:492)  
**FIX:** Check a configurable signing-time tolerance with a test clock, keeping occurrence-time ordering separate. Provide an authenticated reconciliation path for delayed historical events.  
**TEST:** Use synthetic signed fixtures on either side of the time window, current re-deliveries of old events and duplicate event IDs. Check entitlement and bounded audit behavior.

### FINDING-DLJ-35: Trial notices are sent before a single final commit for the whole scan. Concurrent workers or a crash can send notices again and hold a DB connection across many network calls.

**SEVERITY:** P2  
**FILE:** [scheduler.py:350](../../scheduler.py#L350)  
**EVIDENCE:** `if await send_email(record.contact_email, subject, html):` · `ApiKey.subscription_state.in_(("trial", "trial_expired")))))).all()` (scheduler.py:335) · `await session.commit()` (scheduler.py:359)  
**FIX:** Claim a unique per-key notice in a short transaction, send outside the transaction and record delivery independently. Use provider idempotency where available.  
**TEST:** Race two workers, inject a mid-run crash and an email timeout, and verify bounded connections and retry behavior.

### FINDING-DLJ-36: Subscription-to-tenant and cancellation-history lookups lack indexes on their actual lookup keys.

**SEVERITY:** P2  
**FILE:** [billing.py:508](../../billing.py#L508)  
**EVIDENCE:** `ApiKey.paddle_subscription_id == subscription_id))` · `paddle_subscription_id: Mapped[str | None] = mapped_column(String(200), nullable=True)` (db/models.py:335) · `started = select(func.max(TransitionLog.occurred_at)).where(` (scheduler.py:371) · `legacy_applied = await session.scalar(select(ApiKey.id).where(` (billing.py:349)  
**FIX:** Use the indexed subscription binding for current ownership or add a partial subscription-ID index. Index the applied cancellation watermark by key, subscription and occurrence time. Short-circuit the legacy event lookup when the applied receipt exists.  
**TEST:** Compare plans for a single subscription update, duplicate notification and hourly cancellation scan on large synthetic billing histories.

### FINDING-DLJ-37: Rate counters use the process-local default unless deployment supplies a shared backend. Restarts reset windows and replicas enforce independent budgets.

**SEVERITY:** P2  
**FILE:** [rate_limit.py:24](../../rate_limit.py#L24)  
**EVIDENCE:** `limiter = Limiter(key_func=get_remote_address)` · `if limiter.enabled and limit and not limiter.limiter.hit(limit, *identity):` (rate_limit.py:91)  
**FIX:** Configure and validate a shared window store for production, including recovery budgets. Use a nonblocking access path and specify store-outage behavior.  
**TEST:** Split one credential's traffic across two application instances and restart one mid-window. Verify the combined quota, headers and mailbox limits.

### FINDING-DLJ-38: Unauthenticated budgets use the concrete request path as part of identity. Resource IDs fragment the budget and raise counter cardinality.

**SEVERITY:** P2  
**FILE:** [rate_limit.py:67](../../rate_limit.py#L67)  
**EVIDENCE:** `("dlj-ip", client[0] if client else "unknown", path))` · `identity: tuple[str, ...] = ("dlj-ip", request.client.host if request.client else "unknown", request.url.path)` (auth.py:270)  
**FIX:** Use stable route-family identifiers plus client identity with a shared aggregate admission budget. Keep a distinct budget for expensive intake.  
**TEST:** Send ordinary invalid-credential contract requests across several synthetic resource IDs. Assert a bounded number of counters and the intended aggregate allowance.

### FINDING-DLJ-39: Authenticated non-media calls open a separate DB session for tier lookup, then auth reads the same key again. Legacy SQLite credentials also incur a PostgreSQL lookup.

**SEVERITY:** P2  
**FILE:** [rate_limit.py:61](../../rate_limit.py#L61)  
**EVIDENCE:** `tier = await session.scalar(select(ApiKey.tier).where(` · `async with connection.AsyncSessionLocal() as session:` (rate_limit.py:60) · `actor = await session.scalar(select(ApiKey).where(` (auth.py:265) · `row = db.execute("SELECT 1 FROM tenants WHERE api_key = ?", (digest,)).fetchone()` (jm_service.py:409)  
**FIX:** Resolve identity and tier once per request in the appropriate credential store. Keep write-time revocation checks under lock and validate the legacy path during a labeling-store outage.  
**TEST:** Instrument session checkouts and statements for account, project and legacy routes. Verify rotation takes effect immediately and legacy store availability is independent.

### FINDING-DLJ-40: Large JSON models are validated in the auth dependency and then again by FastAPI, including media normalization before identity is established.

**SEVERITY:** P2  
**FILE:** [auth.py:261](../../auth.py#L261)  
**EVIDENCE:** `model.model_validate(await request.json())` · `actor = await session.scalar(select(ApiKey).where(` (auth.py:265) · `items.append(cls.item_model.model_validate(value))` (labeling_router.py:323)  
**FIX:** Use a single validated input shared by the write path, authenticate before expensive normalization, and keep the rule that invalid writes acquire no project locks.  
**TEST:** Count model and media-validator invocations for a 100-item batch. Verify one expensive validation and no project locks for invalid input.

### FINDING-DLJ-41: Project management resolves and locks another owner's billing state before checking that the actor belongs to the project. Denied callers can encounter owner-specific billing errors.

**SEVERITY:** P2  
**FILE:** [projects_router.py:71](../../projects_router.py#L71)  
**EVIDENCE:** `await resolve_entitlement(project.tenant_id, session, for_update=True,` · `await lock_tenant(session, project.tenant_id)` (projects_router.py:67) · `member = await session.scalar(member_query)` (projects_router.py:86)  
**FIX:** Do a scoped membership/ownership precheck before acquiring owner locks. Revalidate membership, payer and actor under the existing lock order for permitted writes.  
**TEST:** Run a synthetic owner/member/outsider authorization matrix across payer states. Denials must be uniform and never wait on an unrelated tenant guard.

### FINDING-DLJ-42: Invitation acceptance can overwrite an existing administrator's role without the owner-only guard enforced by direct role changes.

**SEVERITY:** P2  
**FILE:** [projects_router.py:577](../../projects_router.py#L577)  
**EVIDENCE:** `member.role = invite.role` · `if member is not None and member.role == "admin" and actor_role != "owner":` (projects_router.py:442) · `if issuer_member is None or issuer_member.role != "admin" or invite.role == "admin":` (projects_router.py:557)  
**FIX:** Centralize role transitions and enforce the existing-member admin rule after locking the membership on invite acceptance as well.  
**TEST:** Compare invite and direct transitions for owner and delegated admin, including when the recipient's role changes between issuance and acceptance.

### FINDING-DLJ-43: Consent enablement authenticates before taking the tenant guard and omits the locked actor recheck used by other project settings writes.

**SEVERITY:** P2  
**FILE:** [projects_router.py:271](../../projects_router.py#L271)  
**EVIDENCE:** `await lock_tenant(session, tenant)` · `actor = await session.scalar(select(ApiKey).where(` (auth.py:265) · `project.content_consent_at = project.content_consent_at or datetime.now(timezone.utc)` (projects_router.py:289)  
**FIX:** Re-read the acting credential and digest under the tenant guard before enabling or extending retention. Preserve the independent right to withdraw consent.  
**TEST:** In a local authorization fixture race rotation with consent enablement. Only the currently authorized owner may commit a policy change.

### FINDING-DLJ-44: The byte cap on anonymous reports permits large expansion into pandas rows, Python dicts, a second DataFrame and scorer inputs. CSV has no parsed-row or factor-count cap.

**SEVERITY:** P2  
**FILE:** [label_health/api.py:64](../../label_health/api.py#L64)  
**EVIDENCE:** `for record in df.to_dict(orient="records"):` · `df = normalize_csv(pd.read_csv(BytesIO(data), encoding="utf-8-sig", on_bad_lines="error"))` (label_health/api.py:50) · `df = pd.DataFrame.from_records(safe)` (label_health/api.py:71) · `items = [{"factors": {name: float(row[name]) for name in config.factors},` (label_health/analyze.py:33)  
**FIX:** Enforce row, column and expanded-record budgets while parsing. Process category statistics and scoring in chunks and reject over-budget inputs before duplicating them.  
**TEST:** Compare equivalent CSV and JSON limits. Exercise narrow high-row and wide synthetic inputs at the byte cap and measure peak memory with both slots occupied.

### FINDING-DLJ-45: The 60-second report timeout returns to the caller while the underlying thread continues holding a scarce worker slot.

**SEVERITY:** P2  
**FILE:** [label_health/api.py:123](../../label_health/api.py#L123)  
**EVIDENCE:** `return await asyncio.wait_for(asyncio.shield(future), timeout=_TIMEOUT)` · `_executor = ThreadPoolExecutor(max_workers=2)` (label_health/api.py:25) · `future.add_done_callback(lambda _: _slots.release())` (label_health/api.py:121)  
**FIX:** Use cooperative cancellation between chunks and a killable bounded process for PDF rendering. Keep the permit occupied until the worker actually terminates.  
**TEST:** Stall both fake renderers, advance the deadline, and verify abandoned jobs terminate and a new report can be admitted.

### FINDING-DLJ-46: Calling the multipart parser directly leaves malformed multipart exceptions outside the normal form-to-HTTP-error conversion.

**SEVERITY:** P2  
**FILE:** [label_health/api.py:169](../../label_health/api.py#L169)  
**EVIDENCE:** `form = await asyncio.wait_for(parser.parse(), timeout=max(0, deadline - asyncio.get_running_loop().time()))` · `except TimeoutError as exc:` (label_health/api.py:170) · `_slots.release()` (label_health/api.py:177)  
**FIX:** Handle parser exceptions explicitly, close partially opened uploads on all error/cancellation paths, and preserve 408/413 for existing deadline and size guards.  
**TEST:** Submit malformed local multipart fixtures and cancel midway through parsing. Check controlled 4xx responses, file closure and permit recovery.

### FINDING-DLJ-47: The binary-label reverification count is always zero because the maximum of two normalized probabilities is at least 0.5, including a cold-start tie.

**SEVERITY:** P2  
**FILE:** [label_health/analyze.py:36](../../label_health/analyze.py#L36)  
**EVIDENCE:** `needs_reverification = sum(max(scores.values()) < 0.5 for scores in scored)` · `return {k: v / total for k, v in exp_vals.items()}` (jm_core.py:235)  
**FIX:** Define the review threshold or margin relative to the number of actions, include ties and document the metric in the report.  
**TEST:** Use a tied binary fixture, a confident binary fixture and a multiclass case. Check expected counts without inventing accuracy for zero verified labels.

### FINDING-DLJ-48: The JSON annotation converter checks its record limit after constructing the expanded output. Invalid nested result types can also raise unhandled TypeError.

**SEVERITY:** P2  
**FILE:** [safety/preprocessor.py:332](../../safety/preprocessor.py#L332)  
**EVIDENCE:** `if len(records) > max_records or any(not isinstance(record, dict) for record in records):` · `for result in annotation.get("result", []):` (safety/preprocessor.py:316) · `records.append({**data, **annotation,` (safety/preprocessor.py:324)  
**FIX:** Enforce the cap before each append, validate nested result arrays before iterating, and return a controlled schema error for malformed entries.  
**TEST:** Test COCO and Label Studio inputs just above the limit, plus null and scalar result fields. Assert early rejection and no server error.

### FINDING-DLJ-49: The downloadable client retries throttled requests after fixed sub-window waits and ignores Retry-After.

**SEVERITY:** P3  
**FILE:** [backend/static/dlj_client.py:101](../../backend/static/dlj_client.py#L101)  
**EVIDENCE:** `time.sleep(0.5 * (2**attempt))` · `if response.status_code != 429 and not 500 <= response.status_code < 600:` (backend/static/dlj_client.py:95)  
**FIX:** Honor bounded Retry-After and apply jitter to retryable calls. Preserve the request key and keep a configurable overall deadline.  
**TEST:** Use a fake clock for numeric Retry-After and a transient failure. Verify the replay time and identical request key.

### FINDING-DLJ-50: The SPA mount supplies no application-level immutable cache policy for fingerprinted bundles or compression configuration.

**SEVERITY:** P3  
**FILE:** [jm_service.py:769](../../jm_service.py#L769)  
**EVIDENCE:** `app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")` · `headers={"Cache-Control": "public, max-age=300"},` (jm_service.py:761)  
**FIX:** Set long immutable caching on fingerprinted assets and revalidation on index.html. Configure compression for static assets at the app or edge and verify the deployed headers.  
**TEST:** Check HTML and hashed bundle headers, conditional requests, compressed variants and that private API responses stay no-store.

### FINDING-DLJ-51: Legacy score and learn serialize independently owned domains behind one SQLite writer, and the engine snapshot is read, calculated and rewritten inside that lock.

**SEVERITY:** P1  
**FILE:** [jm_service.py:129](../../jm_service.py#L129)  
**EVIDENCE:** `conn.execute("BEGIN IMMEDIATE")` · `with get_db(write=True) as db:` (jm_service.py:625) · `save_engine(db, domain_id, tenant, engine)` (jm_service.py:643) · `with get_db(write=True) as db:` (jm_service.py:672)  
**FIX:** Move the legacy tables to tenant-scoped PostgreSQL with per-domain versioned transactions and migrate durable data and credentials. Bound contention and handle busy errors during transition.  
**TEST:** Run concurrent local score/learn across tenants and on the same decision. Verify no lost state, duplicate learning or unhandled busy errors, including after cutover.

### FINDING-DLJ-52: Legacy domain listing scans for the tenant and materializes all matching JSON configurations without pagination.

**SEVERITY:** P2  
**FILE:** [jm_service.py:590](../../jm_service.py#L590)  
**EVIDENCE:** `"SELECT domain_id, config_json, created_at, updated_at FROM domains WHERE tenant_key = ?",` · `).fetchall()` (jm_service.py:592) · `name=json.loads(r["config_json"])["name"],` (jm_service.py:598)  
**FIX:** Index tenant, creation time and domain ID, persist a projected name, and add a compatible page/cursor API with deterministic ordering.  
**TEST:** Seed many unrelated tenants and a large owner. Verify bounded reads, stable pages, and zero foreign domains.

### FINDING-DLJ-53: The PostgreSQL pool budget is hard-coded per process. Increasing workers or replicas multiplies up to 15 DLJ connections each before counting hosted JM.

**SEVERITY:** P3  
**FILE:** [db/connection.py:98](../../db/connection.py#L98)  
**EVIDENCE:** `**({"pool_size": 5, "max_overflow": 10} if DATABASE_URL.startswith("postgresql") else {}))` · `echo=False, hide_parameters=True,` (db/connection.py:97)  
**FIX:** Expose pool size, overflow and checkout timeout. Budget across DLJ, hosted JM and workers and instrument checkout waits before choosing production limits.  
**TEST:** Use a constrained disposable PostgreSQL instance and two processes. Assert the configured limits, pool wait reporting and recovery after saturation.

### FINDING-DLJ-54: The full-cycle load test reports latency for successful batches on fresh tenants and has no assertion for growth or tail latency.

**SEVERITY:** P3  
**FILE:** [tests/test_full_cycle_load.py:326](../../tests/test_full_cycle_load.py#L326)  
**EVIDENCE:** `print(f"Scoring p50: {p50(scoring)}\nScoring p95: {p95} ({len(scoring)} successful batches)")` · `for offset in range(start, start + 50, 10):` (tests/test_full_cycle_load.py:189) · `failures = [f"{r.profile.name} ({r.phase}): {r.error}" for r in results if r.error]` (tests/test_full_cycle_load.py:357)  
**FIX:** Add a separate PostgreSQL growth lane with aged data, include errors and throttling in the denominators, and gate on query work and agreed latency budgets.  
**TEST:** Demonstrate that a deliberately slower staging query fails the growth check at 100K or 1M rows while the correctness journey still passes.

### FINDING-DLJ-55: The upload alias reaches the same batch importer but misses MediaIntake's streaming byte, duration and concurrency limits.

**SEVERITY:** P1  
**FILE:** [labeling_router.py:2439](../../labeling_router.py#L2439)  
**EVIDENCE:** `project_meta_router.add_api_route("/upload", project_import_batch, methods=["POST"])` · `r"/v1/(?:projects/[^/]+/(?:predictions(?:/[^/]+/review)?|labels(?:/batch|/items/[^/]+/(?:content|relabel))?)"` (media_intake.py:16) · `if scope["type"] != "http" or not is_media_route(scope["path"], scope["method"]):` (media_intake.py:32)  
**FIX:** Use one shared admission policy for every alias of the importer before body buffering. Add a route inventory assertion so future aliases inherit the same limits.  
**TEST:** Compare the registered import aliases against the policy table and exercise the same small limit boundary and cancellation fixtures through both.

### FINDING-DLJ-56: Dynamic factor names are copied into persisted metadata, while PII validation visits dictionary values and substitutes a generic path for unknown keys.

**SEVERITY:** P2  
**FILE:** [safety/preprocessor.py:231](../../safety/preprocessor.py#L231)  
**EVIDENCE:** `visit(child, f"{path}.{segment}" if path else segment)` · `clean[key] = dict(child)` (safety/preprocessor.py:71) · `if validate_no_pii({"field": value}):` (safety/preprocessor.py:236)  
**FIX:** Validate user-defined factor names at schema creation and ingestion using the same value policy. Return only a generic field path for a rejected name.  
**TEST:** Use synthetic, nonpersonal policy canaries in factor names and values across project creation, ingestion and connector mapping. Check rejection and sanitized diagnostics.

### FINDING-DLJ-57: Relabel accepts new tags and span labels without the project-category membership checks used for initial content. Revisions can diverge from the declared schema.

**SEVERITY:** P2  
**FILE:** [labeling_router.py:1063](../../labeling_router.py#L1063)  
**EVIDENCE:** `next_tags = request.tags if request.tags is not None else current_tags` · `"label": span.label})` (labeling_router.py:1051) · `await repository.record_label_content(session, successor.id, "text_multilabel", [], metadata["tags"], None)` (labeling_router.py:1125) · `if any(tag not in categories for tag in payload.tags):` (labeling_router.py:1237)  
**FIX:** Use the same vocabulary validator for initial and edited annotations before writing a revision and checking idempotency.  
**TEST:** Edit a pending NER and multilabel item with an undeclared category and a valid category. Verify atomic rejection or one valid revision, including strict projects.

### FINDING-DLJ-58: Retained-text exports hold a database transaction and shared project lock across a network send for every 64 KiB. A stalled consumer can delay withdrawal until the overall five-minute deadline.

**SEVERITY:** P2  
**FILE:** [labeling_router.py:1999](../../labeling_router.py#L1999)  
**EVIDENCE:** `await send(message)` · `Domain.settings_version == retention.settings_version).with_for_update(read=True))` (labeling_router.py:1988) · `return ExportResponse(iter(lambda: spool.read(65536), b""), media_type=media_type, headers={` (labeling_router.py:2008)  
**FIX:** Preserve the disclosure fence. Add a short per-send timeout, release promptly on backpressure and budget export concurrency across projects as well as within a project.  
**TEST:** Use a stalled synthetic ASGI consumer and concurrent withdrawal. Check bounded lock wait, lease cleanup and that a later chunk cannot be disclosed.

### FINDING-DLJ-59: Hourly maintenance starts a full hour after every restart. Frequent deployments can indefinitely postpone physical expiry cleanup and cancellation work.

**SEVERITY:** P2  
**FILE:** [scheduler.py:510](../../scheduler.py#L510)  
**EVIDENCE:** `next_maintenance = loop.time() + 3600` · `await expire_trial_keys()` (scheduler.py:495) · `cleaned = await cleanup_cancelled_tenants()` (scheduler.py:497)  
**FIX:** Persist last successful completion or claim a due maintenance lease on startup. Schedule individual jobs independently so one failure cannot suppress the others.  
**TEST:** Restart workers on a synthetic sub-hour cadence, inject one failing job, and verify each other due job runs exactly once per interval.

### FINDING-DLJ-60: Prediction imports generate an internal operation key that the caller cannot recover after retries are exhausted. A caller retry changes keys after an uncertain commit.

**SEVERITY:** P2  
**FILE:** [backend/static/dlj_client.py:168](../../backend/static/dlj_client.py#L168)  
**EVIDENCE:** `json={"request_key": f"client-prediction-{uuid.uuid4()}", "items": predictions},` · `raise` (backend/static/dlj_client.py:90)  
**FIX:** Accept an optional caller-supplied request key and surface the exact key on uncertain completion, mirroring label upload. Validate the 100-item server limit before sending.  
**TEST:** Drop the response to a committed prediction import. Retry with the surfaced key and verify that the original result is returned without an extra prediction.

### FINDING-DLJ-61: Bulk rejection hard-codes approve/reject as the replacement action. A custom action vocabulary can turn a valid bulk review into a 422 and roll back earlier items.

**SEVERITY:** P2  
**FILE:** [labeling_router.py:870](../../labeling_router.py#L870)  
**EVIDENCE:** `"reject" if row.recommended_action == "approve" else "approve")` · `raise HTTPException(status_code=422, detail="Unknown actual_action")` (labeling_router.py:779) · `config = DomainConfig(scoped, payload.name, payload.factors, payload.categories, payload.actions)` (projects_router.py:154)  
**FIX:** Accept an explicit validated replacement action for custom vocabularies, or reject the unsupported mode before reservations. Preserve binary-project behavior.  
**TEST:** Use a connector-created custom-action domain and a binary domain. Verify predictable rejection or a valid action, atomicity and quota accounting.

### FINDING-DLJ-62: The legacy score route clamps non-finite factor inputs to ordinary endpoint values. The stored decision can silently represent a different input.

**SEVERITY:** P2  
**FILE:** [jm_service.py:461](../../jm_service.py#L461)  
**EVIDENCE:** `clamped[k] = max(0.0, min(1.0, float(v)))` · `factors: dict[str, float] = Field(` (jm_service.py:208)  
**FIX:** Require finite numeric inputs before clamping and use a generic 422 for invalid numeric values. Preserve existing handling for finite out-of-range values.  
**TEST:** Unit-test non-finite floats, both finite boundaries, missing factors and an ordinary score. Assert rejected values produce no decision.

### FINDING-DLJ-63: Kappa returns 1.0 when both raters use only one category. Chance-corrected agreement is undefined because its denominator is zero.

**SEVERITY:** P2  
**FILE:** [dashboard_router.py:149](../../dashboard_router.py#L149)  
**EVIDENCE:** `return 1.0 if observed == 1 else None` · `if expected == 1:` (dashboard_router.py:148)  
**FIX:** Return null for undefined kappa and expose raw agreement and overlap separately so a unanimous single-category sample stays interpretable.  
**TEST:** Use single-label, single-category unanimous, no-overlap and mixed-category fixtures. Verify undefined kappa is distinguishable from genuine kappa of one.

### FINDING-DLJ-64: The DLJ response middleware logs every status, including readiness probes, to uvicorn.error. In combined mode the PostgreSQL handler subscribes to that logger, creating log writes and retention work from otherwise idle probes.

**SEVERITY:** P3  
**FILE:** [rate_limit.py:79](../../rate_limit.py#L79)  
**EVIDENCE:** `access_logger.info("http_response route=%s status=%d", route or "<unmatched>", message["status"])` · `access_logger = logging.getLogger("uvicorn.error")` (rate_limit.py:25) · `logging.getLogger("uvicorn.error").addHandler(pg_handler)` (combined_app.py:33)  
**FIX:** Use a dedicated DLJ access logger and apply a single health-probe policy in both middleware layers. Keep actual server failures on the error logger.  
**TEST:** Capture combined-mode log records for a health probe, one application request and a server failure. Verify the intended number of database-bound records.

### FINDING-DLJ-65: Billing infers tier from the first item's display name, while checkout selects a configured price ID. Renaming a product or moving a non-plan item first can reject a valid update or select the wrong tier.

**SEVERITY:** P2  
**FILE:** [billing.py:228](../../billing.py#L228)  
**EVIDENCE:** `first = items[0] if isinstance(items, list) and items else None` · `price_id = prices.get(tier)` (billing.py:154) · `name = product.get("name") if isinstance(product, dict) else None` (billing.py:230)  
**FIX:** Match recognized price IDs across line items, reject ambiguous plans and preserve the status-only update path. Keep an explicitly scoped fallback for historical payloads.  
**TEST:** Use local provider fixtures for a renamed product, reordered add-on, conflicting plan IDs and a status-only update. Check the bound entitlement and audit result.

### FINDING-DLJ-66: Rotating the webhook encryption key makes existing endpoint secrets undecryptable. The generic delivery error then ends an attempt as a permanent failure.

**SEVERITY:** P2  
**FILE:** [webhook_security.py:39](../../webhook_security.py#L39)  
**EVIDENCE:** `return _fernet().decrypt(ciphertext).decode()` · `encoded = os.getenv("WEBHOOK_ENCRYPTION_KEY", "")` (webhook_security.py:23) · `return DeliveryResult(None, "delivery_error")` (scheduler.py:182)  
**FIX:** Store an encryption-key version separately from the endpoint signing version. Decrypt using a rotation key ring and rewrap existing secrets. Treat server key unavailability as a recoverable operational error.  
**TEST:** Rotate the wrapping key on populated endpoints. Verify pending deliveries still sign correctly and a temporarily missing server key causes no permanent customer delivery loss.

### FINDING-DLJ-67: A malformed or unreadable legacy connector configuration can break setup and prediction before the one-time import fence is committed. The connector health endpoint still returns UP.

**SEVERITY:** P2  
**FILE:** [label_studio.py:128](../../label_studio.py#L128)  
**EVIDENCE:** `return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}` · `saved = _saved_configs()` (label_studio.py:150) · `return {"status": "UP", "model_version": "jm-v1"}` (label_studio.py:803)  
**FIX:** Parse and validate configuration at readiness or explicit migration. Preserve the file for reconciliation, return a sanitized unavailable state and expose which dependency needs repair.  
**TEST:** Provide missing, malformed and unreadable fixtures. Verify deliberate default behavior for an absent file and controlled failure/recovery for invalid existing configuration.

### FINDING-DLJ-68: Journal writes scan all cases to find the earliest erasure receipt for one tenant while the calling transaction holds the tenant lock.

**SEVERITY:** P3  
**FILE:** [db/tenant_erasure.py:142](../../db/tenant_erasure.py#L142)  
**EVIDENCE:** `earliest, = db.execute("SELECT min(received_at) FROM tenant_erasures WHERE tenant_id = ?",` · `_CREATE_JOURNAL_TABLE = """CREATE TABLE IF NOT EXISTS tenant_erasures (` (db/tenant_erasure.py:82)  
**FIX:** Create an index on tenant_id and received_at in both fresh and existing journals, and page tenant enumeration on replay.  
**TEST:** Populate many unrelated cases, inspect the earliest-deadline query plan and verify repeated requests retain the original deadline.

### FINDING-DLJ-69: A root compatibility test still requires raw text from a default task. Current retention tests explicitly require project consent plus a request opt-in, and the task handler stores no text.

**SEVERITY:** P2  
**FILE:** [test_tasks.py:114](../../test_tasks.py#L114)  
**EVIDENCE:** `assert row["text"] == "Aspirin appears in the list."` · `category=None, factors_json={}, text=None,` (labeling_router.py:1000) · `async def test_consent_without_request_flag_stays_stripped(wire: Wire) -> None:` (tests/test_content_consent.py:84)  
**FIX:** Align the legacy contract test with the current privacy contract. Keep a separate two-gate positive test and document the test collection boundaries for the release count.  
**TEST:** Run the root task suite and tests/test_content_consent.py together on the supported disposable backend. Both should agree on default stripping and opt-in retention.

### FINDING-DLJ-70: The SLA gate uses all() over the project's engine snapshots. With enough historical labels and no engine rows, the empty set passes and automation can be advertised as available.

**SEVERITY:** P2  
**FILE:** [labeling_router.py:1589](../../labeling_router.py#L1589)  
**EVIDENCE:** `gates_pass = all(JudgmentMemoryEngine.from_state(state).conservation.check_gate(config.n_categories)[0]` · `.outerjoin(Engine, (Engine.domain_id == domain.domain_id) & (Engine.tenant_id == tenant)))).all()` (labeling_router.py:1576) · `auto_approve_active=bool(automation_available and status != "paused"),` (labeling_router.py:1605)  
**FIX:** Require a matching healthy engine snapshot for the relevant scoring scope. Return unavailable or paused for absent evidence state and expose a repair signal.  
**TEST:** Seed a disposable restored project with qualifying evidence, an eligible payer and no engines. Verify the SLA cannot advertise automation until a valid snapshot is restored.

### FINDING-DLJ-71: Enterprise is a recognized entitlement tier but is absent from the rate table, so enterprise keys inherit the 60 RPM trial fallback.

**SEVERITY:** P2  
**FILE:** [rate_limit.py:21](../../rate_limit.py#L21)  
**EVIDENCE:** `TIER_RPM = {"trial": 60, "starter": 60, "professional": 300,` · `limit = parse(f"{TIER_RPM.get(tier or 'trial', 60)}/minute")` (rate_limit.py:65) · `"enterprise": None,` (trial_guard.py:21)  
**FIX:** Define the enterprise budget explicitly or load the contracted rate. Share the same resolver between media and other routes and document the unknown-tier fallback.  
**TEST:** Use a synthetic enterprise key on a media route and a normal route and assert both gates enforce the configured contract rate.

### FINDING-DLJ-72: Streaming a large upload retains one receipt descriptor per chunk until the entire iterable finishes.

**SEVERITY:** P3  
**FILE:** [backend/static/dlj_client.py:142](../../backend/static/dlj_client.py#L142)  
**EVIDENCE:** `chunks.append({"request_key": request_key, "committed": count})` · `chunks: list[dict[str, Any]] = []` (backend/static/dlj_client.py:130)  
**FIX:** Offer an incremental progress/receipt callback or iterator and an optional bounded summary while preserving the existing return contract.  
**TEST:** Upload many small chunks through a mocked server. Check bounded memory in streaming mode and compatibility of the original result.

### FINDING-DLJ-73: Combined DLJ access logging performs another route-tree search for each completed request, in addition to the router's own match and response log.

**SEVERITY:** P3  
**FILE:** [combined_app.py:100](../../combined_app.py#L100)  
**EVIDENCE:** `elif route.matches(request.scope)[0] == Match.FULL:` · `return find(dlj_app.router.routes) or "unmatched"` (combined_app.py:104)  
**FIX:** Capture the safe matched route template during normal routing and pass it to the access logger. Keep unmatched paths redacted.  
**TEST:** Compare middleware CPU and route-matcher call counts on early, late and unmatched routes. Verify no raw request path is logged.

## File coverage

The inventory below accounts for every file in the requested directories and each individually named module. A fixture or package marker can support a finding without having a defect of its own. Test entries show a representative case or the file's support role.

| File | Lines | Review evidence |
|---|---:|---|
| `analytics_router.py` | 306 | Findings 22, 23, 24, 29, 30 |
| `auth.py` | 507 | Findings 06, 09, 40 |
| `backend/static/dlj_client.py` | 229 | Findings 49, 60, 72 |
| `db/__init__.py` | 1 | Package initialization |
| `db/connection.py` | 125 | Findings 53 |
| `db/content_retention.py` | 193 | Persistence, validation or response contract checked against callers |
| `db/entitlement.py` | 130 | Persistence, validation or response contract checked against callers |
| `db/migrate.py` | 529 | Findings 04, 05 |
| `db/models.py` | 510 | Persistence, validation or response contract checked against callers |
| `db/repository.py` | 471 | Findings 10 |
| `db/tenant_erasure.py` | 238 | Findings 01, 68 |
| `db/tenant_lock.py` | 16 | Persistence, validation or response contract checked against callers |
| `db/withdrawal.py` | 121 | Findings 02, 03 |
| `jm_service.py` | 776 | Findings 50, 51, 52, 62 |
| `label_health/__init__.py` | 1 | Package initialization |
| `label_health/analyze.py` | 78 | Findings 47 |
| `label_health/api.py` | 198 | Findings 44, 45, 46 |
| `label_health/ingest.py` | 111 | Persistence, validation or response contract checked against callers |
| `label_health/render.py` | 108 | Persistence, validation or response contract checked against callers |
| `rate_limit.py` | 94 | Findings 37, 38, 39, 64, 71 |
| `safety/__init__.py` | 1 | Package initialization |
| `safety/preprocessor.py` | 334 | Findings 15, 48, 56 |
| `tests/__init__.py` | 1 | Package initialization |
| `tests/e2e/key_recovery.spec.ts` | 82 | Includes `clicking the masked key copies the current credential and leaves it masked` |
| `tests/e2e/modality_image.spec.ts` | 204 | Includes `test_image_project_creation` |
| `tests/e2e/release_fixture.ts` | 71 | Fixture construction and test isolation |
| `tests/e2e/release_flows.spec.ts` | 85 | Includes `test_full_text_lifecycle` |
| `tests/e2e/release_spot.spec.ts` | 83 | Includes `test_homepage_loads` |
| `tests/e2e/test_analytics.spec.ts` | 106 | Includes `distribution chart renders on dashboard` |
| `tests/e2e/test_notes_guidelines.spec.ts` | 106 | Includes `note field is available during verification` |
| `tests/e2e/test_sprint0_extended.spec.ts` | 368 | Includes `quoted CSV and a lost batch response preserve exactly one upload` |
| `tests/harness/README.md` | 43 | Harness configuration, setup or contract support |
| `tests/harness/__init__.py` | 1 | Package initialization |
| `tests/harness/browser/__init__.py` | 1 | Package initialization |
| `tests/harness/browser/test_browser_contracts.py` | 221 | Includes `test_screen` |
| `tests/harness/browser/test_key_recovery_flow.py` | 44 | Includes `test_returning_owner_recovers_from_signup_in_browser` |
| `tests/harness/browser/test_prompt_c_joint.py` | 38 | Includes `test_s27_queue_ui_and_bulk_write_share_explicit_truth` |
| `tests/harness/conftest.py` | 106 | Harness configuration, setup or contract support |
| `tests/harness/contracts/__init__.py` | 1 | Package initialization |
| `tests/harness/contracts/test_auth.py` | 55 | Includes `test_signup` |
| `tests/harness/contracts/test_billing.py` | 74 | Includes `test_checkout` |
| `tests/harness/contracts/test_connector.py` | 76 | Includes `test_configure` |
| `tests/harness/contracts/test_dashboard.py` | 51 | Includes `test_dashboard` |
| `tests/harness/contracts/test_export.py` | 138 | Includes `test_jsonl_csv_filters_slots_and_empty_export` |
| `tests/harness/contracts/test_health.py` | 35 | Includes `test_service_health` |
| `tests/harness/contracts/test_labels.py` | 84 | Includes `test_ingest` |
| `tests/harness/contracts/test_legacy.py` | 83 | Includes `test_registration` |
| `tests/harness/contracts/test_predictions.py` | 163 | Includes `test_prediction_import_replay_scoring_and_boundary` |
| `tests/harness/contracts/test_revisions.py` | 51 | Includes `test_detail` |
| `tests/harness/contracts/test_webhooks.py` | 1 | Harness configuration, setup or contract support |
| `tests/harness/fixtures/__init__.py` | 1 | Package initialization |
| `tests/harness/fixtures/factory.py` | 143 | Fixture construction and test isolation |
| `tests/harness/fixtures/failures.py` | 2 | Fixture construction and test isolation |
| `tests/harness/fixtures/pg_schema.py` | 62 | Fixture construction and test isolation |
| `tests/harness/requirements.txt` | 3 | Harness configuration, setup or contract support |
| `tests/harness/scenarios/__init__.py` | 1 | Package initialization |
| `tests/harness/scenarios/test_s01_s06.py` | 572 | Includes `test_s1_new_signup_and_mismatched_mailbox` |
| `tests/harness/scenarios/test_s07_s14.py` | 794 | Includes `test_s7_checkout_with_two_keys_and_existing_customer` |
| `tests/harness/scenarios/test_s20_s27.py` | 393 | Includes `test_s20_http_and_connector_verification_on_an_older_reviewer_engine` |
| `tests/harness/scenarios/test_s28_s32.py` | 294 | Includes `test_s28_late_signup_after_same_tab_or_cross_tab_rotation` |
| `tests/harness/test_key_recovery.py` | 145 | Includes `test_verified_mailbox_recovers_same_paid_project` |
| `tests/harness/test_known_failures.py` | 88 | Includes `test_known_failure_diagnostic_fields` |
| `tests/harness/test_observers.py` | 63 | Includes `test_overlapping_observers` |
| `tests/harness/test_prompt_a_boundaries.py` | 45 | Includes `test_malformed_connector_action_has_no_write` |
| `tests/harness/test_prompt_a_lifecycle.py` | 34 | Includes `test_trial_expiry_is_logged_once_and_blocks_scoring` |
| `tests/harness/test_prompt_a_projects.py` | 283 | Includes `test_project_create_list_archive_and_version` |
| `tests/harness/test_prompt_c_import.py` | 149 | Includes `test_c_schema_upgrade_retains_project_rows` |
| `tests/harness/test_prompt_d_schema.py` | 67 | Includes `test_d_schema_upgrade_is_repeatable` |
| `tests/harness/test_prompt_e_webhooks.py` | 546 | Includes `test_verified_label_delivery_and_archive_boundary` |
| `tests/harness/test_r2_fixes.py` | 714 | Includes `test_member_role_is_rechecked_after_tenant_lock` |
| `tests/harness/test_r2_unified.py` | 124 | Includes `test_live_equal_time_cancellation_wins` |
| `tests/release_server.py` | 71 | Harness configuration, setup or contract support |
| `tests/sprint0_browser_server.py` | 72 | Harness configuration, setup or contract support |
| `tests/test_analytics.py` | 232 | Includes `test_distribution_returns_categories` |
| `tests/test_annotator_aliases.py` | 107 | Includes `test_restart_without_configured_key` |
| `tests/test_baseline_regressions.py` | 94 | Includes `test_demo_key_update_only_changes_selected_eligible_key` |
| `tests/test_combined_app.py` | 162 | Includes `test_jm_routes_are_prefixed_and_dlj_stays_mounted` |
| `tests/test_content_consent.py` | 223 | Includes `test_owner_can_set_and_read_consent` |
| `tests/test_content_ttl.py` | 154 | Includes `test_deadlines_survive_expansion_and_revision` |
| `tests/test_dlj_rate_limit.py` | 76 | Includes `test_dlj_rate_limit_applied` |
| `tests/test_enterprise_egress.py` | 113 | Includes `test_disconnected_integrations_never_open_transport` |
| `tests/test_exp_dlj.py` | 77 | Includes `test_import` |
| `tests/test_exp_dlj_sweep.py` | 56 | Includes `test_varying_factors` |
| `tests/test_export_withdrawal.py` | 103 | Includes `test_withdrawal_before_first_export_byte` |
| `tests/test_full_cycle_load.py` | 359 | Findings 54 |
| `tests/test_g4_verification.py` | 260 | Includes `test_permit_after_downstream_exit` |
| `tests/test_img_gate.py` | 283 | Includes `test_image_lifecycle_create_to_export` |
| `tests/test_latency_diagnostic.py` | 242 | Includes `test_latency_diagnostic` |
| `tests/test_modality_ingest.py` | 381 | Includes `test_oversized_body_rejected` |
| `tests/test_modality_schema.py` | 174 | Includes `test_fresh_migration` |
| `tests/test_notes_guidelines.py` | 163 | Includes `test_verify_with_note` |
| `tests/test_prediction_withdrawal.py` | 122 | Includes `test_historical_prediction_reads_and_project_scoped_withdrawal` |
| `tests/test_prelaunch.py` | 168 | Includes `test_invalid_auth_dto_omits_private_input` |
| `tests/test_preprocessor.py` | 323 | Includes `test_content_fields_are_removed` |
| `tests/test_prompt_f.py` | 345 | Includes `test_guide_route_returns_html` |
| `tests/test_release_gate.py` | 305 | Includes `test_signup_to_score_text` |
| `tests/test_sprint0.py` | 128 | Includes `test_next_batch_returns_items` |
| `tests/test_sprint0_extended.py` | 212 | Includes `test_next_batch_after_all_verified` |
| `tests/test_tenant_erasure.py` | 255 | Includes `test_authorized_request_and_pre_request_restore` |
| `tests/test_withdrawal_recovery.py` | 132 | Includes `test_missing_withdrawal_journal_creates_schema` |
