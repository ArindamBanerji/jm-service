# DLJ baseline sweep, December 4, 2026

The DLJ application starts at `jm_service.py` in the repository root. The PostgreSQL release harness, browser scenarios and root-level regression modules cover different test sets. Counts below refer to `python -m pytest tests/ -q --timeout=120` unless a different target is named.

## Findings and resolutions

| Priority | Finding | Change and evidence |
|---|---|---|
| P1 | A late review-card reload restored the tag text captured at save time. Typing a new draft while the request was pending could silently lose it. | The input retains its live React state across an authorized save or successor navigation. Unrelated item navigation clears the draft. The original S31 assertion at line 255 passes. |
| P1 | Importing the demo repair helper could change tiers for multiple tenants and print key-table records. | The CLI requires a key UUID, updates one eligible row in one transaction and prints only the outcome. The regression checks the target, a different tenant and the excluded ops account. |
| P1 | The legacy SQLite tenant, domain and decision tables held usable bearer credentials. | Registration stores a SHA-256 digest. Startup converts issued keys and ownership references together. Repeat startup, original-key access and rejection of a digest presented as a bearer are tested. Historical backups and filesystem remnants still need restricted access. |
| P1 | The full-cycle load test failed all five customers when an admin key existed but no service listened on port 8080. | The default path runs a real loopback service in a disposable PostgreSQL schema with a fresh admin credential. An explicit `BASE_URL` selects an external target. The SQLite advisory fixture queues transactions on a single connection for this concurrent load test. |
| P2 | Legacy score and learn committed the decision and engine state separately. Concurrent writes could overwrite each other. | Both operations reserve the SQLite writer before reading the engine, check tenant ownership and commit both records together. Injected database failures cover both paths. |
| P2 | Demo and benchmark tooling printed credentials, credential fragments or response bodies. One benchmark echoed interactive secret entry. | Removed these outputs, used hidden credential entry and retained HTTP status diagnostics. Reviewed the demo registration response and three seeder entry points. |
| P2 | Two browser tools initialized real credentials in each new frame regardless of origin. | Playwright storage state now initializes the key only for the DLJ origin. |
| P2 | Legacy registration accepted empty and arbitrarily long display names. The API demo sent the name as a query parameter that the route ignored. | The request model bounds the name to 1–200 characters and the demo sends the documented JSON body. |
| P2 | The report intake accepted signed and non-ASCII decimal Content-Length values. | Validate HTTP decimal syntax before allocating a worker or reading the body. Parameterized tests exercise invalid headers. |
| P2 | The legacy initialization path left SQLite connections open on failure, and rollback exceptions on modern writes were silently discarded. | Initialization uses a managed connection. Rollback failure emits sanitized diagnostics and preserves the original failure. An injected double failure verifies the error and log contents. |
| P2 | OpenAPI described reports, the downloadable Python client and streamed exports with missing or incorrect success media types. | Declare HTML, PDF, Python source, CSV, NDJSON and binary export media types. A regression checks the generated OpenAPI document. |
| P2 | Root discovery included the independently packaged hosted service. Package-base ambiguity also prevented whole-DLJ mypy checks. | Scope the two broad CI discovery commands and the mypy project. Correct the types of request, upload, schema and observer fixtures. |
| P2 | The route-audit script reported valid project write adapters as missing commits and looked for obsolete draft-reset code. | Trace awaited local delegates and inspect current draft preservation. The script identifies 27 of 27 injected-session writes in its configured modules. |
| P2 | The legacy service tests left a temporary database path and disposed engine installed globally. | Pytest restores the original environment and module attributes after each fixture. Engine disposal runs in a finally block. |
| P2 | Older latency and seed scripts used obsolete signup, project and batch contracts. Seed scripts could fall back to the first existing project or report successful verifications for failed requests. | Both benchmark entry points use the same request sequence as the release probe. The signup path confirms mailbox ownership. Versioned seeders read their respective CSVs and reuse project creation, batch import and verification. Missing factor measurements in these demo CSVs use neutral values of 0.5. Failed project creation or incomplete score and verification receipts stop the seed. Local fixture checks cover 51 rows and 9 planted-error rows in each version. |
| P2 | SQLite migration correctly detected a failed child-row restore, but generic exception sanitization erased the diagnostic. | Internal migration integrity failures preserve their fixed messages and numeric row counts. Unexpected driver exceptions continue through sanitization. The rollback and retry assertions run on a file-backed SQLite database. |
| P3 | Application, script and test modules contained unused imports. | Removed unused imports outside the frozen engine. Pytest fixture imports are retained for discovery. |

