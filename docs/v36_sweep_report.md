# JM v3.6 pre-release sweep

**Evidence date** — 21 December 2026. The Railway baseline was `817d1148476a341ddc7f76409c2ea12e11324814`. The locally tested source candidate is `fe33f7fecc7aef665abcbc313e620e0a425256c7`. It includes the per-test screenshot isolation. The credential removal, pagination fixes and screenshots are in `4dea085`; `b1d787d` fixes scenario capture configuration and review restoration timing. Commit `2308a21` includes the DU-34 and DU-56 demo sources that were present in the initial working tree. The candidate also contains the hardening changes, regression tests and screenshots.

## Production verification

The redeployment preserved the six existing exemption entries and added the four authorized test prefixes. The effective setting contained ten entries. Deployment status, deployed SHA and each test key's exemption passed preflight. Railway TB-1 passed **80/80 in 241.87 seconds** with `--fast`, 58.13 seconds inside the five-minute target. The dedicated-tenant create → score → verify → delete smoke passed in **1.70 seconds**. The queue, verification stats and scorer diagnostics each returned HTTP 200 for the test space. After testing, a fresh space listing for each of the four dedicated tenants returned empty. Cleanup used only those tenants' credentials.

**Production migration evidence accepted by the release owner.** The deployed `GET /jm/health` returned HTTP 200 with `status: ok`. The durable-store handler executes `SELECT version_num FROM jm.jm_alembic_version` for the JM PostgreSQL schema and compares its single result with the application's `HEAD`, `043_scorer_type`. A different revision or a database error produces HTTP 503. This confirms the deployed revision. There was no public Postgres TCP proxy and the project token received `Unauthorized` for the private Railway CLI tunnel. No independent SQL session was established. The release owner accepted the health-handler evidence. See [health.py](../hosted/jm_hosted/routers/health.py#L21) and [schema.py](../hosted/jm_hosted/storage/schema.py).

Tests that create database schemas, swap application state or inject pool failures ran locally. Sending those procedures to a shared production database would exceed the four-tenant authorization. Browser captures used a local seeded service. A Railway HTTP result is reported only for requests actually sent there.

## Design findings and fixes

