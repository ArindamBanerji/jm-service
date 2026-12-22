# JM v3.7 release sweep

The candidate was exercised with synthetic tenants on loopback PostgreSQL, migrated SQLite, the in-memory adapter and Chromium. The deployed Railway configuration was checked separately. The Python module and HTTP-operation inventories give the denominators behind the coverage claims. [Coverage](v37_coverage.md) · [Screenshot inventory](v37_screenshot_inventory.md)

## Design drift

| Design item | Result | Evidence and consequence |
|---|---|---|
| 1. Demand, scan, ingest and review | MATCH | The four expertise routers share scoped policy and eligibility. An advisory issues into `expertise_hints`. Its review leaves primary learning off. Ordinary gate, transfer and feedback use primary records. |
| 2. ExtractorProtocol | MATCH | `scoring/extractor_adapters.py` defines format support, health and typed extraction. The service binds source and schema on a per-attempt adapter. |
| 3. Nine admission checks | MATCH | `scoring/adapter_admission.py` uses owner bindings, registered subjects, aliases, finite in-range complete vectors, confidence, source quality, cold eligibility and detached calibrated geometry. Equal action distances can rank highly for review while failing radius admission. |
| 4. Built-ins | MATCH | The registry exposes deterministic, structured_row and transcript_turn. The deterministic-v1 compatibility name resolves to the same implementation. |
| 5. Webhook and LLM | MATCH | Both validate structured, ordered, source-supported fields. The LLM confidence call receives numeric evidence and schema. Equal normalized multi-factor values set the review flag. Controlled transports exercise both adapters. |
| 6. Registry | MATCH | Durable credentials and registrations are scoped to tenant, space, registration and destination. The per-space binding is narrower than a tenant-global name catalog. |
| 7. Per-space configuration | MATCH | Policy revision, registered destinations, approved sources, retention terms and calibrated adapter revision gate each external dispatch. |
| 8. Security rules | MATCH | Resolution checks public addresses, pins the connection, retains TLS authority, disables redirects and bounds response bytes. Missing decryption material disables the affected adapter. Reviewers still need held-out data before approving a real provider. |
| 9. Validation contract | MATCH | Plugin output can remove unsupported evidence or lower confidence. Every surviving candidate goes through the same geometry and eligibility checks. |
| 10. BrainEngine and job types | DRIFT | Scan, expired-preview cleanup and seven-day archival are implemented. The design table also names cohort_alert, graduation_sweep, transfer_readiness and extraction_queue_drain. Cohorts and transfer are read-driven, graduation latches at verification, and the poller claims scans directly. These four names have no separately dispatched implementation. |
| 11. Operational guarantees | DRIFT | Scoped atomic claim, bounded attempts, leases, periodic recovery, tenant concurrency, expiry and a 30-second drain are implemented. Exactly-once applies to fenced database publication. A provider call may complete before its acknowledgement arrives. Ambiguous external attempts terminate and require reconciliation. |
| 12. Disabled mode | MATCH | Synchronous scan, billing and retention use ordinary expertise storage. Worker startup is gated, and paused tenant erasure relies on FK cascades for queue children. Rollout tests instrument SQL across startup, mixed-version replay, erasure and rollback. |

### Remaining design sections

| Design section | Result | Evidence |
|---|---|---|
| 1. Product and experiments | MATCH | The pipeline uses reviewed hints only for eligible cold entities. The historical experiment results are shown separately in the demo. This qualification did not rerun the six research experiments. |
| 5. Expert review | MATCH | The seeded workspace displays primary and advisory recommendations separately, with source, confidence, review status and advisory weight. Graduation suppresses stale advice. |
| 6. End-to-end flow | MATCH | Enabled scans enqueue, validate and publish under a lease. Owners select a preview for ingest. Human verification records a hint-only outcome. The default runs synchronously. |
| 7. Deployment | DRIFT | The API lifespan runs the engine in process. The design also describes a separate enterprise worker deployment. No separately qualified worker entry point was found. Migration 051 adds scope enforcement beyond the design sketch. |
| 8. Resolved questions | MATCH | Versioned space policy controls the confidence floor and graduation threshold. The common protocol, visible provenance, durable queue and encrypted external credentials implement D3 through D6. |

