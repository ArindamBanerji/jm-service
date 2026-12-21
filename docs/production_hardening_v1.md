# JM hosted API production hardening

## Steps taken and issues fixed

1. **Traced a score request through both application entry points.** The erasure fence could consume the request body before FastAPI validated it. Shared body caching preserves the payload. A regression test submitted 100 sequential scores and checked for 100 distinct receipts.
2. **Traced timestamps and identifiers from input through replay.** UTC normalization and a five-second allowance at receipt issuance address cross-host clock skew. Older observations with numeric offsets still replay after restart. Shared ID validators distinguish UUIDs from free text, and PII errors identify the rejected field. TB-1 now generates UUID idempotency headers and counter-based evidence IDs, references and space names.
3. **Exercised admission with ordinary and exempt credentials.** Both entry points now resolve the credential before applying the exemption. Tests confirmed that an ordinary key hits the minute and monthly limits, while an allowlisted key can score at capacity. A replay consumes one decision in total. Limit responses identify the cause and give a retry time.
4. **Made failures diagnosable under load.** Validation and middleware errors identify the failing stage. Authenticated exempt callers receive field-level validation details. Bounded, sanitized logging reduces stderr volume, and PostgreSQL lock contention returns a retryable 503.
5. **Exercised startup and deep health against the database.** Both paths create a space, score a decision and delete the space. The probe checks the result and rolls back its diagnostic writes. A failed startup probe exits before the server accepts traffic.
6. **Repaired the test fixtures and reran the suite.** Bounded retries and separate teardown timeouts keep cleanup within the test budget. The hosted suite runs from the repository root, and TB-1 verifies immediately after scoring. The full run recorded **1,084 passes, one delegated skip and zero failures or errors**. All **80 TB-1 tests** passed over HTTP against local PostgreSQL with GAE 0.8.0.

Railway health returned HTTP 200. The live TB-1 run exercised scoring, verification and learning before production throttling stopped it. See the Railway benchmark below for the result. The auth release is now live. The section below records the production commit, benchmark and cleanup.

### Authentication and TB-1 follow-up

Both entry points call `jm_hosted.auth.authenticate`. Credential normalization, registration admission, exemption matching and error handling are shared. The whole configured prefix must match. For scorer and verifier keys the existing policy query reads the current agent and active status. A per-application, 1,024-entry LRU caches the bound space for 60 seconds. Binding and retirement remain effective across workers. IP denials emit a bounded warning containing the tenant ID, peer IP and allowed CIDRs.

For a dedicated test tenant, run `python -m pytest hosted/tests/test_rl_deep.py --fast` with `JM_TEST_BASE_URL` and `JM_TEST_API_KEY` configured. Fast mode groups compatible tests into one session space, retains isolated gate and revision scenarios, and overlaps up to eight independent operations. Each verification still waits for its own score receipt. The last space is cleaned at the start of the next run. Add `--local` to select localhost port 8000 and disable retry delays. Default mode keeps individual test spaces and teardown.

The shared fixture serves 42 cases. The other 38 start from a known state, including tests that count decisions, measure revision changes or delete a space. During a combined-app run, the connection closed while E10 waited for a score response. The client now retires idle pooled connections after four seconds and can resend that score once with identical bytes and its original UUID. A mocked lost-response test checks the returned receipt, and three cases check the retry bound and which writes can be replayed.

The repository scan found 107 UTC-aware hosted clock reads and three naive reads in screenshot scripts. The scripts now use UTC. DLJ CORS origins, the frontend development proxy, and container health hosts and ports are configurable. Local-only examples and recovery database guards retain loopback addresses. The four sections of `storage/flows.py` are mapped in its header. The final duplicate-name scan found only `__call__` on unrelated ASGI and database session classes.

### Follow-up verification

| HTTP run | Result | Elapsed |
|---|---:|---:|
| Standalone application, default fixtures | 80 passed | 444.49 s |
| Standalone application, `--fast --local` | 80 passed | 215.97 s |
| Combined application at `/jm`, `--fast` | 80 passed | 212.88 s |

All three runs used a local HTTP listener, a disposable PostgreSQL schema and GAE 0.8.0. The combined benchmark injected the provisioned store and timed requests with application lifespan disabled. Railway's reported 4,430-second baseline was measured in a different environment. The live run below used the dedicated test tenant and the existing deployment.

TB-1 collection returned 80. The 15 combined-app routing tests passed. The 12 quota and retry tests passed, including ordinary and exempt keys at capacity and bounded replay after a connection reset. A separate database-backed test counted binding queries and checked immediate denial after credential retirement. Mypy passed for the eight checked files, including both entry points, auth and the test client. Git whitespace checks passed. All 31 root service integration tests passed with per-test SQLite databases and a temporary `DLJ_JOURNAL_CHECKPOINT_DIR`. The first root run stopped at startup because its withdrawal journal had not been provisioned.

### Railway benchmark on 2026-12-21 UTC

Ran TB-1 against `https://dlj.dakshineshwari.net/jm` with `--fast --timeout=120`. Loaded the dedicated tenant key from the PowerShell profile. The health check and authenticated space listing both returned 200. The listing was empty before the run. Python used the Windows trust store via `truststore.inject_into_ssl()` because the default HTTPX CA bundle rejected the certificate chain.

**80 collected, 8 passed, 1 timed out, 71 did not run.** The pytest log spanned approximately 339 seconds. A14, which verifies 30 decisions in each of two categories, hit the 120-second per-test limit. The timeout terminated pytest on Windows. All eight worker stacks were in the client's HTTP 429 retry wait, including workers scoring decisions and workers verifying them. A separate authenticated usage request during the run returned 429 with `Retry-After: 60` and no machine-readable error code. The five-minute target was missed. The elapsed time is for the interrupted run.

The supplied key authenticated successfully. Its expected exemption did not protect this run from throttling. A subsequent read-only Railway inspection confirmed that the production service was running commit `2f3e560`. Its auth middleware uses the older ten-character comparison. Neither of the two configured entries matched the dedicated test key under the deployed rule or the full-prefix rule in the checkout. The production HTTP logs for the benchmark window contained 24 throttled score requests, nine throttled verification requests and one throttled usage request. The test space was deleted (204) and an authenticated listing confirmed zero remaining spaces. No production configuration was changed.

The TB-1 client now uses the Windows trust store for its pooled, second-session and cleanup clients. The suite can run with the ordinary pytest command on this workstation. Fast mode also overlaps independent scores in B12, D11 and D14, and independent score/override pairs in F10. Feedback updates retain their ordering. The revised local `--fast --local` run passed 80/80 in 191.15 seconds. Default mode passed 80/80 in 245.01 seconds. An authenticated production usage check showed 2,711 scores against the free plan's 10,000 monthly allowance. This read-only inspection preceded the authorized rollout below. A strengthened two-entry-point regression checks raw and Bearer credentials, the shared 401 and 429 error stages and the full configured key. The focused auth, CIDR, quota and client tests passed 27/27. Combined routing tests passed 15/15.

### Production auth rollout and TB-1 benchmark

On 2026-12-21 UTC, commit `f1add08dd60f236df3fb044f84aaeeacc6ee070a` was pushed to `main` from a clean checkout of the previous production commit. Railway marked production deployment `bba16ee5-e76d-4082-8eb9-eded71bce7d5` successful and reported it as the sole active deployment. The release contains the shared admission and quota changes and their tests. Other changes in the development checkout were excluded.

The exemption update preserved the previous setting verbatim and appended the normalized TB-1 key as the third entry. Both the three-entry count and the dedicated-key match were verified after deployment. The edge returned 502 briefly during startup. Before timing the suite, JM health and authenticated usage returned 200, and the unauthenticated space endpoint returned 401 with `stage=auth`.

| Production run against the same release | Result | Pytest elapsed | Full command |
|---|---|---:|---:|
| Initial attempt, workstation entered standby during A11 | 79 passed, 1 failed with an HTTP disconnect | 774.31 s | 795.33 s |
| Uninterrupted `--fast --timeout=120` benchmark | **80 passed, 0 failed, 0 errors** | **311.21 s** | **330.13 s** |

Windows recorded approximately 7 minutes 46 seconds of standby during the initial attempt. The repeat used a temporary keep-awake request, released at process exit. The test code, deployed commit and assertions were identical. For the uninterrupted benchmark, Railway recorded **zero JM HTTP 429s** between 01:15:00 and 01:20:29 UTC. Pytest exceeded the five-minute target by **11.21 seconds**. The slowest tests were B10 at 24.30 seconds, C06 at 23.88 seconds and F07 at 20.34 seconds. Cleanup returned 204 and an authenticated listing confirmed zero remaining test spaces.