| Priority | Finding and user impact | Change and verification |
|---|---|---|
| P0 · release gate | Unresolved merge markers in the version test prevented pytest from collecting the hosted suite. | Restored the product version assertions in [test_product_version.py](../hosted/tests/test_product_version.py). Verified full collection. |
| P0 · credential exposure | The separate expert demo shipped a reusable credential and inserted it in offline error messages. Its browser tests required both behaviors. | Removed the credential from [expert.html](../experiments/je-demo/expert.html). Users now enter their own credential in a masked form. Successful admission clears the field. The page keeps the active credential in memory and excludes it from error messages and persisted state. After reload, it restores the cached review only after the API confirms the space. Updated expert and policy browser fixtures to supply synthetic credentials. The historical key was in `experiments/je-demo/expert.html:1924` at `817d114`. Its owner must revoke it or confirm it was already inactive. Its value is omitted from this report. |
| P1 | Team feedback history accepted an offset but returned page one repeatedly. SQLite could return timestamps without a UTC designator. | Applied the offset to both memory and database paths, retained the durable tie-breaker and normalized SQLite UTC on read in [routers/feedback.py](../hosted/jm_hosted/routers/feedback.py#L326) and [feedback/engine.py](../hosted/jm_hosted/feedback/engine.py#L189). Regression reads two distinct pages and the empty terminal page on both stores. |
| P1 | Transfer history loaded the entire incoming and outgoing history. Large histories also multiplied the cost of looking up recipient gate state. | [routers/transfer.py](../hosted/jm_hosted/routers/transfer.py#L210) defaults to 50 entries per direction, bounds the limit at 200, supports offset and returns the next offset. Incoming lifetime count and revert IDs are preserved. Database pages use stable timestamp and ID ordering. Both stores return UTC timestamps. Tests check both directions and both stores. |
| P1 | The demo displayed the entire tenant credential while the operator entered it. The primary connection and the field demo could also select different deployments. | Masked the input and honored the deployment-provided `jm-api-base` meta value in [brain.html](../experiments/je-demo/brain.html) and [field-demos.js](../experiments/je-demo/field-demos.js). A real browser connects to the configured local service while remote HTTPS is disabled. |
| P2 · fixed | The scenario screenshot runner rewrote a JavaScript declaration to select the test host. After the demo gained configurable routing, the replacement silently stopped working. An offline regression caught the failed gate fetch. | Changed [scenario_screenshots.py](../experiments/je-demo/scenario_screenshots.py) to set the same escaped HTML configuration used by the demo. The expert browser suite also releases its synchronous Playwright context after its module and waits for connection before attempting a restored review. Four DU-12 browser checks now write incidental PNGs to per-test directories. A Windows file-write failure on the shared tracked screenshot exposed the collision risk. |
| P2 · fixed | Duplicate pytest fixture and option definitions made behavior depend on which definition appeared last. The tenant-purge test did not populate the new owned tables for target and survivor tenants. | Removed the shadowed definitions in [conftest.py](../hosted/tests/conftest.py). Seeded decision chains, propagation records and transfers in [test_tenant_purge.py](../hosted/tests/test_tenant_purge.py). The purge/replay regression now exercises those rows. |
| P2 · fixed | Onboarding's local API announced its bound port before it could accept requests. | Increased the bounded readiness poll in [onboarding.spec.ts](../jm-frontend/tests/onboarding.spec.ts#L31). The poll still requires an authenticated HTTP 200. |

## Feature and cross-cutting audit

| Surface | Contract and evidence | Residual risk |
|---|---|---|
| F1 decision chaining | Chain creation validates mappings, checks for cycles and serializes graph writes. List uses grouped propagation counts. The log uses a limit. Final verification is the propagation trigger. Receipt-linked events and nested transactions protect the source decision if a target fails. Opposite-edge and duplicate-verify concurrency tests exist. | Active edge lists have no public page cursor. |
| F2 policy routing | The per-tenant interval uses an inclusive start and exclusive end. Tenant locking serializes overlapping policy edits. The score commit tail rechecks the route. Explicit scoring remains available. Legacy undated spaces are fallbacks and ambiguity returns 409. The integration suite alternates both boundary dates concurrently. | Calendar dates are ISO dates, independently of UTC timestamp serialization. |
| F3 cohort monitor | SQL joins final observations and aggregates rollups before Python grouping. Category, tag and agent reads scope the base query to tenant and space. A stale agent in a recipient has a separate history from its donor. | Unpaged group/alert responses and detailed all-history agent reads still grow with cardinality. |
| F4 transfer dashboard | Readiness and preview read a consistent snapshot. Apply/rollback and overwrite checks have durable tests. History now has bounded pages and preserves deleted recipients. An incompatible GLVQ target produces a clear refusal. | Recipient gate reads still scale with distinct targets on a page. |
| R1 uncertainty | New receipts retain issuance uncertainty in score JSON. Legacy receipts derive it from ranked distances. The SQL queue filters final and ACT receipts before sorting and limiting. Owner/verifier checks precede access to factors. Division-by-zero statistics are nullable. | Sorting historical JSON scores can incur a database sort. Benchmark before adding an expression index. |
| R2 GLVQ | Diagnostics stream rows in chunks of 256 and accumulate online variance. Switches reset the gate within a transaction. A score in flight across a change is rejected before it can contribute evidence. Transfer requires compatible geometry. | Diagnostics hold a read snapshot while scanning history. Duration grows with history. |
| Product shell and operator pages | The provider uses `VITE_API_BASE` or same-origin `/jm/v1`. Dashboard, detail, expert, settings and onboarding have browser suites. Coverage includes section failures, retries, direct hashes, correction conflicts and navigation. New tests retain the selected gate through reload and use keyboard navigation at all three widths. | The separate `/spaces` index still displays the pre-existing placeholder. Individual space detail routes work. |
| Brain demos | Chain, policy, cohort, transfer, scenario and comparison tabs have fixture-backed browser flows. The screenshot runner waits for seeded data and a mid-run comparison chart. The base override comes from page configuration. | The default comparison chart requires its CDN unless a local Chart.js asset is provided to the runner. |

The role-matrix test checks all six feature read surfaces with an owner and without credentials. An unauthenticated request receives 401. An authenticated verifier receives 403 on owner-only scorer, transfer, chain and policy mutations. Unknown spaces return 404 on scoped reads. Invalid shapes and query parameters return 422, and overlap, unconfirmed overwrite and conflicting final outcomes use 409. Transfer preview deliberately returns 403 when a specified target belongs to another tenant. Its existing test enforces that contract.

### B1–B6 checks and backlog

- **B1 · clocks.** The AST scan found 111 `datetime.now(timezone.utc)` calls in 155 hosted application files, one in migrations and 162 in hosted tests. Every detected `datetime.now` call supplied UTC. No bare `except:` or `datetime.utcnow()` matched in the hosted application or migrations. SQLite datetime columns lose timezone metadata. Their UTC storage origin justifies restoration at read boundaries. Named-zone conversion also explicitly handles ambiguous local times. Verification permits a five-second receipt skew and a 24-hour future tolerance. A grossly future observation still returns 422 by design. See [timing.py](../hosted/jm_hosted/timing.py).
- **B2 · database.** Reviewed interval locks, chain joins, diagnostic streaming, receipt filtering and transfer history pages. The migration adds source/time indexes for transfer and chain history, a recipient index for edges, a space/agent/issuance-time index for cohorts, and a reviewer-history index for expert reads. Policy revalidation uses a bound space parameter. Migration SQL interpolates internal schema/dialect expressions. P2 follow-up: batch distinct-recipient gate lookups, and measure the longest diagnostic read snapshot under production cardinality.
- **B3 · races.** Existing tests exercise concurrent finalization, opposite graph edges, overlapping policy writers and an in-flight scorer switch. New integration scenarios verify target isolation and scoring across a policy boundary. Live destructive race or database fault injection was outside the authorized production test surface.
- **B4 · growth.** Transfer pages now have a hard upper bound. P2 follow-up: add compatible pagination for cohort group and alert lists, stream or bin detailed cohort timelines, and benchmark longer histories. The bounded-time SQLite query and index-plan test passed with both 100 agents/1,000 decisions and 200 agents/2,000 decisions.
- **B5 · topology.** Both entry points call the shared hosted admission function. Railway supplies the `/jm` mount prefix. Credential normalization, rate exemption and database-error mapping are downstream of that call. Combined-app static/DLJ routing and the local dashboard compatibility alias are topology differences.
- **B6 · configuration.** `JM_COHORT_DROP_PP` defaults to 10 percentage points, `JM_COHORT_STALE_DAYS` to 7, and `JM_COHORT_BASELINE_DAYS` to 30. The profile scorer remains the default. Tests use explicit settings for disposable databases and services. P3 follow-up: consolidate environment references, endpoint docstrings and timestamp serialization conventions. Displayed component/package versions should be reviewed when setting the release version. Base Docker images still use mutable major-version tags, so exact image reproduction also requires recording the release image digest.

## Test gap analysis

[Cross-feature and recovery tests](../hosted/tests/test_integration_v36.py) exercise actual hosted routes. INT-01 compares receipt uncertainty after a chain supplies a changed factor. INT-02 checks agent counts on each routed space. INT-03 compares GLVQ queue values with returned distances. INT-04 checks incompatible transfer geometry. INT-05 attributes stale alerts to the three agents in the recipient. INT-06 runs scoring, verification, feedback, gate qualification and recipient cold-start. INT-07 propagates after changing target scorer. INT-08 alternates ten routed requests across the boundary with concurrent workers. Additional tests cover database pool recovery for all six release features, feedback pagination on both stores, a durable owner/verifier access matrix, and route/method parity.

| Backend feature suite | Initial collected | Added coverage |
|---|---:|---|
| Chains | 50 | INT-01/05/07 and pool recovery |
| Policy routing | 41 | INT-02/05/08 and pool recovery |
| Cohorts | 42 | One new 200-agent volume case, INT-02/05/06 and pool recovery |
| Transfer dashboard | 31 | Two additional pagination tests, INT-04/06 and pool recovery |
| Uncertainty | 34 | INT-01/03/06 and pool recovery |
| GLVQ | 29 | INT-03/04/07 and pool recovery |

The product adds three browser cases in [release-workspace.spec.ts](../jm-frontend/tests/release-workspace.spec.ts). The demo adds a browser connection/credential presentation test and a static credential regression in [test_v36_browser_contracts.py](../experiments/je-demo/tests/test_v36_browser_contracts.py). Controlled database failures and endpoint fixtures are local tests. The remote test key list grants access to one space per tenant and cannot stand in for same-tenant multi-space scenarios.

## Migration chain

Alembic found **44 linear revisions**, with a single head matching [the application constant](../hosted/jm_hosted/db/migrate.py#L8). Every revision's parent matched the immediately preceding revision. The release tail is `037_decision_chains → 038_policy_dates → 039_cohort_index → 040_transfer_log → 041_space_created_at → 042_expert_reviews → 043_scorer_type`. Revision 042 belongs to expert reviews. The scorer migration is 043. A fresh SQLite upgrade returned exactly one version row containing `043_scorer_type`. SQLite emitted its known SQLAlchemy expression-index reflection warning. The production check is recorded above.

<details>
<summary>All 44 migration scripts in upgrade order</summary>

[000_jm_schema](../hosted/migrations/versions/000_jm_schema.py) · [001_spaces](../hosted/migrations/versions/001_spaces.py) · [002_decisions](../hosted/migrations/versions/002_decisions.py) · [003_webhooks](../hosted/migrations/versions/003_webhooks.py)
[004_usage](../hosted/migrations/versions/004_usage.py) · [005_data_safety](../hosted/migrations/versions/005_data_safety.py) · [006_checkout_intents](../hosted/migrations/versions/006_checkout_intents.py) · [007_ledger_snapshot](../hosted/migrations/versions/007_ledger_snapshot.py)
[008_billing_guardrails](../hosted/migrations/versions/008_billing_guardrails.py) · [009_ledger_advisory_fence](../hosted/migrations/versions/009_ledger_advisory_fence.py) · [010_self_serve_auth](../hosted/migrations/versions/010_self_serve_auth.py) · [011_c6_plans](../hosted/migrations/versions/011_c6_plans.py)
[012_evidence_policy](../hosted/migrations/versions/012_evidence_policy.py) · [013_space_deletion](../hosted/migrations/versions/013_space_deletion.py) · [014_ip_allowlist](../hosted/migrations/versions/014_ip_allowlist.py) · [015_log_drain](../hosted/migrations/versions/015_log_drain.py)
[016_gate_window_index](../hosted/migrations/versions/016_gate_window_index.py) · [017_billing_reconciliation](../hosted/migrations/versions/017_billing_reconciliation.py) · [018_tenant_admission](../hosted/migrations/versions/018_tenant_admission.py) · [019_hosted_operations](../hosted/migrations/versions/019_hosted_operations.py)
[020_entities](../hosted/migrations/versions/020_entities.py) · [021_entity_crud](../hosted/migrations/versions/021_entity_crud.py) · [022_entity_scoring](../hosted/migrations/versions/022_entity_scoring.py) · [023_agent_attribution](../hosted/migrations/versions/023_agent_attribution.py)
[024_entity_epochs](../hosted/migrations/versions/024_entity_epochs.py) · [025_entity_dream](../hosted/migrations/versions/025_entity_dream.py) · [026_entity_dependencies](../hosted/migrations/versions/026_entity_dependencies.py) · [027_jm_v3_propagation](../hosted/migrations/versions/027_jm_v3_propagation.py)
[028_agent_registry](../hosted/migrations/versions/028_agent_registry.py) · [029_tenant_conservation](../hosted/migrations/versions/029_tenant_conservation.py) · [030_connectors](../hosted/migrations/versions/030_connectors.py) · [031_feedback](../hosted/migrations/versions/031_feedback.py)
[032_regime](../hosted/migrations/versions/032_regime.py) · [033_judgment_capital_graduation](../hosted/migrations/versions/033_judgment_capital_graduation.py) · [034_cross_domain_transfer](../hosted/migrations/versions/034_cross_domain_transfer.py) · [035_entity_erasure_barriers](../hosted/migrations/versions/035_entity_erasure_barriers.py)
[036_brain_records](../hosted/migrations/versions/036_brain_records.py) · [037_decision_chains](../hosted/migrations/versions/037_decision_chains.py) · [038_policy_dates](../hosted/migrations/versions/038_policy_dates.py) · [039_cohort_index](../hosted/migrations/versions/039_cohort_index.py)
[040_transfer_log](../hosted/migrations/versions/040_transfer_log.py) · [041_space_created_at](../hosted/migrations/versions/041_space_created_at.py) · [042_expert_reviews](../hosted/migrations/versions/042_expert_reviews.py) · [043_scorer_type](../hosted/migrations/versions/043_scorer_type.py)

</details>

## Source review inventory

Feature commit manifests identify the source, test and configuration files below. The final column records the check applied to that type of file. Endpoint docstring gaps are P3. This inventory excludes generated bundles and archival screenshots.

| File | Changed by | Check |
|---|---|---|
| [combined_app.py](../combined_app.py) | Cohorts, Decision chaining, GLVQ, Shell, Transfer, Uncertainty | 9 functions checked for parse, exception and time patterns |
| [experiments/je-demo/brain.html](../experiments/je-demo/brain.html) | Chain and policy demos, Cohorts, Decision chaining, Transfer | Demo/browser surface scanned for configured roots and embedded credentials |
| [experiments/je-demo/du56-api.js](../experiments/je-demo/du56-api.js) | Cohort/transfer and scenario/comparison demos | Demo/browser surface scanned for configured roots and embedded credentials |
| [experiments/je-demo/du56-comparison.js](../experiments/je-demo/du56-comparison.js) | Cohort/transfer and scenario/comparison demos | Demo/browser surface scanned for configured roots and embedded credentials |
| [experiments/je-demo/du56-scenarios.js](../experiments/je-demo/du56-scenarios.js) | Cohort/transfer and scenario/comparison demos | Demo/browser surface scanned for configured roots and embedded credentials |
| [experiments/je-demo/du56.css](../experiments/je-demo/du56.css) | Cohort/transfer and scenario/comparison demos | Layout and theme exercised through browser captures |
| [experiments/je-demo/du56.js](../experiments/je-demo/du56.js) | Cohort/transfer and scenario/comparison demos | Demo/browser surface scanned for configured roots and embedded credentials |
| [experiments/je-demo/expert.html](../experiments/je-demo/expert.html) | Policy versions | Demo/browser surface scanned for configured roots and embedded credentials |
| [experiments/je-demo/field-demos.css](../experiments/je-demo/field-demos.css) | Cohort/transfer and scenario/comparison demos | Layout and theme exercised through browser captures |
| [experiments/je-demo/field-demos.js](../experiments/je-demo/field-demos.js) | Cohort/transfer and scenario/comparison demos | Demo/browser surface scanned for configured roots and embedded credentials |
| [experiments/je-demo/seed_du34.py](../experiments/je-demo/seed_du34.py) | Cohort/transfer and scenario/comparison demos | 2 functions checked for parse, exception and time patterns |
| [experiments/je-demo/tests/demo_host.py](../experiments/je-demo/tests/demo_host.py) | Cohort/transfer and scenario/comparison demos | 1 test definitions (before parametrization) |
| [experiments/je-demo/tests/test_du12.py](../experiments/je-demo/tests/test_du12.py) | Chain and policy demos | 22 test definitions (before parametrization) |
| [experiments/je-demo/tests/test_du34.py](../experiments/je-demo/tests/test_du34.py) | Cohort/transfer and scenario/comparison demos | 21 test definitions (before parametrization) |
| [experiments/je-demo/tests/test_du56.py](../experiments/je-demo/tests/test_du56.py) | Cohort/transfer and scenario/comparison demos | 23 test definitions (before parametrization) |
| [hosted/jm_hosted/auth.py](../hosted/jm_hosted/auth.py) | Admin and onboarding | 6 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/config.py](../hosted/jm_hosted/config.py) | Cohorts | 4 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/conservation/actor_api.py](../hosted/jm_hosted/conservation/actor_api.py) | GLVQ | 6 endpoint functions; docstring follow-up at lines 62, 111, 131, 173, 249, 333 |
| [hosted/jm_hosted/db/migrate.py](../hosted/jm_hosted/db/migrate.py) | Cohorts, Expert panel, GLVQ, Policy versions, Transfer | 2 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/db/models.py](../hosted/jm_hosted/db/models.py) | Cohorts, Dashboard and detail, Decision chaining, GLVQ, Policy versions, Transfer | 0 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/feedback/contracts.py](../hosted/jm_hosted/feedback/contracts.py) | Dashboard and detail, Expert panel | 0 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/feedback/engine.py](../hosted/jm_hosted/feedback/engine.py) | Dashboard and detail, Expert panel, GLVQ | 22 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/feedback/reviews.py](../hosted/jm_hosted/feedback/reviews.py) | Expert panel | 7 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/main.py](../hosted/jm_hosted/main.py) | Cohorts, Decision chaining, GLVQ, Transfer, Uncertainty | 11 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/middleware/fence.py](../hosted/jm_hosted/middleware/fence.py) | Policy versions | 3 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/models.py](../hosted/jm_hosted/models.py) | Admin and onboarding, Dashboard and detail, Decision chaining, GLVQ, Policy versions, Uncertainty | 3 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/policy.py](../hosted/jm_hosted/policy.py) | Admin and onboarding, Dashboard and detail, Policy versions | 11 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/routers/chains.py](../hosted/jm_hosted/routers/chains.py) | Decision chaining | 4 endpoint functions; docstring follow-up at lines 131, 164, 191, 208 |
| [hosted/jm_hosted/routers/cohorts.py](../hosted/jm_hosted/routers/cohorts.py) | Cohorts | 3 endpoint functions; docstring follow-up at lines 169, 207, 225 |
| [hosted/jm_hosted/routers/compat.py](../hosted/jm_hosted/routers/compat.py) | Decision chaining | 1 endpoint functions; docstring follow-up at lines 18 |
| [hosted/jm_hosted/routers/dashboard.py](../hosted/jm_hosted/routers/dashboard.py) | Dashboard and detail, GLVQ | 16 endpoint functions; docstring follow-up at lines 235, 252, 259, 266, 479, 505, 530, 544, 590, 596, 614, 620, 684, 692, 751, 769 |
| [hosted/jm_hosted/routers/diagnostics.py](../hosted/jm_hosted/routers/diagnostics.py) | GLVQ | 1 endpoint functions; docstring follow-up at lines 86 |
| [hosted/jm_hosted/routers/entities.py](../hosted/jm_hosted/routers/entities.py) | Decision chaining | 15 endpoint functions; docstring follow-up at lines 206, 269, 298, 324, 335, 369, 386, 404, 441, 454, 479, 500, 523, 539, 561 |
| [hosted/jm_hosted/routers/entity_importance.py](../hosted/jm_hosted/routers/entity_importance.py) | GLVQ | 1 endpoint functions, all documented |
| [hosted/jm_hosted/routers/features.py](../hosted/jm_hosted/routers/features.py) | Transfer | 7 endpoint functions; docstring follow-up at lines 38, 52, 61, 73, 79, 85, 95 |
| [hosted/jm_hosted/routers/feedback.py](../hosted/jm_hosted/routers/feedback.py) | Dashboard and detail, Expert panel, GLVQ, Uncertainty | 6 endpoint functions; docstring follow-up at lines 267, 280, 291, 305, 327, 358 |
| [hosted/jm_hosted/routers/ledger.py](../hosted/jm_hosted/routers/ledger.py) | Dashboard and detail | 1 endpoint functions; docstring follow-up at lines 83 |
| [hosted/jm_hosted/routers/score.py](../hosted/jm_hosted/routers/score.py) | Cohorts, Decision chaining, Policy versions, Transfer | 2 endpoint functions; docstring follow-up at lines 32, 37 |
| [hosted/jm_hosted/routers/spaces.py](../hosted/jm_hosted/routers/spaces.py) | Dashboard and detail, Decision chaining, GLVQ, Policy versions, Transfer | 9 endpoint functions; docstring follow-up at lines 41, 179, 203, 308, 382, 398, 410, 438 |
| [hosted/jm_hosted/routers/transfer.py](../hosted/jm_hosted/routers/transfer.py) | GLVQ, Transfer | 3 endpoint functions; docstring follow-up at lines 144, 153 |
| [hosted/jm_hosted/routers/uncertainty.py](../hosted/jm_hosted/routers/uncertainty.py) | Uncertainty | 2 endpoint functions, all documented |
| [hosted/jm_hosted/routers/usage.py](../hosted/jm_hosted/routers/usage.py) | Admin and onboarding | 1 endpoint functions; docstring follow-up at lines 19 |
| [hosted/jm_hosted/routers/verify.py](../hosted/jm_hosted/routers/verify.py) | Decision chaining, Expert panel, GLVQ, Transfer | 1 endpoint functions; docstring follow-up at lines 34 |
| [hosted/jm_hosted/routers/webhooks.py](../hosted/jm_hosted/routers/webhooks.py) | Admin and onboarding | 5 endpoint functions; docstring follow-up at lines 88, 112, 140, 167 |
| [hosted/jm_hosted/safety/audit.py](../hosted/jm_hosted/safety/audit.py) | GLVQ | 9 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/scoring/checkpoint.py](../hosted/jm_hosted/scoring/checkpoint.py) | GLVQ | 3 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/scoring/cohort.py](../hosted/jm_hosted/scoring/cohort.py) | Cohorts | 7 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/scoring/entity_importance.py](../hosted/jm_hosted/scoring/entity_importance.py) | GLVQ | 10 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/scoring/oracle.py](../hosted/jm_hosted/scoring/oracle.py) | Cohorts | 1 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/scoring/scorer_wrapper.py](../hosted/jm_hosted/scoring/scorer_wrapper.py) | GLVQ | 6 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/scoring/transfer.py](../hosted/jm_hosted/scoring/transfer.py) | GLVQ, Transfer | 16 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/scoring/transfer_analytics.py](../hosted/jm_hosted/scoring/transfer_analytics.py) | GLVQ, Transfer | 2 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/scoring/uncertainty.py](../hosted/jm_hosted/scoring/uncertainty.py) | Uncertainty | 1 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/storage/decision_chaining.py](../hosted/jm_hosted/storage/decision_chaining.py) | Decision chaining | 7 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/storage/entity_binding.py](../hosted/jm_hosted/storage/entity_binding.py) | Decision chaining | 1 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/storage/flows.py](../hosted/jm_hosted/storage/flows.py) | Dashboard and detail, Decision chaining, Expert panel, GLVQ, Policy versions, Transfer | 28 functions checked for parse, exception and time patterns |
| [hosted/jm_hosted/storage/postgres.py](../hosted/jm_hosted/storage/postgres.py) | Dashboard and detail, Decision chaining, Policy versions | 39 functions checked for parse, exception and time patterns |
| [hosted/migrations/versions/037_decision_chains.py](../hosted/migrations/versions/037_decision_chains.py) | Policy versions | Revision linkage and fresh upgrade |
| [hosted/migrations/versions/038_policy_dates.py](../hosted/migrations/versions/038_policy_dates.py) | Policy versions | Revision linkage and fresh upgrade |
| [hosted/migrations/versions/039_cohort_index.py](../hosted/migrations/versions/039_cohort_index.py) | Cohorts | Revision linkage and fresh upgrade |
| [hosted/migrations/versions/040_transfer_log.py](../hosted/migrations/versions/040_transfer_log.py) | Transfer | Revision linkage and fresh upgrade |
| [hosted/migrations/versions/041_space_created_at.py](../hosted/migrations/versions/041_space_created_at.py) | Dashboard and detail | Revision linkage and fresh upgrade |
| [hosted/migrations/versions/042_expert_reviews.py](../hosted/migrations/versions/042_expert_reviews.py) | Expert panel | Revision linkage and fresh upgrade |
| [hosted/migrations/versions/043_scorer_type.py](../hosted/migrations/versions/043_scorer_type.py) | GLVQ | Revision linkage and fresh upgrade |
| [hosted/pyproject.toml](../hosted/pyproject.toml) | GLVQ | Build and configuration surface |
| [hosted/tests/test_chains.py](../hosted/tests/test_chains.py) | Decision chaining | 21 test definitions (before parametrization) |
| [hosted/tests/test_chains_pw.py](../hosted/tests/test_chains_pw.py) | Decision chaining | 15 test definitions (before parametrization) |
| [hosted/tests/test_cohorts.py](../hosted/tests/test_cohorts.py) | Cohorts | 25 test definitions (before parametrization) |
| [hosted/tests/test_cohorts_pw.py](../hosted/tests/test_cohorts_pw.py) | Cohorts | 18 test definitions (before parametrization) |
| [hosted/tests/test_dashboard.py](../hosted/tests/test_dashboard.py) | Dashboard and detail | 9 test definitions (before parametrization) |
| [hosted/tests/test_expert_reviews.py](../hosted/tests/test_expert_reviews.py) | Expert panel | 4 test definitions (before parametrization) |
| [hosted/tests/test_feedback.py](../hosted/tests/test_feedback.py) | Dashboard and detail | 19 test definitions (before parametrization) |
| [hosted/tests/test_feedback_persistence.py](../hosted/tests/test_feedback_persistence.py) | Dashboard and detail, Expert panel | 8 test definitions (before parametrization) |
| [hosted/tests/test_glvq_selection.py](../hosted/tests/test_glvq_selection.py) | GLVQ | 19 test definitions (before parametrization) |
| [hosted/tests/test_ledger.py](../hosted/tests/test_ledger.py) | Dashboard and detail | 6 test definitions (before parametrization) |
| [hosted/tests/test_overlap_fix.py](../hosted/tests/test_overlap_fix.py) | Admin and onboarding | 7 test definitions (before parametrization) |
| [hosted/tests/test_policy_routing.py](../hosted/tests/test_policy_routing.py) | Admin and onboarding, Dashboard and detail, Policy versions | 21 test definitions (before parametrization) |
| [hosted/tests/test_policy_routing_pw.py](../hosted/tests/test_policy_routing_pw.py) | Policy versions | 18 test definitions (before parametrization) |
| [hosted/tests/test_settings_data.py](../hosted/tests/test_settings_data.py) | Admin and onboarding | 3 test definitions (before parametrization) |
| [hosted/tests/test_transfer.py](../hosted/tests/test_transfer.py) | Policy versions | 15 test definitions (before parametrization) |
| [hosted/tests/test_transfer_dashboard.py](../hosted/tests/test_transfer_dashboard.py) | GLVQ, Transfer | 23 test definitions (before parametrization) |
| [hosted/tests/test_transfer_dashboard_pw.py](../hosted/tests/test_transfer_dashboard_pw.py) | Transfer | 18 test definitions (before parametrization) |
| [hosted/tests/test_uncertainty.py](../hosted/tests/test_uncertainty.py) | Uncertainty | 16 test definitions (before parametrization) |
| [hosted/tests/test_verify.py](../hosted/tests/test_verify.py) | Cohorts | 12 test definitions (before parametrization) |
| [jm-frontend/index.html](../jm-frontend/index.html) | Shell | Demo/browser surface scanned for configured roots and embedded credentials |
| [jm-frontend/playwright.config.ts](../jm-frontend/playwright.config.ts) | Shell | TypeScript build and browser suite |
| [jm-frontend/src/App.tsx](../jm-frontend/src/App.tsx) | Admin and onboarding, Dashboard and detail, Expert panel, Shell | TypeScript build and browser suite |
| [jm-frontend/src/components/Icon.tsx](../jm-frontend/src/components/Icon.tsx) | Shell | TypeScript build and browser suite |
| [jm-frontend/src/components/Shell.tsx](../jm-frontend/src/components/Shell.tsx) | Admin and onboarding, Dashboard and detail, Expert panel, Shell | TypeScript build and browser suite |
| [jm-frontend/src/components/TopBar.tsx](../jm-frontend/src/components/TopBar.tsx) | Dashboard and detail, Shell | TypeScript build and browser suite |
| [jm-frontend/src/components/shared/AccuracyTrend.tsx](../jm-frontend/src/components/shared/AccuracyTrend.tsx) | Dashboard and detail, Shell | TypeScript build and browser suite |
| [jm-frontend/src/components/shared/ApiProvider.tsx](../jm-frontend/src/components/shared/ApiProvider.tsx) | Expert panel, Shell | TypeScript build and browser suite |
| [jm-frontend/src/components/shared/ConservationMeter.tsx](../jm-frontend/src/components/shared/ConservationMeter.tsx) | Shell | TypeScript build and browser suite |
| [jm-frontend/src/components/shared/ErrorBoundary.tsx](../jm-frontend/src/components/shared/ErrorBoundary.tsx) | Shell | TypeScript build and browser suite |
| [jm-frontend/src/components/shared/GateStatusBadge.tsx](../jm-frontend/src/components/shared/GateStatusBadge.tsx) | Shell | TypeScript build and browser suite |
| [jm-frontend/src/components/shared/LoadingSkeleton.tsx](../jm-frontend/src/components/shared/LoadingSkeleton.tsx) | Shell | TypeScript build and browser suite |
| [jm-frontend/src/components/shared/TierBadge.tsx](../jm-frontend/src/components/shared/TierBadge.tsx) | Admin and onboarding, Shell | TypeScript build and browser suite |
| [jm-frontend/src/main.tsx](../jm-frontend/src/main.tsx) | Shell | TypeScript build and browser suite |
| [jm-frontend/src/pages/DashboardPage.tsx](../jm-frontend/src/pages/DashboardPage.tsx) | Dashboard and detail | TypeScript build and browser suite |
| [jm-frontend/src/pages/Decisions.tsx](../jm-frontend/src/pages/Decisions.tsx) | Dashboard and detail | TypeScript build and browser suite |
| [jm-frontend/src/pages/ExpertImpact.tsx](../jm-frontend/src/pages/ExpertImpact.tsx) | Expert panel | TypeScript build and browser suite |
| [jm-frontend/src/pages/ExpertPanelPage.tsx](../jm-frontend/src/pages/ExpertPanelPage.tsx) | Expert panel, Uncertainty | TypeScript build and browser suite |
| [jm-frontend/src/pages/OnboardingPage.tsx](../jm-frontend/src/pages/OnboardingPage.tsx) | Admin and onboarding | TypeScript build and browser suite |
| [jm-frontend/src/pages/SettingsPage.tsx](../jm-frontend/src/pages/SettingsPage.tsx) | Admin and onboarding | TypeScript build and browser suite |
| [jm-frontend/src/pages/SpaceActions.tsx](../jm-frontend/src/pages/SpaceActions.tsx) | Dashboard and detail | TypeScript build and browser suite |
| [jm-frontend/src/pages/SpaceDetailPage.tsx](../jm-frontend/src/pages/SpaceDetailPage.tsx) | Dashboard and detail, Expert panel | TypeScript build and browser suite |
| [jm-frontend/src/pages/adminShared.tsx](../jm-frontend/src/pages/adminShared.tsx) | Admin and onboarding | TypeScript build and browser suite |
| [jm-frontend/src/pages/data.tsx](../jm-frontend/src/pages/data.tsx) | Dashboard and detail | TypeScript build and browser suite |
| [jm-frontend/src/pages/panels.tsx](../jm-frontend/src/pages/panels.tsx) | Dashboard and detail | TypeScript build and browser suite |
| [jm-frontend/src/styles/admin.css](../jm-frontend/src/styles/admin.css) | Admin and onboarding | Layout and theme exercised through browser captures |
| [jm-frontend/src/styles/expert.css](../jm-frontend/src/styles/expert.css) | Expert panel | Layout and theme exercised through browser captures |
| [jm-frontend/src/styles/theme.css](../jm-frontend/src/styles/theme.css) | Shell | Layout and theme exercised through browser captures |
| [jm-frontend/src/styles/workspace.css](../jm-frontend/src/styles/workspace.css) | Dashboard and detail | Layout and theme exercised through browser captures |
| [jm-frontend/src/workspace.ts](../jm-frontend/src/workspace.ts) | Admin and onboarding, Dashboard and detail, Shell | TypeScript build and browser suite |
| [jm-frontend/tests/dashboard.spec.ts](../jm-frontend/tests/dashboard.spec.ts) | Dashboard and detail | Browser test suite |
| [jm-frontend/tests/expert-panel.spec.ts](../jm-frontend/tests/expert-panel.spec.ts) | Expert panel, Uncertainty | Browser test suite |
| [jm-frontend/tests/onboarding.spec.ts](../jm-frontend/tests/onboarding.spec.ts) | Admin and onboarding, Dashboard and detail | Browser test suite |
| [jm-frontend/tests/settings.spec.ts](../jm-frontend/tests/settings.spec.ts) | Admin and onboarding | Browser test suite |
| [jm-frontend/tests/shell.spec.ts](../jm-frontend/tests/shell.spec.ts) | Admin and onboarding, Dashboard and detail, Expert panel, Shell | Browser test suite |
| [jm-frontend/tests/space-detail.spec.ts](../jm-frontend/tests/space-detail.spec.ts) | Dashboard and detail | Browser test suite |
| [jm-frontend/tests/workspace-fixture.ts](../jm-frontend/tests/workspace-fixture.ts) | Dashboard and detail | TypeScript build and browser suite |
| [jm-frontend/vite.config.ts](../jm-frontend/vite.config.ts) | Shell | TypeScript build and browser suite |
| [tests/test_combined_app.py](../tests/test_combined_app.py) | Shell | 8 test definitions (before parametrization) |