One cosmetic exception remains. Removing the unused `typing.Optional` import in `jm_core.py` changes the engine digest checked at service startup. It remains part of the frozen engine artifact. The release risk register also records historical-data and deployment assumptions that need operator evidence.

## Checks across the eight requested dimensions

| Dimension | Scope and evidence |
|---|---|
| Imports and dependencies | Parsed the DLJ Python tree, inspected import relationships, checked runtime application imports and ran Ruff undefined-name, bare-except and unused-import checks. The remaining F401 results are 27 fixture registrations and the frozen import. The static client and script directories work as standalone files or namespace packages. |
| Error handling and validation | Reviewed exception handlers, cleanup, endpoint bounds, multipart intake and sanitized database diagnostics. Verified invalid headers and rollback failure through dedicated regressions. |
| Database and migrations | Reviewed direct SQL and identifier interpolation, connection lifetimes, tenant filters, modern schema upgrade tests and legacy score/learn transactions. User values on changed SQL paths are bound parameters. |
| Auth and security | Reviewed admin comparisons, hashed-key lookup, legacy ownership, protected route dependencies, utility credential output and browser credential initialization. |
| Frontend | Reviewed draft ownership across mutations, route changes and account changes, scanned production TypeScript for console logging and checked the application build, e2e TypeScript and S28–S32 browser scenarios. |
| Test coverage | Baseline collection had 338 named functions in `tests/`. Parameterization expands the execution count. Reviewed skips, strict dialect divergences and assertion-free bodies. Added seven cases to that suite and two failure-injection cases in the separate legacy suite. |
| API contracts | Enumerated 86 decorated handlers in 12 modules, checked status and response declarations, compared download declarations with emitted headers and exercised the project score/verify/queue/export journey over HTTP. |
| Logging | Reviewed service logs and utility output for raw credentials and sensitive data. Error logs on the changed database paths use sanitized diagnostics. Interactive tools retain progress output. |

## Verification results

| Check | Result |
|---|---|
| Initial PostgreSQL suite | 386 collected, 385 passed, one failure in the live load test. S31 passed on this run. |
| Final PostgreSQL suite | 393 passed, zero failures or skips in 609.36 seconds. The installed pytest-freezegun plugin emitted 786 distutils deprecation warnings. |
| Unchanged S28–S32 browser scenarios | Five passed in the focused run, including both S31 draft assertions. |
| Whole-DLJ mypy | Clean across 161 source files. |
| Frontend | Application TypeScript and Vite build passed. E2E TypeScript passed. |
| Additional backend checks | 157 passed and one dialect-specific skip in the broader targeted regression run. The focused legacy and sweep tests passed all 38 cases after adding transaction rollback coverage. |
| Migration checks after diagnostic fix | PostgreSQL migration and schema targets passed eight cases with one SQLite-only skip. The corresponding SQLite migration target passed six with one PostgreSQL-only skip. |
| Local release latency | An overlapping run measured 56.78 ms median and 110.01 ms p95. After the suites finished, the isolated 30-write run passed at 38.52 ms median and 56.85 ms p95, against budgets of 50 and 100 ms. |
| Demo tooling | Both benchmark CLI entry points passed with mock HTTP responses. Both CSV adapters passed fixture checks. An offline end-to-end seeder check verified 51 score receipts, 51 verifications and origin-scoped browser storage. |

## Source inventory

Each row lists first-party source files directly under the named directory. Installed dependencies, caches, built bundles, generated images and independent hosted packages are outside this inventory. The root contains application modules and plain pytest modules. `backend/static` contains the downloadable client. There is no root `app/` package.