Predeployment checks on the isolated release passed all 80 TB-1 tests against local PostgreSQL in 153.89 seconds. Another 56 auth, routing, configuration and version checks passed, along with mypy and the staged whitespace check.

## 1. Audit findings

Source paths below are relative to `hosted/jm_hosted/` unless they start with `hosted/` or name a repository-root file. The initial inventory contained 145 files. Production uses PostgreSQL. SQLite and the development fixture have different concurrency and persistence properties.

| Area | Priority | Finding and source |
| --- | --- | --- |
| A · error handling | P1 | Both application entry points registered independent validation handlers. Generic 422 responses obscured the failed field, while logging a complete validation record could include its input. Both handlers now share `middleware/errors.py:42`. The handler derives diagnostic field names from declared route parameters and Pydantic models, which keeps arbitrary request keys out of diagnostics. Configuration, auth, validation, fence, quota and transient database failures identify their stage. |
| B · timing | P1 | A client observation immediately following a receipt could sort before issuance across machines. Memory, durable storage and oracle admission now use `timing.py:48`. `timing.py:13` converts offset-aware instants to UTC. Verify requests and sandbox evidence records retain their original offset spelling solely for old receipt replay digests. Signed evidence uses the attested UTC instant. Ledger cursors use the same UTC timestamp contract. |
| C · admission and metering | P1 | Independent route counters did not consistently use authenticated exemption. `middleware/auth.py:53` resolves the principal and sets request state. `billing/metering.py:77` enforces the monthly cap in the receipt transaction. See the limit table below. |
| D · body reads | P0 | Middleware and endpoint requests can be distinct Starlette objects backed by one ASGI stream. `middleware/body.py:8` uses Starlette body replay for middleware and byte-limited streaming for terminal billing and log drain handlers. `middleware/fence.py:13` checks the entity before routing. |
| E · PII | P1 | Random UUID digit runs were screened as human identifiers. A complete UUIDv4 token or suffix has a distinct machine format. `common/pii_validator.py:11` still screens its descriptive prefix. `contracts.py:13` screens reference IDs and tags, space names and axis labels. Machine-ID validation also applies to evidence IDs and oracle policies. |
| F · test infrastructure | P2 | Live TB-1 used tenant-wide cleanup, per-operation retries and fixture teardown on the ordinary client. The fixture uses UUID idempotency tokens and counted references, evidence IDs and space names. Teardown now uses a separate client with a ten-second HTTP timeout. The B10 loopback run demonstrated that a fixed delay per verification could consume 90 seconds of its 120-second test budget. TB-1 now verifies immediately against the skew-tolerant server. See `hosted/tests/conftest.py` and `hosted/tests/test_rl_deep.py`. |
| G · deployment | P0 | The old liveness check could succeed while JM was unable to score. `routers/health.py:48` checks the configured DB revision and then creates a space, scores and deletes it. `selftest.py:32` rolls back the diagnostic tenant and usage. `docker-entrypoint.sh:37` gates serving on migration, journal replay and scoring. `Dockerfile:44` selects the health route for the deployed service. |
| H · logging | P1 | Per-request debug prints and unrestricted exception rendering could disclose request metadata and saturate stderr. `score_trace.py:41` bounds debug markers to 20 per process per second with JM_DEBUG enabled. Validation emits field and Pydantic error type. Score diagnostics omit keys, tenant, receipt, category and path. Ordinary request-completion telemetry has a separate budget of 100 records per process per second. External log drains are separate. |
| I · external state | P1 | Server wall time affects rate windows, monthly rollover, recovery expiry, leases, webhook intake, retention and gate ordering. Worker processes can disagree around a boundary. The timing inventory below distinguishes these remaining dependencies from input parsing. SQLite replay assumes local filesystem locking. |
| J · input format | P1 | Input format checks had drifted between the router and model. The contract table and schema index below identify the model, wire type and exceptions. Operator and provider credentials have separate trust domains. |
| K · middleware | P1 | Failure origin and body ownership were implicit in the request chain. The two JM entry points share auth, fence, validation and 429 handling. See execution order below. |
| L · concurrency | P1 | Database locking had a pool checkout timeout but no application bound on PostgreSQL lock acquisition. API-owned PostgreSQL pools now set a five-second lock timeout. Contention and serialization failures return a retryable database-stage 503. Journal-specific connections and worker pools have their own settings. |

### Exception fallbacks

- Validation fallthroughs in `contracts.py:idempotency_uuid`, `events/__init__.py:_timestamp` and `scoring/evidence.py:require_quality_producer` translate low-level parsing errors into a stable rejection after the exception block.
- `middleware/fence.py:_body_entity` leaves malformed input to endpoint validation. The cached bytes remain available. `routers/dashboard.py:_factor_items` omits optional factors that cannot be reconstructed for display.
- `logging_handler.py:emit`, `_drain` and `close` isolate diagnostic failures, wake-up timeouts and shutdown on a closed event loop. Database write failures and capacity drops have a counter. Formatting or notification failures in emit can still lose a diagnostic without incrementing that counter.
- `hosted/tests/conftest.py:_delete_all_spaces` and `fresh_space` ignore HTTP cleanup failures. The next module run can recover the disposable space.

### Limits and retry behavior

`JM_RATE_LIMIT_EXEMPT_KEYS` matches each configured nonempty prefix in full, case-sensitively. The request must authenticate before exemptions take effect. A stable allowlisted credential can keep running TB-1 across quota windows. A newly issued key with a different prefix needs its own allowlist entry.

| Enforcement | Scope, storage and exempt behavior |
| --- | --- |
| Protected HTTP requests | `middleware/auth.py:53` and `storage/postgres.py:313`. Tenant-wide minute allowance of 60, 600 or 3,000 by plan, shared by the tenant’s ordinary keys. Includes space creation and deletion. Valid allowlisted key skips the minute counter. Other keys keep their original allowance. |
| Free decision cap | `billing/metering.py:77`. 10,000 per tenant per UTC calendar month. Receipt replay consumes no second unit. Allowlisted keys may score at the cap and continue recording usage. Retry at next month's UTC boundary. |
| Public registration | `storage/postgres.py:239` permits five attempts in a rolling hour per hashed IP. The development fallback uses an in-process monotonic window. `/v1/auth/register` has its own ten-per-minute limit. An authenticated allowlisted credential bypasses registration admission. Anonymous callers receive a retry time. |
| Recovery | `/v1/auth/recover` and confirm allow five attempts per minute per hashed IP. Anonymous and ordinary callers retain IP-based admission protection. A validated allowlisted principal uses the same exemption as other public admission routes. |
| Inbound events | `events/inbox.py:56` and `routers/events.py:51`. 60/600/3,000 per minute by plan. Durable path counts persisted admissions. Development path uses a deque. Both honor the authenticated flag. |
| Counterfactual and entity writes | `routers/counterfactual.py:44` limits counterfactual requests to ten per tenant per rolling minute. Application replicas share a persisted window with a transaction lock. `routers/entities.py:174` limits fixture mutations per tenant per minute. Both honor the authenticated flag. |
| Separate admission paths | Health, dashboard assets, operator provisioning and billing/log webhooks use dedicated route contracts. Provider API 429s originate upstream and are handled by their respective connectors. |
| Resource limits | Active-space count returns 409 on capacity, independently of 429 admission. Tier entitlements, account status, grant scope, network allowlist and erasure continue to apply to every key. |
| Client retry | A 429 contains an error code, stage, exempt flag and seconds in both JSON and Retry-After. Minute windows use a conservative 60 seconds. TB-1 reuses the original bytes and idempotency token, with three retries and a total sleep budget of 60 seconds. Monthly and long registration denials return immediately. Other status codes pass through. |

### Request execution order

1. In the combined app, `CombinedApp.build_middleware_stack` wraps JM paths in CORS. Preflight may finish here. DLJ handles its own routes.
2. `jm_request_logging` wraps completion in a bounded history. DLJ access logging passes JM through. `jm_request_handling` checks service configuration and the signup fallback.
3. Durable authentication normalizes one credential, resolves the active principal, reads plan and grants, checks network restrictions and admits the request to its minute window. A rejection stops routing. Admission counters can advance before a later rejection.
4. The erasure fence inspects the target space and entity. For score/verify it reads the cached bytes. A retired target returns 410, an invalid space segment returns 422. The endpoint receives the original bytes.
5. FastAPI validates route identifiers, headers and body. Route dependencies and role checks precede scoring. The score transaction rechecks receipt replay, checks quota and publishes the receipt. The wrapper turns a 201 replay into 200.
6. Standalone hosted middleware runs request logging, replay status, telemetry, then database auth and fence. There is no combined-app CORS wrapper in this entry point. The development fixture uses synthetic credentials and its own store.