## Mount audit

All 36 router modules have a matching mount. The dynamic parity regression also compares resolved runtime paths and HTTP methods, including hidden router endpoints. Both apps mount the v3 route factory. Health and register own their versioned or unversioned paths. Pricing declares shared absolute `/jm/pricing` routes. Dashboard has a hidden local compatibility alias.

| Router | Hosted prefix | Railway prefix | Result |
|---|---|---|---|
| [admin](../hosted/jm_hosted/routers/admin.py) | `/v1` | `/jm/v1` | Pass |
| [auth](../hosted/jm_hosted/routers/auth.py) | `/v1` | `/jm/v1` | Pass |
| [billing](../hosted/jm_hosted/routers/billing.py) | `/v1` | `/jm/v1` | Pass |
| [brain](../hosted/jm_hosted/routers/brain.py) | `/v1` | `/jm/v1` | Pass |
| [chains](../hosted/jm_hosted/routers/chains.py) | `/v1` | `/jm/v1` | Pass |
| [cohorts](../hosted/jm_hosted/routers/cohorts.py) | `/v1` | `/jm/v1` | Pass |
| [compat](../hosted/jm_hosted/routers/compat.py) | `/v1` | `/jm/v1` | Pass |
| [connectors](../hosted/jm_hosted/routers/connectors.py) | `/v1` | `/jm/v1` | Pass |
| [counterfactual](../hosted/jm_hosted/routers/counterfactual.py) | `/v1` | `/jm/v1` | Pass |
| [dashboard](../hosted/jm_hosted/routers/dashboard.py) | `/v1/dashboard` | `/jm/v1/dashboard` | Pass |
| [diagnostics](../hosted/jm_hosted/routers/diagnostics.py) | `/v1` | `/jm/v1` | Pass |
| [entities](../hosted/jm_hosted/routers/entities.py) | `/v1` | `/jm/v1` | Pass |
| [entity_dream](../hosted/jm_hosted/routers/entity_dream.py) | `/v1` | `/jm/v1` | Pass |
| [entity_epochs](../hosted/jm_hosted/routers/entity_epochs.py) | `/v1` | `/jm/v1` | Pass |
| [entity_importance](../hosted/jm_hosted/routers/entity_importance.py) | `/v1` | `/jm/v1` | Pass |
| [events](../hosted/jm_hosted/routers/events.py) | `/v1` | `/jm/v1` | Pass |
| [features](../hosted/jm_hosted/routers/features.py) | `/v1` | `/jm/v1` | Pass |
| [feedback](../hosted/jm_hosted/routers/feedback.py) | `/v1` | `/jm/v1` | Pass |
| [gate](../hosted/jm_hosted/routers/gate.py) | `/v1` | `/jm/v1` | Pass |
| [health](../hosted/jm_hosted/routers/health.py) | `(router paths)` | `/jm` | Pass |
| [jev](../hosted/jm_hosted/routers/jev.py) | `/v1` | `/jm/v1` | Pass |
| [judgment](../hosted/jm_hosted/routers/judgment.py) | `/v1` | `/jm/v1` | Pass |
| [ledger](../hosted/jm_hosted/routers/ledger.py) | `/v1` | `/jm/v1` | Pass |
| [mcp](../hosted/jm_hosted/routers/mcp.py) | `/v1/mcp` | `/jm/v1/mcp` | Pass |
| [pricing](../hosted/jm_hosted/routers/pricing.py) | `(router paths)` | `(router paths)` | Pass |
| [regime](../hosted/jm_hosted/routers/regime.py) | `/v1` | `/jm/v1` | Pass |
| [register](../hosted/jm_hosted/routers/register.py) | `(router paths)` | `/jm` | Pass |
| [score](../hosted/jm_hosted/routers/score.py) | `/v1` | `/jm/v1` | Pass |
| [spaces](../hosted/jm_hosted/routers/spaces.py) | `/v1` | `/jm/v1` | Pass |
| [temporal](../hosted/jm_hosted/routers/temporal.py) | `/v1` | `/jm/v1` | Pass |
| [tenants](../hosted/jm_hosted/routers/tenants.py) | `/v1` | `/jm/v1` | Pass |
| [transfer](../hosted/jm_hosted/routers/transfer.py) | `/v1` | `/jm/v1` | Pass |
| [uncertainty](../hosted/jm_hosted/routers/uncertainty.py) | `/v1` | `/jm/v1` | Pass |
| [usage](../hosted/jm_hosted/routers/usage.py) | `/v1` | `/jm/v1` | Pass |
| [verify](../hosted/jm_hosted/routers/verify.py) | `/v1` | `/jm/v1` | Pass |
| [webhooks](../hosted/jm_hosted/routers/webhooks.py) | `/v1` | `/jm/v1` | Pass |