| Directory | Source files |
|---|---|
| `.` | `account.py`, `analytics_router.py`, `auth.py`, `billing.py`, `dashboard_router.py`, `e_jm_8_head_to_head.py`, `e_jm_9_ablation_stability.py`, `e_jm_param_sweep.py`, `email_service.py`, `jm_api_demo.py`, `jm_core.py`, `jm_experiment.py`, `jm_service.py`, `label_studio.py`, `labeling_factors.py`, `labeling_router.py`, `legal_pages.py`, `media_intake.py`, `modality.py`, `playwright.config.ts`, `policy_engine.py`, `projects_router.py`, `rate_limit.py`, `scheduler.py`, `test_account.py`, `test_billing.py`, `test_billing_fixes.py`, `test_bulk_review.py`, `test_content.py`, `test_dashboard.py`, `test_db.py`, `test_deployment.py`, `test_invariant_ablation.py`, `test_jm_docker_live.py`, `test_jm_docker_live_v2.py`, `test_jm_docker_live_v3.py`, `test_jm_service.py`, `test_label_health.py`, `test_label_studio.py`, `test_labeling_factors.py`, `test_labeling_router.py`, `test_lbl_p2.py`, `test_legal_pages.py`, `test_migration_fixes.py`, `test_ops_e2e.py`, `test_policy_engine.py`, `test_polish.py`, `test_queue.py`, `test_resweep_fixes.py`, `test_round4_fixes.py`, `test_round5_fixes.py`, `test_round6_fixes.py`, `test_sample.py`, `test_scheduler.py`, `test_search.py`, `test_signup.py`, `test_smoke.py`, `test_span_edit.py`, `test_sweep3_fixes.py`, `test_sweep_configs.py`, `test_tags_image.py`, `test_tasks.py`, `test_text.py`, `test_validation_fixes.py`, `trial_guard.py`, `webhook_router.py`, `webhook_security.py` |
| `backend/static` | `dlj_client.py` |
| `db` | `__init__.py`, `connection.py`, `entitlement.py`, `migrate.py`, `models.py`, `repository.py`, `tenant_lock.py` |
| `e2e` | `components.spec.ts`, `dlj_db_fix.py`, `dlj_seed_more.js`, `dlj_seed_more_v2.js`, `dlj_seed_more_v3.js`, `dlj_seed_project.js`, `dlj_seed_project_v2.js`, `dlj_seed_project_v3.js`, `dlj_seed_unverified.js`, `dlj_trigger_drift.js`, `dlj_video_capture.js`, `dlj_video_capture_v2.js`, `dlj_video_capture_v3.js`, `fix_round2.spec.ts`, `fix_round3.spec.ts`, `fix_round4.spec.ts`, `fix_round5.spec.ts`, `fix_round6.spec.ts`, `fix_state.spec.ts`, `flows.spec.ts`, `ner_editor.spec.ts`, `polish.spec.ts`, `screens.spec.ts`, `smoke.spec.ts`, `tags_image.spec.ts`, `test_prompt_f.spec.ts`, `test_sprint0.spec.ts`, `track2.spec.ts` |
| `experiments` | `__init__.py`, `active_learning_harness.py`, `exp_dlj_01_active_learning.py`, `exp_dlj_02_transfer.py`, `exp_dlj_sweep.py`, `generate_charts.py`, `generate_sweep_charts.py` |
| `experiments/i4_parameter_sweep` | `__init__.py`, `run_sweep.py`, `sweep_chart.py` |
| `experiments/invariant_ablation` | `__init__.py`, `ablation_chart.py`, `run_i4_extended.py`, `run_invariant_ablation.py` |
| `frontend` | `vite.config.ts` |
| `frontend/src` | `App.tsx`, `api.ts`, `copyKey.ts`, `csv.ts`, `domain.tsx`, `index.css`, `main.tsx`, `operationContext.ts`, `reportHandoff.ts` |
| `frontend/src/components` | `CategorySelector.tsx`, `ConfidenceIndicator.tsx`, `CsvDropzone.tsx`, `DeliveryHealthIndicator.tsx`, `DistributionPanel.tsx`, `ErrorBanner.tsx`, `FactorBar.tsx`, `GuidelinesBanner.tsx`, `GuidelinesPanel.tsx`, `IAAPanel.tsx`, `ImageViewer.tsx`, `KeyboardShortcuts.tsx`, `LoadingSpinner.tsx`, `MetricCard.tsx`, `NEREditor.tsx`, `NERViewer.tsx`, `PredictionReviewCard.tsx`, `SLABadge.tsx`, `ShortcutsModal.tsx`, `SidebarKey.tsx`, `SignupBanner.tsx`, `TagSelector.tsx`, `TextViewer.tsx`, `ThroughputPanel.tsx`, `TierBadge.tsx` |
| `frontend/src/pages` | `AnalyticsPage.tsx`, `GuidePage.tsx`, `IntegrationsSettingsPage.tsx`, `PredictionReviewPage.tsx`, `QuickstartPage.tsx` |
| `frontend/src/screens` | `AnnotatorProfiles.tsx`, `Dashboard.tsx`, `HealthReport.tsx`, `Pricing.tsx`, `ProjectSettings.tsx`, `Projects.tsx`, `ReviewCard.tsx`, `ScoredQueue.tsx`, `Settings.tsx`, `Signup.tsx`, `Upload.tsx` |
| `label_health` | `__init__.py`, `analyze.py`, `api.py`, `ingest.py`, `render.py` |
| `scripts` | `check_round5.py`, `check_round6.py`, `dlj_latency_bench.py`, `dlj_latency_bench_v2.py`, `dlj_screenshots.py`, `dlj_screenshots_v3.py`, `dlj_screenshots_v4.py`, `dlj_traceable_case.py`, `generate_sample.py`, `test_paddle.py` |
| `tests` | `__init__.py`, `release_server.py`, `sprint0_browser_server.py`, `test_analytics.py`, `test_baseline_regressions.py`, `test_exp_dlj.py`, `test_exp_dlj_sweep.py`, `test_full_cycle_load.py`, `test_g4_verification.py`, `test_img_gate.py`, `test_latency_diagnostic.py`, `test_modality_ingest.py`, `test_modality_schema.py`, `test_notes_guidelines.py`, `test_prelaunch.py`, `test_prompt_f.py`, `test_release_gate.py`, `test_sprint0.py`, `test_sprint0_extended.py` |
| `tests/e2e` | `key_recovery.spec.ts`, `modality_image.spec.ts`, `release_fixture.ts`, `release_flows.spec.ts`, `release_spot.spec.ts`, `test_analytics.spec.ts`, `test_notes_guidelines.spec.ts`, `test_sprint0_extended.spec.ts` |
| `tests/harness` | `__init__.py`, `conftest.py`, `test_key_recovery.py`, `test_known_failures.py`, `test_observers.py`, `test_prompt_a_boundaries.py`, `test_prompt_a_lifecycle.py`, `test_prompt_a_projects.py`, `test_prompt_c_import.py`, `test_prompt_d_schema.py`, `test_prompt_e_webhooks.py`, `test_r2_fixes.py`, `test_r2_unified.py` |
| `tests/harness/browser` | `__init__.py`, `test_browser_contracts.py`, `test_key_recovery_flow.py`, `test_prompt_c_joint.py` |
| `tests/harness/contracts` | `__init__.py`, `test_auth.py`, `test_billing.py`, `test_connector.py`, `test_dashboard.py`, `test_export.py`, `test_health.py`, `test_labels.py`, `test_legacy.py`, `test_predictions.py`, `test_revisions.py`, `test_webhooks.py` |
| `tests/harness/fixtures` | `__init__.py`, `factory.py`, `failures.py`, `pg_schema.py` |
| `tests/harness/scenarios` | `__init__.py`, `test_s01_s06.py`, `test_s07_s14.py`, `test_s20_s27.py`, `test_s28_s32.py` |