| Stage reporting failure | Status and diagnostic | Work already performed |
| --- | --- | --- |
| CORS preflight | 400, `preflight_denied` | No authentication, body read or route call. |
| Configuration | 503, missing configuration or unavailable status | No score or usage write. |
| Auth and admission | 401 for an invalid key, 403 for IP or grant scope, 429 for a depleted admission window | Public attempt counters may advance. Credential rejection stops before the fence and scorer. |
| Erasure fence | 410 for erasure or 422 with `invalid_space_id` | Authenticated admission has run. No score has been written. |
| Request validation | 422, `invalid_request_fields` or `sensitive_data` | No endpoint write. The exempt diagnostic and debug trace identify declared fields. |
| Quota and storage | 429, `decision_limit_reached`, or 503, `database_busy` | A failed transactional write rolls back. The earlier rate admission remains counted. |

### Input contract

| Field | Location | Format | Validated where | PII filtered |
| --- | --- | --- | --- | --- |
| observed_at | verify body | Offset-aware ISO 8601 with Z or numeric offset. Pydantic also accepts numeric epoch inputs. Normalize to UTC. Naive timestamps fail. | VerifyIn and timing.normalize_timestamp | No |
| Idempotency-Key | score, compatibility score, conservation policy | UUID. TB-1 generates v4. Existing UUID versions remain valid. | contracts.idempotency_uuid | No |
| Idempotency-Key | event ingestion | Optional opaque replay key with a 24-hour window. | routers/events and events/inbox | No |
| reference_id, reference_tags | score.reference | Nonempty ASCII letters, digits, underscore or hyphen, at most 64 characters. Up to five tags. | Reference and contracts.ReferenceId | Yes |
| evidence_id, oracle_policy | verify, space creation | 1–128 characters, restricted machine-ID alphabet | contracts.MachineId | Yes |
| name, categories, actions, factors | space creation | 1–128 characters per label. Categories 1–32, actions 2–32, factors 1–64. Scorer checks axes and prior shape. | SpaceCreate, contracts.SpaceName, scorer_wrapper | Yes |
| receipt_id, space_id, entity_id, agent_id | paths and bodies | UUID. Server generates receipt and space IDs. Scope is checked separately. | route types and input models | No |
| tenant_id | tenant routes, stored records | UUID on typed routes. Development tenant aliases exist only in fixture state. | route types and auth principal | No |
| category, factors | score body | Named category and factor keys must belong to the configured axes. Strict finite numbers in [0, 1], including both endpoints. | ScoreIn, Unit and scorer_wrapper.vector | Only at axis creation |
| owner/scorer/verifier credential | header | Exactly one Authorization or X-API-Key value. Raw key or Bearer token. Authentication produces a principal. | middleware/auth | Secret credential |
| email | registration and recovery | Trim, lowercase, length and email syntax checks | routers/auth.EmailIn | Intentional email input |
| signed_evidence | verify body | Key identifier, outcome, optional successful action and 128 hexadecimal signature characters | SignedEvidence and scoring/evidence | No |
| timeline from/to | query | Ordered offset-aware timestamps | routers/temporal and UTC timestamp contract | No |

The shared PII library recognizes email, telephone, SSN, payment-card numbers with Luhn check, IBAN with check digits, national insurance numbers, and contextual passport and date-of-birth patterns. An ordinary client gets the rejected field for a PII denial. Only a validated exempt caller can see a four-character preview, and debug logs never include that preview. Provider IDs, billing tokens, account emails and free-form event payloads have their own contracts.

### Shared state, rollback and restart

| State | Concurrency and restart behavior |
| --- | --- |
| Receipt, idempotency record, meter, audit | `storage/flows.py:371` prepares the score outside the write tail. The tail rechecks the request key under the tenant lock. The unique receipt and usage update share a transaction. Uncommitted work rolls back on disconnect. |
| Verify | `storage/flows.py:576` locks the live space row, rechecks evidence digest and any final verdict. Identical replays may both return success with the same stored response. Conflicting final evidence returns 409. A final receipt can advance learning once. |
| Feedback | `routers/feedback.py:169` records corrections under a space lock. `routers/feedback.py:339` locks the space and queued events for apply. An identical explicit correction conflicts. A later different correction is meaningful. Startup replays queued work. |
| Scorers, caches and fixture writes | Durable space checkpoints live in the DB. Entity snapshot caches depend on revision and epoch. Development decision maps and scorers are process-local, protected on writes by an RLock and lost on restart. |
| Counters, history, logs | Durable tenant minute windows and monthly usage survive restart. Development counterfactual windows, development registration, TB-1 counters and the dashboard history reset. RequestLogBuffer uses an RLock and 500 entries. The asynchronous log handler has a bounded queue and drop accounting. |
| Advisory locks | `storage/purge.py:16` coordinates erasure versus normal writes. `entities/relationships.py:15` coordinates graph updates versus score snapshots. Registration serializes an IP's attempts. `purge.py:62`, `purge.py:64`, `purge.py:96` and `storage/erasure.py:135` guard journal enrollment, independent-store identity checks, restore replay and journal provisioning. Transaction end releases PostgreSQL transaction locks. |
| Isolation | API writes generally use the engine default (normally READ COMMITTED on PostgreSQL). Gate reads explicitly request REPEATABLE READ. SQLite space writes begin with BEGIN IMMEDIATE since FOR UPDATE has no effect there. The diagnostic probe joins savepoints on a single uncommitted connection. Journal and product DBs use separate transactions with replay across crashes. |

## 2. Fixes applied

| Severity | Before | After |
| --- | --- | --- |
| P0 | Fence consumption could leave the router with an empty body. | Cached body replay and a migrated-database regression posts 100 sequential decisions and checks 100 unique receipts. Bounded billing and drain endpoints keep their original size limits. |
| P0 | A malformed supplied event time silently became the current server time. | Ingestion rejects invalid supplied timestamps. A missing timestamp receives the server intake time. Provider epoch seconds use timezone-independent arithmetic. |
| P0 | Readiness only checked the process or revision. | Authenticated deep health measures create/score/delete against the configured database. The Docker launcher runs the same cycle before accepting traffic. Failure rolls back diagnostic rows. Startup exits with status 1 and logs the failed operation or exception class without rendering SQL parameters. |
| P1 | Generic validation, clock-sensitive receipt ordering, duplicated ID screening and noisy debugging obscured failure causes. | Shared boundary validators, stage-tagged errors, UTC normalization, bounded skew and bounded sanitized tracing identify the responsible component. |
| P1 | Some limit responses lacked reset timing and route counters used different admission rules. | Both entry points use authenticated exemption and return structured 429s. PostgreSQL API lock contention has an explicit bound and a retryable response. |
| P2 | Running the hosted suite from the repository root made Alembic resolve its configuration relative to the caller’s directory. | A package-scoped fixture sets the hosted working directory and restores it after the hosted tests. The readiness regression now runs from either directory. SQLite tests copy a closed, migrated template into their own temporary directories. Explicit migration upgrade, downgrade and PostgreSQL tests still run against their own databases. |
| P2 | Fixture deletion could spend multiple retries during teardown. | A separate non-retrying client cleans up each created space. Retry waits respect the test budget. Geometry tests train off-center, correction tests score their cohort before applying feedback, and F10 compares two categories within the single allowed space. |

## 3. P3 items

- Root requirements pin SQLAlchemy and asyncpg, and the hosted package pins GAE. Base images, Debian packages, build backends and several transitive Python dependencies remain floating. Reproducible release artifacts require a resolved lock and image digests.
- OpenAPI describes typed routes. Some endpoints accept explicitly extensible JSON dictionaries. The server can enumerate their container fields, while dynamic provider-specific keys depend on the submitted mapping.
- Several modules intentionally implement independent operator, webhook or recovery contracts. In particular, event idempotency permits opaque keys, while scoring requires UUIDs.
- The attached clock and transaction index points to remaining server-owned wall-clock dependencies. Cross-host clock synchronization still affects billing/month, expiries and leases.

## 4. Verification