## Screenshot inventory

The async [capture script](../scripts/capture_screenshots.py) captured JPEGs at quality 85 with an isolated, seeded local API. All 120 files decoded successfully, widths matched their filenames, and each light/dark pair differed. Layout checks recorded no document-level horizontal overflow. The correction drawer and partially completed comparison chart are separate captured states.

| State | 375 light | 375 dark | 768 light | 768 dark | 1440 light | 1440 dark |
|---|---|---|---|---|---|---|
| dashboard | [375 light](../jm-frontend/artifacts/screenshots/product/dashboard_375_light.jpg) | [375 dark](../jm-frontend/artifacts/screenshots/product/dashboard_375_dark.jpg) | [768 light](../jm-frontend/artifacts/screenshots/product/dashboard_768_light.jpg) | [768 dark](../jm-frontend/artifacts/screenshots/product/dashboard_768_dark.jpg) | [1440 light](../jm-frontend/artifacts/screenshots/product/dashboard_1440_light.jpg) | [1440 dark](../jm-frontend/artifacts/screenshots/product/dashboard_1440_dark.jpg) |
| expert | [375 light](../jm-frontend/artifacts/screenshots/product/expert_375_light.jpg) | [375 dark](../jm-frontend/artifacts/screenshots/product/expert_375_dark.jpg) | [768 light](../jm-frontend/artifacts/screenshots/product/expert_768_light.jpg) | [768 dark](../jm-frontend/artifacts/screenshots/product/expert_768_dark.jpg) | [1440 light](../jm-frontend/artifacts/screenshots/product/expert_1440_light.jpg) | [1440 dark](../jm-frontend/artifacts/screenshots/product/expert_1440_dark.jpg) |
| expert_correction | [375 light](../jm-frontend/artifacts/screenshots/product/expert_correction_375_light.jpg) | [375 dark](../jm-frontend/artifacts/screenshots/product/expert_correction_375_dark.jpg) | [768 light](../jm-frontend/artifacts/screenshots/product/expert_correction_768_light.jpg) | [768 dark](../jm-frontend/artifacts/screenshots/product/expert_correction_768_dark.jpg) | [1440 light](../jm-frontend/artifacts/screenshots/product/expert_correction_1440_light.jpg) | [1440 dark](../jm-frontend/artifacts/screenshots/product/expert_correction_1440_dark.jpg) |
| onboarding_complete | [375 light](../jm-frontend/artifacts/screenshots/product/onboarding_complete_375_light.jpg) | [375 dark](../jm-frontend/artifacts/screenshots/product/onboarding_complete_375_dark.jpg) | [768 light](../jm-frontend/artifacts/screenshots/product/onboarding_complete_768_light.jpg) | [768 dark](../jm-frontend/artifacts/screenshots/product/onboarding_complete_768_dark.jpg) | [1440 light](../jm-frontend/artifacts/screenshots/product/onboarding_complete_1440_light.jpg) | [1440 dark](../jm-frontend/artifacts/screenshots/product/onboarding_complete_1440_dark.jpg) |
| onboarding_score | [375 light](../jm-frontend/artifacts/screenshots/product/onboarding_score_375_light.jpg) | [375 dark](../jm-frontend/artifacts/screenshots/product/onboarding_score_375_dark.jpg) | [768 light](../jm-frontend/artifacts/screenshots/product/onboarding_score_768_light.jpg) | [768 dark](../jm-frontend/artifacts/screenshots/product/onboarding_score_768_dark.jpg) | [1440 light](../jm-frontend/artifacts/screenshots/product/onboarding_score_1440_light.jpg) | [1440 dark](../jm-frontend/artifacts/screenshots/product/onboarding_score_1440_dark.jpg) |
| onboarding_welcome | [375 light](../jm-frontend/artifacts/screenshots/product/onboarding_welcome_375_light.jpg) | [375 dark](../jm-frontend/artifacts/screenshots/product/onboarding_welcome_375_dark.jpg) | [768 light](../jm-frontend/artifacts/screenshots/product/onboarding_welcome_768_light.jpg) | [768 dark](../jm-frontend/artifacts/screenshots/product/onboarding_welcome_768_dark.jpg) | [1440 light](../jm-frontend/artifacts/screenshots/product/onboarding_welcome_1440_light.jpg) | [1440 dark](../jm-frontend/artifacts/screenshots/product/onboarding_welcome_1440_dark.jpg) |
| settings | [375 light](../jm-frontend/artifacts/screenshots/product/settings_375_light.jpg) | [375 dark](../jm-frontend/artifacts/screenshots/product/settings_375_dark.jpg) | [768 light](../jm-frontend/artifacts/screenshots/product/settings_768_light.jpg) | [768 dark](../jm-frontend/artifacts/screenshots/product/settings_768_dark.jpg) | [1440 light](../jm-frontend/artifacts/screenshots/product/settings_1440_light.jpg) | [1440 dark](../jm-frontend/artifacts/screenshots/product/settings_1440_dark.jpg) |
| space_chains | [375 light](../jm-frontend/artifacts/screenshots/product/space_chains_375_light.jpg) | [375 dark](../jm-frontend/artifacts/screenshots/product/space_chains_375_dark.jpg) | [768 light](../jm-frontend/artifacts/screenshots/product/space_chains_768_light.jpg) | [768 dark](../jm-frontend/artifacts/screenshots/product/space_chains_768_dark.jpg) | [1440 light](../jm-frontend/artifacts/screenshots/product/space_chains_1440_light.jpg) | [1440 dark](../jm-frontend/artifacts/screenshots/product/space_chains_1440_dark.jpg) |
| space_decisions | [375 light](../jm-frontend/artifacts/screenshots/product/space_decisions_375_light.jpg) | [375 dark](../jm-frontend/artifacts/screenshots/product/space_decisions_375_dark.jpg) | [768 light](../jm-frontend/artifacts/screenshots/product/space_decisions_768_light.jpg) | [768 dark](../jm-frontend/artifacts/screenshots/product/space_decisions_768_dark.jpg) | [1440 light](../jm-frontend/artifacts/screenshots/product/space_decisions_1440_light.jpg) | [1440 dark](../jm-frontend/artifacts/screenshots/product/space_decisions_1440_dark.jpg) |
| space_feedback | [375 light](../jm-frontend/artifacts/screenshots/product/space_feedback_375_light.jpg) | [375 dark](../jm-frontend/artifacts/screenshots/product/space_feedback_375_dark.jpg) | [768 light](../jm-frontend/artifacts/screenshots/product/space_feedback_768_light.jpg) | [768 dark](../jm-frontend/artifacts/screenshots/product/space_feedback_768_dark.jpg) | [1440 light](../jm-frontend/artifacts/screenshots/product/space_feedback_1440_light.jpg) | [1440 dark](../jm-frontend/artifacts/screenshots/product/space_feedback_1440_dark.jpg) |
| space_gate | [375 light](../jm-frontend/artifacts/screenshots/product/space_gate_375_light.jpg) | [375 dark](../jm-frontend/artifacts/screenshots/product/space_gate_375_dark.jpg) | [768 light](../jm-frontend/artifacts/screenshots/product/space_gate_768_light.jpg) | [768 dark](../jm-frontend/artifacts/screenshots/product/space_gate_768_dark.jpg) | [1440 light](../jm-frontend/artifacts/screenshots/product/space_gate_1440_light.jpg) | [1440 dark](../jm-frontend/artifacts/screenshots/product/space_gate_1440_dark.jpg) |
| space_overview | [375 light](../jm-frontend/artifacts/screenshots/product/space_overview_375_light.jpg) | [375 dark](../jm-frontend/artifacts/screenshots/product/space_overview_375_dark.jpg) | [768 light](../jm-frontend/artifacts/screenshots/product/space_overview_768_light.jpg) | [768 dark](../jm-frontend/artifacts/screenshots/product/space_overview_768_dark.jpg) | [1440 light](../jm-frontend/artifacts/screenshots/product/space_overview_1440_light.jpg) | [1440 dark](../jm-frontend/artifacts/screenshots/product/space_overview_1440_dark.jpg) |
| tab1_setup | [375 light](../experiments/je-demo/artifacts/screenshots/tab1_setup_375_light.jpg) | [375 dark](../experiments/je-demo/artifacts/screenshots/tab1_setup_375_dark.jpg) | [768 light](../experiments/je-demo/artifacts/screenshots/tab1_setup_768_light.jpg) | [768 dark](../experiments/je-demo/artifacts/screenshots/tab1_setup_768_dark.jpg) | [1440 light](../experiments/je-demo/artifacts/screenshots/tab1_setup_1440_light.jpg) | [1440 dark](../experiments/je-demo/artifacts/screenshots/tab1_setup_1440_dark.jpg) |
| tab2_feedback | [375 light](../experiments/je-demo/artifacts/screenshots/tab2_feedback_375_light.jpg) | [375 dark](../experiments/je-demo/artifacts/screenshots/tab2_feedback_375_dark.jpg) | [768 light](../experiments/je-demo/artifacts/screenshots/tab2_feedback_768_light.jpg) | [768 dark](../experiments/je-demo/artifacts/screenshots/tab2_feedback_768_dark.jpg) | [1440 light](../experiments/je-demo/artifacts/screenshots/tab2_feedback_1440_light.jpg) | [1440 dark](../experiments/je-demo/artifacts/screenshots/tab2_feedback_1440_dark.jpg) |
| tab3_chaining | [375 light](../experiments/je-demo/artifacts/screenshots/tab3_chaining_375_light.jpg) | [375 dark](../experiments/je-demo/artifacts/screenshots/tab3_chaining_375_dark.jpg) | [768 light](../experiments/je-demo/artifacts/screenshots/tab3_chaining_768_light.jpg) | [768 dark](../experiments/je-demo/artifacts/screenshots/tab3_chaining_768_dark.jpg) | [1440 light](../experiments/je-demo/artifacts/screenshots/tab3_chaining_1440_light.jpg) | [1440 dark](../experiments/je-demo/artifacts/screenshots/tab3_chaining_1440_dark.jpg) |
| tab4_policy | [375 light](../experiments/je-demo/artifacts/screenshots/tab4_policy_375_light.jpg) | [375 dark](../experiments/je-demo/artifacts/screenshots/tab4_policy_375_dark.jpg) | [768 light](../experiments/je-demo/artifacts/screenshots/tab4_policy_768_light.jpg) | [768 dark](../experiments/je-demo/artifacts/screenshots/tab4_policy_768_dark.jpg) | [1440 light](../experiments/je-demo/artifacts/screenshots/tab4_policy_1440_light.jpg) | [1440 dark](../experiments/je-demo/artifacts/screenshots/tab4_policy_1440_dark.jpg) |
| tab5_cohort | [375 light](../experiments/je-demo/artifacts/screenshots/tab5_cohort_375_light.jpg) | [375 dark](../experiments/je-demo/artifacts/screenshots/tab5_cohort_375_dark.jpg) | [768 light](../experiments/je-demo/artifacts/screenshots/tab5_cohort_768_light.jpg) | [768 dark](../experiments/je-demo/artifacts/screenshots/tab5_cohort_768_dark.jpg) | [1440 light](../experiments/je-demo/artifacts/screenshots/tab5_cohort_1440_light.jpg) | [1440 dark](../experiments/je-demo/artifacts/screenshots/tab5_cohort_1440_dark.jpg) |
| tab6_transfer | [375 light](../experiments/je-demo/artifacts/screenshots/tab6_transfer_375_light.jpg) | [375 dark](../experiments/je-demo/artifacts/screenshots/tab6_transfer_375_dark.jpg) | [768 light](../experiments/je-demo/artifacts/screenshots/tab6_transfer_768_light.jpg) | [768 dark](../experiments/je-demo/artifacts/screenshots/tab6_transfer_768_dark.jpg) | [1440 light](../experiments/je-demo/artifacts/screenshots/tab6_transfer_1440_light.jpg) | [1440 dark](../experiments/je-demo/artifacts/screenshots/tab6_transfer_1440_dark.jpg) |
| tab7_scenarios | [375 light](../experiments/je-demo/artifacts/screenshots/tab7_scenarios_375_light.jpg) | [375 dark](../experiments/je-demo/artifacts/screenshots/tab7_scenarios_375_dark.jpg) | [768 light](../experiments/je-demo/artifacts/screenshots/tab7_scenarios_768_light.jpg) | [768 dark](../experiments/je-demo/artifacts/screenshots/tab7_scenarios_768_dark.jpg) | [1440 light](../experiments/je-demo/artifacts/screenshots/tab7_scenarios_1440_light.jpg) | [1440 dark](../experiments/je-demo/artifacts/screenshots/tab7_scenarios_1440_dark.jpg) |
| tab8_comparison | [375 light](../experiments/je-demo/artifacts/screenshots/tab8_comparison_375_light.jpg) | [375 dark](../experiments/je-demo/artifacts/screenshots/tab8_comparison_375_dark.jpg) | [768 light](../experiments/je-demo/artifacts/screenshots/tab8_comparison_768_light.jpg) | [768 dark](../experiments/je-demo/artifacts/screenshots/tab8_comparison_768_dark.jpg) | [1440 light](../experiments/je-demo/artifacts/screenshots/tab8_comparison_1440_light.jpg) | [1440 dark](../experiments/je-demo/artifacts/screenshots/tab8_comparison_1440_dark.jpg) |