## Files changed by the sweep

- `.github/workflows/harness.yml`
- `db/connection.py`
- `db/migrate.py`
- `docs/quality/accepted_risks.md`
- `docs/quality/dlj_astra_sweep_2026-12-04.md`
- `docs/session_state.md`
- `e2e/dlj_db_fix.py`
- `e2e/dlj_seed_project.js`
- `e2e/dlj_seed_project_v2.js`
- `e2e/dlj_seed_project_v3.js`
- `e2e/dlj_video_capture.js`
- `experiments/invariant_ablation/run_i4_extended.py`
- `frontend/dist/index.html`
- `frontend/src/screens/ReviewCard.tsx`
- `jm_api_demo.py`
- `jm_experiment.py`
- `jm_service.py`
- `label_health/api.py`
- `label_health/ingest.py`
- `label_studio.py`
- `labeling_router.py`
- `projects_router.py`
- `pyproject.toml`
- `scripts/check_round6.py`
- `scripts/dlj_latency_bench.py`
- `scripts/dlj_latency_bench_v2.py`
- `scripts/dlj_traceable_case.py`
- `test_dashboard.py`
- `test_db.py`
- `test_jm_service.py`
- `test_label_studio.py`
- `test_migration_fixes.py`
- `test_policy_engine.py`
- `test_round4_fixes.py`
- `test_round5_fixes.py`
- `test_sweep3_fixes.py`
- `test_sweep_configs.py`
- `tests/harness/contracts/test_connector.py`
- `tests/harness/fixtures/pg_schema.py`
- `tests/harness/test_observers.py`
- `tests/harness/test_prompt_d_schema.py`
- `tests/release_server.py`
- `tests/test_baseline_regressions.py`
- `tests/test_full_cycle_load.py`
- `tests/test_modality_schema.py`
- `tests/test_prompt_f.py`