- The complete hosted run from the repository root finished in 21 minutes 31 seconds with **1,084 passed, one skipped, zero failures and zero errors**. Collection increased from 1,072 to 1,085 cases. The run included the authenticated TB-1 client, PostgreSQL migration and purge races, and the Uvicorn subprocess. The one hosted skip delegates withdrawal recovery to DLJ. All five tests in `tests/test_withdrawal_recovery.py` passed separately. Pytest reported 2,204 warnings.
- The HTTP service used a disposable PostgreSQL schema and the packaged GAE 0.8.0 wheel. The remainder of pytest ran in its own environment with the development installation. An intermediate launcher incorrectly inherited the server’s database settings. The complete run above used isolated server and client environments.
- Mypy passed for all 60 changed Python files. The source review included 699 functions, 59 longer than 30 lines. Focused checks covered legacy evidence replay across restart, transaction rollback, concurrent admission, and the three-stage readiness sequence of healthy, unavailable and denied requests.

- TB-1 collected 80 tests. All 80 passed over authenticated loopback HTTP against migrated PostgreSQL with the pinned GAE 0.8.0 wheel. The final standalone TB-1 run took 447.83 seconds with a 120-second per-test timeout. An earlier full pass took 601.92 seconds under concurrent load. The initial comparison run on the same stack passed 73 with seven assertion failures and zero setup errors. No TB-1 test was skipped or marked xfail.
- PostgreSQL concurrency and auth checks passed 27 tests. Combined-app route parity passed eight tests. A 30-test configuration, schema, datetime and diagnostics selection passed.
- An isolated run with the packaged GAE 0.8.0 wheel passed 11 tests, including deep scoring, failure rollback, the PostgreSQL probe and startup. The development installation uses GAE 0.11.1.
- The hosted TOML parsed, shell syntax validation passed, the timing check passed and git diff --check passed. An OCI image build and a Railway rollout were outside this local verification.

## 5. Remaining risks

- A read-only GET to the Railway `/jm/health` endpoint returned HTTP 200 with status `ok` and version `3.3.0` on 2026-12-20 at 21:38 UTC. The live benchmark subsequently exercised scoring and verification. The production rollout, deep-health probe, provider restart policy, platform log aggregation and external outage alerting still require operational verification. An in-container health check cannot notify users after a whole deployment disappears.
- The five-second bound applies per lock acquisition in application-created PostgreSQL API pools. An entire request can still exceed 30 seconds. Worker, administration and independent journal connections use separate timeout settings.
- The verify contract allows five seconds of cross-clock lead at issuance and a 24-hour future guard. Grossly incorrect timestamps can still be rejected. A caller-independent protocol would require server-owned observation intake plus a separate evidence event time.
- TB-1 performs whole-tenant space cleanup. Use a dedicated disposable test tenant when setting JM_TEST_API_KEY.
- Process-local diagnostic history can differ between replicas. Crash rollback does not undo an external provider action already acknowledged by that provider.

### Appendix A · Request schemas and parameters

The tables below inventory the hosted OpenAPI input surface. An asterisk marks required body fields. JSON containers declared open-ended may carry additional keys.

| Body schema | Fields and formats |
| --- | --- |
| AgentBody | `name`\* string length ≥1 length ≤128, `description` string length ≤512, `allowed_entity_types` list of string, `allowed_categories` list of string, `read_fields` list of string, `gate_overrides` map to integer |
| AgentPatchBody | `expected_revision`\* integer ≥1, `status` string or null, `allowed_entity_types` list of string or null, `allowed_categories` list of string or null, `read_fields` list of string or null, `gate_overrides` map to integer or null |
| BatchIn | `items`\* list of UpsertRow items ≥1 items ≤500 |
| BrainConfig | `enabled` boolean, `k` integer ≥1 ≤100, `risk_threshold` number ≥0 ≤1, `outcome_schema` quality_v1 |
| BrainQuery | `category`\* string length ≥1 length ≤128, `factors`\* map to number ≥0 ≤1, `proposed_action`\* string length ≥1 length ≤128 |
| CandidateDecision | `decision`\* accept/reject |
| CapitalConfigIn | `cost_per_error` map to number, `replacement_cost_per_decision` number ≥0, `accuracy_without_learning` number ≥0 ≤1, `decisions_per_year` integer ≥0 ≤2147483647 |
| Choice | `type`\* choice, `options`\* list of string length ≥1 length ≤128 |
| ComparePolicy | `name`\* string length ≥1 length ≤128, `overrides` object |
| CompatIn | `space_id`\* uuid, `state`\* string, `questions`\* map to Choice |
| ConfirmIn | `email`\* string length ≥3 length ≤200, `token`\* string length ≥1 length ≤256 |
| CounterfactualCompareRequest | `policies`\* list of ComparePolicy items ≥1 items ≤3, `decision_window` integer ≥0 ≤1000 |
| CounterfactualRequest | `policy_override` object, `decision_window` integer ≥0 ≤1000 |
| CredentialBody | `key_id`\* string length ≥1 length ≤128, `role` string, `can_verify` boolean |
| DreamRuleCreate | `name`\* string length ≥1 length ≤128, `rule_type`\* stale_field_decay/recompute, `definition`\* object |
| DreamRunCreate | `rule_id`\* uuid |
| DreamScheduleCreate | `rule_id`\* uuid, `interval_seconds`\* integer ≥60 ≤604800, `enabled` boolean |
| EmailIn | `email`\* string length ≥3 length ≤200 |
| EntityConfigCreate | `space_id`\* uuid, `factor_map`\* map to string length ≥1 length ≤128, `extractor_version` integer ≥1 |
| EntityCreate | `entity_type`\* person/project/initiative/system/customer, `display_name` string length ≥1 length ≤256 or null, `external_key` string length ≥1 length ≤256 or null, `space_id` uuid or null, `external_id` uuid or null, `state` object or null, `metadata` object |
| EntityLinkCreate | `target_entity_id`\* uuid, `link_type`\* string length ≥1 length ≤64, `confidence` number ≥0 ≤1 or null, `metadata` object |
| EntityUpdate | `display_name` string length ≥1 length ≤256 or null, `metadata` object or null, `state` object or null |
| EpochActivate | `expected_epoch` integer ≥0 or null, `warm_start` JSON or null |
| EpochCreate | `categories`\* list of string length ≥1 length ≤128 items ≥1 items ≤32, `actions`\* list of string length ≥1 length ≤128 items ≥2 items ≤32, `factors`\* list of string length ≥1 length ≤128 items ≥1 items ≤64, `expressions` map to object, `prior`\* JSON, `parent_epoch` integer ≥0 or null |
| ExplicitFeedbackIn | `receipt_id`\* uuid, `correct_action`\* string length ≥1 length ≤128 |
| FeedbackConfigPatch | `implicit_weight` number ≥0 ≤1 or null, `explicit_weight` number ≥0 ≤1 or null, `min_feedback_before_update` integer ≥1 ≤1000 or null, `enabled` boolean or null |
| FeedbackResolution | `action`\* confirm/override/skip |
| FieldSpec | `linked_entity` LinkedEntity or null, `path`\* string, `kind`\* number/boolean/enum/number_list, `minimum` number or null, `maximum` number or null, `choices` list of string items ≤64 |
| HookIn | `url`\* uri length ≥1 length ≤2083, `events`\* list of CONFIRM/OVERRIDE/NO_LABEL items ≥1 |
| HookPatch | `active`\* boolean |
| IPAllowlistUpdate | `cidrs`\* list of string |
| ImplicitFeedbackIn | `receipt_id`\* uuid, `signal_type`\* accepted/overridden, `chosen_action` string length ≤128 or null |
| KeyCreate | `role`\* string |
| LinkedEntity | `relationship`\* intake/parent/member, `direction`\* out/in, `aggregate` unique/mean/min/max, `limit` integer ≥1 ≤32 |
| MapIn | `fields` map to list of FieldSpec, `mappings` list of SimpleMap items ≤256 |
| MergeResolution | `action`\* merge/reject/defer |
| PlanChange | `plan`\* string |
| PolicyIn | `enabled`\* boolean, `theta_min_aggregate`\* number ≥0, `max_automation_rate`\* number ≥0 ≤1 or string, `gate_closure_policy`\* LIFO/LOWEST_ACCURACY |
| Reference | `reference_id`\* string length ≥1 length ≤64, `reference_tags` list of string length ≥1 length ≤64 items ≤5 |
| RegimeResolutionIn | `resolution`\* adapted/reverted/acknowledged |
| Rule | `trigger_entity_type`\* string, `trigger_field`\* string, `direction`\* in/out, `target_relationship`\* string, `target_type`\* string, `target_field`\* string, `rule_type`\* copy/increment/aggregate, `overflow`\* first_n/reject_on_overflow, `when_equals` string or integer or number or boolean or null, `delta` integer ≥-1000000 ≤1000000 or null, `reducer` count/sum/mean or null, `empty` integer or number or null |
| RuleWrite | `definition`\* Rule, `enabled` boolean, `id` uuid or null, `prior_version` integer ≥0 |
| ScoreIn | `reference`\* Reference, `category`\* string length ≥1 length ≤128, `factors` map to number ≥0 ≤1 or null, `entity_id` uuid or null, `agent_id` uuid or null |
| SignedEvidence | `key_id`\* string length ≥1 length ≤64, `state`\* pending/review/immature/ambiguous/success, `successful_action` string length ≥1 length ≤128 or null, `signature`\* string length ≥128 length ≤128 |
| SimpleMap | `entity_type`\* string length ≥1 length ≤64, `category`\* string length ≥1 length ≤128, `factors`\* map to string |
| SpaceCreate | `brain` BrainConfig or null, `name`\* string length ≥1 length ≤128, `categories`\* list of string length ≥1 length ≤128 items ≥1 items ≤32, `actions`\* list of string length ≥1 length ≤128 items ≥2 items ≤32, `factors`\* list of string length ≥1 length ≤128 items ≥1 items ≤64, `prior` list of number ≥0 ≤1 items ≤65536 or null, `oracle_policy`\* string length ≥1 length ≤128, `evidence_policy` reported/attested_only |
| TenantCreate | `email`\* string length ≥3 length ≤254, `zdr` boolean |
| TierOverride | `tenant_id`\* string, `plan`\* string |
| TransferApplyIn | `donor_space_id`\* uuid, `mapping` map to map to string or null, `confirm_overwrite` boolean |
| TransferValidateIn | `donor_space_id`\* uuid, `mapping` map to map to string or null |
| UpsertRow | `entity_type`\* person/project/initiative/system/customer, `external_id`\* uuid, `if_revision`\* integer ≥0, `state`\* object, `space_id` uuid or null |
| VerifyIn | `outcome_quality` number ≥0 ≤1 or null, `receipt_id`\* uuid, `evidence_id`\* string length ≥1 length ≤128, `observed_at`\* date-time, `executed_action`\* string length ≥1 length ≤128, `factors` map to number ≥0 ≤1 or null, `signed_evidence` SignedEvidence or null |