## Release findings and fixes

| Severity | Finding | Status | Change and evidence |
|---|---|---|---|
| P0 | A worker could transmit already-erased source material when an instance with the queue paused cleared the preview after the worker loaded it. | FIXED | The pre-send transaction checks the canonical preview status, payload and expiry together with current consent and lease ownership. A controlled provider test erases the preview between resolution and dispatch, and checks zero transmissions and zero provider charge. [Worker](../hosted/jm_hosted/brain_scans.py) |
| P1 | Deep readiness could return 200 for a stopped or unresponsive poller. | FIXED | Successful poll, maintenance and heartbeat timestamps plus live loop tasks determine readiness. Failed loops retry with bounded jitter. A stopped engine returns 503 with stage brain_engine. The ordinary liveness endpoint remains available. [Engine](../hosted/jm_hosted/brain_engine.py) · [Health](../hosted/jm_hosted/routers/health.py) |
| P1 | Paid readiness probes and synchronous external calls lacked a shared durable daily budget. | FIXED | The dispatch transaction charges a per-registration counter and an anonymous tenant total. Both adapter calls and uncached probes consume capacity. The global ceiling survives space deletion until UTC rollover. Cached probes cost zero. `JM_EXTRACTOR_TENANT_DAILY_CALLS` defaults to 1,000 and `JM_EXTRACTOR_REGISTRATION_DAILY_CALLS` to 100. Zero disables new attempts. Queued failures expose capacity_exhausted. [Counters](../hosted/jm_hosted/storage/extractor_registry.py) |
| P1 | A credential could rotate between loading a readiness adapter and sending its probe. | FIXED | After resolving the destination, the owner/consent/credential transaction compares the live registration identity and revision before allowing the outgoing request. [Readiness route](../hosted/jm_hosted/routers/extractors.py) |
| P1 | Cross-key plugin replay could conflate different calibration revisions or permit conflicting source-version content in synchronous mode. | FIXED | The ordinary scan row binds a short-lived source-version digest, content digest, effective context and bounded key aliases. Both modes check these under the space lock. Revocation and expiry clear the binding. Legacy in-flight rows retain same-content replay for their remaining TTL. [Replay](../hosted/jm_hosted/storage/expertise_intake.py) |
| P1 | Queue source and request-key rows independently recorded a tenant and space while the database enforced only the referenced job ID. | FIXED | Migration 051 enforces a composite FK to the parent job for both children, retaining cascade semantics. Its nullable replay field supports existing rows. [Migration](../hosted/migrations/versions/051_scan_scope.py) |
| P1 | The settings representation included configured exemption strings, which can be whole credentials. | FIXED | The exemption set is excluded from repr and str. A regression checks both representations. [Settings](../hosted/jm_hosted/config.py) |
| P1 | After a pooled PostgreSQL connection was closed while idle, an otherwise valid request could receive a database 503 on checkout. | FIXED | Product and erasure-journal PostgreSQL pools now validate a reused connection on checkout. Two database tests close their own idle backend and require the following query to succeed on a different backend. Interruptions after a transaction starts still surface to the caller. [Product pool](../hosted/jm_hosted/storage/postgres.py) · [Erasure journal](../hosted/jm_hosted/storage/erasure.py) |
| P2 | The transfer history pagination test assumed adjacent requests always receive distinct timestamps. | FIXED | The history and multiple-target tests now provide two ordered instants. This exercises chronological order deterministically on both backends while preserving the API tie breaker. [Transfer dashboard tests](../hosted/tests/test_transfer_dashboard.py) |
| P2 | Documentation and release metadata have different version boundaries. | OPEN | Hosted package and health default to 3.3.0. OpenAPI advertises 3.3.1. The version-contract tests pin those values. Release management should decide the package/API labels before publishing a v3.7 tag. |
| P2 | Runtime constants and job catalog differ from prototype examples. | OPEN | Polling, stale-lease and drain intervals are class defaults. BRAIN_MAX_CONCURRENT defaults to 3 and BRAIN_MAX_CONCURRENT_PER_TENANT to 1. Both accept 1–32. The effective per-tenant ceiling cannot exceed the global ceiling. The polling loop documents where PostgreSQL LISTEN/NOTIFY could lower wake-up latency. Align the four proposed job names and operational tuning documentation with the shipped scheduler. |
| P2 | The design describes first-use external probes and a standalone enterprise worker. | OPEN | Operators can probe an approved adapter and run the in-process engine. A first-use probe needs an explicit spend policy. A standalone worker needs its own lifecycle and deployment qualification. |
| P2 | Distributed provider cost cannot be inferred from a successful extraction. | OPEN | Call/token and byte caps bound work, but currency enforcement needs pricing for each approved provider and independent invoice reconciliation. |
| P2 | Coverage evidence has gaps. | OPEN | The coverage appendix identifies individual functions, error lines and routes without observed outcomes. Release sign-off must distinguish an exercised validation branch from a verified business outcome. |