## Verification

The original tree failed hosted collection. After repairing collection, the comparable baseline contained **1,441** hosted cases. An initial run used a local in-memory HTTP service for TB-1 and produced 1,420 passes, 17 failures and four skips. Sixteen failures involved the development store's default-disabled feedback. The remaining failure exposed missing chain and transfer fixture data in the purge test. The next full run used a disposable durable HTTP service for TB-1 and isolated local databases for storage tests. Final collection after all additions was **1,462** hosted cases (+21). Browser suites grew from 102 to 105 product cases and the demo directory grew from 130 to 132 cases.


| Check | Result |
|---|---|
| Hosted type checking | `python -m mypy hosted/jm_hosted/ --config-file pyproject.toml` passed for 155 modules. |
| Product build | `npx tsc --noEmit` and `npm run build` passed. |
| Product Playwright | 105 passed, 0 failed in 1.1 minutes against the completed local build. The original 102 cases plus three release cases ran in one pass. |
| Demo suite | 132 passed, 0 failed in 407.81 seconds on the final run. This includes 93 browser cases and 39 fixture, replay, runner and static checks. |
| Hosted browser suites | All 84 cases passed across chains (26), policy (20), cohorts (20) and transfer (18). The updated policy demo credential flow also passed all 20 cases in a separate run. With product and demo browser suites, 282 browser cases passed. |
| Full local hosted run | 1,450 passed, 0 failed, 4 skipped in 34m 31s (1,454 collected at launch). Eight cases added after collection passed in focused runs. Three optional skips also passed with their test environments enabled. Across the final 1,462 distinct hosted cases, 1,461 passed and one explicitly delegates to the DLJ recovery suite. |
| Cross-feature and role/mount tests | 18 passed. Includes all eight integration flows, six recovery cases, two feedback pagination cases, the role matrix and runtime mount parity. |
| Transfer pagination | Both in-memory and SQLite incoming/outgoing page tests passed. |
| Cohort scale | Both 100-agent/1,000-decision and 200-agent/2,000-decision SQLite checks passed, including the two-second query budget and index plan. |
| Additional durable coverage | All ten tenant purge tests passed with PostgreSQL enabled, including the two independent-writer schedules. The service telemetry check passed with its isolated subprocess enabled. All five tests in the referenced DLJ withdrawal/recovery suite passed separately. |
| Image verification | 72 product and 48 demo JPEGs decoded, 120/120 tracked in the source candidate. All widths matched and all color-mode pairs differed. |
| Git | `git diff --check 817d114..fe33f7f` passed. |

## Release recommendation

**HOLD the v3.6 tag.** The migration check is accepted and the test suites have passed. The expert demo previously shipped a reusable credential. Removing it from the source protects future builds, but anyone who obtained the old value may still have it. No revocation or prior expiry was verified during this sweep.

1. Have the credential owner confirm the old key is inactive or revoke it. Publish the corrected static expert demo and verify the served copy uses the masked sign-in form.
2. Deploy the reviewed candidate and run SHA/exemption preflight, health, smoke and TB-1 against that SHA. The production results in this report apply to `817d114`. The four test tenants were empty at handoff.

The suggested tag commit after those conditions clear is **`fe33f7fecc7aef665abcbc313e620e0a425256c7`**. The commits for this sweep are local. No v3.6 tag was created.