| Route | Parameters and body |
| --- | --- |
| `GET /health` | — |
| `GET /health/deep` | — |
| `GET /jm/pricing/api` | — |
| `POST /register` | body EmailIn |
| `POST /v1/admin/log-drain` | — |
| `GET /v1/admin/logs` | `limit` (query, integer ≥1 ≤1000), `severity` (query, string or null), `since` (query, date-time or null), `until` (query, date-time or null), `service` (query, string or null), `search` (query, string length ≤256 or null), `before_id` (query, integer >0 or null) |
| `POST /v1/admin/set-tier` | body TierOverride |
| `POST /v1/agents` | `space_id` (query, uuid), body AgentBody |
| `GET /v1/agents` | `limit` (query, integer ≥1 ≤100), `after` (query, uuid or null) |
| `GET /v1/audit` | `after` (query, integer ≥0), `limit` (query, integer ≥1 ≤100), `x-api-key` (header, string or null) |
| `POST /v1/auth/recover` | body EmailIn |
| `POST /v1/auth/recover/confirm` | body ConfirmIn |
| `POST /v1/auth/register` | body EmailIn |
| `POST /v1/billing/events` | — |
| `POST /v1/compat/systemone` | `Idempotency-Key` (header, uuid), `x-api-key` (header, string or null), body CompatIn |
| `GET /v1/connectors` | `x-api-key` (header, string or null) |
| `GET /v1/connectors/google_calendar/status` | `x-api-key` (header, string or null) |
| `POST /v1/connectors/google_calendar/sync` | `x-api-key` (header, string or null) |
| `GET /v1/connectors/hubspot/status` | `x-api-key` (header, string or null) |
| `POST /v1/connectors/hubspot/sync` | `x-api-key` (header, string or null) |
| `GET /v1/connectors/resolution/candidates` | `x-api-key` (header, string or null) |
| `POST /v1/connectors/resolution/candidates/{candidate_id}/resolve` | `candidate_id` (path, string), `x-api-key` (header, string or null), body CandidateDecision |
| `GET /v1/connectors/resolution/stats` | `x-api-key` (header, string or null) |
| `GET /v1/connectors/slack/status` | `x-api-key` (header, string or null) |
| `POST /v1/connectors/slack/sync` | `x-api-key` (header, string or null) |
| `GET /v1/dashboard/accuracy-by-category` | `space_id` (query, uuid or null), `x-api-key` (header, string or null) |
| `GET /v1/dashboard/connectors` | `x-api-key` (header, string or null) |
| `POST /v1/dashboard/connectors/{provider}/sync` | `provider` (path, string), `x-api-key` (header, string or null) |
| `GET /v1/dashboard/dream` | `x-api-key` (header, string or null) |
| `POST /v1/dashboard/dream/trigger` | `x-api-key` (header, string or null) |
| `GET /v1/dashboard/entities` | `search` (query, string length ≤128 or null), `limit` (query, integer ≥1 ≤100), `cursor` (query, string or null), `sort_by` (query, name/type/decisions/accuracy/last/id), `order` (query, asc/desc), `x-api-key` (header, string or null) |
| `GET /v1/dashboard/entities/{entity_id}/detail` | `entity_id` (path, uuid), `x-api-key` (header, string or null) |
| `GET /v1/dashboard/entities/{entity_id}/timeline` | `entity_id` (path, uuid), `limit` (query, integer ≥1 ≤500), `x-api-key` (header, string or null) |
| `GET /v1/dashboard/feedback-queue` | `limit` (query, integer ≥1 ≤100), `x-api-key` (header, string or null) |
| `POST /v1/dashboard/feedback/{feedback_id}/resolve` | `feedback_id` (path, uuid), `x-api-key` (header, string or null), body FeedbackResolution |
| `GET /v1/dashboard/gate-timeline` | `space_id` (query, uuid or null), `x-api-key` (header, string or null) |
| `GET /v1/dashboard/merge-candidates` | `limit` (query, integer ≥1 ≤100), `x-api-key` (header, string or null) |
| `POST /v1/dashboard/merge/{candidate_id}/resolve` | `candidate_id` (path, string), `x-api-key` (header, string or null), body MergeResolution |
| `GET /v1/dashboard/overview` | `space_id` (query, uuid or null), `x-api-key` (header, string or null) |
| `GET /v1/dashboard/recent-decisions` | `limit` (query, integer ≥1 ≤100), `space_id` (query, uuid or null), `x-api-key` (header, string or null) |
| `GET /v1/dashboard/request-log` | `limit` (query, integer ≥1 ≤500), `filter` (query, score/verify/entity/connector or null), `x-api-key` (header, string or null) |
| `GET /v1/dream/patterns` | `x-api-key` (header, string or null) |
| `GET /v1/dream/status` | `x-api-key` (header, string or null) |
| `POST /v1/dream/trigger` | `x-api-key` (header, string or null) |
| `POST /v1/entities` | `x-api-key` (header, string or null), body EntityCreate |
| `GET /v1/entities` | `entity_type` (query, string or null), `limit` (query, integer), `cursor` (query, string or null), `space_id` (query, uuid or null), `x-api-key` (header, string or null) |
| `POST /v1/entities/batch` | `x-api-key` (header, string or null), body BatchIn |
| `GET /v1/entities/{entity_id}` | `entity_id` (path, uuid), `x-api-key` (header, string or null) |
| `PATCH /v1/entities/{entity_id}` | `entity_id` (path, uuid), `if_revision` (query, integer or null), `x-api-key` (header, string or null), body EntityUpdate |
| `DELETE /v1/entities/{entity_id}` | `entity_id` (path, uuid), `x-api-key` (header, string or null) |
| `POST /v1/entities/{entity_id}/config` | `entity_id` (path, uuid), `x-api-key` (header, string or null), body EntityConfigCreate |
| `GET /v1/entities/{entity_id}/config` | `entity_id` (path, uuid), `space_id` (query, uuid or null), `x-api-key` (header, string or null) |
| `POST /v1/entities/{entity_id}/links` | `entity_id` (path, uuid), `x-api-key` (header, string or null), body EntityLinkCreate |
| `GET /v1/entities/{entity_id}/links` | `entity_id` (path, uuid), `x-api-key` (header, string or null) |
| `GET /v1/entities/{entity_id}/links/page` | `entity_id` (path, uuid), `direction` (query, out/in), `relationship` (query, string), `limit` (query, integer ≥1 ≤100), `cursor` (query, string or null), `x-api-key` (header, string or null) |
| `DELETE /v1/entities/{entity_id}/links/{link_id}` | `entity_id` (path, uuid), `link_id` (path, uuid), `x-api-key` (header, string or null) |
| `GET /v1/entities/{entity_id}/timeline` | `entity_id` (path, uuid), `limit` (query, integer), `cursor` (query, string or null), `x-api-key` (header, string or null) |
| `GET /v1/entities/{entity_id}/validity` | `entity_id` (path, uuid), `x-api-key` (header, string or null) |
| `POST /v1/events` | `Idempotency-Key` (header, string or null), `x-api-key` (header, string or null), body JSON |
| `PUT /v1/events/mapping` | `x-api-key` (header, string or null), body object |
| `GET /v1/events/mapping` | `x-api-key` (header, string or null) |
| `GET /v1/events/stats` | `x-api-key` (header, string or null) |
| `GET /v1/health` | — |
| `GET /v1/ip-allowlist` | `x-api-key` (header, string or null) |
| `GET /v1/mcp/tools` | `x-api-key` (header, string or null) |
| `GET /v1/qualification` | `limit` (query, integer), `cursor` (query, uuid or null), `x-api-key` (header, string or null) |
| `POST /v1/spaces` | `x-api-key` (header, string or null), body SpaceCreate |
| `GET /v1/spaces` | `limit` (query, integer), `cursor` (query, uuid or null), `x-api-key` (header, string or null) |
| `DELETE /v1/spaces/{space_id}` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/agents` | `space_id` (path, uuid), body AgentBody |
| `GET /v1/spaces/{space_id}/agents` | `space_id` (path, uuid) |
| `PATCH /v1/spaces/{space_id}/agents/{agent_id}` | `space_id` (path, uuid), `agent_id` (path, uuid), body AgentPatchBody |
| `POST /v1/spaces/{space_id}/agents/{agent_id}/credentials` | `space_id` (path, uuid), `agent_id` (path, uuid), body CredentialBody |
| `GET /v1/spaces/{space_id}/agents/{agent_id}/gate` | `space_id` (path, uuid), `agent_id` (path, uuid), `category` (query, string) |
| `GET /v1/spaces/{space_id}/agents/{agent_id}/importance` | `space_id` (path, uuid), `agent_id` (path, uuid), `category` (query, string) |
| `GET /v1/spaces/{space_id}/audit` | `space_id` (path, uuid), `limit` (query, integer ≥1 ≤100), `cursor` (query, string or null), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/brain` | `space_id` (path, uuid), `category` (query, string or null), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/capital` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/counterfactual` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/counterfactual` | `space_id` (path, uuid), `x-api-key` (header, string or null), body CounterfactualRequest |
| `POST /v1/spaces/{space_id}/counterfactual/compare` | `space_id` (path, uuid), `x-api-key` (header, string or null), body CounterfactualCompareRequest |
| `GET /v1/spaces/{space_id}/dashboard` | `space_id` (path, uuid or null), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/dashboard/accuracy-by-category` | `space_id` (path, uuid or null), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/dashboard/gate-timeline` | `space_id` (path, uuid or null), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/dashboard/overview` | `space_id` (path, uuid or null), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/dashboard/recent-decisions` | `space_id` (path, uuid or null), `limit` (query, integer ≥1 ≤100), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/dashboard/timeline` | `space_id` (path, uuid or null), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/diff` | `space_id` (path, uuid), `from` (query, date-time), `to` (query, date-time), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/dream/rules` | `space_id` (path, uuid), `x-api-key` (header, string or null), body DreamRuleCreate |
| `GET /v1/spaces/{space_id}/dream/rules` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/dream/runs` | `space_id` (path, uuid), `x-api-key` (header, string or null), body DreamRunCreate |
| `GET /v1/spaces/{space_id}/dream/runs` | `space_id` (path, uuid), `limit` (query, integer ≥1 ≤100), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/dream/schedules` | `space_id` (path, uuid), `x-api-key` (header, string or null), body DreamScheduleCreate |
| `PATCH /v1/spaces/{space_id}/dream/schedules/{schedule_id}` | `space_id` (path, uuid), `schedule_id` (path, uuid), `enabled` (query, boolean), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/dream/status` | `space_id` (path, uuid), `limit` (query, integer ≥1 ≤100), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/entities` | `space_id` (path, uuid or null), `entity_type` (query, string or null), `limit` (query, integer), `cursor` (query, string or null), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/entities` | `space_id` (path, uuid), `x-api-key` (header, string or null), body EntityCreate |
| `GET /v1/spaces/{space_id}/entities/{entity_id}/importance` | `space_id` (path, uuid), `entity_id` (path, uuid), `category` (query, string length ≥1), `epoch` (query, integer ≥0 or null), `agent_id` (query, uuid or null), `x-api-key` (header, string or null) |
| `PUT /v1/spaces/{space_id}/entity-config` | `space_id` (path, uuid), `x-api-key` (header, string or null), body MapIn |
| `GET /v1/spaces/{space_id}/entity-config` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/epochs` | `space_id` (path, uuid), `x-api-key` (header, string or null), body EpochCreate |
| `GET /v1/spaces/{space_id}/epochs` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/epochs/{epoch_id}/activate` | `space_id` (path, uuid), `epoch_id` (path, uuid), `x-api-key` (header, string or null), body EpochActivate |
| `POST /v1/spaces/{space_id}/events` | `space_id` (path, uuid), `Idempotency-Key` (header, string or null), `x-api-key` (header, string or null), body object |
| `GET /v1/spaces/{space_id}/feedback` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/feedback` | `space_id` (path, uuid), `x-api-key` (header, string or null), body ExplicitFeedbackIn |
| `PUT /v1/spaces/{space_id}/feedback/config` | `space_id` (path, uuid), `x-api-key` (header, string or null), body FeedbackConfigPatch |
| `GET /v1/spaces/{space_id}/feedback/history` | `space_id` (path, uuid), `limit` (query, integer ≥1 ≤100), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/feedback/implicit` | `space_id` (path, uuid), `x-api-key` (header, string or null), body ImplicitFeedbackIn |
| `GET /v1/spaces/{space_id}/feedback/stats` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/gate` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/graduation` | `space_id` (path, uuid), `category` (query, string or null), `start_date` (query, date or null), `end_date` (query, date or null), `limit` (query, integer ≥1 ≤100), `cursor` (query, string or null), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/graduation/export` | `space_id` (path, uuid), `format` (query, json/csv), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/graduation/summary` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/importance/{entity_id}` | `space_id` (path, uuid), `entity_id` (path, uuid), `category` (query, string length ≥1), `epoch` (query, integer ≥0 or null), `agent_id` (query, uuid or null), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/jev` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/jev/report` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/judgment-capital` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `PUT /v1/spaces/{space_id}/judgment-capital/config` | `space_id` (path, uuid), `x-api-key` (header, string or null), body CapitalConfigIn |
| `GET /v1/spaces/{space_id}/ledger` | `space_id` (path, uuid), `limit` (query, integer ≥1 ≤100), `cursor` (query, string or null), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/predict` | `space_id` (path, uuid), `x-api-key` (header, string or null), body BrainQuery |
| `GET /v1/spaces/{space_id}/propagation` | `space_id` (path, uuid), `enabled` (query, boolean or null), `cursor` (query, string or null), `limit` (query, integer ≥1 ≤100), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/propagation-rules` | `space_id` (path, uuid), `x-api-key` (header, string or null), body RuleWrite |
| `GET /v1/spaces/{space_id}/propagation-rules` | `space_id` (path, uuid), `enabled` (query, boolean or null), `cursor` (query, string or null), `limit` (query, integer ≥1 ≤100), `x-api-key` (header, string or null) |
| `DELETE /v1/spaces/{space_id}/propagation-rules/{rule_id}` | `space_id` (path, uuid), `rule_id` (path, uuid), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/qualification` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/qualification/status` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/regimes` | `space_id` (path, uuid), `limit` (query, integer ≥1 ≤100), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/regimes/{regime_id}` | `space_id` (path, uuid), `regime_id` (path, uuid), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/regimes/{regime_id}/resolve` | `space_id` (path, uuid), `regime_id` (path, uuid), `x-api-key` (header, string or null), body RegimeResolutionIn |
| `POST /v1/spaces/{space_id}/score` | `space_id` (path, uuid), `Idempotency-Key` (header, uuid), `x-api-key` (header, string or null), body ScoreIn |
| `GET /v1/spaces/{space_id}/timeline` | `space_id` (path, uuid), `from` (query, date-time), `to` (query, date-time), `limit` (query, integer ≥1 ≤100), `cursor` (query, string or null), `x-api-key` (header, string or null) |
| `GET /v1/spaces/{space_id}/transfer` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/transfer/apply` | `space_id` (path, uuid), `x-api-key` (header, string or null), body TransferApplyIn |
| `GET /v1/spaces/{space_id}/transfer/history` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/transfer/revert` | `space_id` (path, uuid), `x-api-key` (header, string or null) |
| `POST /v1/spaces/{space_id}/transfer/validate` | `space_id` (path, uuid), `x-api-key` (header, string or null), body TransferValidateIn |
| `POST /v1/spaces/{space_id}/verify` | `space_id` (path, uuid), `x-api-key` (header, string or null), body VerifyIn |
| `POST /v1/spaces/{space_id}/warn` | `space_id` (path, uuid), `x-api-key` (header, string or null), body BrainQuery |
| `POST /v1/spaces/{space_id}/webhooks` | `space_id` (path, uuid), `x-api-key` (header, string or null), body HookIn |
| `GET /v1/spaces/{space_id}/webhooks` | `space_id` (path, uuid), `limit` (query, integer ≥1 ≤100), `cursor` (query, string or null), `x-api-key` (header, string or null) |
| `PATCH /v1/spaces/{space_id}/webhooks/{hook_id}` | `space_id` (path, uuid), `hook_id` (path, uuid), `x-api-key` (header, string or null), body HookPatch |
| `DELETE /v1/spaces/{space_id}/webhooks/{hook_id}` | `space_id` (path, uuid), `hook_id` (path, uuid), `x-api-key` (header, string or null) |
| `POST /v1/tenants` | body TenantCreate |
| `GET /v1/tenants/{tenant_id}/automation-report` | `tenant_id` (path, uuid), `day` (query, date or null), `cursor` (query, string or null), `limit` (query, integer ≥1 ≤100) |
| `POST /v1/tenants/{tenant_id}/checkout` | `tenant_id` (path, uuid) |
| `PUT /v1/tenants/{tenant_id}/conservation` | `tenant_id` (path, uuid), `If-Revision` (header, integer ≥0), `Idempotency-Key` (header, uuid), body PolicyIn |
| `PUT /v1/tenants/{tenant_id}/conservation-permissions/{key_id}` | `tenant_id` (path, uuid), `key_id` (path, uuid), `admin` (query, boolean) |
| `GET /v1/tenants/{tenant_id}/gate` | `tenant_id` (path, uuid) |
| `GET /v1/tenants/{tenant_id}/ip-allowlist` | `tenant_id` (path, uuid) |
| `POST /v1/tenants/{tenant_id}/ip-allowlist` | `tenant_id` (path, uuid), body IPAllowlistUpdate |
| `POST /v1/tenants/{tenant_id}/keys` | `tenant_id` (path, uuid), body KeyCreate |
| `DELETE /v1/tenants/{tenant_id}/keys/{key_id}` | `tenant_id` (path, uuid), `key_id` (path, uuid) |
| `POST /v1/tenants/{tenant_id}/plan` | `tenant_id` (path, uuid), body PlanChange |
| `POST /v1/tenants/{tenant_id}/portal` | `tenant_id` (path, uuid) |
| `GET /v1/tenants/{tenant_id}/upgrade` | `tenant_id` (path, uuid) |
| `GET /v1/tenants/{tenant_id}/usage` | `tenant_id` (path, uuid) |
| `GET /v1/usage` | `x-api-key` (header, string or null) |