## Architecture review cross-check

| Review finding | Shipped evidence or outstanding qualification |
|---|---|
| A1 unavailable adapter | Per-revision bounded readiness cache, sanitized adapter failures and no implicit fallback. Provider readiness is operator-triggered. Deep health tests JM storage, scoring and enabled worker liveness. The design also proposes automatic first-use readiness. That remains open because it requires a separately authorized and metered external call. |
| A2 repeat submission | Version/content/context checks and scoped, bounded aliases for plugin replay. Original receipt replay remains independently fenced. |
| A3 queued source custody · P0 | A short-lived encrypted source envelope lives in the ordinary preview. Jobs/archives carry references and operational metadata only. Enrollment and durable custody enable async reread even for inline submissions. This is the shipped interpretation of the design's reread requirement. |
| A4 spend and fan-out | Per-tenant worker slots, monthly tier reservation, daily attempted-call ceilings and bounded provider output. An upper bound in currency requires the operator's provider pricing. |
| A5 promotion · P2 | Real SQL rollout and rollback fixtures exist. A prospective staging canary remains an operator acceptance step. |
| A6 creatable subjects | An owner must enroll a subject. Extraction cannot invent a speaker/subject relationship. |
| A7 advisory weight · P2 | Pending eligible hints use max(0, 1 − n/T). Graduated or stale advice is suppressed. |
| A8 erasure · P0 | Dispatch and publication each have independent authorization/erasure checks. Explicit source or subject erasure invalidates derivatives. Already delivered bytes are subject to the provider agreement. |
| B1 / B2 / B2a · protocol and geometry | Both adapter axes pass the shared validation boundary. Missing or incompatible calibration abstains. R1 uncertainty ranks demand and cannot substitute for the distance-to-radius check. |
| B3 / B4 · isolation and replay | Ordinary and hint receipts have different persistent stores. Replaying a request key or source identity rechecks live visibility. Graduated historical results cannot reissue actionable advice. |
| B5 · configuration | Owner selects a versioned space policy. Model confidence can veto candidates. Sites still need pilot-specific calibration. |
| C1 / C2 · external content | Bounded pinned transport, structured output, independent confidence call, locator checking and evidence membership checks are exercised locally. Numeric plausibility alone cannot establish that a claim is true. |
| C3 / C4 · custody and recipient | Tenant/destination-bound encrypted credentials, revocation, declared region, retention and source consent. The owner must approve the actual external recipient. |
| D1 / D2 · operations and duplicates | Lease, heartbeat, reclaim, retry, archival and operator-visible degraded readiness. A terminal ambiguous provider attempt is recorded for reconciliation. |
| D3 / D4 · bounds and compatibility | BodyReader bounds the encoded request before extraction. The existing synchronous response is available, and async polling uses a stable scoped scan ID. |