### Appendix B · Clock, transaction and lock inventory

Line numbers identify explicit server clock reads and transaction or lock operations. SQLAlchemy sessions also open read transactions implicitly. Files without a match in these categories are omitted. The timing audit describes individual clock uses in context. [Timing audit](timing_audit_v1.md)

| Module | Wall-clock reads | Transaction or lock sites |
| --- | --- | --- |
| `billing/metering.py` | 104 | — |
| `billing/paddle.py` | 183, 229, 252, 278, 334, 340 | 220, 222, 254, 256, 284 |
| `brain.py` | 97 | — |
| `connectors/google_calendar.py` | 21 | — |
| `connectors/hubspot.py` | 17 | — |
| `connectors/slack.py` | 23 | — |
| `connectors/worker.py` | 89 | — |
| `conservation/actor_api.py` | 152, 313 | 37, 64, 135, 177, 191 |
| `conservation/api.py` | 137, 202, 244, 256 | 76, 82, 117, 228 |
| `conservation/budget.py` | 227 | 52, 58, 367 |
| `conservation/integration.py` | 92 | 190, 194, 198 |
| `conservation/partitions.py` | — | 217 |
| `dream/enrichment.py` | 21 | — |
| `dream/scheduler.py` | 12 | — |
| `entities/relationships.py` | — | 18 |
| `events/inbox.py` | — | 132 |
| `feedback/engine.py` | 181 | — |
| `logging_handler.py` | 97, 103 | 100 |
| `mcp_server.py` | 81 | — |
| `middleware/auth.py` | 78, 84, 98 | — |
| `middleware/request_log.py` | 78 | — |
| `propagation/engine.py` | 244, 405, 492 | 46, 63, 270, 541 |
| `propagation/router.py` | 71, 204 | 101, 123, 195 |
| `propagation/worker.py` | 23, 79, 133, 156 | 93, 105 |
| `purge.py` | — | 59, 62, 64, 96 |
| `regime/detector.py` | 159, 197, 214 | — |
| `regime/qualification.py` | 39 | — |
| `rotate_keys.py` | — | 25, 26 |
| `routers/admin.py` | 116, 133, 199, 254, 278, 396 | 117, 194, 196, 227, 281, 282, 284, 312, 313, 315, 350, 351, 354, 373, 380, 387, 389 |
| `routers/auth.py` | 78, 103 | 80, 82, 106, 109, 122 |
| `routers/counterfactual.py` | 47 | 85 |
| `routers/dashboard.py` | 42 | 656, 659, 766 |
| `routers/entities.py` | 34 | 130, 199, 241, 248, 282, 352, 422, 426, 488, 512, 517, 551 |
| `routers/entity_dream.py` | 25 | 92, 139, 189, 197, 229, 232 |
| `routers/entity_epochs.py` | — | 101 |
| `routers/events.py` | 95, 176, 180 | 98, 152 |
| `routers/feedback.py` | 165, 199, 417 | 147, 150, 172, 174, 344, 347, 361 |
| `routers/judgment.py` | 68, 82, 249 | 63 |
| `routers/ledger.py` | 69 | — |
| `routers/regime.py` | 90 | 41, 91 |
| `routers/score.py` | 112 | — |
| `routers/spaces.py` | 303, 341 | 187, 191, 309, 312 |
| `routers/usage.py` | 16 | — |
| `routers/verify.py` | 45, 73 | — |
| `routers/webhooks.py` | — | 75, 95, 145, 149, 170, 172 |
| `safety/audit.py` | 80 | 28 |
| `scoring/epochs.py` | 191 | 182, 188 |
| `scoring/graduation.py` | 89, 120, 171 | 149 |
| `scoring/transfer.py` | 201 | — |
| `storage/entity_dream.py` | 148, 167, 216, 241 | 179 |
| `storage/entity_erasure.py` | 25 | 95, 99, 115 |
| `storage/entity_hooks.py` | — | 42 |
| `storage/entity_snapshot.py` | — | 140, 154 |
| `storage/erasure.py` | 169, 209, 213, 256 | 135 |
| `storage/flows.py` | 399, 496, 589, 779 | 317, 318, 351, 380, 386, 461, 491, 580, 585 |
| `storage/postgres.py` | 142, 169, 183, 222, 307, 364, 388 | 112, 130, 145, 160, 170, 189, 191, 199, 223, 246, 248, 275, 286, 287, 302, 303, 315, 319, 321, 356, 359, 368, 369, 380, 383, 415, 424 |
| `storage/purge.py` | — | 20, 38 |
| `storage/seal_legacy.py` | — | 27, 28 |
| `timing.py` | 49, 62 | — |
| `worker.py` | 51, 96, 119, 228, 267, 284, 322 | 74, 84, 88, 99, 103, 116, 131, 136, 172, 193, 201, 210, 233, 269, 279, 288, 296, 300, 330 |

### Appendix C · Application state and module containers

The main app initializes request-shared services and fixture stores. The inventory includes mutable containers initialized at import, including lookup tables used as constants. These objects are per Python interpreter. Database-backed repositories, persisted checkpoints, usage rows, erasure journals and worker queues supply durable state. A cache miss or process restart rebuilds cache entries from those stores where a durable path exists. Fixture-mode stores have no recovery source.

| Module | Application state assignments | Module containers or decorated caches |
| --- | --- | --- |
| `_typing.py` | — | `__all__` (12) |
| `agents/__init__.py` | — | `__all__` (6) |
| `agents/router.py` | — | `__all__` (165) |
| `agents/storage.py` | — | `__all__` (432) |
| `billing/tiers.py` | — | `TIERS` (23) |
| `common/pii_validator.py` | — | `__all__` (22) |
| `connectors/__init__.py` | — | `CONNECTOR_REGISTRY` (15), `__all__` (21) |
| `connectors/slack.py` | — | `__all__` (355) |
| `connectors/slack_fixtures.py` | — | `__all__` (63) |
| `dream/__init__.py` | — | `__all__` (6) |
| `dream/enrichment.py` | — | `__all__` (440) |
| `dream/scheduler.py` | — | `__all__` (74) |
| `entities/relationships.py` | — | `RELATIONS` (32) |
| `events/__init__.py` | — | `DEFAULT_MAPPING` (16), `__all__` (211) |
| `feedback/__init__.py` | — | `__all__` (6) |
| `main.py` | `settings` (193), `in_memory` (194), `store` (195), `spaces` (196), `counterfactual_rate_windows` (197), `scores` (198), `scorers` (199), `decisions` (200), `brain_records` (201), `observations` (202), `webhooks` (203), `deliveries` (204), `finals` (205), `evidence` (206), `entities` (207), `entity_timeline` (208), `entity_links` (209), `entity_configs` (210), `entity_maps` (211), `entity_epochs` (212), `entity_hooks` (213), `connector_workers` (214), `event_mappings` (215), `events` (216), `event_idempotency` (217), `event_rate_windows` (218), `event_lock` (219), `graduation_ledgers` (220), `judgment_capital_configs` (221), `dream_schedulers` (222), `dream_patterns` (223), `dream_gate_status` (224), `feedback_engine` (226), `regime_detector` (229), `qualification_engine` (230), `regime_closed` (231), `regime_notifications` (232), `entity_write_windows` (233), `entity_feature_tenants` (234), `zdr_tenants` (235), `usage_counts` (236), `admin_act_enabled` (237), `write_lock` (238), `registration_attempts` (239), `registration_lock` (240), `request_log` (241), `hook_encryption_key` (169) | `OPENAPI_TAGS` (36) |
| `mcp_server.py` | — | `__all__` (147) |
| `mcp_tools.py` | — | `TOOL_DEFINITIONS` (8), `__all__` (61) |
| `middleware/request_log.py` | — | `__all__` (84) |
| `regime/__init__.py` | — | `__all__` (6) |
| `routers/connectors.py` | `dream_schedulers` (74), `dream_patterns` (92), `dashboard_connector_syncing` (123) | — |
| `routers/counterfactual.py` | — | `__all__` (135) |
| `routers/dashboard.py` | `dashboard_feedback_resolutions` (678), `dashboard_merge_resolutions` (745) | `__all__` (787) |
| `routers/entities.py` | `entities` (238), `entity_timeline` (239) | `ENTITY_TYPES` (30) |
| `routers/entity_dream.py` | — | `__all__` (245) |
| `routers/entity_importance.py` | — | `__all__` (189) |
| `routers/events.py` | — | `_RATE_LIMITS` (22), `__all__` (195) |
| `routers/judgment.py` | — | `__all__` (263) |
| `routers/spaces.py` | `transfer_history` (172) | — |
| `score_trace.py` | — | `_debug_budget` (34) |
| `scoring/counterfactual.py` | — | `DEFAULT_POLICY` (23), `__all__` (247) |
| `scoring/counterfactual_result.py` | — | `__all__` (84) |
| `scoring/entity_importance.py` | — | `__all__` (205) |
| `scoring/epochs.py` | — | `__all__` (208) |
| `scoring/evidence.py` | — | `_registry` (62), `_decode_key` (70) |
| `scoring/expressions.py` | — | `__all__` (220) |
| `scoring/graduation.py` | — | `__all__` (189) |
| `scoring/judgment_capital.py` | — | `__all__` (94) |
| `scoring/transfer.py` | — | `__all__` (259) |
| `storage/database_url.py` | — | `_reported_roles` (34) |
| `storage/entity_dream.py` | — | `__all__` (279) |
| `storage/entity_erasure.py` | `entity_erasure_barriers` (129), `retired_entity_keys` (187) | — |
| `storage/entity_hooks.py` | — | `__all__` (75) |
| `storage/flows.py` | `entity_cache` (264) | — |
| `worker.py` | — | `_REGISTERED_DREAM_SCHEDULERS` (34) |