All seven named Fable changes have code paths. A1 is the extractor protocol, A3 is periodic polling with the LISTEN/NOTIFY note and seven-day archival, A4 is the unique scoped scheduler deduplication key, B1 is pinned and bounded HTTPS, B2 is independent confidence scoring and uniform-value detection, B4 is the tenant claim limit, and C2 is claim-time heartbeat plus startup and periodic recovery.

## Repository audit

- The AST inventory reads 388 project Python source files under hosted, excluding virtual environments. It scans concrete public application definitions, catch clauses, formatted SQL candidates and test bodies. Counts and coverage limitations appear in the appendix.
- The SQL review separates fixed migration identifiers, validated schema names, and local test/diagnostic database setup from request values. Application data predicates use bound expressions. The literal search for credentials produced no hardcoded production credential in the audited Python sources. The exemption representation issue was found by inspecting serialization behavior.
- Every JM application router appears in both entry points. The standalone app's custom OpenAPI handler and the combined app's framework-served OpenAPI operation differ in implementation. The standalone dashboard also has compatibility aliases. After prefix normalization these differences leave no missing business operation. The route parity suite checks duplicate method/path pairs on the combined app.
- The production health endpoint returned 200. A read-only query of the active successful deployment snapshot confirmed that **all four dedicated test-key prefixes matched**. A separate check using the local PowerShell profile was inconclusive for that credential. No production writes were made.
- The Alembic chain is linear through `049_brain_jobs → 050_scan_envelopes → 051_scan_scope`. The runtime HEAD constant is `051_scan_scope`. Scoped children have a direct or composite FK path to the tenant. The new migration test inspects both child keys and their deletion behavior. Migration 051 also makes the child job's scope an enforced part of the relationship.
- The anonymous and unrecognized-credential tests enumerate every ordinary `/v1` method and require the auth-stage rejection. Registration, recovery, operator, billing-signature and public health paths have separate admission contracts. The scope is documented in the test. [Release regression tests](../hosted/tests/test_v37_sweep.py) · [Rejection and recovery tests](../hosted/tests/test_v37_recovery_paths.py)

| Hosted source scan | Result |
|---|---|
| TODO/FIXME/HACK markers, bare except, empty test bodies | Zero in the project Python inventory. |
| Missing annotations | Zero on concrete public application functions and methods in the AST inventory. The count excludes tests and private functions. |
| Runtime constants | 67 module-level uppercase assignments flagged for inspection. Wire limits, schema bounds and operational tunables have different purposes. The new spend and concurrency settings are documented above. |
| Dynamic SQL | 37 expression candidates including migrations, probes and tests. Runtime migration expressions choose fixed dialect-specific fragments. PostgreSQL schema selection accepts the fixed JM schema. |
| Migrations | One root, one head, 52 revisions including 051. SQLite and PostgreSQL migration tests exercise upgrade and downgrade. |
| Middleware and auth | Shared admission in both deployment modes, plus endpoint-specific owner/verifier and tenant scope checks. Public, signature-authenticated and operator endpoints are audited separately from tenant admission. |

## Added test coverage

| New suite | Cases | Behaviors |
|---|---:|---|
| [Release regressions](../hosted/tests/test_v37_sweep.py) | 24 | Dispatch after erasure, probe budgets, alias replay and source conflicts, spend after deletion, stale worker and scheduler health, protected API inventory, audit and dashboard scope. |
| [Error recovery](../hosted/tests/test_v37_recovery_paths.py) | 23 | Database disconnect recovery, invalid and stale credential rotations, missing registrations, unenrolled, duplicate and oversize sources, invalid review and subsequent correction, credential rotation before health dispatch, exhausted budget before reservation, migrated FK scope. |
| [Endpoint outcomes](../hosted/tests/test_v37_endpoint_coverage.py) | 14 | Agent listing, gate and importance, public OpenAPI, stale-schema readiness, map readback, epoch and dream listings, connector sync/status/candidate isolation, upgrade options, paid ledger alias, qualification aliases, feedback enablement, webhook delivery and deactivation. |