### Appendix D · File coverage

The initial audit covered 145 files. The implementation added four hosted modules. The field, transaction and state inventories above identify which boundaries each subsystem owns.

| Directory | Files reviewed |
| --- | --- |
| `.` | `Dockerfile`, `combined_app.py`, `docker-entrypoint.sh` |
| `hosted/jm_hosted` | `__init__.py`, `_typing.py`, `auth.py`, `brain.py`, `config.py`, `contracts.py`, `email.py`, `logging_handler.py`, `main.py`, `mcp_server.py`, `mcp_tools.py`, `models.py`, `purge.py`, `rotate_keys.py`, `score_trace.py`, `selftest.py`, `timing.py`, `webhook_destination.py`, `worker.py` |
| `hosted/jm_hosted/agents` | `__init__.py`, `models.py`, `router.py`, `security.py`, `storage.py` |
| `hosted/jm_hosted/billing` | `__init__.py`, `metering.py`, `paddle.py`, `tiers.py` |
| `hosted/jm_hosted/common` | `__init__.py`, `pii_validator.py` |
| `hosted/jm_hosted/connectors` | `__init__.py`, `base.py`, `google_calendar.py`, `google_calendar_fixtures.py`, `hubspot.py`, `resolution.py`, `slack.py`, `slack_fixtures.py`, `worker.py` |
| `hosted/jm_hosted/conservation` | `__init__.py`, `actor_api.py`, `api.py`, `budget.py`, `integration.py`, `partitions.py`, `schema.py` |
| `hosted/jm_hosted/db` | `__init__.py`, `migrate.py`, `models.py` |
| `hosted/jm_hosted/dream` | `__init__.py`, `enrichment.py`, `scheduler.py` |
| `hosted/jm_hosted/entities` | `__init__.py`, `contracts.py`, `entity_models.py`, `relationships.py` |
| `hosted/jm_hosted/events` | `__init__.py`, `inbox.py` |
| `hosted/jm_hosted/feedback` | `__init__.py`, `contracts.py`, `engine.py` |
| `hosted/jm_hosted/middleware` | `__init__.py`, `auth.py`, `body.py`, `errors.py`, `fence.py`, `request_log.py` |
| `hosted/jm_hosted/propagation` | `__init__.py`, `engine.py`, `router.py`, `rules.py`, `schema_027.py`, `worker.py` |
| `hosted/jm_hosted/regime` | `__init__.py`, `detector.py`, `integration.py`, `qualification.py` |
| `hosted/jm_hosted/routers` | `__init__.py`, `admin.py`, `auth.py`, `billing.py`, `brain.py`, `compat.py`, `connectors.py`, `counterfactual.py`, `dashboard.py`, `entities.py`, `entity_dream.py`, `entity_epochs.py`, `entity_importance.py`, `events.py`, `features.py`, `feedback.py`, `gate.py`, `health.py`, `jev.py`, `judgment.py`, `ledger.py`, `mcp.py`, `pricing.py`, `regime.py`, `register.py`, `score.py`, `spaces.py`, `temporal.py`, `tenants.py`, `usage.py`, `verify.py`, `webhooks.py` |
| `hosted/jm_hosted/safety` | `__init__.py`, `audit.py`, `entity_keys.py`, `hook_keys.py`, `zdr.py` |
| `hosted/jm_hosted/scoring` | `__init__.py`, `checkpoint.py`, `counterfactual.py`, `counterfactual_result.py`, `entity_factors.py`, `entity_importance.py`, `epochs.py`, `evidence.py`, `expressions.py`, `gate.py`, `graduation.py`, `jev_measure.py`, `judgment_capital.py`, `oracle.py`, `scorer_wrapper.py`, `transfer.py` |
| `hosted/jm_hosted/storage` | `__init__.py`, `database_url.py`, `entity_cache.py`, `entity_dream.py`, `entity_erasure.py`, `entity_hooks.py`, `entity_snapshot.py`, `erasure.py`, `flows.py`, `postgres.py`, `purge.py`, `schema.py`, `seal_legacy.py` |
| `hosted` | `pyproject.toml` |
| `hosted/tests` | `conftest.py`, `test_rl_deep.py` |