The public-function table gives the number of distinct new cases that reached each module. The HTTP table counts successful and rejected outcomes separately. The final row count includes the parameterized memory and durable variants.

## Browser evidence

There are **54 product captures and 108 demo captures**. The requested prose counts conflict with the width/theme matrix. All nine product views, all 17 actual brain tabs and the expert demo were captured at 375, 768 and 1440 pixels in both themes. The captures use a 900-pixel viewport height. The seed includes recent receipts, a chain, an active cohort alert, an established control and an actionable cold-subject hint. The expert demo capture shows the clinical feedback layer after scoring, with its review controls visible. Password fields were masked. [All 162 filenames and verified dimensions](v37_screenshot_inventory.md)

## How the checks ran

The uninstrumented hosted gate used `python -m pytest hosted/tests/ -v --timeout=120` with a disposable migrated PostgreSQL database, an independent SQLite withdrawal journal, a loopback Uvicorn service and a synthetic exempt tenant. The service, recovery and PostgreSQL opt-in fixtures were enabled. The branch pass used pytest-cov call-phase contexts plus focused reruns for changed modules. HTTP instrumentation retained only test ID, method, canonical route and response status. The browser seed ran against local services. External extractor tests used controlled transports.

## Verification and release decision

| Check | Final result |
|---|---|
| Hosted regression | **1,800 passed, 0 failed, 1 skipped** in 2042.62 seconds. R9 had 1,739 passing cases and the same delegated DLJ withdrawal test. The 61 new cases all passed. |
| Independent checks | TB-1 fast passed 80/80 in 208.44 seconds. The final full run also passed all 80 TB-1 cases and all four PostgreSQL security stress cases. The separate root suite passed 31/31. |
| Measured functions and routes | 788/836 concrete public application functions entered during pytest call phases. All 192 normalized HTTP operations had at least two observed tests and at least one 2xx. The three operations with only successful responses were public OpenAPI and the two pricing endpoints. |
| Error and guard coverage | 636 explicit raise sites and 118 exception-handler entries lacked call-phase hits. The appendix identifies 109 unobserved guard branches, including eligibility and authorization. These counts overlap and exclude separate server processes. |
| Types and frontend | Mypy passed on all 20 changed Python files. TypeScript checking and the production frontend build passed. |
| Schema and routing | One Alembic head, 051_scan_scope. The runtime constant matches. SQLite and PostgreSQL migration checks passed. All business operations mount in both apps. |
| Artifacts and whitespace | 162 JPEGs decoded at the expected dimensions. Each light/dark pair differs. Git whitespace checks passed. |

The diagnostic branch-coverage run encountered 44 TB-1 setup errors and one concurrent-score failure with database 503s. A subsequent pre-hardening run had one 503 during the privacy stress case. Both previous harnesses also encountered a closed idle PostgreSQL connection on teardown. With the checkout safeguard, all TB-1 and security stress cases passed. The default-mode full run then had 1,799 passed, one delegated skip and one failure in a chronological pagination assertion. The test now supplies two distinct transfer instants so the operating system clock cannot give both writes the same timestamp. The final full run used the TB-1 fast fixture mode on a fresh loopback database. The two dedicated reconnect tests directly establish idle-session recovery. The earlier 503s do not individually establish when each connection closed.

**Release recommendation: HOLD the v3.7 tag under the requested exhaustive security and recovery coverage criterion.** The hosted regression, endpoint test minimum and build gates passed. For tag sign-off, exercise the reachable outstanding custody, lease, authorization and recovery paths and distinguish unreachable defensive guards in the coverage appendix. Decide whether the four proposed scheduler jobs, standalone worker and first-use probes are in v3.7 scope, then align the release labels. A deterministic-only staging canary can use the current opt-in controls. Production provider enablement still requires separately approved calibration, recipient terms and spend limits.

The sweep is based on commit `4ff35dc`. The deployment check was read-only.
