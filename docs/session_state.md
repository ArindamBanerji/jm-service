# Session State — jm-service

## Repo layout

```
jm-service/
  jm_core.py          — JM engine (443 lines): centroids, scoring, learning, conservation gate
  jm_service.py        — FastAPI service (558 lines): multi-tenant API wrapping jm_core
  jm_experiment.py     — Engine validation suite (381 lines): 4 experiments
  jm_api_demo.py       — End-to-end API demo (214 lines)
  test_jm_service.py   — Integration tests (471 lines): 26 pytest tests
  Dockerfile           — Container build
  docker-compose.yml   — Compose config
  requirements.txt     — Python deps (fastapi, uvicorn, pydantic, httpx, pytest)
  docs/session_state.md — This file
```

## Frozen files

Do NOT modify these files without explicit approval. Check hashes before and after any change.

| File | MD5 | Notes |
|---|---|---|
| `jm_core.py` | `1301b8934ac6368651627bbbd309bbf2` | Engine — centroids, conservation gate, state export/import |

## Standing rules

1. **mypy after every code change** — `python -m mypy <changed_file>` and fix before proceeding
2. **26 integration tests must pass** — `python -m pytest test_jm_service.py -v` after any service change
3. **4 engine experiments must pass** — `python jm_experiment.py` after any engine change
4. **No git operations from Codex** — changes stay local, human pushes
5. **Session state protocol** — read this file as STEP -1, append results as FINAL STEP

## Current file hashes

| File | MD5 |
|---|---|
| `jm_core.py` | `1301b8934ac6368651627bbbd309bbf2` |
| `jm_service.py` | `e7b608f4a62990c1e84e8d7dac6eb6ca` |
| `test_jm_service.py` | `207aa63eada41977fab4e9ef4a84de44` |
| `jm_experiment.py` | `d6421076d766b0918fbb29116355189b` |
| `jm_api_demo.py` | `360fd7734506940db8b8858da5c87167` |

## Results log

| Date | Task | Result | Notes |
|---|---|---|---|
| 2026-10-19 | Initial setup + lifespan fix | PASS | 4/4 experiments pass, 26/26 tests pass, 8 API endpoints verified, smoke test passed. Replaced deprecated `on_event("startup")` with `lifespan` async context manager. |
| 2026-10-20 | E-JM-8 head-to-head | PASS | No sustained crossover; final JM−k-NN gap at N=500+ = -27.35 pp (95% CI -33.33 to -20.56 pp); conservation gate fired on 39 scored decisions. |
| 2026-10-20 | E-JM-9 ablation stability | PASS | Smallest N excluding zero = 200; CI width at N=1000 = 6.30 pp; one allowed near-monotonicity violation. |
| 2026-10-20 | E-JM-8 head-to-head v2 | PASS | crossover=546, final_gap=-4.50pp [95% CI -8.60, -0.30], gate_fires=41, evictions=800 |
| 2026-10-20 | E-JM-9 ablation stability v2 | PASS | CI_excludes_zero_at=none, effect_at_1000=+2.10pp [95% CI -1.50, +5.70], CI_monotonic=yes |
| 2026-10-20 | E-JM-8 head-to-head v4 | PASS | crossover=410, final_gap=+0.90pp [95% CI -1.70, +3.50], gate_fires=247, evictions=1800 |
| 2026-10-20 | E-JM-9 ablation stability v4 | FAIL | CI_excludes_zero_at=N2000, effect_at_2000=+2.25pp [95% CI +0.05, +4.30], CI_monotonic=no; one large 0.00→20.00pp width violation |
| 2026-10-20 | E-JM param sweep v5 | PASS | recommended: noise=0.10, cap=50, gap=+19.50pp |
| 2026-10-20 | E-JM-8 head-to-head v5 | PASS | crossover=639, final_gap=+6.15pp [95% CI +3.75, +8.35], gate_fires=6, evictions=1800 |
| 2026-10-20 | E-JM-9 ablation stability v5 | FAIL | CI_excludes_zero_at=N500, effect_at_2000=+9.20pp [95% CI +7.20, +11.30], CI_monotonic=no; one large 0.00→36.00pp width violation |
| 2026-10-20 | E-JM charts v5 polished | PASS | 4 charts updated with outreach styling |

## Docker Setup Verification — 2026-10-19
- Changed `Dockerfile`: copies all Python files, exposes/runs on port 8000, and persists SQLite at `/data/jm_tenants.db`.
- Changed `docker-compose.yml`: `jm-api` builds locally, maps `8000:8000`, sets `JM_DB_PATH`, mounts `jm-data:/data`, and health-checks `/v1/health`.
- Created `.dockerignore` with `__pycache__`, `*.pyc`, `.pytest_cache`, `*.db`, and `.git` exclusions.
- Gates: PASS — Dockerfile structure validated without running Docker; Compose YAML/service contract valid; `.dockerignore` complete; 26/26 tests passed.
- mypy: N/A — no Python files modified.

## Invariant ablation table — 2026-11-01

- 6 ablations run (I1–I6), 5 paired seeds × 2,000 decisions, 1,000 paired
  bootstrap resamples. Frozen `jm_core.py` remained unchanged at MD5
  `1301b8934ac6368651627bbbd309bbf2`.
- Results:

| Invariant | Accuracy full | Accuracy ablated | Delta (95% CI) | Prediction |
|---|---:|---:|---:|---|
| I1 decision form | 70.55% | 61.36% | +9.19 pp [8.29, 10.12] | confirmed |
| I2 sigma-mu separation | 62.14% | 60.72% | +1.42 pp [0.84, 1.97] | confirmed |
| I3 acquisition not depth | 70.55% | 66.80% | +3.75 pp [2.94, 4.62] | confirmed |
| I4 exogenous conservation | 62.10% | 61.75% | +0.35 pp [-0.01, 0.72] | inconclusive |
| I5 certified verified record | 68.64% | 61.97% | +6.67 pp [5.72, 7.55] | confirmed |
| I6 re-convergence | 67.27% | 55.19% | +12.08 pp [11.19, 12.97] | confirmed |

- Predictions matched: 5/6; I4 exposed gate gaming (149–162 adversarial
  updates admitted per seed) but its pooled accuracy CI included zero.
- Tests: 7 new, 33 total (26 existing + 7 new), 0 failures. Four original
  engine experiments passed. Mypy passed on all five changed Python files.

## I4 extended ablation (N=10,000) — 2026-11-01

- Result: -0.02 pp [95% CI -0.20, +0.17] for full minus confidence-gated
  ablation, pooled across 5 seeds (50,000 paired decisions; 1,000 bootstrap
  resamples).
- Adversarial updates admitted: 3,455 total; 3,431 bypassed a failed historical
  gate and 2,441 (70.7%) moved centroids away from their canonical targets.
- Confidence calibration: no ablation-side inflation. At N=10,000, ablated
  mean confidence was 0.765 correct / 0.633 incorrect versus full 0.775 / 0.664.
- CI trend: not toward significance. The N=5,000 checkpoint briefly favored
  the ablation (-0.23 pp [-0.38, -0.08]); by N=10,000 the effect returned to
  zero. Per the stopping rule, N=20,000 was not run.
- Verdict: **STILL INCONCLUSIVE**. I4's structural gate-bypass violation is
  confirmed, but it produced no measurable terminal accuracy or calibration
  damage at this scale.

## I4 parameter sweep — 2026-11-01

- Configs tested: 18 diagnostic cells across adversarial intensity, horizon,
  wrong-update penalty ratio, and pairwise invariant removal. Each cell used 5
  paired seeds and 1,000 clean holdout probes per seed; CIs used 1,000 paired
  bootstrap resamples.
- Finding: **Outcome A — I4 matters above a high-adversarial-intensity
  boundary.** At N=10K, I4 was unresolved through 50% injection, protective by
  +8.08 pp [6.64, 9.48] at 60%, +25.68 pp [24.12, 27.30] at 80%, and +34.42 pp
  [32.84, 36.06] at 95%.
- Key threshold: between 50% and 60% uniformly injected plausible wrong labels
  after a 1,000-decision warmup. At 40%, effects were transient/non-monotonic
  across 5K–50K; penalty ratios 2:1–20:1 were unresolved.
- Pairwise result: matched controls showed no positive I4 interaction with I1
  or I5 and only a modest +1.06 pp increment with I2. Intensity, not general
  compositional fragility, is the primary boundary.
- Tests: 21 new sweep tests, 54 combined tests, 0 failures. Mypy passed on all
  changed Python files. Frozen `jm_core.py` remained unchanged at MD5
  `1301b8934ac6368651627bbbd309bbf2`.

## LBL-P2 COMPLETE — 2026-11-18
- `jm_core.py` unfrozen for this prompt, modified, and re-pinned. Original 26 tests are in `test_jm_service.py`; this checkout has no `tests/` directory or pre-existing `pyproject.toml`, so a minimal mypy config was added and pytest targeted the relevant root files.
- Baseline `WelfordState`: count, mean, m2. Baseline export keys: config, tau, eta_confirm, eta_override, centroids, variance_trackers, conservation, total_decisions, total_correct. Baseline `learn(self, decision_id: str, actual_action: str, confirmed: bool = True) -> LearnResult`; `score(self, factors: dict[str, float], category: str) -> ScoreResult`.
- Added: `score_readonly()`, `score_readonly_batch()`, `signal_confidence_inversion()`, `centroid_disagreement()` and correct/incorrect Welford trackers.
- Extended: `learn()` with keyword-only eta, outcome_correct, track_outcome; `export_state()`/`from_state()` preserve dual Welford state and load legacy states without those keys.
- Tests: 26 existing passed + 19 new = 45 total; 0 failures. All four engine experiments passed with UTF-8 console output. Mypy clean for `jm_core.py` and `test_lbl_p2.py` with `pyproject.toml`.
- New SHA-256: 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09.
- Repo-wide pytest collection encountered pre-existing live Docker scripts that exit without a running HTTP server; targeted core/integration suite is the 45-test gate above. Existing third-party pytest_freezegun deprecation warnings remain.

## LBL-P3 — Factor Computation Module
Status: COMPLETE
Date: 2026-11-18
Files created: labeling_factors.py, test_labeling_factors.py
Tests: 19 passed, 0 failed
mypy: clean on both files
Notes: Commands ran from parent claude_projects directory. `test_jm_core.py` is absent; existing core patterns came from `test_lbl_p2.py`. The requested high-easier item_difficulty direction differs from v6's high-harder prose, so this module follows the prompt with confidence-band entropy. `compute_factor_array` is a list subclass with named `.get()` lookup to satisfy frozen `score()` at runtime; the test uses an explicit static cast at that boundary. Frozen jm_core.py SHA-256 remained 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09. Existing pytest_freezegun deprecation warnings remain.

## LBL-PH0 — Label Health Report (Phase 0)
Status: COMPLETE
Date: 2026-11-18
Files created: label_health/__init__.py, label_health/ingest.py, label_health/analyze.py, label_health/render.py, label_health/api.py, test_label_health.py
Tests: 19 passed, 0 failed; 83 passed in the combined Label Health, factor, LBL-P2, and service suite.
mypy: clean on all 5 requested files.
Notes: Mounted three anonymous `/v1/label-health` routes in `jm_service.py` and added deployment dependencies in `requirements.txt`. The HTML report has an inline risk filter. Fewer than 50 verified rows produce a warning per the requested acceptance test. Category conservation phase uses a per-category ConservationState over verified outcomes. WeasyPrint is installed but Windows lacks its native GObject library; PDF generation falls back to a simplified ReportLab PDF on that host. Frozen jm_core.py SHA-256 remained 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09. Existing pytest_freezegun deprecation warnings remain.

## LBL-SWEEP-1 — Astra Cross-Module Consistency Sweep
Status: COMPLETE
Date: 2026-11-18
Files created: docs/astra_sweep_1_findings.md
Findings: 6 blockers, 5 warnings, 3 notes
Verdict: BLOCKED
Notes: Factor semantics, calibration history, report input/replay/output and service image packaging require review before P1. All 38 requested tests and five individual mypy checks passed. Core SHA-256 matched.

## LBL-P3-FIX — Factor Semantics Alignment
Status: COMPLETE
Date: 2026-11-18
Files modified: labeling_factors.py, test_labeling_factors.py
Sweep findings addressed: B1 (difficulty direction and schema formula), B2 (calibration history), W4 (default provenance)
Tests: 48 passed, 0 failed across factor and label health suites.
mypy: clean on both modified files.
Line-by-line analysis:
  model_confidence(): clips finite input to [0,1], high means confident, is_default=False; missing confidence must be supplied as a neutral input by a future caller.
  annotator_calibration(): matches category, averages the last 50 boolean annotator_correct values (legacy outcome_correct also accepted), defaults only when none match; caller must supply qualified records for one annotator and epoch in oldest-to-newest order, excluding imports and current item.
  item_difficulty(): validates every score including singleton, computes normalized three-band disagreement entropy, high means hard; zero or one score gives 0.5 with is_default=True. This requested band proxy differs from v6's class-probability entropy default and needs a registered contract before P1.
  schema_complexity(): validates class count and depth, applies min(1, 0.8*C/20 + 0.2*(depth-1)/2), ignores relation count, defaults to zero with is_default=True for empty schema.
  compute_factor_vector(): preserves canonical v6 factor order and seven display fields.
  compute_factor_array(): preserves that order as floats; FactorArray.get() still supplies named lookup to jm_core.score().
Notes: Core SHA-256 remained 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09. Missing model confidence and factor-contract version remain caller concerns. Other sweep blockers B3-B6 remain open. Existing pytest_freezegun deprecation warnings remain.

## LBL-PH0-FIX — Report Behavior Hardening
Status: COMPLETE
Date: 2026-11-18
Files modified: label_health/ingest.py, label_health/analyze.py, label_health/render.py, label_health/api.py, test_label_health.py, Dockerfile
Sweep findings addressed: B3 (CSV schema), B4 (action replay), B5 (zero-verified and cost), B6 (Dockerfile), W1 (readonly factor dictionaries), W5 (boundary tests)
Tests: 25 label health passed, 0 failed (19 original + 6 new); 29 factor tests passed.
mypy: clean on ingest.py, analyze.py, render.py, api.py and test_label_health.py individually.
Line-by-line analysis:
  ingest.py: v6 columns normalize to internal verified outcomes and actions, factor_ prefixes strip, legacy columns still work. Checks 0/199/200 rows, 1/2 factors, duplicate/empty headers, empty categories and 21 categories. Zero and 49 verified produce warnings; 50 has no threshold warning. One observed action retains its value and gains a second default action. Validation checks finite factors, ranges, action vocabulary and delimiter safety.
  analyze.py: 300-row path scores and learns verified rows with real factor dictionaries, then readonly batch-scores all rows. Zero-verified path returns null accuracy and cost with a clear message. Unknown actions raise ValueError for API translation to 422. Parsed timestamps sort stably; invalid timestamps preserve CSV order with a warning. Low-evidence cost is marked low confidence.
  render.py: null overall/category accuracy and null cost render as Insufficient data; empty-evidence message is escaped. Optional inversion and profile sections remain conditional. PDF generation retains the existing Windows fallback.
  api.py: checks CSV filename, empty/NUL bytes, size and duplicate/empty headers; parse/validation/replay ValueError paths return 422 with details. Size overflow returns 413. Analyze, HTML and PDF routes share validation.
  Dockerfile: copies label_health/ beside root Python files for service imports.
Notes: The explicit zero/49-verified acceptance behavior overrides v6's 50-verified rejection rule. The current JSON and cost payload retain legacy keys and fixed 10K/$25 assumptions, so the full v6 response and optional input contract still need work. The Dockerfile copy was inspected, not image-built. Frozen jm_core.py SHA-256 remained 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09. Existing pytest_freezegun deprecation warnings remain.

## LBL-P1 — Postgres Persistence Layer
Status: COMPLETE
Date: 2026-11-18
Files created: db/__init__.py, db/models.py, db/connection.py, db/repository.py, db/migrate.py, test_db.py
Files updated: requirements.txt, Dockerfile
Tests: 15 passed, 0 failed. Existing factor and label health suites passed 54 tests.
mypy: clean on models.py, connection.py, repository.py, test_db.py individually.
Line-by-line analysis:
  models.py: domains, engines, label_log and annotators have the requested UUID keys, JSON state/config, domain foreign keys and timestamps. Engine and annotator pairs are unique. A partial unique index enforces the one project engine with null annotator ID. Label log has a unique domain/label pair and the domain/category/verified_at composite index.
  connection.py: environment DATABASE_URL selects PostgreSQL with asyncpg by default or SQLite with aiosqlite. AsyncSessionLocal yields request sessions, commits on normal completion and rolls back on error; tests exercise both paths.
  repository.py: domain and annotator CRUD and filtered label reads use AsyncSession. Annotator count uses a PostgreSQL/SQLite conflict update for concurrent inserts. Engine export_state/from_state round trip, version increments use conditional updates, and stale versions raise StaleDataError. get_label_log orders verified history by verification time, newest first. score_and_persist writes score and engine state in the caller transaction. verify_and_learn locks the label row, reconstructs the pending decision from durable factors because engine exports omit decision_log, learns, verifies and saves with an optimistic version check. Missing labels raise HTTP 404.
Notes: Chose idempotent SQLAlchemy metadata.create_all in db/migrate.py. The command `python jm-service/db/migrate.py` succeeded from claude_projects with an in-memory SQLite DATABASE_URL. PostgreSQL connectivity and concurrent writers were not exercised. The new repository is a foundation and is not yet wired into jm_service.py's existing SQLite routes. The requested four-table schema has no tenant key, so tenant-scoped isolation remains a required integration/migration decision before hosted multi-tenant use. Removed obsolete SQLAlchemy 1.4 stubs from the test environment to use SQLAlchemy 2.0 typing. Frozen jm_core.py SHA-256 remained 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09. Existing pytest_freezegun deprecation warnings remain.

## LBL-P4 — Ingest + Verify Endpoints
Status: COMPLETE
Date: 2026-11-18
Files created: labeling_router.py, test_labeling_router.py
Files modified: jm_service.py (router import and mount only)
Tests: 18 passed, 0 failed. Existing factor, label health and database suites passed 69 tests.
mypy: clean on labeling_router.py and test_labeling_router.py with an uncached run after obsolete SQLAlchemy stubs were removed.
Line-by-line analysis:
  POST /v1/labels/ingest: Pydantic requires label/category and at least two finite [0,1] factors. A first request creates the domain with its factor order and approve/reject actions. Later requests reject changed factor names, add new categories through the domain and synchronize missing centroids in the selected engine. Repository score and state/log writes share the request session. Duplicate rows and stale engine versions yield 409; response includes decision ID, score and gate status.
  POST /v1/labels/verify: Locks the domain/label row, returns 404 if absent and 409 if previously verified. Loads the row's annotator engine, checks the action vocabulary, then calls repository.verify_and_learn in the request transaction. Category verified accuracy is computed with a SQL average. Response exposes action, supplied ground-truth correctness, engine update and accuracy.
  POST /v1/labels/ingest/batch: Pydantic caps the batch at 100. Each item is processed sequentially under one request session; an item error includes its zero-based index and rolls back the entire batch. The test verifies rollback of an auto-created domain and earlier score rows.
  GET /v1/labels/{domain_id}/pending: Requires a known domain, filters unverified rows by optional category and orders by increasing confidence with stable tie fields. Limit is constrained to 1–200. The route only reads state.
Notes: New routes use the LBL-P1 database dependency while existing generic routes keep their SQLite implementation. The supplied four-table schema has no tenant identity or access policy; these routes therefore require tenant isolation/authentication work before public hosted deployment. The MVP auto-created action vocabulary is approve/reject as requested and differs from v6's policy tier actions. Tests used SQLite and a mounted test app; PostgreSQL concurrency and production auth remain unverified. Frozen jm_core.py SHA-256 remained 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09. Existing pytest_freezegun deprecation warnings remain.

## LBL-P6 — Policy Engine (Autonomy Tiers)
Status: COMPLETE
Date: 2026-11-18
Files created: policy_engine.py, test_policy_engine.py
Files modified: labeling_router.py (ingest tier fields and autonomy endpoint), jm_service.py (autonomy router mount), test_labeling_router.py (test app mount)
Tests: 20 policy passed, 0 failed; 87 existing factor, report, database and router tests passed. Combined policy/router run passed 38.
mypy: clean on policy_engine.py, test_policy_engine.py and modified labeling_router.py individually with uncached checks.
Line-by-line analysis:
  compute_tier(): failed gate returns RED first. Inclusive count boundaries are 30, 100 and 200; GREEN requires at least 80% and AUTONOMOUS at least 85%. A caller can supply the 90% preference floor. Inputs are checked for valid category, count and finite accuracy when gate passes.
  check_demotion(): failed gate returns RED. AUTONOMOUS falls to GREEN below 83%; GREEN falls to AMBER below 75%. A result below 75% cascades through GREEN to AMBER in one evaluation so an unsafe GREEN badge is not shown.
  action_policy(): RED maps to human_review, AMBER and GREEN to confirm, AUTONOMOUS to auto_accept.
  evaluate_domain(): loops over every configured category including zero-evidence categories, reads verified count, cumulative accuracy and last-50 rolling accuracy, applies category gate inputs and demotion, and returns per-category TierStatus.
  labeling_router.py changes: ingest scores and persists first, replays verified category outcomes into a separate ConservationState, then includes tier, action policy, next-tier status and the policy-only auto_accepted flag. Domain autonomy reads category evidence and returns the lowest tier as overall_tier. The test app and jm_service.py mount the second router for the domain URL.
Notes: Followed this prompt's RED at <30 and AMBER confirm policy, which differ from v6 §6's RED warmup <50 and AMBER human_review. The v6 document has no 83%/75% demotion rule; the explicit prompt supplies those thresholds. The 90% preference floor is available to policy callers but the router defaults to classification's 85% because domain kind is not stored. The auto_accepted flag is advisory and triggers no automatic action. Current persistence lacks verified provenance, schema epochs, project/annotator dual scopes and tenant access controls, so this endpoint does not yet enforce v6's production auto-accept eligibility. Tests used SQLite; PostgreSQL behavior remains unverified. Frozen jm_core.py SHA-256 remained 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09. Existing pytest_freezegun deprecation warnings remain.

## LBL-SWEEP-2 — Astra Full-Stack Consistency Sweep
Status: COMPLETE
Date: 2026-11-18
Files created: docs/astra_sweep_2_findings.md
Prior sweep B1-B6: All six targeted regressions fixed. Remaining v6 contract differences are recorded in the findings.
New findings: 6 blockers, 7 warnings, 3 notes, 4 design-update-needed
Verdict: BLOCKED
Tests: 107 passed in the requested five-file suite. Combined mypy clean on all 10 requested source files. Frozen engine SHA-256 matched.
Notes: PostgreSQL rejected the verify query; SQLite probes reproduced a missing dashboard category and cold-annotator autonomous eligibility. Tenant isolation, deployment readiness and HTML-to-PDF delivery also block release.

## LBL-SWEEP2-FIX — B2/B3/B4/W7 Targeted Fixes
Status: COMPLETE
Date: 2026-11-18
Files modified: labeling_router.py, db/repository.py, policy_engine.py, test_labeling_router.py, test_policy_engine.py
Sweep findings addressed: B2 (Postgres cast), B3 (category mutation), B4 (cold annotator), W7 (zero accuracy)
Tests: 112 passed, 0 failed (107 existing + 5 new). The 43 router/policy tests and 26 separate legacy service tests also passed.
mypy: clean on all three source files and both test files.

Line-by-line analysis:
- Accuracy computation — repository.verified_accuracy counts verified rows with observed outcomes and averages a numeric CASE over true/false, scoped by domain, category and optional annotator. verify reads the just-flushed result within the learning transaction. No SQL boolean-to-number cast remains. Label Health's pandas conversions operate entirely in memory. The mounted API on a temporary PostgreSQL 17 instance committed all three verifications and returned 2/3 in verify and autonomy.
- Config mutation — _prepare_engine refreshes under a PostgreSQL row lock on category growth, rechecks membership and capacity, then assigns a new categories list and config_json dictionary. SQLAlchemy persists the changed value with the score. save_engine_state separately writes the exported engine snapshot using its version predicate. No model migration was required. The restart test created a fresh app, DB engine and client over the same SQLite file and recovered both categories from scores by different annotators.
- Auto-accept gate — _ingest first checks the domain category's AUTONOMOUS tier and conservation gate. For an identified annotator it additionally requires at least 30 verified outcomes and at least 80% accuracy for that same domain and category. The regression checks cold start, 24/29, 24/30 and 24/31. Domain-only requests use the existing project policy. The flag is advisory.
- None accuracy handling — _category_stats returns None for both cumulative and rolling accuracy on zero observed outcomes. compute_tier returns RED for unknown accuracy; TierStatus and compute_tier_status preserve the optional float. evaluate_domain handles absent history and skips rolling demotion when no rolling measure exists. Ingest and autonomy serialize unknown accuracy as null; an observed zero remains numeric.

Notes: Frozen jm_core.py SHA-256 matched 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09. The five-suite run emitted 224 existing pytest-freezegun deprecation warnings. The category fix applies on ingest; historical missing categories are restored on their next ingest. Tenant isolation, deployment readiness, report PDF delivery and broader production execution guards remain tracked in sweep 2.

## LBL-P9 — Dashboard API
Status: COMPLETE
Date: 2026-11-18
Files created: dashboard_router.py, test_dashboard.py
Files modified: jm_service.py (router import and mount only), docs/session_state.md
Tests: 16 dashboard tests passed, 0 failed. Six-suite regression passed 128/128, and the separate legacy service suite passed 26/26. All five mounted dashboard routes returned 200 with populated data on a temporary PostgreSQL 17 instance.
mypy: clean on dashboard_router.py and test_dashboard.py. An additional jm_service.py check reported six pre-existing typing errors in CORS setup, RegisterRequest and factor ranges; a shadow-file check with the dashboard import/mount removed reproduced the same six errors.
Line-by-line analysis:
- GET overview — Requires an existing domain (shared 404 check). Counts all scored labels, takes verified count and cumulative accuracy from the last curve point, evaluates configured categories with the shared category history helper and evaluate_domain, and reads inversion from the project engine. A missing project engine uses a fresh in-memory engine and writes no state. Empty domains return zero counts, null accuracy/inversion, empty curve and RED categories. Verified category parity after ingest/verify was checked against the existing autonomy endpoint.
- GET corrections — Groups verified rows by category and both action names. Known, differing actions count as overrides independently of label correctness. Rate is overrides/all verified, null at zero denominator. Each percentage is 100 × pattern count / overrides in that category. Counts sort descending with category and action names breaking ties; no overrides yields empty patterns and null top_pattern.
- GET annotators — Selects the top named annotators by total scored labels (default 50, maximum 100), then aggregates by category within that domain in the same SQL statement. Accuracy uses verified outcomes only. Extremes ignore unverified categories, coincide for a single observed category, and use category order for ties. With no verifications, accuracy and both extremes are null. Last activity is the latest score or verification timestamp.
- GET factors — Loads only the project-engine inversion. Aggregates verified score-time JSON factor values by exact configured key and correctness in SQL, using PostgreSQL json_each_text or SQLite json_each. Missing values do not enter the means. Missing outcome cohorts yield null mean and gap, observed zero gaps stay zero. Numeric gaps rank descending, with config order for ties and unknown gaps last.
- GET compounding — Domain and optional category filters precede cumulative SQL windows. Verification time, score time and row ID break ordering ties. Emits every Nth observation plus any trailing partial window, with zero-based point index and UTC timestamp. Current accuracy includes all observed outcomes. Baseline requires one complete window; improvement is 100 × (current - baseline) percentage points, null until that window exists. This measures observed verified outcomes over time.
Notes: No per-label, per-category or per-annotator query loops. A local file-backed SQLite sample with 100,000 verified rows, one category, two factors and 200 named annotators took 10.48 s for overview, 0.57 s for corrections, 0.42 s for annotators, 0.77 s for factors and 2.01 s for compounding in one run. Overview's shared category helper materializes and replays domain verification history, and the curve separately orders it; the default window returns 10,000 points. These are scoped history scans and one local timing sample. Under the service's default PostgreSQL isolation, separate overview queries can observe intervening commits. Hosted tenant access control remains a release dependency from sweep 2. Frozen jm_core.py SHA-256 matched 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09.

## LBL-P15 — Deployment
Status: COMPLETE
Date: 2026-11-18
Files created: docker-entrypoint.sh, test_deployment.py, railway.toml
Files modified: Dockerfile, docker-compose.yml, jm_service.py (health endpoint, version and existing mypy issues), db/migrate.py (synchronous migration entry point), requirements.txt, test_jm_service.py (health fixture and contract)
Tests: 8 deployment passed, 0 failed. Requested seven-suite regression passed 136/136. Combined legacy plus seven-suite regression passed 162/162 after updating the health expectation and lifespan fixture.
mypy: clean on jm_service.py, db/migrate.py and test_deployment.py using jm-service/pyproject.toml.
Line-by-line analysis:
  Dockerfile: python:3.11-slim installs only the Cairo/Pango/GDK libraries used by WeasyPrint, installs pinned requirements, copies root Python modules and label_health/db packages, makes the entrypoint executable, exposes 8000 and checks the selected PORT. Image size and an actual container startup were not measured because Docker is unavailable locally.
  docker-compose.yml: postgres:17-alpine has pg_isready healthcheck and pgdata. jm-api waits for the healthy database, supplies an asyncpg DATABASE_URL, retains legacy SQLite on a separate jm-data volume and uses /v1/health for readiness.
  docker-entrypoint.sh: set -eu runs db.migrate.run_migration before an exec of Uvicorn, binding Railway's PORT with 8000 as the local default. The migration executed twice successfully against a temporary local PostgreSQL 17 instance.
  health endpoint: startup hashes frozen jm_core.py once and caches the comparison. Each request SELECTs 1 from the async labeling DB and the legacy SQLite DB and closes both connections. Healthy returns 200, a legacy DB error returns degraded 200, and a labeling DB or hash error returns unhealthy 503. Responses carry version 0.2.0 and individual checks.
Notes: Railway configuration uses the Dockerfile and /v1/health. Railway still requires a provisioned PostgreSQL service, DATABASE_URL and a persistent /data volume for legacy SQLite. The Docker image was not built locally. The old health test initially failed because it asserted the former status/version and skipped lifespan. Its fixture and assertion now cover the current contract. Existing pytest-freezegun deprecation warnings remain. Frozen jm_core.py SHA-256 remained 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09.

## LBL-P17 — Label Studio Integration
Status: COMPLETE
Date: 2026-11-18
Files created: label_studio.py, test_label_studio.py
Files modified: jm_service.py (router import and mount only)
Tests: 14 connector tests passed, 0 failed. Requested eight-suite regression passed 150/150; separate legacy service suite passed 26/26.
mypy: clean on label_studio.py, test_label_studio.py and the mounted jm_service.py.
Line-by-line analysis:
  POST /setup: resolves a project-specific stored or environment mapping, creates the JM domain with fixed factor order and approve/reject actions, and returns jm-v1. Repeated setup reuses the domain; a factor-schema mismatch returns 409.
  POST /predict: resolves data.* paths, uses 0.5 for missing mapped factors, rejects invalid inputs through IngestItem, and calls the shared _ingest repository-backed scoring path. A repeated unchanged task reuses its durable label_log score and evaluates current project tier without adding a decision; changed inputs return 409. The response has exactly results:[{result:[], score, model_version}]. Scores are multiplied by 0.49 until project AUTONOMOUS eligibility, so the Label Studio project must use an auto-accept threshold above 0.49. An empty result contains no pre-label class or span.
  POST /webhook: supports created and updated annotations, takes task identity and completed_by, extracts a Choices/Labels action, auto-ingests an unseen task and uses the same repository verify-and-learn transaction for first-time verified outcomes. A submission without configured ground truth remains pending and does not train. Identical verified retries return processed; changed ANNOTATION_UPDATED results replace the prior verification and replay the project engine from durable score rows. Unknown actions return ignored. Revisions are O(domain history) and need load testing at production volumes.
  GET /health: returns status UP and model_version jm-v1.
  POST /configure: validates factor mappings and field paths, persists a project mapping to LS_CONFIG_PATH using a same-directory temporary JSON file and atomic replace. The default path is /data/label_studio.json inside the container. A required X-LS-Token header is checked against LABEL_STUDIO_TOKEN on setup, predict, webhook and configure; missing configuration returns 503.
Notes: Factor mapping comes from per-project JSON or LS_FACTOR_MAP; LABEL_STUDIO_DOMAIN_ID supplies the default domain. The router is mounted at /v1/label-studio, so its URL can be used as the backend base. The supplied response format matches the requested results envelope. Official Label Studio material shows a separate LabelStudioMLBase/ModelResponse wrapper and webhook event contract; a live registration and label-config-specific prediction test remain unverified. The v6 design requires an authenticated signing relay with HMAC and durable event receipts for production webhooks. This implementation uses a shared custom header and row identity for retries, so that security/replay contract remains open. Annotation creation without gold evidence is retained as pending. The config JSON file assumes a persistent /data mount and a single writer; multiple workers require transactional storage. The project-level engine learns while annotator_id is retained for dashboard grouping, and annotator-specific engine learning remains unimplemented. Frozen jm_core.py SHA-256 remained 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09.

## LBL-P16 — Verification Review UI
Status: COMPLETE
Date: 2026-11-18
Files created: frontend/ Vite + React + TypeScript project, six screen components, typed api.ts, CSV parser, domain context, shared components.
Files modified: jm_service.py (static mount), Dockerfile (multi-stage frontend build), .dockerignore.
Build: npm --prefix jm-service/frontend run build succeeded; dist/index.html exists. TypeScript compiled with zero errors. Dashboard chunk loads on demand.
Tests: deployment, legacy service, and Label Studio suites 48 passed, 0 failed. Existing pytest-freezegun deprecation warnings only. FastAPI static smoke test returned root 200 and OpenAPI 200; report PDF route remained registered. mypy jm_service.py clean. Frozen jm_core.py SHA-256 verified: 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09.
Line-by-line analysis:
  Upload: CSV drag/drop calls /label-health/analyze, shows validation errors and report summary, then parses and ingests rows in 100-item batches before navigating to the queue. A batch failure reports how many earlier rows were ingested; CSV verification outcomes stay in the ephemeral report and do not train the live domain.
  ScoredQueue: calls the actual pending API, sorts ascending confidence, filters by category, refreshes every 30 seconds, and shows unverified count. The backend returns at most 200 rows and exposes neither scored_at nor a verified-label audit mode, so the queue does not claim those fields.
  ReviewCard: shows factors with the v6 display anchors, recommendation, confidence, and category tier/gate. Approve and Override submit an explicit ground-truth correctness value to /labels/verify and advance to the next pending label. Keyboard A/O/E works outside form controls. Escalate leaves the label pending and explains that the default approve/reject backend action vocabulary cannot record escalation.
  Dashboard: overview cards, RED/AMBER/GREEN/AUTONOMOUS ladder, Recharts running accuracy, inversion alert, and top three correction patterns consume the corresponding API responses. Autonomous uses blue and GREEN remains confirmation.
  AnnotatorProfiles: shows the backend's annotator summary, supports sortable columns and an expandable row. The API lacks per-category accuracy values; expansion says so instead of inventing a breakdown.
  HealthReport: uploads CSV to /label-health/report, previews returned HTML in a sandboxed iframe, and downloads PDF from /label-health/report/pdf without requiring a domain.
  api.ts: typed requests target the mounted backend paths and use multipart field file for reports. Pending is typed as an array; error details include batch item indices. Neither pending factor defaults nor per-label conservation status are returned by the current API.
  Static serving: HashRouter avoids deep-link reload failures, and StaticFiles mounts at / after API routers when dist exists. Docker builds with Node 22 in a separate stage and copies only dist into the Python runtime image; .dockerignore excludes frontend/node_modules and local dist. Docker CLI was unavailable locally, so the image build itself was not run.
Notes: Launch gaps requiring backend contracts are a durable escalation action, cursor pagination/full queue counts, and per-annotator category breakdowns. The frontend uses the existing unauthenticated labeling endpoints; account and role controls are not present in this scope.

## LBL-SWEEP-3 — Final Release Sweep + Gap Analysis
Status: COMPLETE
Date: 2026-11-18
Files created: docs/astra_sweep_3_findings.md
Release verdict: BLOCKED
V6 gaps: 5 shipped, 18 partial, 11 not built (34 assessed capability groups)
Tests: 150 passed in the requested eight-suite regression, 0 failed; combined mypy clean on 13 files. Frontend production build passed and frozen engine hash matched.
Notes: Four hosted-release blockers remain in ownership, review identity/evidence, autonomous eligibility and connector replay. PostgreSQL 17 HTTP smoke and Chromium CSV-to-review/report download passed; container image and live Label Studio registration remain unverified.

## LBL-SWEEP3-FIX — Tenant Auth + Review Binding + Eligibility + Replay Scope
Status: COMPLETE
Date: 2026-11-18
Files created: auth.py.
Files modified: db/models.py, db/repository.py, db/migrate.py, labeling_router.py, dashboard_router.py, label_studio.py, jm_service.py, frontend/src/api.ts, frontend/src/App.tsx, frontend/src/screens/ScoredQueue.tsx, frontend/src/screens/ReviewCard.tsx, test_labeling_router.py, test_label_studio.py and existing test fixtures. policy_engine.py required no change.
Sweep findings addressed: B1 tenant isolation, B2 review binding, B3 autonomous eligibility, B4 connector replay scope.
Tests: 161 passed, 0 failed in the requested eight-suite regression (11 new tests); 322 existing pytest-freezegun warnings. Focused auth and Label Studio suites: 47 passed. TypeScript/Vite production build succeeded. Combined mypy clean on changed source and tests. Frozen jm_core.py SHA-256 verified: 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09.
Integration checks: PostgreSQL 17 migration ran twice; two tenant keys used the same public domain independently; cross-tenant pending and verify returned 404 while own ingest, verify and dashboard succeeded. Browser smoke confirmed switching domains reloads the review card and verifies only the newly loaded domain.
Line-by-line analysis:
  auth.py: random 32-byte keys returned once; only SHA-256 hashes stored; inactive, absent or invalid keys return 401; ADMIN_API_KEY and X-Admin-Key protect key issuance. Authenticated requests put tenant ID in the DB session.
  db/models.py and db/migrate.py: all four data tables have indexed tenant_id; api_keys stores hashes; annotation source and supersession columns support revisions. Migration adds columns and indexes to existing tables and creates missing tables idempotently. Existing rows receive the empty legacy tenant ID and need explicit reassignment if retained for hosted use.
  db/repository.py: domain, engine, log, annotator and verification queries check session tenant; new rows inherit it. Internal domain IDs hash tenant plus public domain, preserving isolation under the existing globally unique keys. Revision rows supersede old rows for metrics and train the selected annotator engine; prior centroid movement is retained as the allowed MVP tradeoff.
  labeling_router.py: all five labeling/autonomy endpoints require tenant; ingest and batch resolve scoped IDs; verify locks and checks domain, tenant and label; pending and accuracy queries filter tenant and exclude superseded rows. Wrong tenant returns 404.
  dashboard_router.py: every endpoint resolves a tenant-owned domain and scopes its queries; returned domain ID remains public. Superseded revisions are excluded from current counts, curves and corrections.
  label_studio.py: predict, webhook and configure require tenant key and LS token; setup and health remain without tenant key. Predict caps unqualified score below 0.49 after annotator count/accuracy, item confidence, project tier and conservation checks. Annotation identity includes project and annotation ID; updates follow the prior row and append a scoped successor. Multiple annotations on one task remain distinct.
  frontend/src/api.ts: authenticated calls add X-Api-Key from saved key or dev environment; free Label Health Report calls omit it. ReviewCard clears and reloads on domain switch, binds submission to the domain from which the row was loaded, and refuses a changed-domain submission.
Notes: Public Label Health Report and /v1/health stay anonymous. Setup can create a domain only with configured tenant context; authenticated predict creates it otherwise. API keys stored in browser localStorage follow the requested MVP flow and require stronger credential handling before a security-sensitive launch. The review card still lacks original source annotation content in the pending API; container image and live Label Studio registration were not verified. This entry records completion of the four requested fixes, not a fresh unconditional public-launch verdict.

## LBL-DEPLOY-1 — Railway Deployment Fixes + Smoke Test
Status: FAILED — the Docker Compose build/start gate could not be run because neither Docker nor Podman is installed on Windows or the available Ubuntu WSL distro. Code and non-container checks passed; deployment is not certified.
Date: 2026-11-21
Files created: test_smoke.py.
Files modified: db/connection.py, Dockerfile, docker-entrypoint.sh, docker-compose.yml.
Fixes: DATABASE_URL prefix normalization for postgresql:// and postgres://; Dockerfile HEALTHCHECK already used PORT, retained; added libgobject-2.0-0 and libffi-dev beside existing WeasyPrint libraries; migration retry up to 5 attempts with 2-second waits; development compose ADMIN_API_KEY.
Verification: mypy clean on db/connection.py and test_smoke.py; Python compile clean; 8/8 deployment tests passed; four URL forms resolved as expected; frontend npm production build passed and dist/index.html exists; compose YAML parsed with PostgreSQL +asyncpg URL, admin key, and both services; Railway healthcheckPath is /v1/health; entrypoint passed sh -n; frozen jm_core.py SHA-256 matched 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09. The standalone HTTP smoke passed 9/9 twice against a temporary local SQLite-backed uvicorn instance. Temporary databases and server were removed/stopped.
Line-by-line analysis:
  db/connection.py: postgresql:// and postgres:// replace only the leading scheme with postgresql+asyncpg://; existing postgresql+asyncpg:// and sqlite+aiosqlite:// stay unchanged. The normalized URL is passed to create_async_engine; session commit/rollback behavior is unchanged.
  Dockerfile: frontend/package.json and package-lock.json exist; npm ci/build succeeded outside Docker. Source and package COPY inputs exist. Runtime image copies the built dist, root Python files, label_health, db, and entrypoint; chmod makes the shell script executable. Healthcheck reads PORT with 8000 fallback. Cairo, Pango, GDK Pixbuf, GObject and libffi packages are listed. Actual apt install/image build remains unverified.
  docker-entrypoint.sh: set -eu, migration retries on failures 1-4 with 2-second sleeps and exits 1 after failure 5; success prints completion; exec uvicorn uses PORT or 8000. Shell syntax passed sh -n. Retry timing has not been exercised inside a container.
  docker-compose.yml: Postgres 17 healthcheck gates jm-api startup; DATABASE_URL uses postgresql+asyncpg; development-only ADMIN_API_KEY matches the smoke default; data volumes remain defined. Compose startup itself was unavailable.
  test_smoke.py: polls public health for up to 60 seconds, uploads a valid 300-row CSV to anonymous JSON/HTML/PDF report routes, creates a tenant key through the protected admin route, then ingests/verifies and reads dashboard/autonomy through that key. Prints PASS/FAIL for all nine checks; uses a fresh domain per run; returns exit 1 if health never becomes ready or any check fails. Two local HTTP runs passed 9/9.
Notes: Windows WeasyPrint native import failed during the local smoke, so the PDF endpoint succeeded through its ReportLab fallback. The new Linux image libraries are present in Dockerfile but untested in a built image. To close this gate, run the three commands in test_smoke.py's usage block on a machine with Docker Compose, inspect build/migration/health logs, and verify 9/9. Railway deployment and live Label Studio registration were not attempted.

## LBL-SWEEP-4 — Railway Deployment Readiness
Status: COMPLETE
Date: 2026-11-21
Files created: docs/astra_sweep_4_railway_findings.md
Verdict: BLOCKED
Tests: 161 passed across the eight requested suites. Frozen engine SHA-256 matched.
Notes: LBL-DEPLOY-1 remains FAILED. The release revision lacks required Docker inputs, durable legacy and connector storage needs a verified Railway volume, and anonymous report rendering needs capacity limits. A clean image build and managed PostgreSQL smoke test remain outstanding.

## LBL-DEPLOY-2 — Railway Release Readiness
Status: COMPLETE — code and clean-checkout inputs prepared; live Railway validation pending
Date: 2026-11-21
Files modified: Dockerfile, docker-compose.yml, db/connection.py, label_health/api.py, label_studio.py, test_deployment.py, docs/session_state.md
Files created: frontend/dist release assets tracked; .dockerignore updated
Blockers addressed: built frontend packaged from source-controlled dist; /data paths for legacy and connector state; two-worker anonymous report capacity with 60-second waits; asyncpg sslmode conversion and Railway SSL option
Tests: 161 existing passed, 5 new deployment checks passed; 0 failed. Frontend build passed.
mypy: clean on db/connection.py, label_health/api.py, label_studio.py and test_deployment.py.
Line-by-line analysis:
  Dockerfile: Python image copies all application packages and prebuilt frontend/dist, creates /data, and chmods entrypoint; .dockerignore excludes caches while retaining dist.
  db/connection.py: PostgreSQL schemes normalize to asyncpg, sqlite passes through, sslmode=require maps to connect_args ssl=True, Railway defaults SSL on; pool is 5+10. Unsupported sslmode raises an explicit error.
  label_health/api.py: 10 MiB byte check, two-worker executor and semaphore, 60-second acquisition and processing limits, 504 on timeout and 422 on CSV validation. A timed-out worker retains its slot until it finishes.
  label_studio.py: default config path is /data/ls_config.json; compose and image set the same path.
Notes: Docker/Podman and live Railway PostgreSQL remain unavailable locally. A Railway /data volume and managed database TLS handshake require staging verification. The smoke gate from LBL-DEPLOY-1 remains open. Existing report requests use 10 MiB application limit after multipart parsing; ingress controls may also be needed for hostile uploads.

## LBL-SWEEP-5 — Final Pre-Ship Cleanliness Sweep
Status: COMPLETE
Date: 2026-11-21
Files created: docs/astra_sweep_5_final_findings.md
Tests: 166 passed, 0 failed, 332 warnings in the requested workspace run. Requirements-only run: 151 passed, 15 skipped, 0 failed. LF export of the committed suites: 38 passed and 1 failed. Local HTTP smoke: 9/9.
mypy: clean, 0 errors across 15 files
Verdict: BLOCKED
Notes: Production Starlette advisories, lost Label Studio reviewer identity, and unreproducible release tests block launch. The frozen Git blob and working copy match the expected hash.

## LBL-DEPLOY-3 — Final Ship Fixes
Status: COMPLETE — code and reproducible release revision committed; container/PostgreSQL smoke remains a separate deployment gate
Date: 2026-11-21
Files modified: requirements.txt, label_studio.py, labeling_router.py, test_jm_service.py, test_label_studio.py, test_labeling_router.py, docs/session_state.md
Files added to release candidate: .gitattributes, pyproject.toml, test_labeling_factors.py, test_label_health.py, test_db.py, test_labeling_router.py, test_policy_engine.py, test_dashboard.py, test_label_studio.py, test_smoke.py
Findings addressed: patched FastAPI/Starlette pins; reviewer attribution on first verification and reviewer change; previously missing tests/config; current legacy health contract and lifespan fixture; LF checkout rules for frozen engine and shell entrypoint.
Tests: 195 passed, 0 failed, 1 Starlette TestClient deprecation warning in a requirements-only isolated environment. The same 195 tests passed from a fresh export of the staged Git tree. `pip check` passed.
mypy: clean on label_studio.py and labeling_router.py in the project environment (0 errors). The isolated environment without optional third-party typing packages reports missing-import errors in dependency modules; no source error was reported in the project environment.
Frozen SHA-256: 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09, including the exported candidate.
Missing files for commit: none of the requested release files; all are committed. Unrelated experiments remain untracked.
Line-by-line analysis:
  requirements.txt: FastAPI 0.163.1 and explicit Starlette 1.10.0 replace the vulnerable resolution; pytest-asyncio 0.23.8 is declared; matplotlib is omitted from hosted-service dependencies because only experiments import it. The isolated resolver installed the pins without conflict.
  label_studio.py: verified create binds a previously anonymous prediction to completed_by before learning; update includes reviewer identity in idempotency and appends a scoped revision when reviewer changes; both flows have database assertions. Events without ground truth remain pending.
  labeling_router.py: VerifyRequest accepts optional annotator_id, rejects blank values, binds the row before learning, and loads or creates that reviewer's engine; omitted annotator_id retains the scored scope.
  test_jm_service.py: health expects status/version/checks from the current endpoint and enters the app lifespan with an isolated SQLite labeling database.
Notes: The committed candidate was tested as an exported Git tree. Managed PostgreSQL, Docker image startup, and native Linux PDF rendering still require the separately documented deployment smoke gate.

## Phase 1+2 Prompt (DLJ-P1P2)
- Date: 2026-11-23
- Files created: legal_pages.py, billing.py, trial_guard.py, email_service.py, test_billing.py, test_legal_pages.py.
- Files modified: jm_service.py (CORS, Sentry, billing and legal routers), db/models.py (ApiKey tier, Lemon Squeezy fields, monthly and daily counters), db/migrate.py (idempotent api_keys column additions), requirements.txt (sentry-sdk), auth.py (request-scoped key hash), labeling_router.py and label_studio.py (transactional label quotas and warning headers), test_labeling_router.py (quota integration checks).
- CORS: restricted to dlj.dakshineshwari.net, rgi.dakshineshwari.net, and the two requested localhost origins.
- Legal pages: /terms, /privacy, /attribution.
- Billing: POST /v1/billing/webhook verifies Lemon Squeezy HMAC signatures and updates an API key already linked to the customer ID. The webhook has no rate limiting decorator.
- Trial: 14-day expiry and 50 labels per UTC day on PostgreSQL-backed labeling ingest.
- Volume: per-key monthly caps for paid tiers with an X-Volume-Warning header at 90%; quota reservation and scoring share one database transaction.
- Email: four Resend templates and an httpx sender with no new Resend dependency.
- Sentry: opt-in via SENTRY_DSN.
- Tests: 271 passed in the collectable suite; the literal repo-wide pytest command stops during collection because the three pre-existing live-Docker scripts exit without a running HTTP server. The final suite excluded those three scripts.
- mypy: clean on all 13 changed Python files.
- Final check: StaticFiles remains the last mount; /v1/billing/webhook has no rate limiter; frozen jm_core.py SHA-256 remains 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09.
- Deployment follow-up: link a Lemon Squeezy customer ID to an ApiKey during checkout before subscription_created arrives; configure products, webhook secret, and SENTRY_DSN/RESEND_API_KEY as needed. The legacy SQLite /v1/domains/{domain_id}/score route is outside the new PostgreSQL quota guard. The 30-day deletion and trial-email timing stated in the supplied copy do not yet have scheduled jobs.

## Paddle Swap (DLJ-PADDLE)
- Date: 2026-11-23
- Files modified: billing.py (Paddle webhook rewrite), test_billing.py, db/models.py, db/migrate.py, legal_pages.py, docs/session_state.md.
- Change: active billing integration and legal copy switched from the prior provider to Paddle, the merchant of record.
- Paddle-Signature verification: `ts=<ts>;h1=HMAC-SHA256(secret, ts:raw_body)` when PADDLE_WEBHOOK_SECRET is configured; unsigned requests are accepted when it is unset for the requested sandbox flow.
- Event format: `event_type` at the top level; subscription.created, subscription.updated, and subscription.canceled use dotted names.
- Product name: `data.items[0].product.name`.
- Env vars: PADDLE_API_KEY is the API credential for future outbound Paddle calls; this webhook uses optional PADDLE_WEBHOOK_SECRET.
- DB columns: paddle_customer_id and paddle_subscription_id. PostgreSQL migration renames historical columns when present; SQLite adds the new columns.
- No old-provider references remain in Python source or tests; historical session-state entries above retain their original wording.
- Tests: 272 passed in the collectable suite (excluding the three pre-existing live-Docker scripts); the requested targeted runs passed 16 billing tests and 49 legal/deployment/service tests.
- mypy: clean on billing.py, db/models.py, db/migrate.py, legal_pages.py, and test_billing.py.
- Final check: webhook has no rate limiting decorator; existing customer-to-ApiKey linkage is still required before subscription.created can upgrade an account. Configure PADDLE_WEBHOOK_SECRET before accepting production traffic.

## Checkout Flow + Scheduler (DLJ-CHECKOUT)
- Date: 2026-11-23
- Files created: scheduler.py, test_scheduler.py.
- Files modified: billing.py (authenticated checkout transaction and custom_data fallback), db/models.py (contact email and once-only trial notice timestamps), db/migrate.py (new columns), jm_service.py (scheduler lifecycle), test_billing.py, docs/session_state.md.
- Checkout flow: GET /v1/billing/checkout-url requires an API key, creates a Paddle transaction with `custom_data.tenant_id`, and returns Paddle's `checkout.url`. Paddle does not document `custom_data` as a hosted checkout URL query parameter, so the service uses the transactions API.
- Webhook: subscription.created resolves a previously linked customer or falls back to `custom_data.tenant_id`, links `paddle_customer_id`, and saves `data.customer.email` when supplied. An active subscription.updated event clears cancellation. No rate limiting decorator is on the webhook.
- Scheduler: an asyncio task starts with FastAPI lifespan, runs hourly, and is cancelled on shutdown. Trial notices are delivered through Resend once when `contact_email` is present; otherwise the missing address is logged. Cancellation cleanup deletes LabelLog, Engine, Annotator, and Domain rows after 30 days and deactivates the key, while skipping tenants with another active key.
- Env vars: PADDLE_API_KEY, PADDLE_PRICE_MAP (`starter=pri_xxx,...`), PADDLE_SANDBOX (defaults to true), optional PADDLE_WEBHOOK_SECRET for sandbox signature verification, and RESEND_API_KEY for email. Paddle must have a configured default payment link for the transaction response to include a checkout URL.
- Tests: 277 passed in the collectable suite. Literal repo-wide pytest still exits during collection from three pre-existing live-Docker scripts without a running HTTP server; those scripts were excluded for the passing run.
- mypy: clean on billing.py, scheduler.py, db/models.py, db/migrate.py, jm_service.py, test_billing.py, and test_scheduler.py.
- Final check: StaticFiles remains the last mount; checkout-url has require_tenant; webhook has no rate limiting decorator; frozen jm_core.py SHA-256 remains 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09.

## DLJ Annotation UI Design v2 (DLJ-DESIGN-V2)
- Date: 2026-11-24
- Files created: docs/design/dlj_annotation_ui_design_v2.md. The v1 input was located in the sibling copilot-sdk repository.
- Files unchanged: all source code (design-only prompt).
- Current test count: 277 collected with the three standalone live-Docker clients excluded. Unfiltered collection exits after a partial 72. Collection and mypy were run; no new test-pass claim.
- Current-state corrections: confirmed six screens/239 LOC and hash routes; distinguished a disabled status filter, informational escalation, first-200 review lookup, limited profile expansion, local key storage, report PDF and engine-state export.
- Added verified component inventory, package ranges, all 32 application operations with auth/rates, and complete column lists for the five ORM models. Distinguished legacy SQLite registration/domains from authenticated DLJ labeling and billing.
- Qualified competitive comparisons using primary sources and separated cumulative verified correctness from measured model improvement.
- Filled design gaps: anonymous vs persistent CSV parsing, text storage/detail/retrieval, tenant scope, additive migrations and rollback, versioned edits, Unicode NER offsets and React peer compatibility, 500-row synthetic report and quota-aware 12-label sample, settings/key usage, public domain-name recovery and Paddle confirmation.
- Updated four phases, scope boundaries, effort and test budgets. Added §10 with executable Phase A specs, Phase B outlines, dependencies, risk mitigations, integration checks and verification commands.
- Execution plan: 4 Phase A prompts (DLJ-A1 through DLJ-A4); sequential pytest targets 282, 290, 296 and 300. Mandatory check matched documented operations to OpenAPI plus hidden legal routes and every model column to SQLAlchemy metadata. Mypy clean on jm_service.py and db/models.py.
- Next: DLJ-A1 (Sample Data + Demo Mode).

## DLJ-A1 — Sample Data + Demo Mode
- Date: 2026-11-24
- Files created: scripts/generate_sample.py, frontend/public/demo/sample_data.json, test_sample.py
- Files modified: Upload.tsx, labeling_router.py, api.ts
- Tests: 282 passed
- mypy: clean
- Build: passed

## DLJ-A2 — Source Text Round Trip
- Date: 2026-11-24
- Schema/API: Added nullable `label_log.text` with repeatable SQLite/PostgreSQL migration; optional 32 KiB UTF-8 text in single and batch ingest; authenticated `GET /v1/labels/{domain_id}/{label_id}` detail; pending rows expose only an optional 80-code-point `text_preview`. Empty text maps to NULL; nonempty whitespace and Unicode are preserved.
- Read/rollback behavior: Old rows display “Source text unavailable.” Detail reads are tenant and domain scoped, including verified labels and IDs outside the first pending page. Batch errors roll back scoring and quota. Sample reseed fills missing text only from the server-owned fixture without charging again. Existing data and the additive column remain on app rollback.
- Tests: 8 new cases; 86 targeted passed, 290 collectable passed with the three live Docker scripts and standalone `test_ops_e2e.py` excluded; 29 legacy service integration tests passed. The unmodified §10 full-suite command yielded 290 passes plus 8 setup errors in `test_ops_e2e.py` because its live-service fixtures are not provided.
- mypy: clean on changed Python modules/tests and shared gate modules.
- Build: passed; `frontend/dist` refreshed and sample fixture present.
- Browser: built UI on isolated local SQLite with a local test key. Prefixed and unprefixed 200-row CSVs both produced reports with 2 factors and scored 200 labels. Quoted multiline Unicode and literal `<b>` markup survived upload, storage, and detail rendering as text. Verified label reopened read-only; legacy row showed the missing-text state.

## DLJ-SIGNUP — Self-Serve Registration
- Date: 2026-11-24
- Files created: test_signup.py, frontend/src/screens/Signup.tsx, frontend/src/components/SignupBanner.tsx.
- Files modified: auth.py (public register endpoint), db/models.py (case-insensitive unique email index), db/migrate.py (repeatable index migration), email_service.py (API key delivery wrapper), jm_service.py (router mount), App.tsx (route and sidebar), api.ts (register call), Upload.tsx, ScoredQueue.tsx, Dashboard.tsx, index.css.
- Endpoint: `POST /v1/auth/register` is public and limited to 5 requests/minute per IP. It validates and normalizes email, rejects duplicates, creates a trial tenant/key, returns the plaintext key in the registration response only, and invokes email delivery. Actual delivery requires `RESEND_API_KEY`; failure is logged while the browser copy remains available.
- Tests: 6 new signup cases; 296 passed in the collectable suite. The requested full-suite command yielded 296 passes plus 8 setup errors in the pre-existing `test_ops_e2e.py` because its live-service fixtures are unavailable. `test_jm_service.py`: 29 passed.
- mypy: clean on auth.py, db/models.py, db/migrate.py, jm_service.py, and email_service.py.
- Build: passed.
- Browser: computer-use browser host was unavailable and existing browser windows were minimized, so direct clipboard, localStorage, and incognito checks could not run. Local HTTP smoke test served the signup page (200), registered `test@example.com` (201, 64-character key, trial), and scored a label using that key (200). The isolated local service had no Resend key, so email delivery was not live-tested.
- Final review: read every function in auth.py and the complete Signup screen; confirmed duplicate rejection, one-time response contract, delivery invocation, and StaticFiles as the final mount.

## DLJ-A3 — Queue Pagination and Page Export
- Date: 2026-11-24
- Files created: test_queue.py (exactly 6 new cases).
- Files modified: labeling_router.py, jm_service.py, frontend/src/api.ts, frontend/src/screens/ScoredQueue.tsx, frontend/src/index.css.
- API defaults: `GET /v1/labels/{domain_id}/pending` remains a bare array with limit=50 (1–200), offset=0, and confidence/scored_at/ID ascending order. Optional allowlisted `sort_by` and asc/desc order apply before pagination; null values sort last and scored_at/unique ID break ties. `X-Total-Count` counts the same tenant/category/pending filter and is exposed by CORS.
- Queue: 50/100/200 rows, server sorting, previous/next, count from header, stable refresh, reset on domain/filter/sort changes, last-page clamp, categories from autonomy, optional 80-code-point source preview, and later-page detail links. Export this page downloads only visible pending rows in displayed order; Papa.unparse quotes CSV and escapes spreadsheet formula prefixes.
- Tests: 40 targeted passed; 302 collectable passed with the three live Docker scripts and `test_ops_e2e.py` excluded. The unmodified §10 full-suite command yielded 302 passes plus 8 pre-existing `test_ops_e2e.py` setup errors (missing live-service fixtures). `test_jm_service.py`: 29 passed. Collection baseline was 304 before A3 and 310 after it; the extra 6 relative to the design's sequential target are DLJ-SIGNUP.
- mypy: clean on labeling_router.py, test_queue.py, jm_service.py, and db/models.py.
- Build: passed; served dist refreshed.
- Browser: Computer Use stopped because URL policy enforcement is unavailable for the current Windows browser, so interactive sorting, refresh, page export, and detail navigation were not observed. API tests exercised 205–213 pending rows, both sort directions, category/tenant scope, last page, tie stability, and later-page 80-code-point preview/detail. A direct Papa Parse check preserved page order, commas/quotes/newlines and escaped a formula-looking ID.

## DLJ-A4 — Settings and Account Summary
- Date: 2026-11-24
- Account API: Authenticated `GET /v1/account` returns the active key's tenant ID/name, tier, active/created/trial/cancel status, UTC day/month period keys, usage counters, and applicable caps. It excludes plaintext keys, hashes, contact email, and billing credentials. `GET /v1/account/domains` returns only tenant-owned public domain IDs; `POST /v1/account/domains/resolve` recovers a legacy public name for the owning tenant.
- Public-ID migration: Added nullable `domains.public_domain_id` with repeatable SQLite/PostgreSQL migration. New ingests and Label Studio carry the public name; repeat ingest backfills an older domain. Legacy hashed domains remain unresolved until the owner supplies the name.
- Billing and UI: Settings handles missing/replaced/cleared local keys, trial and cancelled states, usage, domain selection, Paddle checkout errors, and pending return with backend refresh. Upgrade links point to `/#/settings`. Existing Paddle transaction creation and webhook signature policy remain in `billing.py`; legal pages describe local keys, counters, and stored text.
- Tests: Exactly 4 new `test_account.py` cases. Billing/deployment/service gate: 63 passed. Collectable suite: 306 passed with the three live Docker scripts and `test_ops_e2e.py` excluded. The unmodified shared command yielded 306 passes plus 8 pre-existing `test_ops_e2e.py` setup errors from missing live-service fixtures.
- mypy: clean on 10 changed/related Python source files.
- Build: passed; refreshed `frontend/dist`.
- Browser: Chrome tested the built UI against an isolated local SQLite service and a mocked Paddle checkout. Direct Settings deep link, domain change, local key replace/clear, missing checkout configuration error, checkout return pending state, and refreshed Starter tier after a signed local webhook all worked. No Paddle sandbox or live checkout was exercised.

## DLJ-B1 — Text Tasks and Category Revisions
- Date: 2026-11-24
- Endpoints: `POST /v1/labels/{domain_id}/tasks` creates bounded source-text work items, unscored until classified or scored through ordinary quota-aware ingest when a category is supplied. `POST /v1/labels/{domain_id}/items/{label_id}/relabel` requires the current revision ID as token and appends an audited category revision without scoring or training an already scored item.
- Schema/read behavior: Nullable unscored label fields and revision actor/time/prior/token fields have repeatable SQLite/PostgreSQL migration. Pending and dashboard counts exclude unscored tasks. Detail follows the latest revision and exposes its revision ID. Upload creates text tasks; ReviewCard offers category selection.
- Tests: Exactly 8 new `test_tasks.py` cases. Target: 42 passed on SQLite and 42 on PostgreSQL. Collectable suite: 314 passed on each with standalone live-service scripts excluded. The unmodified shared pytest command yielded 314 passes and 8 pre-existing `test_ops_e2e.py` setup errors from absent live-service fixtures.
- mypy/build: clean; frontend build passed.
- Browser: Native Computer Use stopped because URL policy enforcement was unavailable for the Windows browser. No B1 interactive review result was observed.

## DLJ-B2 — Structured NER Content and Read-Only Viewer
- Date: 2026-11-24
- Schema/API: Added one-to-one `label_content` with UUID parent FK, unique `label_log_id`, ON DELETE CASCADE, content type, spans/tags JSON arrays, and nullable HTTPS image URL (2,048-character limit). Migration creates the table repeatably; SQLite connections enable foreign-key enforcement. Authenticated `POST /v1/labels/{domain_id}/items/{label_id}/content` attaches content to the tenant-scoped current revision. Authenticated detail at `/items/{label_id}` and the legacy detail route return content only when present; pending rows remain bounded. Relabel copies content to the successor revision.
- Validation: NER spans use half-open Unicode code-point offsets into exact stored text; reject missing text, empty/out-of-range/overlapping spans, mismatched substrings, and labels outside domain categories. Multilabel tags use the same category vocabulary. Image references require bounded HTTPS URLs and reject data/base64 URLs. Duplicate content for a revision returns 409.
- Viewer: NEW `NERViewer` renders escaped React text with focusable highlighted entities, inline labels, a color legend, and a textual entity list. `Array.from(text)` handles emoji, combining characters, and repeated substrings; ReviewCard shows it below TextViewer when NER spans exist.
- Tests: Exactly 8 new `test_content.py` cases. Target: 50 passed on SQLite and 50 on PostgreSQL. Collectable suite: 322 passed on each database with the standalone live operations script excluded. The unmodified shared command yielded 322 passes plus 8 pre-existing `test_ops_e2e.py` setup errors because its live-service fixtures are unavailable. Cascade deletion was exercised on both databases.
- mypy: clean on changed Python modules/tests and shared service module. Build: passed; built assets refreshed.
- Browser: Headless Chrome against the built UI and isolated local SQLite service showed two keyboard-focusable highlights at the expected code-point offsets, the entity legend, and literal HTML displayed as text. The local service was stopped after the check.

## DLJ-B3 — Bulk Review
- Date: 2026-11-24
- Files created: `test_bulk_review.py` (exactly 8 cases).
- Files modified: `labeling_router.py` (bulk-verify endpoint), `db/models.py`, `db/repository.py`, `db/migrate.py` (optional verification reason), `trial_guard.py` (structured cap scope), `frontend/src/screens/ScoredQueue.tsx` (page checkboxes, keyboard selection and fixed action bar), `frontend/src/api.ts` (bulkVerify), `frontend/src/index.css`.
- Endpoint: Authenticated `POST /v1/labels/{domain_id}/bulk-verify`, rate limited 10/minute, 1–200 unique IDs. It validates the whole tenant/domain set before changes, skips already verified rows, reserves one quota unit per processed row, and returns processed/skipped counts plus per-label errors. Approve confirms the recommendation; reject overrides it. Each processed row calls the existing `verify` → `verify_and_learn` path, preserving conservation and engine updates. Trial daily and paid monthly caps return partial results with explicit skip reasons; optional reason is stored on the verified log.
- Queue: Selection is page scoped and clears on domain/filter/sort/page changes. Ctrl+A selects the visible page, Escape clears it, and completion shows counts, refreshes the queue, and hides the action bar when empty. The UI states that bulk review consumes a plan quota unit per processed label.
- Tests: 8 passed on SQLite / 8 passed on PostgreSQL. Full collectable suite: 330 passed on SQLite / 330 passed with PostgreSQL configured, excluding the standalone live scripts. Legacy migration and labeling regression gate: 50 passed. Collection with only the three Docker scripts excluded remains 338, including eight standalone `test_ops_e2e.py` functions that require live-service fixtures.
- mypy: clean on six changed/related Python files. Build: passed.
- Browser: Headless Chrome against the built UI and isolated local SQLite service with 51 pending labels confirmed page selection reset, Ctrl+A, Escape, two-label bulk approval, updated 49-row count, toast, and action-bar dismissal. The local service and temporary browser script were stopped/removed.

## DLJ-POST-T2-REVIEW — Post-Track 2 Design Review
- Date: 2026-11-24
- Files created: docs/design/dlj_post_track2_design_v2.md
- Review: 13 checklist items evaluated against live codebase (10 listed in v1 §13 plus 3 from the review brief)
- Findings: 1 PASS / 7 ISSUE / 5 BLOCKER
- Execution plan: 12 Codex prompts, 30 days estimated

## DLJ-POST-T2-DESIGN — Execution specification
- Updated docs/design/dlj_post_track2_design_v2.md in place with the five feature contracts, dual-DB migration, API payloads, worker behavior and release gates.
- Execution plan: 12 ordered Codex prompts, 30 engineering days. Track 2 work still in progress is estimated separately.
- B3 compatibility check: test_bulk_review.py passed 8/8 on SQLite and 8/8 on PostgreSQL.

## DLJ-B4 — Scoped Search
- Date: 2026-11-24
- Files created: `test_search.py` (exactly 6 cases).
- Files modified: `labeling_router.py` (search on pending), `frontend/src/screens/ScoredQueue.tsx` (search input and 300 ms debounce), `frontend/src/api.ts` (search option), `frontend/src/index.css` (search styling).
- Parameter: `GET /v1/labels/{domain_id}/pending?search=<query>` accepts at most 200 characters. A nonblank query matches case-insensitive literal substrings in `label_id`, `annotator_id`, `category`, or stored `text`. Search uses the existing tenant/domain/category/pending filters before count, sorting, and pagination. Empty or whitespace-only search leaves the queue unfiltered. `X-Total-Count` reports the filtered count; the response remains a bare array.
- Queue: Full-width search input below filters, 300 ms debounce, clear control, filtered result count, first-page reset, and preserved sort order. Selection resets when the applied search changes.
- Tests: 6 passed (SQLite) / 6 passed (PostgreSQL). Full collectable suite: 336 passed (SQLite) / 336 passed (PostgreSQL), with the three live Docker scripts and standalone live operations script excluded.
- mypy: clean on `labeling_router.py` and `db/repository.py`.
- Build: passed (`tsc` and Vite).
- Final review: read every function in `labeling_router.py` and `ScoredQueue.tsx`; confirmed filtered count and rows share the same predicates, sort applies before pagination, and empty search matches the unfiltered queue.

## DLJ-PW-EXPAND — Playwright Test Expansion
- Date: 2026-11-24
- Files created/modified: e2e/track2.spec.ts
- Tests added: 21 Playwright tests covering signup, sample data, settings, enhanced queue, review card, and signup banner.
- Previous PW count: 31 observed (7 smoke + 24 screens; the requested 32 baseline was off by one).
- New PW count: 52 in 3 files.
- Build: passed.
- Test list: verified (--list). No browser run or server start, as requested.
- TypeScript: e2e/tsconfig.json does not exist; direct tsc check of track2.spec.ts passed.

## DLJ-B5 — Inline NER Span Editor
- Date: 2026-11-24
- Files created: `frontend/src/components/NEREditor.tsx`, `test_span_edit.py`, `e2e/ner_editor.spec.ts`.
- Files modified: `labeling_router.py`, `frontend/src/screens/ReviewCard.tsx`, `frontend/src/components/NERViewer.tsx`, `frontend/src/api.ts`, `frontend/src/index.css`.
- API: `POST /v1/labels/{domain_id}/items/{label_id}/relabel` accepts optional `spans` alongside the existing category and current revision token. It validates at most 100 nonoverlapping, bounded Unicode code-point spans against stored text, derives omitted span text, and rejects mismatches. A span-only change creates an audited successor revision; stale tokens return 409. Relabel resolves the current revision from the original label ID for repeat edits.
- Storage: The existing one-to-one `label_content` table owns NER spans and content type. Edited spans are written as `text_ner` on the successor revision; `label_log` remains the source-text and revision table. No redundant `label_log.spans` column was added.
- UI: ReviewCard provides drag selection, inline entity-type choice, highlight click to change or delete, Escape to close, unsaved indicator, and Save Spans. The read-only NER viewer remains for verified labels. Both viewers use the same stable entity colors. Empty domain categories show a custom type input in the editor.
- Tests: 9 new Python cases; 345 passed on SQLite and 345 passed on PostgreSQL in the full collectable suite (live Docker scripts and standalone live operations script excluded). Two new Playwright tests passed against the Vite UI with mocked API responses, covering Unicode selection/save, type change, and deletion.
- mypy: clean on `labeling_router.py`, `db/models.py`, and `db/repository.py`. Build: passed (`tsc` and Vite).

## DLJ-C2+C3 — TagSelector + Image Viewer
- Date: 2026-11-24
- Files created: `test_tags_image.py`, `frontend/src/components/TagSelector.tsx`, `frontend/src/components/ImageViewer.tsx`, `e2e/tags_image.spec.ts`.
- Files modified: `labeling_router.py` (optional tags in relabel), `frontend/src/screens/ReviewCard.tsx` (tag editor and image viewer), `frontend/src/api.ts` (tag request type), `frontend/src/index.css` (component styling).
- Features: Multi-label chips with autocomplete, custom tags, case-insensitive duplicate guard, keyboard removal and dismissal, unsaved state, and Save Tags. Image classification shows a bounded, contained image, category badge, loading state, and broken-image message. The existing CategorySelector remains available for image category relabeling.
- Storage/API: The existing `label_content.tags_json`, `content_type`, and `image_url` fields back these views; no duplicate `label_log` columns were added. Tag edits use the existing category and revision token, create an audited successor revision, trim and deduplicate tags case-insensitively, and enforce 20 tags and 50 characters each. Plain text content upgrades to `text_multilabel` on tag save.
- Tests: 6 passed (SQLite) / 6 passed (PostgreSQL). Full collectable suite: 351 passed (SQLite), excluding the live Docker and operations scripts. Two Playwright browser checks passed for tag autocomplete/edit/save and image error handling.
- mypy: clean on `labeling_router.py`.
- Build: passed (`tsc` and Vite).

## DLJ-D1+D2 — Polish (Shortcuts, Dark Mode, Guidelines, IAA)
- Date: 2026-11-24
- Files created: test_polish.py, e2e/polish.spec.ts, frontend/src/components/KeyboardShortcuts.tsx, frontend/src/components/ShortcutsModal.tsx, frontend/src/components/GuidelinesPanel.tsx, frontend/src/components/IAAPanel.tsx
- Files modified: frontend/src/App.tsx (shortcuts mount and theme toggle), frontend/src/screens/ReviewCard.tsx (guidelines toggle and text-entry shortcut guard), frontend/src/screens/ScoredQueue.tsx (j/k/Enter focus), frontend/src/screens/Dashboard.tsx (IAA card), frontend/src/screens/Settings.tsx (guidelines editor), frontend/src/api.ts, frontend/src/index.css (dark mode), labeling_router.py (guidelines endpoints), dashboard_router.py (IAA endpoint), db/models.py (guidelines column), db/migrate.py
- Features: Global keyboard shortcuts and ? help modal, dark mode toggle with system preference, annotation guidelines editable in Settings and viewable on Review, IAA using current verified annotations paired by source_task_id with Cohen's kappa.
- Tests: 8 passed (SQLite) / 8 passed (PostgreSQL); full collectable suite 359 passed; 2 Playwright polish checks passed.
- mypy: clean on labeling_router.py, dashboard_router.py, db/models.py, db/migrate.py.
- Build: passed.
- Access limitation: current auth has no admin role; any authenticated key belonging to the domain's tenant can edit guidelines.

## DLJ-FIX-BE1 — Billing/Webhook Hardening

- Date: 2026-11-24
- Findings fixed: P1.1, P1.5, P1.6, P1.10, P1.15
- Files modified: `billing.py`, `db/models.py`, `db/migrate.py`, `test_billing.py`, `test_account.py`
- Files created: `test_billing_fixes.py`
- Webhook: A missing secret returns 503 unless `PADDLE_SANDBOX=true`. Checkout includes the purchasing key UUID. Activation resolves the linked customer first, then the explicit key. Legacy tenant-only transactions use the oldest eligible key with UUID as a tie-breaker. Customer IDs have a partial unique index.
- Entitlements: Subscription mutations require an event ID and timezone-aware occurrence time. Each accepted event gets a durable receipt in the entitlement transaction. Replays return 409, and stale events preserve newer state. An email uniqueness conflict preserves both the tier change and the original contact. Unrecognized products return 400.
- Tests: 10 passed (SQLite) / 10 passed (PostgreSQL). Full suite: 388 passed, 1 skipped. The PostgreSQL-only migration test also passed on PostgreSQL. Concurrent duplicate deliveries yielded one 200 and one 409 on each database.
- mypy: clean on `billing.py`, `trial_guard.py`, and `db/models.py`.

## DLJ-FIX-FE — Frontend State Race + Domain-Switch Fixes

- Date: 2026-11-24
- Findings fixed: Sweep 2 P1.1-P1.7 + P2.19 + P2.20
- Files modified: `frontend/src/screens/ReviewCard.tsx`, `frontend/src/screens/ScoredQueue.tsx`, `frontend/src/screens/Settings.tsx`, `frontend/src/components/CategorySelector.tsx`, `frontend/src/api.ts`, `frontend/src/App.tsx` (and generated `frontend/dist/index.html`).
- Files created: `e2e/fix_state.spec.ts`
- Frontend build: passed
- PW test list: verified (62 tests total, including the four new state tests); new spec type check passed. `e2e/tsconfig.json` does not exist, so the requested project check reported that missing file.

## DLJ-FIX-BE2 — Migration Safety
- Date: 2026-11-24
- Findings fixed: P1.3, P1.4
- Files modified: db/migrate.py
- Files created: test_migration_fixes.py
- PostgreSQL timestamp additions use TIMESTAMPTZ. Previously migrated timezone-naive values are interpreted as UTC during repair. SQLite additions use TIMESTAMP.
- The SQLite label_log rebuild stages and restores label_content in a savepoint with foreign keys enforced. A count mismatch rolls back the rebuild. Tests covered NER spans, tags, image URLs, rollback, cascade deletion, repeat upgrades and fresh-schema column types.
- Tests: 5 passed (SQLite) / 5 passed (PostgreSQL). Each run skipped the other dialect’s timestamp test. All six regression cases passed across the two runs. Full suite with the four requested exclusions: 388 passed, 1 skipped.
- mypy: clean on db/migrate.py, db/models.py and db/connection.py.

## DLJ-FIX-BE3 — Relabel Safety + Input Validation

- Date: 2026-11-24
- Findings fixed: P1.2, P1.8, P1.9, P1.16, P1.17, P1.19, P2.6
- Files modified: `labeling_router.py`, `label_studio.py`, `jm_service.py`, `test_tasks.py` (updated schema fixture for the new relabel rule)
- Files created: `test_validation_fixes.py`
- Tests: 14 passed (SQLite) / 14 passed (PostgreSQL); full suite 388 passed, 1 skipped
- mypy: clean

## DLJ-RESWEEP-BE — Backend Re-Sweep (Post-Fix)

- Date: 2026-11-24
- Dimensions: 8 (fix verification, interaction, auth, data integrity, validation, errors, test gaps, new issues)
- Files analyzed: 80, including 46 application route registrations
- Findings: P1=23, P2=24, P3=3
- Fix verification: 12 CLOSED, 7 PARTIAL, 7 OPEN, 0 REGRESSED across the 26 published P1 findings
- Verification: full default pytest suite 388 passed, 1 skipped. Six relevant test modules in forward and reverse order each returned 59 passed, 1 skipped on both database configurations. Playwright listed 62 tests across 7 files. Live operations and provider calls were not exercised.
- Report: [docs/quality/dlj_resweep_backend.md](quality/dlj_resweep_backend.md)

## DLJ-RESWEEP-FE — Frontend Re-Sweep (Post-Fix)
- Date: 2026-11-24
- Dimensions: 8 (fix verification, state mgmt, API contracts, Track 2 features, accessibility, dark mode, build/deploy, E2E coverage)
- Components analyzed: 27 (App, 8 screens, 18 child components)
- Findings: P1=7, P2=26, P3=8
- Fix verification: 8 CLOSED, 1 PARTIAL, 0 OPEN, 0 REGRESSED using the IDs in the re-sweep brief. Using the original report IDs: 5 CLOSED, 1 PARTIAL, 3 OPEN, 0 REGRESSED.
- Track 2 features: 1 COMPLETE, 10 PARTIAL, 0 BROKEN (11 feature groups defined in the report)
- Verification: frontend type-check and production build passed; Playwright 59 passed / 3 failed, including 4/4 state-fix tests passed.
- Report: docs/quality/dlj_resweep_frontend.md

## DLJ-PW-FLOWS — Playwright Flow + Component Tests

- Date: 2026-11-24
- Files created: `e2e/flows.spec.ts`, `e2e/components.spec.ts`
- Flow tests: 10 (multi-step interaction sequences)
- Spot tests: 30 (component-level coverage)
- Total PW tests: 102
- Typecheck: passed (direct TypeScript check of both new specs; `e2e/tsconfig.json` is absent)
- Browser verification: 40 new mocked tests passed.
- Current UI limits covered as implemented: queue search is re-entered after returning from review; category changes save immediately; a missing image URL does not mount ImageViewer. No application code changed.

## DLJ-FIX-R2-BE — Round 2 Backend Fixes

- Date: 2026-11-24
- Findings fixed: R14, R44, R13, R35, R30, R45, R18, R31, R29, R11
- Files modified: `billing.py`, `scheduler.py`, `labeling_router.py`, `label_studio.py`, `trial_guard.py`, `jm_service.py`, `test_validation_fixes.py`, `test_deployment.py`
- Files created: `test_resweep_fixes.py` (19 regression cases)
- Retention cleanup locks and rechecks the cancelling key in the deletion transaction, including subscription identity, and skips tenants with another active key. Cancellation events bypass product validation. Bulk verification accepts explicit outcome and warns on implicit truth derivation. Batch conflict logs omit SQL parameters. Legacy domain creation rejects pipe separators. Verified-incorrect corrections must change category. Cancelled paid keys use the trial daily cap. Connector annotations and numeric factors are validated; config writes use a unique temporary file and atomic replacement.
- Tests: 19 focused passed (SQLite) / 19 focused passed (PostgreSQL); full SQLite suite 407 passed, 1 skipped.
- mypy: clean across the eight requested modules.

## DLJ-FIX-R2-FE — Round 2 Frontend + Deployment Fixes

- Date: 2026-11-24
- Findings fixed: S7.1, S1.1, S1.2, S2.1, S2.2, S3.1, S8.1
- Files modified: `Dockerfile`, `.dockerignore`, `frontend/src/screens/Upload.tsx`, `frontend/src/api.ts`, `frontend/src/App.tsx`, `frontend/src/screens/Signup.tsx`, `frontend/src/screens/ReviewCard.tsx`, `frontend/src/screens/ScoredQueue.tsx`, `frontend/src/components/NEREditor.tsx`, `frontend/src/components/TagSelector.tsx`, `e2e/screens.spec.ts`, `e2e/track2.spec.ts`
- Files created: `e2e/fix_round2.spec.ts`, `e2e/tsconfig.json`
- Frontend build: passed; frontend and Playwright typechecks: passed
- PW tests: 107 passed, including all 3 previously failing tests
- Docker image build: unavailable in this environment (Docker CLI absent in Windows and WSL)

## DLJ-SWEEP3-BE — Backend Sweep Round 3

- Date: 2026-11-24
- Dimensions: 8
- Files analyzed: 35
- Findings: P1=20, P2=13, P3=2
- Round 2 fix verification: 5 CLOSED, 5 PARTIAL, 0 OPEN, 0 REGRESSED
- Remaining open P1s (all rounds): 20 in the backend ledger
- Verification: 408 tests collected. The four fix modules returned 48 passed and 1 dialect-specific skip on each of SQLite and PostgreSQL, including all 19 round 2 cases.
- Report: [docs/quality/dlj_sweep3_backend.md](quality/dlj_sweep3_backend.md)

## DLJ-SWEEP3-FE — Frontend Sweep Round 3

- Date: 2026-11-24
- Dimensions: 8
- Components analyzed: 27 (App, 8 screens, 18 child components)
- Findings: P1=5, P2=21, P3=4
- Round 2 fix verification: 5 CLOSED, 2 PARTIAL, 0 OPEN, 0 REGRESSED
- Remaining open P1s (all rounds): 5 distinct frontend findings, including S1.3 outside the seven-fix denominator
- Verification: frontend and E2E typechecks and frontend production build passed. Playwright: 107 passed, 0 failed across 10 specs. Docker image runtime unverified.
- Report: docs/quality/dlj_sweep3_frontend.md

## DLJ-ARCH-REDESIGN — Structural Redesign Specification

- Date: 2026-11-24
- Sections: 7 (diagnosis, legacy disposition, billing FSM, frontend credential model, integration harness, execution plan, P1 closure map)
- Open P1s addressed: 24 of 24 distinct open findings in the specification; implementation and closure gates remain outstanding.
- Phases: 7 (P0–P6)
- Total effort: 47 engineering days; estimated 24–30 working days with three engineers and reviewer/operations support.
- Report: [docs/design/dlj_arch_redesign_v1.md](design/dlj_arch_redesign_v1.md)

## DLJ-FIX-R3-FE — Round 3 Frontend Fixes

- Date: 2026-11-24
- Findings fixed: 5 FE P1s (bulk outcome, signup race, CSV residue, category/tag conflict, usage crash).
- Files modified: `frontend/src/api.ts`, `frontend/src/screens/Signup.tsx`, `frontend/src/screens/Upload.tsx`, `frontend/src/screens/ReviewCard.tsx`, `frontend/src/screens/Settings.tsx`, `frontend/src/components/CategorySelector.tsx`, `frontend/src/components/TagSelector.tsx` (and generated `frontend/dist/index.html`).
- Files created: `e2e/fix_round3.spec.ts`.
- Frontend build: passed; frontend TypeScript check passed. The root `npx tsc` resolves TypeScript 4.9.5 and cannot parse the existing E2E config; the frontend TypeScript compiler checked `e2e/tsconfig.json` successfully.
- PW tests: 5 passed in `fix_round3.spec.ts`; 112 tests listed across 11 files.

## DLJ-ARCH-REDESIGN-V2 — Merged Execution Plan

- Date: 2026-11-24
- Replaces: dlj_arch_redesign_v1.md + dlj_post_track2_design_v2.md
- P1s: 21 BLOCKS LAUNCH, 3 ACCEPTABLE RISK, 3 DEFERRED (v1.1; the same three accepted risks)
- Merged prompts: 12 in 7 waves
- Total effort: 28 days wall-clock with two engineering slots (38 engineer-days)
- Integration scenarios: 27 (from v1's 32)
- Report: [docs/design/dlj_arch_redesign_v2.md](design/dlj_arch_redesign_v2.md)

## DLJ-FIX-R3-BE — Round 3 Backend Fixes

- Date: 2026-11-24
- Findings fixed: R14 (complete), R44 (complete), R13 (complete), R45 (complete), R18 (complete), R01, R03, R09
- Files modified: `billing.py`, `scheduler.py`, `trial_guard.py`, `labeling_router.py`, `label_studio.py`, `db/repository.py`, `label_health/api.py`, `test_content.py`, `test_resweep_fixes.py`
- Files created: `test_sweep3_fixes.py`
- Tests: 15 passed (SQLite) / 15 passed (PostgreSQL); full suite 422 passed, 1 skipped
- mypy: clean

## DLJ-SWEEP4-BE — Backend Sweep Round 4 (Convergence)

- Date: 2026-11-24
- Dimensions: 6
- New findings: P1=1, P2=3, P3=1
- Round 3 fix verification: 4 CLOSED, 4 PARTIAL, 0 OPEN
- Cumulative P1 closed: 21 of 40 distinct (52.5%). Two additional issues downgraded, 17 still P1.
- Structural P1s remaining: 11 (8 scheduled in the merged plan, 3 accepted and deferred to v1.1)
- Convergence: not ready for unrestricted Post-Track 2 feature implementation. Ready to start merged prompt 00 and the corrective waves.
- Verification: five fix modules, 63 passed and one dialect-specific skip on each of SQLite and PostgreSQL. Full default suite: 422 passed, 1 skipped.
- Report: docs/quality/dlj_sweep4_backend.md

## DLJ-SWEEP4-FE — Frontend Sweep Round 4 (Convergence)

- Date: 2026-11-24
- Dimensions: 6
- New findings: P1=1, P2=2, P3=0
- Round 3 fix verification: 1 CLOSED of 5; 4 PARTIAL
- FE P1 convergence: 1 new, 4 carried forward, 5 open
- P2s incidentally improved: 3 partially improved, 0 fully closed
- Convergence: not ready for Post-Track 2
- Verification: production build and frontend/E2E typechecks passed; Chromium 110 passed, 2 failed across 11 specs.
- Report: docs/quality/dlj_sweep4_frontend.md

## DLJ-ARCH-V2-FIXES — Integration Budget + Fix Credit

- Date: 2026-11-24
- Changes: (1) Wave 4 includes a joint 04+05 integration day, bringing the schedule to 29 working days. (2) Pre-existing fix credit covers 19 launch-blocking P1s and 2 previously closed P1 regressions (R44 and R18), 21 IDs in total.
- Effort adjustment: 38 → 37 engineer-days (3 saved through test reuse, 2 added for both engineers on integration day).
- File modified: docs/design/dlj_arch_redesign_v2.md

## DLJ-FIX-R4 — Round 4 Combined Fixes

- Date: 2026-11-24
- FE fixes: bulk outcome field and explicit selection, signup request identity, shared review mutation lock, null usage counters, deferred credential cleanup
- BE fixes: R13, R45, R03, R09 partials completed; stalled upload timeout and admission release
- Files modified: frontend/src/api.ts, App.tsx, screens/Signup.tsx, ReviewCard.tsx, Settings.tsx, ScoredQueue.tsx, components/CategorySelector.tsx; labeling_router.py, dashboard_router.py, db/repository.py, label_health/api.py; existing Playwright expectations and test_sweep3_fixes.py
- Files created: test_round4_fixes.py, e2e/fix_round4.spec.ts, docs/quality/dlj_fix_round4_code_audit.md
- PW: 118 passed, 0 failures (including both previously failing bulk payload assertions)
- pytest: 432 passed, 1 skipped; round 4 tests 10 passed on SQLite and 10 on PostgreSQL
- mypy: clean
- Frontend build and TypeScript checks: passed

## DLJ-SWEEP5 — Convergence Sweep (Round 5, Combined BE+FE)

- Date: 2026-11-24
- Dimensions: 5
- Round 4 fixes: 6 CLOSED of 10, 4 PARTIAL
- FE P1: 2
- BE P1: 2 patchable remaining + 10 structural launch blockers + 3 accepted risks = 15
- Tests: 432 pytest passed, 1 skipped + 118 Playwright passed; focused PostgreSQL run 10 passed
- Execution plan: NOT READY
- Report: docs/quality/dlj_sweep5_convergence.md

## DLJ-FIX-R5 — Round 5 Combined Fixes (Red-Green Verified)

- Date: 2026-11-24
- Methodology: RED-GREEN-RED — each test failed before its fix and passed afterward; assertions depend on the changed code paths
- FE fixes: cross-tab epoch invalidation (R3-01+R4-01), draft preservation on canonical navigation (R3-03), persisted receipt cleanup
- BE fixes: annotator projection (R45), exception sanitization (N02), webhook action type guard (N03)
- Files modified: frontend/src/App.tsx, frontend/src/screens/Signup.tsx, frontend/src/screens/ReviewCard.tsx, dashboard_router.py, db/connection.py, scheduler.py, label_studio.py
- Files created: test_round5_fixes.py, e2e/fix_round5.spec.ts, scripts/check_round5.py
- Red-green evidence: 6/6 fixes verified by red-green; executable post-checks passed
- PW: 121 passed (0 failures)
- pytest: 436 passed, 1 skipped; focused PostgreSQL tests 4 passed
- mypy: clean
- Frontend build and TypeScript checks: passed
- Partials closed: R3-01, R4-01, R3-03, R45
- Patchable P1s closed: N02, N03

## DLJ-SWEEP6 — Convergence Sweep (Round 6, Full Broad Audit)

- Date: 2026-11-24
- Dimensions: 6 (fix verification + broad BE + broad FE + tests + P1 scorecard + gate)
- Round 5 fixes: 5 CLOSED of 6; N02 PARTIAL
- New findings: P1=5, P2=3, P3=0
- Definitive P1: patchable=7 (4 BE, 3 FE), structural=9, accepted=3; total=19
- FE P1: 3
- Tests: 436 pytest passed, 1 skipped + 121 Playwright passed; round 5 module 4 passed on each database
- Execution plan: NOT READY
- Report: docs/quality/dlj_sweep6_convergence.md

## DLJ-FIX-R6 — Round 6 Combined Fixes (Red-Green Verified)

- Date: 2026-11-25
- Methodology: RED-GREEN-RED; all seven regression tests failed on their original paths before the application changes and passed afterward
- BE fixes: commit before response (B6-01), complete diagnostic sanitization (N02), connector delivery ordering (B6-02), billing webhook body limit (B6-03)
- FE fixes: Save Tags draft preservation (R3-03), whole-store clear (F6-01), removal of source File from browser history (F6-02)
- Files modified: db/connection.py, db/models.py, db/migrate.py, labeling_router.py, auth.py, account.py, label_studio.py, billing.py, scheduler.py, frontend/src/App.tsx, frontend/src/screens/ReviewCard.tsx, frontend/src/screens/Upload.tsx, frontend/src/screens/HealthReport.tsx, test_round5_fixes.py
- Files created: test_round6_fixes.py, e2e/fix_round6.spec.ts, frontend/src/reportHandoff.ts, scripts/check_round6.py, docs/quality/dlj_fix_round6_code_audit.md
- Red-green evidence: 7/7 verified; 15 shared-session write endpoints enumerated, 15 explicit commits, 0 missing
- PW: 124 passed (0 failures)
- pytest: 443 passed, 1 skipped; focused PostgreSQL round 6 tests 7 passed
- mypy: clean; frontend build and TypeScript checks passed
- Patchable P1s closed: B6-01, N02, B6-02, B6-03, R3-03, F6-01, F6-02

## DLJ-SWEEP7 — Convergence Sweep (Round 7, Full Broad Audit)

- Date: 2026-11-25
- Dimensions: 7 (fix verification + broad BE + broad FE + tests + P1 scorecard + gate + self-check)
- Round 6 fixes: 3 CLOSED of 7, 4 PARTIAL
- New findings: P1=2, P2=7, P3=0
- Definitive P1: patchable=6, structural=9, accepted=3 (18 total)
- FE P1: 2
- Tests: configured pytest 443 passed, 0 failed, 1 skipped; SQLite pytest 442 passed, 1 failed, 1 skipped; Playwright 124 passed of 124
- Execution plan: NOT READY
- Self-check: 76/76 files, 46/46 application endpoints (22 write-capable)
- Report: docs/quality/dlj_sweep7_convergence.md

## DLJ-DESIGN-V3 + PROMPT-00 — Plan Update and Harness

- Date: 2026-11-25
- Part A: Updated `docs/design/dlj_arch_redesign_v2.md` to v3. The former 12-prompt schedule becomes Prompt 00 followed by seven delivery prompts (A–F and 12) in six waves, with five mandatory independent Astra reviews.
- Estimate: 29 → 27 working days, including 2.5 review days. Effort: 37 → 33 engineer-days.
- PostgreSQL is primary. SQLite is advisory. R24 moves to ACCEPTABLE RISK. The release ledger contains 24 launch obligations, four accepted risks and one closed commit-ordering contract.
- Sweep 5–7 findings assigned: A owns B6-03 and expanded N02, B owns expanded R3-03 and F7-01, C owns B6-02 and B7-01.
- Part B: Built `tests/harness/` with isolated PostgreSQL schemas, real application routes, data factories, browser contracts, scenario shells and a separate advisory SQLite CI job.
- Endpoints covered: 46 of 46. All 22 write contracts observe durable state by HTTP response start using a separate reader or a test provider ledger.
- Scenarios shelled: 27 of 27, all skipped with an owning prompt and acceptance criteria. Known-failure tests: 6 of 6, all strict xfails.
- Harness results: 55 passed (46 HTTP and nine browser contracts), 27 skipped, six xfailed on each of PostgreSQL and SQLite.
- Existing tests: 443 pytest passed, one skipped. All 124 Playwright tests passed against an isolated service with a fresh SPA build.
- mypy: clean across 26 harness source files. Post-check: `tests/harness/README.md`. Next gate: independent R1 review before Prompt A.

## DLJ-R1 — Harness Review (Post-Wave 1)

- Date: 2026-11-25
- Contracts: 46/46. Write durability: 22/22 serial paths verified at response start. Overlapping calls can suppress a required observer.
- Scenarios: 27/27 correctly owned. Known failures: 6/6 reproduced as strict expected failures.
- Existing: 443 pytest passed, one skipped. Playwright: 124 passed with two workers; the two default eight-worker runs passed 100/124 and 105/124.
- Prompt A: NOT READY. Correct root pytest discovery, request-scoped durability observations, identity/billing and DTO contract gaps, and the browser gate configuration.
- Report: docs/quality/dlj_r1_harness_review.md

| 2026-11-25 | Paddle checkout URL fix | PASS | Option A: construct hosted checkout URL from txn_id instead of using checkout.url field. Added error logging. |

## DLJ-PADDLE-JS — Paddle.js Overlay + Checkout URL Revert

- Date: 2026-11-25
- Reverted billing.py to return original checkout.url from Paddle API
- Added Paddle.js to frontend/index.html with sandbox environment
- Updated test assertions to match original checkout.url format
- Tests: 60 passed, 27 skipped, 6 expected failures
- mypy: clean
- Frontend build: passed
- Live verification: pending (need to redeploy and test button click)

## DLJ-R1-FIXER — R1 Harness Blocker Fixes

- Date: 2026-11-25
- Harness blockers addressed: 5/5 (pytest discovery, request-owned durability, identity/billing entry contracts, DTO freeze, repeatable browser worker count).
- Files modified: `tests/harness/conftest.py`, `tests/harness/fixtures/factory.py`, `tests/harness/contracts/test_auth.py`, `test_billing.py`, `test_labels.py`, `test_dashboard.py`, `test_revisions.py`, `playwright.config.ts`.
- File created: `tests/harness/test_observers.py` (overlapping observed writes and missing-observation failure).
- Combined root discovery: 537 collected, exit 0 with the live/ops and untracked live Paddle script excluded. Combined execution before the final observer test: 500 passed, two failed, 28 skipped, six xfailed. The two failures are existing checkout tests expecting the earlier Paddle response shape.
- Harness on PostgreSQL: 60 passed, 27 skipped, six xfailed. SQLite advisory run before the final observer test: 59 passed, 27 skipped, six xfailed. The added observer test passed separately.
- Existing offline suite: 441 passed, two failed, one skipped. The checkout failures reproduce in isolation. The untracked `scripts/test_paddle.py` fails on a live SSL request during unconstrained root collection.
- Playwright: 124 passed with two configured workers against an isolated service.
- mypy: clean for harness conftest and factory.
- Next gate: Prompt A remains pending until the two existing checkout tests are reconciled with the current billing response contract and the offline root suite passes.

## DLJ-PROMPT-A-WIP — Incomplete delivery

- Date: 2026-11-25
- Added both A schema blocks to ORM models and additive migration columns; historical backfill and upgraded-schema constraint validation remain open.
- Tightened Label Studio project, task, category, annotation and annotator ID boundaries; added focused PostgreSQL/SQLite harness regressions in `tests/harness/test_prompt_a_boundaries.py`.
- S1–S14 remain skipped: focused boundary checks do not satisfy the complete scenario oracles.
- Verification: `tests/` 62 passed, 27 skipped, six xfailed; `test_jm_service.py` 29 passed; focused migration tests five passed and one skipped; changed-source mypy clean.
- Prompt A is **NOT COMPLETE**. Billing FSM, signup challenge and frontend, project CRUD/access, admission, historical provider repair, safe diagnostics, and full S1–S14 activation are outstanding. Do not advance to R2.

## DLJ-PADDLE-SITE — Go-Live Site Requirements

- Date: 2026-11-25
- Added /refund, a support email and legal links in the SPA footer, and a public pricing table at /#/pricing.
- Tests: 70 passed, 22 skipped, 4 xfailed on local PostgreSQL port 5433. Both runs collected 96 tests. The initial run on the default port 5432 had 68 fixture errors because PostgreSQL rejected the harness password, so an unchanged pass count could not be established.
- Frontend build: passed. Chromium verified the contact link, the three public HTML policies and all four pricing rows on localhost:8080.
- mypy: clean (jm_service.py and legal_pages.py).
| 2026-11-25 | Contact email on legal pages | PASS | Added support@dakshineshwari.net to /terms, /privacy, /refund and /attribution server HTML |

## DLJ-PROMPT-A-2 — Prompt A Completion

- Date: 2026-11-25
- P1s addressed: R02, R14, R19, N05, B6-03, R08, R09, N02, N03, R05, R23 (11 of 11).
- Scenarios activated: S1–S14 (14 of 14); additional project, invite, archive, and historical-key recovery tests are active.
- Schema: both A migration blocks from A-1 are applied; A-2 added proof-rotation markers and guarded historical provider repair. New tables across Prompt A: 11. New domain/key columns across Prompt A: 9.
- Billing FSM: subscription lifecycle, payer-bound checkout intent, current subscription binding, transition log, tenant-serialized retention, and bounded webhook admission.
- Signup: register → mailbox challenge (202) → single-use confirm (201). The first upgrade deactivates active historical email-linked keys without mailbox proof; a successful challenge rotates their digest in place, preserving tenant and billing history. Previously revoked keys without the migration marker cannot self-reactivate.
- Project routes: create/list, versioned settings, member grants, mailbox-bound invites and acceptance. Owner-only archive/reactivation and admin grants, inviter authority recheck, and read-only archive enforcement on HTTP and connector writes are covered.
- Admission: bounded report/upload and billing readers before body parsing. Diagnostics: database and job errors use approved diagnostic fields.
- Historical repair: confirmed Paddle links are bound to an unambiguous payer; ambiguous/legacy links are quarantined; a guarded manifest supports conditional undo. PostgreSQL is authoritative and SQLite is advisory.
- Files modified: `auth.py`, `billing.py`, `account.py`, `labeling_router.py`, `label_studio.py`, `scheduler.py`, `trial_guard.py`, `db/models.py`, `db/migrate.py`, `db/connection.py`, `jm_service.py`, `label_health/api.py`, `email_service.py`, `frontend/src/api.ts`, `frontend/src/screens/Signup.tsx`, and affected pytest/Playwright contracts.
- Files created: `projects_router.py`, `db/tenant_lock.py`, `tests/harness/test_prompt_a_projects.py`, `tests/harness/test_prompt_a_lifecycle.py`.
- Tests: combined root suite 544 passed, 14 skipped, 4 xfailed; `tests/` PostgreSQL and SQLite advisory each 100 passed, 13 skipped, 4 xfailed; PostgreSQL migration tests 6 passed, 1 skipped.
- mypy: clean (12 service/model files). Frontend build and TypeScript checks: passed. Playwright: 124 passed.
- Release note: first-upgrade deactivation requires affected email-linked key holders to complete mailbox confirmation. Export role checks await the Prompt D export endpoint; the signup receipt remains visible until the user can save the one-time key. `transition_log` records applied changes; rejected and duplicate delivery attempts do not yet get separate persisted rows because `event_id` is the table's primary key, so R2 must resolve that audit contract before launch.
- Next gate: R2 Astra review (billing, projects and access); no production release decision is implied by this test pass.

## DLJ-R2 — Billing, Projects and Access Review (Post-Wave 2)

- Date: 2026-11-25
- P1 closure: 1/11 CLOSED, 10 PARTIAL, 0 OPEN.
- Scenarios: 3/14 PASS, 11 WEAK, 0 MISSING. All 14 ran.
- New review findings: P1=14, P2=8, P3=1.
- Tests: final serial PostgreSQL 100 passed, 13 skipped, 4 xfailed. SQLite advisory 100 passed, 13 skipped, 4 xfailed. PW 124 passed. Offline root discovery 562 collected, exit 0.
- Run variance: default PostgreSQL credentials failed on 5432. Overlapping primary runs on 5433 each had one browser failure. The focused retry and serial full run passed.
- Gate verdict: NOT READY.
- Deferred: export authorization through the future Prompt D endpoint. Billing decision history and safe legacy credential recovery must pass R2.
- Report: docs/quality/dlj_r2_review.md
- Next: correct the R2 findings and repeat the review before starting Prompt B or Prompt C.

## DLJ-R2-FIXER — R2 P1 Fixes + Scenario Strengthening

- Date: 2026-11-25
- P1 findings addressed: F1, F2, F3, F4, F5, F6, F7, F8, F10, F12, F15, F16, F17, F21 (14 of 14); independent R2 reopening remains the gate.
- P2 findings addressed: F13 and F18. F11's malformed connector dispatch now returns 422 before lookup.
- Scenarios strengthened: S2–S12 with claim and lock barriers, signed provider deliveries, fresh readback, diagnostic sinks, provider repair, and collision/ownership checks.
- Billing: purchaser, payer, tier and transaction are bound to checkout intent; signed sandbox webhooks, event-specific transitions, durable decision receipts, lifecycle notices and state versions cover entitlement changes.
- Retention and access: pending purchases, repair holds and disabled paid siblings protect tenant data; project mutations lock tenant then payer then project/member; ambiguous aliases are rejected and revisions retain the actual actor key.
- Historical repair: conflicting bindings quarantine only the affected tenant, guarded undo checks binding and trial start, and unknown signup ownership requires operator reconciliation.
- Files modified: `billing.py`, `auth.py`, `account.py`, `scheduler.py`, `projects_router.py`, `labeling_router.py`, `label_studio.py`, `trial_guard.py`, `db/models.py`, `db/migrate.py`, `db/connection.py`, `tests/harness/conftest.py`, `tests/harness/fixtures/factory.py`, `tests/harness/scenarios/test_s01_s06.py`, `tests/harness/scenarios/test_s07_s14.py`, `tests/harness/contracts/test_billing.py`, `test_billing.py`, `test_account.py`, `test_billing_fixes.py`, `test_resweep_fixes.py`.
- Files created: `db/entitlement.py`, `tests/harness/test_r2_fixes.py`.
- Tests: PostgreSQL `tests/` 123 passed, 13 skipped, 4 xfailed; SQLite advisory harness 122 passed, 14 skipped, 4 xfailed; offline root suite 444 passed, 1 skipped. Root discovery collected 585 with the known live Paddle import script excluded.
- mypy: clean on 13 service/model files. Playwright: 124 passed with two workers. No frontend source changed; frontend build was not repeated.
- Next gate: reopen the independent R2 billing, projects and access review before Prompt B or Prompt C.

## DLJ-R2-REOPEN — Billing, Projects and Access Review (Post-Fixer)

- Date: 2026-11-25
- Original P1 closure: 2/11 CLOSED, 9 PARTIAL, 0 OPEN.
- R2-found P1 closure: 4/14 CLOSED, 10 PARTIAL, 0 OPEN.
- Scenarios: 7/14 PASS, 7 WEAK, 0 MISSING. All 14 active on PostgreSQL.
- New findings: P1=3, P2=2, P3=0.
- Tests: PostgreSQL tests/ and standalone harness each 123 passed, 13 skipped, 4 xfailed. Advisory SQLite 122 passed, 14 skipped, 4 xfailed. Playwright 124 passed. Frontend build passed. Offline root discovery collected 585.
- Gate verdict: NOT READY.
- Report: docs/quality/dlj_r2_review.md
- Next: close the retention, billing, access and boundary findings and repeat R2. Prompt B and Prompt C remain blocked.

## DLJ-R2-FIXER-2 — R2 Reopen Criteria 1-5

- Date: 2026-11-25.
- Criterion 1 (retention): shared `effective_state` protects disabled, null-state paid siblings; tenant deletion terminalizes all siblings, audits every transition, and admin issuance refuses a destroyed tenant. PostgreSQL and SQLite regression checks passed.
- Criterion 2 (billing): retryable delivery attempts are audited separately from terminal receipts; premature signed updates can apply after creation. Resubscription requires a new subscription ID, the historical exemption checks customer and subscription provenance, and checkout metadata and audit IDs are bounded.
- Criterion 3 (access): invitation acceptance refreshes after locking and claims conditionally; payer and issuer key locks are sorted. UUID project selection resolves legacy alias collisions, credential actor identity uses one lookup, and domain-creating paths check payer entitlement.
- Criterion 4 (input and diagnostics): startup URL parsing is redacted, connector-derived IDs and actions are validated before writes, billing and report intake have hard waiter bounds, explicit null project settings return 422, and the PostgreSQL owner constraint matches its inverse.
- Criterion 5 (scenarios): S3, S4, S5, S6, S9, S10 and S12 gained waiter, diagnostic, nested input, boundary, retry, renewal and concurrent retention observations.
- New P1s addressed: N1, N2 and N3. New P2s addressed: N4 and N5. Independent closure review remains required.
- Files modified: `account.py`, `auth.py`, `billing.py`, `db/connection.py`, `db/migrate.py`, `db/entitlement.py`, `label_health/api.py`, `label_studio.py`, `labeling_router.py`, `projects_router.py`, `scheduler.py`, `tests/harness/scenarios/test_s01_s06.py`, `tests/harness/scenarios/test_s07_s14.py`, `tests/harness/test_r2_fixes.py`, `e2e/components.spec.ts`.
- Tests: sequential PostgreSQL `tests/` 130 passed, 13 skipped, 4 xfailed; SQLite advisory harness 127 passed, 16 skipped, 4 xfailed. The focused retention regression passed on both dialects. An overlapping run had fixture setup errors; the sequential PostgreSQL rerun passed.
- mypy: clean on 13 requested backend files. Frontend build: passed. Playwright: 124 passed with two workers.
- Next gate: independent R2 reopen review #2. Prompt B and Prompt C remain blocked until that gate passes.

## DLJ-R2-REOPEN-2 — Post-Fixer Round 2 Review

- Date: 2026-11-25
- Original P1 closure: 5/11
- First-R2 P1 closure: 9/14
- Reopen P1 closure: 1/3
- Scenarios: 10/14 PASS, 4 WEAK (S3, S5, S6, S10), 0 MISSING
- New findings: P1=2, P2=1, P3=0
- Tests: PostgreSQL tests/ and standalone harness each 130 passed, 13 skipped, 4 xfailed. SQLite advisory 127 passed, 16 skipped, 4 xfailed. PW first run 123 passed and 1 failed, isolated full rerun 124 passed. Frontend build passed.
- Independent upgrade check: migrated a populated pre-A PostgreSQL schema twice, verified the disabled paid payer's domain survived sibling cleanup and executed the named ownership-constraint inverse.
- Gate verdict: NOT READY
- Report: docs/quality/dlj_r2_review.md
- Next: resolve the outstanding closure rows and scenario evidence before repeating R2. Prompt B and Prompt C remain blocked.

## DLJ-R2-FIXER-3 — Contract-aligned fixes

- Date: 2026-11-25
- Contract 1 (eligibility): unified checkout/fulfilment/issuance/cleanup eligibility via `resolve_entitlement`; added timestamp tiebreaking, historical provenance checks, disposition-aware receipt retry, and mixed-tombstone normalization.
- Contract 2 (lock order): rechecked collaborator roles after locking, included the acceptor key in sorted invitation locks, and rejected UUID-shaped public aliases.
- Contract 3 (validation first): validated connector shape before payer access, bounded action IDs, validated full provider transaction IDs, and gated project creation on payer eligibility.
- Contract 4 (scenarios): strengthened S3 with peak/recovery assertions, S5 with ground-truth and validation-order checks, S6 with action boundaries, and S10 with both renewal/cleanup commit orders plus reconciliation evidence.
- Findings closed by contract alignment: N6, N7, R02, R14, R19, F1, F2, N1, N2, N03, R05, F6, F16, F17, plus N8 P2.
- Files modified: `account.py`, `auth.py`, `billing.py`, `db/entitlement.py`, `db/migrate.py`, `db/models.py`, `labeling_router.py`, `label_studio.py`, `projects_router.py`, `scheduler.py`, `trial_guard.py`, `frontend/src/screens/ScoredQueue.tsx`, `tests/harness/contracts/test_billing.py`, `tests/harness/scenarios/test_s01_s06.py`, `tests/harness/scenarios/test_s07_s14.py`, `tests/harness/test_r2_fixes.py`.
- Tests: PostgreSQL `tests/` and standalone harness each 134 passed, 13 skipped, 4 xfailed; SQLite advisory harness 131 passed, 16 skipped, 4 xfailed.
- mypy: clean on all 13 requested backend files.
- Playwright: 124 passed in both full runs.
- Frontend build: passed.
- Next gate: R2 reopen review #3.

## DLJ-R2-REOPEN-3 — Contract-verified review

- Date: 2026-11-25
- Contract 1 (eligibility): PARTIAL
- Contract 2 (lock order): PARTIAL
- Contract 3 (validation): PARTIAL
- Contract 4 (scenarios): PARTIAL
- P1 closure: 19/30 incoming findings CLOSED, 11 PARTIAL
- Scenarios: 10/14 PASS, 4 WEAK (S3, S5, S6, S10), 0 MISSING
- New findings: P1=3, P2=1, P3=0
- Tests: PostgreSQL full and standalone each 134 passed, 13 skipped, 4 xfailed. Advisory SQLite 131 passed, 16 skipped, 4 xfailed. PW 124 passed ×2. Initial run variance is recorded in the report.
- Gate verdict: NOT READY
- Report: docs/quality/dlj_r2_review.md
- Next: resolve the documented reopen criteria and repeat independent R2 before Prompt B or Prompt C.

## DLJ-R2-UNIFIED — Accepted-risk ledger for v1.1

The launch installation starts with an empty PostgreSQL schema. A marker recorded in the first migration keeps historical repair jobs off subsequent fresh-install deploys. Before importing a legacy snapshot, reopen the affected rows below. Estimates are engineering estimates for shared work packages and overlap across related IDs.

| Item | Reason and mitigation | Trigger and owner | Future effort |
|---|---|---|---|
| N1 · old rejected receipts | An old receipt can lack trustworthy disposition history. Keep the existing retry/readback checks and preserve source events for reconciliation. New deliveries use applied receipts. | Billing owner, before importing any old receipt table or replaying unclassified deliveries. | 1–2 days |
| N2 · erroneous existing manifests | A pre-existing manifest can associate a modern key with historical ownership. Preserve an audited snapshot and quarantine ambiguous mappings. | Storage owner, before importing manifests or unblocking a quarantined payer. | 2 days with R23 |
| N9 · repair followed by checkout | A later valid checkout can make historical repair quarantine a previously reconciled payer. Keep historical repair off fresh redeploys. | Billing and storage owners, before rerunning repair on a previously repaired tenant with checkout activity. | 2 days with N2 |
| R23 · provider ownership repair | Ambiguous pre-A provenance requires operator evidence before activation. Preserve the existing before/after manifest and conditional undo. | Migration owner, on the first proposed pre-A provider import. | 2–3 days with N2/N9 |
| F1 · historical intent exemption | An old customer/subscription mapping may have insufficient provenance. New grants require a purchaser, payer and provider transaction bound to an intent. | Billing owner, before accepting an intent-free historical creation. | 1 day with R23 |
| N10 · old mixed tombstones with a pending purchase | Historical normalization can override an outstanding intent. Keep those rows out of the launch database and preserve them for reconciliation. | Storage owner, before processing mixed historical keys or restoring such a backup. | 2–3 days with R14/F2/F5 |
| R14 · historical terminalization | Replaying old terminal states requires guarded reconciliation and per-key version checks. Modern retention runs under the tenant guard. | Lifecycle owner, before admitting historical tombstones. | 1–2 days with N10 |
| F2 · legacy cleanup holds | Historical rows can have mixed payer, intent and repair holds. Inventory holds before normalization. | Retention owner, when importing historical siblings with nonterminal obligations. | 1 day with N10 |
| F5 · legacy audit gaps | Historical normalization can change state without a contemporaneous transition or notice. Preserve original versions and reconcile them offline. | Billing owner, before historical transitions feed notices or support tooling. | 1 day with N10 |
| N11 · historical simultaneous events | Existing watermarks may encode a prior arrival-order decision. Preserve signed history for offline reconciliation. Current deliveries have a deterministic cancellation tie rule. | Billing owner, before replaying an old event stream with ties. | 1–2 days with R19 |
| R19 · retrospective lifecycle reconciliation | Previously persisted state may disagree with a replay of equal-time events. Compare payer state, notice history, quota and retention before cutover. | Billing owner, before a historical payer or watermark enters service. | 1 day with N11 |

## DLJ-R2-UNIFIED — Find, fix and verify sweep

- Date: 2026-11-25
- Classification: 6 LAUNCH and 8 DEFERRED among 14 incoming partial/new P1s. 19 previous P1 closures retained.
- LAUNCH P1s fixed: N03, R05, F6, F16, F17 and prospective R19. N12 (P2) also fixed.
- DEFERRED P1 rows: R14, F2, F5, N10, R23, N2, N9 and retrospective N11. Historical-only edges of N1, F1 and R19 are included in the accepted-risk ledger above.
- Scenarios: 14/14 PASS on PostgreSQL. S3, S5, S6 and S10 strengthened.
- Contracts verified: 4/4 for a fresh installation.
- Additional fixes: fresh-install provenance survives redeployment, signed duplicates recheck under the guard, terminal deliveries have a specific reconciliation reason, invitation acceptance uses the verified signup mailbox, and expiry/invalid-task errors retain their public detail. Ordinary screens no longer wait for Paddle.js. Transaction landing pages initialize the checkout SDK.
- Tests: PostgreSQL 140 passed, 13 skipped, 4 xfailed in both the full and standalone runs. SQLite advisory 137 passed, 16 skipped, 4 xfailed. Supplemental offline root suite 444 passed, 1 skipped.
- Playwright: 124 passed ×2, two workers, zero retries. Frontend build and E2E typecheck passed.
- mypy: clean on 21 files.
- Gate verdict: PASS for fresh PostgreSQL.
- Report: docs/quality/dlj_r2_review.md
- Next: Prompt B + Prompt C (Wave 3, parallel).

## DLJ-PROMPT-B — Project UI

- Date: 2026-11-25
- P1s addressed: R3-01, R3-02, R3-03, R3-08, F7-01 (5 of 5).
- Scenarios activated: S28-S32 (5 of 5), including same-tab and cross-tab signup rotation, real chunked import rotation, project isolation, dirty review navigation, and malformed response recovery.
- Design contract: §2 B/C verified across modified frontend paths; operations capture credential, project, generation, operation ID, and abort signal. Review navigation stores identifiers only.
- Files modified: frontend/src/App.tsx, frontend/src/api.ts, frontend/src/domain.tsx, frontend/src/components/CategorySelector.tsx, frontend/src/components/CsvDropzone.tsx, frontend/src/screens/AnnotatorProfiles.tsx, Dashboard.tsx, ReviewCard.tsx, ScoredQueue.tsx, Settings.tsx, Signup.tsx, Upload.tsx, tests/harness/conftest.py, tests/harness/browser/test_browser_contracts.py, tests/harness/scenarios/test_s28_s32.py.
- Files created: frontend/src/operationContext.ts, frontend/src/screens/Projects.tsx, frontend/src/screens/ProjectSettings.tsx.
- Tests: 162 passed, 0 skipped, 0 xfailed in full `tests/` and standalone `tests/harness/` PostgreSQL runs. Joint B/C S27 queue bulk browser integration passed.
- PW: 124 passed on final build (one worker); E2E typecheck passed.
- mypy: clean for auth.py and labeling_router.py.
- Frontend build: passed.
- Next gate: R3 Astra review (B+C combined).

## DLJ-PROMPT-C — Shared Writes

- Date: 2026-11-25
- P1s addressed: R01, R03, R04, R29, R45, R13/R3-07, B6-02, B7-01 (8 of 8).
- Scenarios activated: S20-S27 (8 of 8).
- Schema: C block applied (uq_revision_predecessor, connector_config, project_request, label_log columns).
- Design contracts: §2 B/C and the four R2 contracts verified across modified files.
- Files modified: db/models.py, db/migrate.py, db/repository.py, label_studio.py, labeling_router.py, dashboard_router.py, jm_service.py, tests/harness/scenarios/test_s20_s27.py, tests/harness/scenarios/test_s28_s32.py, tests/harness/contracts/test_connector.py, tests/harness/test_known_failures.py.
- Files created: tests/harness/test_prompt_c_import.py, tests/harness/browser/test_prompt_c_joint.py.
- Tests: PostgreSQL 164 passed, 0 skipped, 0 xfailed; SQLite advisory 161 passed, 3 skipped.
- mypy: clean.
- Frontend build: passed.
- Playwright: 124 passed.
- Next gate: R3 Astra review (B+C combined, then Wave 4).

## DLJ-R3-UNIFIED — B+C combined review

- Date: 2026-11-25
- Contracts: 4/4 VERIFIED under the R2 fresh-install contracts. Connector configuration and stored task binding require scoped reads before payer access.
- B P1 closure: 5/5 CLOSED.
- C P1 closure: 8/8 CLOSED.
- Schema: §4 C block MATCHES on fresh PostgreSQL and a populated A-to-C upgrade run twice.
- B+C interaction: 5/5 paths VERIFIED.
- Scenarios: 27/27 PASS, 0 WEAK.
- New findings found and fixed: C retention dependencies, member import permissions, connector identity/watermark/first spans, configuration version and binding, UUID sample replay, stale signup receipts, route and draft ownership, DTO and truth validation. Strengthened concurrency, migration and real-browser regressions.
- Deferred findings added: none.
- Tests: PostgreSQL 167 passed in full discovery and 167 passed standalone; SQLite 164 passed, 3 PostgreSQL-only skips; Playwright 124 passed ×2 consecutively.
- mypy: clean on 14 changed Python files. E2E TypeScript passed.
- Frontend build: passed.
- Gate verdict: PASS for fresh PostgreSQL.
- Report: docs/quality/dlj_r3_review.md
- Next: Prompt D + Prompt E (Wave 4, parallel).

## DLJ-PROMPT-E — Webhooks
- Date: 2026-11-25
- Schema: E block applied (webhook_endpoint, shared webhook_event preserved/check-first, webhook_delivery, webhook_attempt); retention deletes dependent webhook rows before projects.
- CRUD: register, list, paginated deliveries, update, deactivate, test, rotate; admin+ role gate, five active endpoints, ten tests/hour.
- Delivery: dispatcher in scheduler loop, PostgreSQL SKIP LOCKED plus global claim fence, conditional SQLite fallback, four concurrent sends, one send/endpoint, four attempts (10/60/300-second retries), 30-second fenced leases and recovery.
- Security: public HTTPS revalidated at connection time, redirects disabled, Fernet-encrypted secrets shown once, exact canonical UTF-8 bytes signed with HMAC-SHA256, no source text or response body in delivery logs.
- Contracts: §2 E/F verified; shared Prompt D envelope unchanged; R2/R3 eligibility, lock-order and validation contracts preserved.
- Files modified: db/models.py, db/migrate.py, scheduler.py, jm_service.py, requirements.txt, tests/harness/conftest.py, docs/session_state.md.
- Files created: webhook_router.py, webhook_security.py, tests/harness/test_prompt_e_webhooks.py.
- Tests: PostgreSQL 198 passed, 0 skipped, 0 xfailed; SQLite advisory 185 passed, 3 skipped; Prompt E 15/15 passed on both dialects.
- mypy: clean.
- Frontend build: passed.
- Playwright: 124 passed.
- Next gate: R4 Astra review (D+E combined).

## DLJ-PROMPT-D — Export and Predictions

- Date: 2026-11-25
- Schema: D blocks applied (`project_export_slot`, `prediction`, `webhook_event`) with repeatable fresh/upgrade migration coverage and retention-safe child deletion.
- Export: JSONL/CSV streaming response, optional DocBin, project filters, reviewer role gate, two five-minute lease slots, 5,000-document/16 MiB text caps, 32 MiB browser cap, CSV formula escaping, and PostgreSQL REPEATABLE READ keyset pages.
- Predictions: import (1–100), idempotent replay, scored provenance, five-gate automation without machine learning evidence, optimistic human review, reopen, and state/source/accuracy statistics.
- Event production: canonical `label.verified` and `prediction.auto_approved` envelopes are written transactionally to `webhook_event`; HTTP, prediction-review, and connector human-evidence paths are covered.
- Contracts: §2 D/F verified; R2/R3 eligibility, lock/revalidation, validation-before-access, shared-write, and evidence contracts preserved.
- Files modified: auth.py, db/models.py, db/migrate.py, db/repository.py, labeling_router.py, label_studio.py, scheduler.py, tests/harness/conftest.py, tests/harness/contracts/test_export.py, tests/harness/contracts/test_predictions.py, tests/harness/scenarios/test_s20_s27.py.
- Files created: tests/harness/test_prompt_d_schema.py.
- Tests: PostgreSQL 187 passed, 0 skipped, 0 xfailed; SQLite advisory 181 passed, 3 PostgreSQL-only skipped, plus the final D/S21/S26 subset 8 passed after connector event coverage.
- mypy: clean on all 9 required backend modules.
- Playwright: 124 passed.
- Frontend build: passed.
- Next gate: R4 Astra review (D+E combined).

## EXP-DLJ Experiments (completed)

- Date: 2026-11-25.
- experiments/__init__.py (empty).
- experiments/active_learning_harness.py — shared active learning harness.
- experiments/exp_dlj_01_active_learning.py — centroid distance versus uncertainty sampling.
- experiments/exp_dlj_02_transfer.py — cross-project transfer efficacy.
- experiments/generate_charts.py — four publication charts.
- tests/test_exp_dlj.py — 10 infrastructure tests.
- experiments/results/exp_dlj_01_results.json — EXP-DLJ-01 PASS on deterministic synthetic fallback; centroid distance reached 85% in 200–250 labels across five seeds.
- experiments/results/exp_dlj_02_results.json — EXP-DLJ-02 PASS on deterministic synthetic fallback; cold-start mean 335 labels, transfer mean 0 labels to 80%.
- experiments/results/charts/ — four PNG charts.
- Test count: baseline 188 collected + 10 new = 198 passed in the final full suite.
- mypy: clean on five new Python files.
- No changes to jm_core.py or existing production code.

## EXP-DLJ Parameter Sweep (completed)

- Date: 2026-11-26.
- experiments/exp_dlj_sweep.py — configurable synthetic data generator and both parameter sweeps.
- experiments/generate_sweep_charts.py — seven line and heatmap sweep charts.
- tests/test_exp_dlj_sweep.py — six generator and sweep smoke tests.
- experiments/results/exp_dlj_01_sweep_results.json — 24 unique cells across noise, dimensions, categories, batch size, pool size and the noise × dimensions grid.
- experiments/results/exp_dlj_02_sweep_results.json — 19 unique cells across source size, similarity, dimensions and the source size × similarity grid.
- experiments/results/charts/ — seven new sweep charts plus four prior charts, 11 total.
- Test count: 201 selected baseline + six new = 207 passed, one unrelated SQLite test deselected; 16 experiment tests passed in isolation.
- mypy: clean on six experiment and test modules.
- Operating envelope: DLJ-01 centroid advantage +10.0 pp at default; still +5.5 pp at 20% training-label noise and +5.5 pp at ten factors. At a 500-item pool it loses by 0.8 pp. No noise or dimensionality breakdown was observed in the tested range.
- Operating envelope: DLJ-02 transfer reduction 100% at full rule similarity. At 75% similarity, no transfer seed reached 80% within 500 labels; the negative reduction values in censored cells use a 525-label cap and are estimates.
- All sweep results use deterministic synthetic data; AG News was not cached.
- Baseline collection repair: relocated misplaced webhook `terminal_at` lines in db/models.py and db/migrate.py and the connector prediction guard in label_studio.py.

## R4 Unified Review (D+E Combined)

- Date: 2026-11-26
- Reviewer: Astra+high unified sweep, Prompt D and Prompt E.
- Scope: Fresh PostgreSQL deployment. The eight historical and four legacy accepted risks remain deferred to v1.1.
- PostgreSQL gate: 208 passed, 0 failures in full tests/ discovery. The requested name filter passed 207 and deselected S13. The additional root CI regression run passed 427, skipped 1 SQLite-only case and deselected 33.
- SQLite advisory: 189 passed, 3 PostgreSQL-only skips. PostgreSQL is the only gate. SQLite advisory tests remain for local dev convenience but do not block.
- Playwright: Previous standalone result 124 passed. No frontend code changed. Browser-backed Python scenarios passed in the PostgreSQL gate.
- P1 found: 10. P2 found: 9. P3 found: 0. P1 fixed: 10. P2 fixed: 9.
- SQLite gate issue: Fixed the root regression job that still collected hard-coded SQLite fixtures. Retained the separate advisory job and all tests.
- Integration D↔E: Verified canonical event and delivery persistence, rollback visibility, signed bytes, claim fencing, archive cancellation and child-first retention. A two-session probe observed exactly one claim after commit and none after rollback.
- Export: Local PostgreSQL 17.11 returned 5,000 documents at exactly 16 MiB of source text. Both one-over limits returned 413 and released the slots. Railway Hobby resource measurements remain unverified.
- mypy: Clean on 24 changed Python files. Frontend build passed.
- Verdict: PASS for fresh PostgreSQL.
- Report: docs/quality/dlj_r4_review.md

## Prompt F — Guide, Prediction Review UI, Integrations Settings

**Shipped:** 2026-11-26
**Baseline (pre-F):** PG 192 passed (16 experiment tests deselected), PW 124 passed
**Post-F:** PG 221 passed (16 experiment tests deselected), PW 136 passed
**New tests:** 29 PG + 12 PW

### Deliverables
- `/#/docs` guide page with eight workflow sections, desktop sidebar navigation and a responsive mobile selector.
- `/dlj_client.py` downloadable single-file `DLJClient` with chunked uploads, stable replay keys, three-attempt exponential retry and a configurable 30-second timeout.
- `/docs` Swagger UI and `/openapi.json` remain available; new routes are tagged and documented.
- Prediction review UI with origin/state filters, sortable queue, Accept/Correct/Reopen, optimistic revision checks and focus-scoped `a/c/r/n/p/Escape` shortcuts.
- Project integrations settings with webhook CRUD, HTTPS validation, delivery health, one-time/rotated secrets and the latest 20 attempts.
- Authenticated delivery-history and project webhook-health endpoints.

### Scenarios
- S1, S23 and S27 reruns passed; canonical S28–S31 browser-backed scenarios remained active and passed in the full PostgreSQL gate.
- F-specific quickstart, role gates, sequential-review conflict, secret rotation during delivery and failure/recovery health gates passed.

### Files changed
- `backend/static/dlj_client.py` (new)
- `jm_service.py`
- `labeling_router.py`
- `webhook_router.py`
- `frontend/src/pages/GuidePage.tsx` (new)
- `frontend/src/pages/PredictionReviewPage.tsx` (new)
- `frontend/src/pages/IntegrationsSettingsPage.tsx` (new)
- `frontend/src/components/PredictionReviewCard.tsx` (new)
- `frontend/src/components/DeliveryHealthIndicator.tsx` (new)
- `frontend/src/App.tsx`, `frontend/src/api.ts`, `frontend/src/index.css`
- `tests/__init__.py` (new; makes harness imports unambiguous)
- `tests/test_prompt_f.py` (new — 29 tests)
- `e2e/test_prompt_f.spec.ts` (new — 12 tests)

### Verification
- PostgreSQL gate: 221 passed, 16 experiment tests deselected, 0 failures.
- Prompt F backend: 29/29 passed.
- Playwright: 136/136 passed.
- mypy: clean on `jm_service.py`, `labeling_router.py`, `webhook_router.py` and `tests/test_prompt_f.py`.
- Frontend typecheck and production build: passed.
- Python client: syntax valid; all eight public methods present.
- No DDL changes and no new migrations.

## R5 Review — Unified Astra Sweep (Prompt F + Full Regression)

**Date:** 2026-11-26  
**Verdict:** PASS. Prompt 12 is unblocked.  
**Baseline:** PostgreSQL 221 passed, Playwright 136 passed.  
**Post-review:** PostgreSQL 222 passed, 16 experiment tests deselected. Playwright 138 passed. The 16 experiment tests also passed separately.  
**Findings:** P1: 6 resolved (including one verification-path error), P2: 7 fixed, P3: 1 open (guide section deep-link restoration).  
**Scenarios:** 27/27 passed against their design oracles.  
**Files reviewed:** 27 source, test and packaging files, including all 15 files listed for Prompt F.  
**Checks:** mypy and TypeScript clean. Frontend production build passed.  
**Fixes applied:** Corrected the verification targets, packaged the client in the release image, blocked credential-bearing redirects, required observed verification outcomes and span acknowledgement, guarded keyboard shortcuts, corrected retries and export writes, unified queue filtering and paging, validated review decisions, corrected webhook health and attempt history, aligned operator guidance with the signer and rotation behavior, and strengthened client, worker and browser regression tests.  
**Report:** [R5 findings](quality/dlj_r5_review.md)

## Sprint 0 — Smart Sampling + SLA Badge + Quickstart

**Date:** 2026-11-26
**Baseline:** PG 222, PW 138
**Post-Sprint0:** PG 232, PW 142
**New tests:** 10 PG + 4 PW

### Deliverables
- GET /v1/projects/{id}/next-batch — centroid distance ordering, fallback to random
- GET /v1/projects/{id}/sla — accuracy floor, margin, gate status
- Smart Queue toggle on dashboard/queue
- SLA badge on dashboard (green/amber/red shield)
- /#/quickstart — 5-step interactive walkthrough
- Quickstart link in nav

### Files changed
- `labeling_router.py`
- `frontend/src/api.ts`
- `frontend/src/App.tsx`
- `frontend/src/index.css`
- `frontend/src/screens/ScoredQueue.tsx`
- `frontend/src/screens/Dashboard.tsx`
- `frontend/src/components/SLABadge.tsx` (new)
- `frontend/src/pages/QuickstartPage.tsx` (new)
- `tests/test_sprint0.py` (new)
- `e2e/test_sprint0.spec.ts` (new)
- `frontend/dist/index.html` (production build output)

Verification: PostgreSQL 232 passed with 16 experiment tests deselected; Playwright 142 passed; frontend TypeScript and production build passed; backend mypy passed. No DDL or migration changes. The frozen `jm_core.py` SHA-256 remains `1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09`.

## Sprint 0 Review — Bug Sweep + Test Hardening

**Date:** 2026-11-26  
**Baseline:** PG 232 passed, PW 142 passed  
**Post-review:** PG 251 passed, 16 experiment tests deselected. PW 160 passed.  
**Bugs found:** 15, all fixed.  
**Tests added:** 19 backend + 18 Playwright. The browser journeys run the built app against an isolated PostgreSQL schema. External webhook delivery is simulated.  
**Verification:** Backend mypy, frontend and E2E TypeScript, and the production frontend build passed. The frozen engine hash matched. No schema or migration changes.  
**Files:** `auth.py`, `labeling_router.py`, `frontend/src/api.ts`, `frontend/src/screens/ScoredQueue.tsx`, `frontend/src/screens/ReviewCard.tsx`, `frontend/src/components/SLABadge.tsx`, `frontend/src/pages/GuidePage.tsx`, `frontend/src/pages/QuickstartPage.tsx`, `frontend/dist/index.html`, `tests/test_sprint0.py`, `tests/test_sprint0_extended.py`, `tests/sprint0_browser_server.py`, `tests/e2e/test_sprint0_extended.spec.ts`, `playwright.config.ts`, `e2e/tsconfig.json`, `e2e/test_prompt_f.spec.ts`, `docs/quality/dlj_sprint0_review.md`, `docs/session_state.md`.  
**Report:** [Sprint 0 review](quality/dlj_sprint0_review.md)

## Analytics UI — Distribution + Throughput + Confusion + Agreement

**Date:** 2026-11-26  
**Baseline:** PG 251, PW 160  
**Post:** PG 268, PW 167  
**New tests:** 17 PG + 7 PW

### Deliverables
- GET /v1/projects/{id}/analytics/distribution — category counts + imbalance warning
- GET /v1/projects/{id}/analytics/throughput — daily labels, per-annotator, avg time
- GET /v1/projects/{id}/analytics/confusion — category confusion matrix + top pairs
- GET /v1/projects/{id}/analytics/agreement — inter-annotator agreement heatmap
- Dashboard: distribution bars + throughput line chart
- Insight: confusion matrix + agreement heatmap
- No DDL changes

### Files changed
- `analytics_router.py` (new)
- `jm_service.py`
- `frontend/src/api.ts`
- `frontend/src/App.tsx`
- `frontend/src/index.css`
- `frontend/src/screens/Dashboard.tsx`
- `frontend/src/components/DistributionPanel.tsx` (new)
- `frontend/src/components/ThroughputPanel.tsx` (new)
- `frontend/src/pages/AnalyticsPage.tsx` (new)
- `frontend/dist/index.html`
- `tests/test_analytics.py` (new)
- `tests/e2e/test_analytics.spec.ts` (new)

Verification: PostgreSQL 268 passed with 16 experiment tests deselected; Playwright 167 passed on the clean rerun; backend mypy, frontend TypeScript, E2E TypeScript, and the production frontend build passed. No schema or migration files were changed. The frozen `jm_core.py` SHA-256 remains `1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09`.

## Multi-Modality Design — Astra Review + Completion

**Date:** 2026-11-26  
**Input:** docs/design/dlj_multimodal_design_v2.md  
**Output:** docs/design/dlj_multimodal_design_v3.md (execution-ready)  
**Findings:** 9 P1, 7 P2, 2 P3  
**Execution plan:** 7 Codex prompts, 116 estimated new tests (83 PostgreSQL + 33 Playwright)

## Design Consolidation

**Date:** 2026-11-26  
**Input:** 4 current design docs (arch_redesign_v2, annotation_ui_v2, post_track2_v2, multimodal_v3)  
**Output:** docs/design/dlj_product_design_v1.md (unified)  
**Sections:** 16 chapters, 133 section/subsection headings; all 39 source sections mapped  
**Contradictions resolved:** 17  
**Gaps identified:** 15 (5 documentation gaps filled, 10 product or evidence questions remain)  
**Superseded:** 8 files indexed in docs/design/SUPERSEDED.md  
**Verification:** 100 mounted operations, 77 DTOs, 26 ORM tables and 238 columns cross-checked; 27 scenario IDs and all archive links verified. Documentation only. Latest recorded Analytics gate: PG 268, PW 167.

## Notes + Guidelines

**Date:** 2026-11-26
**Baseline:** PG 268, PW 167
**Post:** PG 280, PW 172
**New tests:** 12 PG + 5 PW
**DDL:** 3 nullable columns added (`notes`, `review_notes`, `guidelines_updated_at`; existing `guidelines` reused)

### Deliverables
- Per-label notes on verify/review (500 char, optional, in JSONL/CSV export)
- Per-project guidelines (markdown, 10 KiB UTF-8 max, admin-only edit)
- Guidelines banner at top of labeling queue (collapsible, state remembered per project)

### Files changed
- `db/models.py`, `db/migrate.py`, `db/repository.py`
- `labeling_router.py`, `projects_router.py`
- `frontend/src/api.ts`, `frontend/src/index.css`
- `frontend/src/components/GuidelinesPanel.tsx`, `frontend/src/components/GuidelinesBanner.tsx`
- `frontend/src/screens/ReviewCard.tsx`, `frontend/src/screens/ScoredQueue.tsx`, `frontend/src/screens/ProjectSettings.tsx`
- `e2e/components.spec.ts`, `tests/test_notes_guidelines.py`, `tests/e2e/test_notes_guidelines.spec.ts`
- `frontend/dist/index.html`

**Verification:** PostgreSQL 280 passed with 16 experiment tests deselected; Playwright 172 passed; backend mypy, frontend TypeScript, E2E TypeScript, and production frontend build passed. The frozen `jm_core.py` SHA-256 remains `1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09`.

## MM-01 — Project Schema and Modality Policy

**Date:** 2026-11-26
**Baseline:** PG 280, PW 172
**Post:** PG 289, PW 172
**New tests:** 9 PG + 0 PW
**DDL:** 3 columns on `domains` (`content_type`, `label_schema`, `modality_enforced`), 1 check constraint (`ck_domains_modality_pair`), `image_url` widened to `TEXT` on `label_content`

### Deliverables
- Domain model extended with `content_type`, `label_schema`, and `modality_enforced`
- Database constraint enforces the five valid text/image and single/multi/NER pairs
- `modality.py` provides the capability matrix, release-switch validation, and first-label lock check
- Project creation accepts optional modality axes; omitted axes preserve legacy `text`/`single`, unenforced behavior
- Project detail/list responses expose modality policy and lock state
- `GET /v1/projects/capabilities` returns only currently enabled combinations
- Settings updates preserve optimistic concurrency and reject modality changes after the first label
- Runtime switches: `DLJ_IMAGE_PROJECTS_ENABLED`, `DLJ_MULTILABEL_PROJECTS_ENABLED`, `DLJ_NER_PROJECTS_ENABLED`

### Files changed
- `db/models.py`
- `db/migrate.py`
- `db/repository.py`
- `modality.py` (new)
- `projects_router.py`
- `tests/test_modality_schema.py` (new)
- `docs/session_state.md`

**Verification:** PostgreSQL 289 passed with 16 experiment tests deselected; Playwright 172 passed; frontend TypeScript and backend mypy passed. Fresh, repeated, and populated-database migration paths passed on PostgreSQL. The frozen `jm_core.py` SHA-256 remains `1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09`.

## MM-03 — Image Project Frontend Workflows

**Date:** 2026-11-26
**Baseline:** PG 306 (MM-02-inclusive actual), PW 172
**Post:** PG 306, PW 181
**New tests:** 0 PG + 9 PW

### Deliverables
- Project creation with capability-gated `content_type` and `label_schema` selectors
- `ImageViewer.tsx` with lazy/async loading, per-project external-host consent, no-referrer requests, responsive sizing, and a hostname-safe broken-image fallback
- Image rendering in labeling and prediction review while category controls, scoring, and keyboard verification remain unchanged
- Image badges and captions in queue rows without exposing media URLs
- CSV/JSON image import with reserved `item_media_url`/`item_text` fields, row-indexed errors, 100-item authenticated chunks, and no anonymous report upload
- Project settings show editable modality before first item and locked modality afterward
- Mobile-responsive image queue and account-change cleanup of image consent/import state

### Files changed
- `frontend/src/api.ts`, `frontend/src/domain.tsx`, `frontend/src/App.tsx`, `frontend/src/index.css`
- `frontend/src/screens/Projects.tsx`, `frontend/src/screens/ProjectSettings.tsx`, `frontend/src/screens/Upload.tsx`
- `frontend/src/screens/ScoredQueue.tsx`, `frontend/src/screens/ReviewCard.tsx`
- `frontend/src/components/ImageViewer.tsx`, `frontend/src/components/CsvDropzone.tsx`, `frontend/src/components/PredictionReviewCard.tsx`
- `frontend/src/pages/PredictionReviewPage.tsx`, `frontend/src/pages/QuickstartPage.tsx`, `frontend/src/csv.ts`
- `frontend/dist/index.html`
- `tests/e2e/modality_image.spec.ts` (new), `tests/e2e/test_sprint0_extended.spec.ts` (real-PG render bounds)

**Verification:** PostgreSQL 306 passed with 16 experiment tests deselected; Playwright 181 passed; frontend TypeScript, E2E TypeScript, production frontend build, and backend mypy passed. MM-03 introduced no backend application changes. The frozen `jm_core.py` SHA-256 remains `1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09`.

## MM-02 — Atomic Media Ingestion and Bounded Intake

**Date:** 2026-11-26
**Baseline:** PostgreSQL 289 passed, Playwright 172 passed.
**Post:** PostgreSQL 306 passed, 16 experiment tests deselected. Playwright 181 passed, including nine MM-03 tests added in the shared checkout.
**New tests:** 17 PostgreSQL, 0 Playwright.
**Closes:** G4 (admission and transport).

### Deliverables

- Media JSON routes enforce a 20 MiB transport limit before parsing. Two permits per worker bound large or unknown-length requests. A saturated worker returns 429 with Retry-After. Billing and anonymous reports retain their own intake policies.
- Image projects accept validated HTTPS references with signed bytes preserved. Inline JPEG, PNG, GIF and WebP require DLJ_INLINE_IMAGES_ENABLED and pass signature and base64 checks under the 10 MiB decoded per-request budget.
- Project and legacy imports, predictions, connector callbacks, content creation and revision paths enforce the selected project's policy. Atomic writes preserve source media, attribution and quota. Unenforced projects retain mixed-content support.
- Canonical aliases replay existing receipts. Frozen legacy digest fixtures cover text and opaque HTTPS. A changed image under the same key returns 409.
- With identical decision inputs, text and image scores, confidence, recommendations, factors and conservation status matched. The frozen jm_core.py SHA-256 was verified as 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09.
- Backend mypy, frontend TypeScript and the production frontend build passed.

### Files changed

- Backend: `media_intake.py` (new), `modality.py`, `jm_service.py`, `labeling_router.py`, `label_studio.py`.
- Tests: `tests/test_modality_ingest.py` (new). The existing project-switch scenario in `tests/harness/scenarios/test_s28_s32.py` checks the new project's HTTP response and its rendered rows.
- Shared frontend integration: `frontend/src/api.ts`, `frontend/src/components/ImageViewer.tsx`, `frontend/src/screens/ProjectSettings.tsx`, `frontend/dist/index.html`, and the project-card assertion in `tests/e2e/modality_image.spec.ts`.
- Handoff: `docs/session_state.md`.


## MM-04 — Image Export and IMG Gate

**Date:** 2026-11-26
**Baseline:** PG 306 passed (16 experiment tests deselected), PW 181 passed.
**Post:** PG 316 passed (16 experiment tests deselected), PW 181 passed.
**New tests:** 10 PG + 0 PW. One new pytest case drives Chromium against the real app and PostgreSQL.

### Deliverables

- Image JSONL includes `image_url`, with JSON null for a missing reference. Image CSV places `image_url` immediately after `text`, with an empty cell for a missing reference. Signed HTTPS references and embedded PNGs survived export byte-for-byte.
- The response headers `X-DLJ-Content-Type` and `X-DLJ-Label-Schema` report the project axes, with `mixed` for unenforced legacy projects. Both are exposed through CORS. Downloads retain `Cache-Control: no-store`.
- The repeatable-read export uses cursor pages of keys and byte lengths, reads large media individually, and enforces a 32 MiB encoded media export budget before sending the attachment. Current prediction and revision provenance are preserved. Legacy text JSONL, populated CSV, and the historical empty text CSV header retain their previous formats.
- The project CSV includes the original public IDs and scoring factors. A browser downloaded the CSV, re-imported it through the MM-03 upload screen into a second project, and verified the URLs, captions and factors by API readback. The queue identifies the project download separately from its page preview.
- All ten IMG gate cases passed, including score parity, inline PNG decoding, export cap and slot release, missing media, project isolation, prediction provenance and revisions. The conservation case exercised both the 10-verification warmup and the pause after 50 human decisions.
- Backend mypy, frontend TypeScript and the production build passed. The frozen `jm_core.py` SHA-256 remains `1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09`.

### Files changed

- `labeling_router.py`, `jm_service.py`
- `frontend/src/api.ts`, `frontend/src/csv.ts`, `frontend/src/screens/ScoredQueue.tsx`, `frontend/src/screens/Upload.tsx`, `frontend/dist/index.html`
- `tests/test_img_gate.py` (new), `tests/harness/scenarios/test_s28_s32.py` (S30 holds the actual browser response and sends each request once)
- `docs/session_state.md`


## Pre-Launch Sweep — Find All + Fix All

**Date:** 2026-11-26  
**Baseline:** PostgreSQL 316 passed, 16 experiment cases deselected. Playwright 178 passed and 3 failed out of 181. Frontend typecheck, build and backend mypy passed.  
**Post:** PostgreSQL 325 passed, 16 experiment cases deselected. Playwright 184 passed. Frontend and browser-spec TypeScript, the production frontend build and backend mypy passed.

### Findings summary

| Severity | Found | Fixed | Deferred |
|---|---:|---:|---:|
| P1 | 5 | 5 | 0 |
| P2 | 14 | 14 | 0 |
| P3 | 4 | 3 | 1 |

### P1 findings

| ID | Final file and line | Failure and correction |
|---|---|---|
| L01 | `media_intake.py:64` | A stalled body could hold a large-media permit indefinitely. A single monotonic 30-second deadline now covers reading the entire body. Expiry returns 408 and releases the permit. |
| L02 | `frontend/src/csv.ts:8`, `:83` | Browser imports could silently convert null or boolean factors to numbers and discard incompatible image annotations. Validate the original numeric values, reject conflicting aliases and validate the content type, spans and tags before normalization. |
| L03 | `frontend/src/screens/HealthReport.tsx:30`, `frontend/src/api.ts:442` | A PDF requested under a previous account could finish downloading after rotation. Invalidate the operation on account change or unmount, abort the fetch and check ownership before creating a download URL. |
| L04 | `frontend/src/components/ImageViewer.tsx:20` | Legacy review could contact a third-party image host before consent, and an old load/error event could affect a new source. Scope the viewer to project and source, require explicit consent, and clear it on account change. Embedded media stays local. |
| L05 | `jm_service.py:296`, `:322`, `requirements.txt:19` | Malformed input could be reflected in validation responses or captured in optional diagnostics. Keep field locations, types and actionable messages, omit raw inputs and contexts, and mark responses no-store. Disable sensitive Sentry collection of request bodies, headers, cookies, query data, database query data and frame variables. Validated SDK initialization locally without sending an event. |

### P2 findings

| ID | Final file and line | Failure and correction |
|---|---|---|
| L06 | `backend/static/dlj_client.py:26`, `:104` | The downloadable client could form an invalid batch from individually valid images or could only create legacy-style projects. Support explicit project axes and split uploads by item count, encoded JSON bytes and decoded image bytes. Preserve the replay key across retries. |
| L07 | `backend/static/dlj_client.py:171` | Large valid image CSV fields exceeded the Python CSV parser default, EOF handling could terminate parsing with a closed-stream error, and a filter could change format behind the parser. Handle all three and verify an actual large CSV download. CSV parsing raises the process-wide field limit to at least 32 MiB. |
| L08 | `db/repository.py:51` | Image webhooks omitted the media discriminator and authorized detail reference. Write both into the canonical event inside the label transaction. A legacy mixed project uses a scoped existence check. The event excludes the actual signed URL or inline bytes. |
| L09 | `jm_service.py:258`, `:460` | Incomplete Railway production configuration could first fail during a customer operation, and readiness could open or create an empty legacy database. Validate required settings, PostgreSQL and Fernet setup during startup. Probe the existing legacy tenant table read-only off the event loop. |
| L10 | `label_health/api.py:132` | A report upload using the wrong multipart field could leave temporary files open. Close the parsed form before returning 422. |
| L11 | `rate_limit.py:16`, `jm_service.py:347` | Public dynamic routes lacked consistent intake limits and clients could not inspect the applicable window. Apply distinct per-worker public budgets, report the actual SlowAPI window on decorated routes, and expose reset/retry headers through allowlisted CORS. Browser shell traffic has a separate budget from readiness probes and report generation. |
| L12 | `billing.py:95`, `auth.py:339`, `label_studio.py:44` | Paddle key rotation could reject a matching signature in a multi-signature header. Malformed non-ASCII credentials could cause comparison errors. Validate digest syntax, check each supplied signature against the original bytes, and compare admin/connector tokens as bytes. |
| L13 | `analytics_router.py:110`, `:155`, `:228`, `:282` | Analytics loaded full label records, including unused content, to count or aggregate them. Group distribution in PostgreSQL, stream projected columns for throughput and agreement, and restrict revision/prediction fields for confusion. Lifetime throughput still reads historical timestamps to preserve the defined averages. |
| L14 | `db/repository.py:136`, `:252`, `dashboard_router.py:41`, `labeling_router.py:446`, `:548` | Evidence recursion began outside the requested project and batch scoring repeated invariant lookups. Scope the recursive anchor, stream category evidence, reuse the locked domain and cache evidence within one batch and vocabulary. Engine persistence uses a version-checked update. For UUID writes, authorization identifies the owner directly and locks the actor and payer in sorted order. The import reuses its authorized domain and payer only inside the same HTTP request and transaction, and rechecks payer eligibility and quota on each reservation (`auth.py:223`, `db/entitlement.py:88`, `trial_guard.py:50`, `labeling_router.py:612`). The four-label regression counts exactly one payer-lock query and one evidence query and checks that the negative human outcome is retained. |
| L15 | `frontend/src/screens/Projects.tsx:25` | A capability request failure hid the list of accessible projects. Load the list and capabilities independently and retain the identity checks and recoverable error. |
| L16 | `tests/e2e/modality_image.spec.ts:69`, `tests/e2e/test_sprint0_extended.spec.ts:22`, `:102` | Real-database UI tests evaluated state before requests or failure notifications arrived. Synchronize the image queue, project and upload checks with the relevant responses, wait for the simulated lost request to fail, and allow canonical review detail to render. The replay test still compares both request bodies and counts committed rows. |
| L17 | `.github/workflows/harness.yml:37`, `.dockerignore:12`, `tests/harness/requirements.txt:3` | CI could pass without running the complete PostgreSQL and Node Playwright suites, and build context included local artifacts. Run both suites, install the browser and Python SDK test dependency, and exclude test data, browser results, experiments and local env files from the image context. SQLite remains advisory. |
| L18 | `projects_router.py:166`, `frontend/src/api.ts:537` | The chooser fetched all accessible projects and all modality-lock lookups in one response. Return 100 projects by default, cap pages at 200 and expose the next offset. Both browser choosers follow pages with the operation's original credential. Clients listing more than 100 projects must follow `X-Next-Offset`. |
| L19 | `rate_limit.py:40` | Personalized API responses using the custom API-key header lacked a consistent HTTP cache policy. Set private, no-store by default for API responses other than public health and preserve explicit stricter download policies. This applies with the limiter enabled or disabled. |

### P3 findings

| ID | Location | Disposition |
|---|---|---|
| L20 | `frontend/src/pages/GuidePage.tsx:32` | Fixed the image import, privacy, storage and export guidance to match the shipped behavior. |
| L21 | `scheduler.py:492` | Fixed the cleanup log unit. The counter measures expired keys. |
| L22 | `pyproject.toml:6`, `frontend/package.json:8` | Fixed two sources of misleading test-tool output. Register harness markers for standalone test discovery and use the project-pinned TypeScript compiler for browser-spec typechecking in CI. |
| L23 | Local test environment, `pytest_freezegun.py:17` | Deferred the external plugin's `distutils` deprecation warning. It comes from the installed pytest plugin and does not affect assertions or runtime code. |

### Coverage and verification

- The source inventory covered 34 backend Python modules, 47 frontend TypeScript/TSX files, 48 Python test/support files and 20 browser specs/support files at baseline. The runtime OpenAPI inventory contained 97 tagged operations. The PostgreSQL gate includes S1–S14 and S20–S32. Source checks included bare exception handlers, user-derived SQL, production console calls and candidate embedded secrets. Browser fixtures and external error sinks were reviewed separately.
- Reviewed the root-level FastAPI modules and the `db/`, `label_health/`, frontend, current `tests/`, browser suites and deployment configuration against the product and modality designs. The deployed Python implementation lives at repository root. Existing protected routes use tenant/project authorization. Public signup, guide, health, signed billing notifications and anonymous reports have their own entry contracts. The CORS allowlist contains the two product origins and two localhost origins.
- Reviewed query construction, parameter binding, commit/rollback boundaries, version checks, revision evidence, quota, and Paddle/webhook signing. HTTP contracts exercise signed bodies and duplicate delivery. No migration or DDL change in this sweep. The PostgreSQL gate includes fresh schema creation, repeated migration and preservation of seeded data (`tests/test_modality_schema.py:30`, `:67`, `:76`). No production database or live provider was contacted.
- Checked the export snapshot, cursor paging, capped temporary spool, CSV escaping, JSONL records, modality metadata and text/image compatibility. The IMG gate covers real CSV re-import, signed references, embedded media, revision lineage and conservation. Export rows are generated in bounded pages within a repeatable-read transaction and spooled to disk above 1 MiB before download. The media middleware retains its 20 MiB limit and two large-body permits.
- Verified scoped browser errors, account rotation, real upload/review flows, external image consent and fallback, mobile views, guide, quickstart and keyboard actions. Playwright includes both real PostgreSQL journeys and intercepted deterministic UI cases.
- Reviewed runtime and build inputs for embedded credential patterns, public error responses, provider diagnostics and readiness. The commit history and externally managed credentials are outside the source scan. The manual Paddle sandbox switch is present in `frontend/index.html:21`.
- Scoring measurement: 30 consecutive authenticated HTTP writes, after one warmup, on a disposable local PostgreSQL schema with connection pooling. The final quiet run measured 34.6 ms median, 46.5 ms p95 and 56.7 ms maximum. A run alongside regression tests measured 31.3, 42.7 and 46.8 ms respectively. An earlier pooled sample before the scoring changes measured 91.2 ms median and 150.0 ms p95. These are small-project loopback measurements. The engine SHA-256 is `1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09`.
- Release boundaries: verify the Railway image smoke test, environment values, backup/restore and latency under expected production load at cutover. CI workflow edits were checked locally. Docker was unavailable here. The shared local environment uses different uvicorn, Pydantic, pytest, pytest-asyncio and NumPy patch/minor versions from the image pins. A metadata check found no incompatible direct pinned package pair. The exact image remains a deployment smoke check. The previously accepted legacy and historical migration items remain on the v1.1 ledger. Agreement matrices grow with annotator count and historical analytics still scale with the project. No production capacity result is inferred from local tests.

### Tests added

- `tests/test_prelaunch.py` (9 pytest cases): private validation fields, CORS and rate-window headers, project list pagination, intake deadline and permit release, scoped evidence and payer-lock query counts, Paddle signature rotation, missing production configuration, upload byte budgets, and a real SDK image export with an authenticated webhook reference.
- `e2e/fix_round6.spec.ts` (1) and `tests/e2e/modality_image.spec.ts` (2): stale report downloads, invalid image scoring evidence with independent queue readback, and project list pagination during a capability outage.

### Files changed

- **Production and client** — `jm_service.py`, `media_intake.py`, `rate_limit.py`, `analytics_router.py`, `auth.py`, `billing.py`, `dashboard_router.py`, `db/repository.py`, `db/entitlement.py`, `trial_guard.py`, `label_health/api.py`, `label_studio.py`, `labeling_router.py`, `projects_router.py`, `scheduler.py`, `backend/static/dlj_client.py`.
- **Frontend and generated bundle** — `frontend/src/api.ts`, `frontend/src/csv.ts`, `frontend/src/screens/Projects.tsx`, `frontend/src/screens/HealthReport.tsx`, `frontend/src/components/ImageViewer.tsx`, `frontend/src/pages/GuidePage.tsx`, `frontend/dist/index.html`.
- **Regression tests and harness** — `tests/test_prelaunch.py`, `e2e/fix_round6.spec.ts`, `e2e/components.spec.ts`, `e2e/tags_image.spec.ts`, `tests/e2e/modality_image.spec.ts`, `tests/e2e/test_sprint0_extended.spec.ts`, `tests/harness/conftest.py`.
- **Build, CI and documentation** — `.dockerignore`, `.github/workflows/harness.yml`, `requirements.txt`, `tests/harness/requirements.txt`, `pyproject.toml`, `frontend/package.json`, `docs/session_state.md`.

## G4 Verification Report

**Date:** 2026-11-26
**Verdict:** FAIL. A strict text import can commit and charge for a label after silently dropping submitted annotations. Three additional launch-contract checks also failed. Application code was left for the fixing prompt.
**Baseline:** PostgreSQL 325 passed, 16 experiments deselected. Playwright 184 passed.
**Post:** PostgreSQL 330 passed, 8 strict expected failures, 16 experiments deselected (exit 0). Playwright 184 passed (exit 0).
**Frozen engine:** `jm_core.py` SHA-256 `1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09`.

### Audit results

Counts in the last column are collected pytest cases, assigned once to their principal audit. “Gaps” counts distinct open findings. The design references are `docs/design/dlj_multimodal_design_v3.md:74` and `docs/design/dlj_product_design_v1.md:1024,1684,1829`. Production routers are at the repository root in this checkout.

| Audit | Items checked | Gaps found | Tests added |
|---|---|---:|---:|
| 1. Bounded intake | 5 checks, including installed dispatch and all 51 non-GET method/path registrations | 1 | 2 |
| 2. URL validation | 4 groups covering scheme, authority/characters/length, format and exact signed bytes | 1 | 2 |
| 3. Data URI validation | 3 groups covering grammar, individual/aggregate size and four signatures | 0 independent; connector timing counted under 4 | 1 |
| 4. Writer enforcement | 7 writer families including both connector adapters and prediction reopen | 3 | 5 |
| 5. Error safety | Validation responses and application diagnostic sinks | 1 | 2 |
| 6. No server fetch | HTTP/DNS call sites and image-reference data flow | 0 | 0; existing tests cover this |
| 7. Replay compatibility | Canonical identity and persisted legacy receipts | 0 | 1 |

### P1 findings

| ID | Evidence | Required result |
|---|---|---|
| G4-01 | `media_intake.py:15`, `labeling_router.py:2016`. The registered prediction review endpoint implements correction. An unsupported encoding reached downstream validation (422). The route misses the admission, size, encoding and read-deadline policy required for correction endpoints in this audit. Its DTO rejects replacement media. | A normal-sized unsupported-encoding correction receives the transport 415 before parsing. Apply the same applicable correction policy to both review and label relabel. |
| G4-02 | `labeling_router.py:139–171`, `modality.py:124–137`. On an enforced text/single project, submitting a nonempty flat tag list or span list returned 200. Each independent case read back one committed label and one quota charge. The flat fields disappeared before the shared validator ran. | Both cases return 422 with zero committed labels and zero quota charge. Keep valid legacy and typed representations compatible. |
| G4-03 | `labeling_router.py:2095–2126`. Prediction reopen creates a successor without the stored-layout check used by review at line 2032. With a deliberately missing persisted image-content row, reopen returned 200 and linked a new invalid successor. This requires an already inconsistent source. Ordinary reopen of a valid image preserves it. | Reject the inconsistent source before changing the prediction or predecessor. Verify the revision link remains unchanged in a fresh session. |
| G4-04 | `auth.py:183`, `label_studio.py:462–472,560–570`. Both mapped adapters rejected an over-budget image with the correct 413, **after five SQL statements** in each test. Config lookup and tenant locking precede validation, contrary to §4’s decoded-size-before-database rule. The test uses a small synthetic limit and counts statements without recording SQL or parameters. | Reject per-item/aggregate inline overflow before the first database statement. Keep the project-dependent mapping and layout checks under their normal authorization and locking rules. |

### P2 findings and coverage gaps

- **G4-05** — `labeling_router.py:957` includes the submitted category in the relabel 422. A synthetic private taxonomy value appeared verbatim in the response. Similar interpolations occur for stored categories at lines 711 and 777 and `label_studio.py:715`; factor names and task IDs occur at `label_studio.py:195,199,497,500`. Report a stable field description or index instead. The test establishes reflection to the requesting caller. It does not establish a cross-tenant leak.
- **G4-06** — `modality.py:61` removes every trailing dot when validating a hostname. It subsequently accepts the original spelling with an empty DNS label before the root. Preserve a single valid terminal root dot and reject multiple terminal dots. No DNS lookup was used for this test.
- Previously missing passing regressions now cover downstream exception/cancellation after a permit was acquired, external URL boundaries, multiple base64 decoder blocks, error paths with a signed-image canary and replay of an actual persisted pre-notes nested-image digest. The 30-second stalled-reader test already exists at `tests/test_prelaunch.py:67`.

### 1. Transport and registered routes

`jm_service.py:346` installs `MediaIntake` around the FastAPI router. Its receive loop completes before FastAPI’s body parser or `require_tenant` calls `request.json()` at `auth.py:179`. `media_intake.py:38–50` rejects unsupported encoding (415), malformed or multiple length declarations (400) and declared oversize (413). Lines 64–93 count each chunk before extending the buffer. The 20 MiB boundary is inclusive. Missing length reserves immediately; a small declaration crossing 1 MiB also requires a permit. A busy worker returns 429 with `Retry-After: 1`. The middleware replays only an accepted body to the router.

The prelaunch L01 change in the working tree (`media_intake.py:64–76`) establishes one monotonic 30-second deadline for the full receive loop. The file is untracked here, so a commit hash could not be attributed. Lines 52–62 register release immediately in an `ExitStack` around both receive and downstream dispatch. Normal completion, validation rejection, oversize, disconnect, scoring/DB exception, read timeout and coroutine cancellation unwind that stack. The deadline governs receipt of bytes. It does not time out database or scoring work. Existing end-to-end tests cover declared/observed oversize, chunked input with no length, saturation, cancellation, deadline and retry (`tests/test_modality_ingest.py:67–145`, `tests/test_prelaunch.py:67`).

The ledger below groups all 51 registered non-GET method/path pairs. Paths share the prefix `/v1`. Braces within an alternatives list denote separate registered routes. All GETs bypass this POST-only middleware.

| Count | Method and actual routes | Media intake |
|---:|---|---|
| 2 | POST `/labels/ingest`, `/labels/ingest/batch` | Covered |
| 2 | POST `/projects/{p}/labels`, `/projects/{p}/labels/batch` | Covered |
| 4 | POST `/labels/{p}/items/{l}/{relabel,content}` and `/projects/{p}/labels/items/{l}/{relabel,content}` | Covered |
| 1 | POST `/projects/{p}/predictions` | Covered; this is batch import. There is no registered `/predictions/batch`. |
| 2 | POST `/label-studio/{predict,webhook}` | Covered; the webhook is the connector callback. |
| 2 | POST `/projects/{p}/predictions/{id}/{review,reopen}` | Both excluded. Review supports correction (G4-01). Reopen accepts revision identity and reuses stored content (G4-03). |
| 8 | POST `/labels/verify`, `/labels/{p}/{bulk-verify,sample,tasks}`, `/projects/{p}/labels/{verify,bulk-verify,sample,tasks}` | Excluded; evidence, text-only task or synthetic sample |
| 3 | POST `/label-health/{analyze,report,report/pdf}` | Excluded; separate bounded multipart reader at `label_health/api.py:127` |
| 2 | PUT `/projects/{p}/guidelines`, `/domains/{p}/guidelines` | Excluded; text settings |
| 2 | POST `/label-studio/{configure,setup}` | Excluded; connector configuration |
| 7 | POST `/admin/api-keys`, `/admin/api-keys/{k}/{rotate,reconcile-signup-owner}`, `/auth/{register,confirm}`, `/account/domains/resolve`, `/billing/webhook` | Excluded; identity/account policies and independent Paddle stream at `billing.py:383` |
| 7 | POST `/projects`; PATCH/DELETE `/projects/{p}`; PUT `/projects/{p}/settings`; POST `/projects/{p}/{members,invites}`, `/projects/{p}/invites/{i}/accept` | Excluded; project administration |
| 5 | POST `/projects/{p}/webhooks`; PATCH/DELETE `/projects/{p}/webhooks/{e}`; POST `/projects/{p}/webhooks/{e}/{rotate,test}` | Excluded; outbound webhook configuration and dispatch |
| 4 | POST `/register`, `/domains`, `/domains/{p}/{score,learn}` | Excluded; separate legacy JM API |

### 2–3. URL and inline validation

| Check | Code and observed behavior |
|---|---|
| External scheme and authority | `modality.py:43–67` requires HTTPS, hostname and valid port, rejects userinfo and invalid authority. HTTP, FTP, file, JavaScript and data references are rejected by the external URL function. `labeling_router.py:123–128` deliberately dispatches valid image data URIs to a separate validator. G4-06 qualifies the hostname result. |
| Characters and length | `modality.py:46–48` checks 1–2,048 characters, whitespace, Unicode controls, backslashes and fragments before parsing. Tests cover both the exact length and one beyond it. |
| Strict format and original bytes | `modality.py:68–74` accepts case-insensitive JPG/JPEG/PNG/WebP/GIF suffixes and exact decoded format hints (`format`, `fm`, or §4’s `response-content-type`). PDF/SVG/HTML without a permitted hint are rejected. Opaque HTTPS is allowed on legacy projects. Validation returns the original string including query order, duplicates and percent-escape spelling. |
| Inline grammar and size | `modality.py:35–40,77–104` requires a supported image prefix and canonical standard base64, rejects SVG, parameters, whitespace and bad padding. Encoded size is checked against 13,981,016 before decode. Decode uses 65,536-character blocks, followed by the independent 10,485,760-byte decoded limit. `labeling_router.py:131–136,287–309` computes the request-wide total on normalized content. `modality.py:138–146` gates new embedded writes on `DLJ_INLINE_IMAGES_ENABLED`; the replay check precedes that policy, so historical receipts remain readable. Connector ordering is G4-04. |
| Magic bytes | `modality.py:39–40,105–112` checks JPEG FF D8, full eight-byte PNG signature, GIF87a or GIF89a, or RIFF plus WEBP at offset 8. MIME mismatch fails. This establishes signature matching, not successful image rendering. |

### 4. Writers and persisted media

| Writer | Shared check and transaction effect |
|---|---|
| Project import, legacy ingest and their batch routes | `labeling_router.py:608,639,662,810,2215` → `prepare_content:475` → `validate_media_for_project:479`. Project batch preflights every normalized item before the score loop. `_ingest:548` performs the scored write and persists structured content at line 565. Enforced text rejects image, enforced image requires it. G4-02 identifies input lost ahead of preflight. |
| Prediction import | `labeling_router.py:1914–1954` uses batch syntax/aggregate validation and shared content preparation before scoring. The original revision carries the image. For embedded data the prediction snapshot stores the original-content reference and digest; detail reconstructs it at line 1205. |
| Connector predict and webhook | `label_studio.py:212,221–247,460–495,536,627–650` maps into the shared content type, validates new writes through shared preparation, and checks stored layout/source equality for bound writes. Existing-source reassignment gets 409. G4-04 concerns when the decoded bound runs. |
| Relabel and prediction correction/reopen | `labeling_router.py:361–367,958–987,1057,2032,2057` rejects supplied replacement media, checks compatible edits and stored layout, and copies the source into the successor. `db/repository.py:224–228` copies discriminator, spans, tags and exact URL. Reopen’s source check is missing (G4-03). |
| Single and bulk verification | `labeling_router.py:689,738,801` checks the existing layout on single verify; bulk delegates to it. Ordinary verification updates evidence in place. The connector relearn successor copies content at `db/repository.py:386`. |
| Typed content creation | `labeling_router.py:1134,1146–1175` calls the shared project validator and the per-discriminator checks before persisting. |
| Synthetic sample and text task | `labeling_router.py:853,899` explicitly call the shared validator with no image. These text-only writers refuse a strict image project. |

### 5–7. Diagnostics, external loading and receipts

- **Diagnostic sinks.** The FastAPI handler (`jm_service.py:321–325`) projects validation errors to location, type and message; the optional Sentry configuration at line 296 disables private data capture. SQLAlchemy hides parameter values and the DB exception formatter selects trusted metadata (`db/connection.py:53,80,93,121`). Batch warnings record index and exception class (`labeling_router.py:828,834`). One synthetic signed URL was submitted across nine invalid/conflicting request cases covering 400, 401, 409, 413, 415 and 422. Its private query marker was absent from all nine responses and captured INFO-and-higher logs. G4-05 is a separate hand-built error, outside the global validation handler. No external telemetry service was exercised.
- **Server fetch.** The model stores the reference in `LabelContent.image_url` (`db/models.py:124`). URL splitting and caption derivation in `modality.py:43,115` are local. Connector task lookup and equality comparison use stored values. `db/repository.py:216,224` persists/copies content. `labeling_router.py:1205,1219,1560,1684,1704,1800,1953,2159` resolves, emits, counts or omits the stored reference. `db/repository.py:62–65` emits a media indicator and an authenticated reference for events. There is no image dereference in these paths. The actual network clients handle Paddle (`billing.py:169`), email (`email_service.py:17`) and distinct configured webhook destinations (`scheduler.py:155–176`, `webhook_security.py:79`). The existing test at `tests/test_modality_ingest.py:147` guards DNS lookup of its fixture image host. The previous consent finding was browser-side: `frontend/src/components/ImageViewer.tsx:27–49` renders remote images after consent and sets no-referrer and lazy loading.
- **Receipts.** `labeling_router.py:592–604,625–639` hashes normalized compact sorted JSON before caption generation. Project, actor, operation and request key scope the lookup. Old-receipt fallback removes the later notes field only for inputs representable by the old serializer. It retains original nested media. The frozen no-content and opaque-HTTPS vectors live in `tests/test_modality_ingest.py:198,306`; strict image identity and mismatch are covered at lines 336 and 351. A new test seeds the historical nested-image digest, obtains the stored result through the flat alias, then gets 409 for changed image bytes under that key. Independent SQL readback finds the original URL and exactly one charge.

### Tests added and gate decision

`tests/test_g4_verification.py` adds 11 functions, 13 collected cases. Five pass. Eight assertions cover the six open findings. They are strict expected failures restricted to the specific contract-mismatch exception. Setup errors remain ordinary failures, and an unexpected pass makes the suite fail until the mark is removed.

| Test | Evidence |
|---|---|
| `test_permit_after_downstream_exit` | Holds the other permit, exercises scoring/DB exceptions, rejection and cancellation after the final receive, then proves another dispatch succeeds. |
| `test_prediction_correction_has_intake_policy` | Checks the registered correction route through the real middleware with a small encoding-policy request. |
| `test_external_reference_contract` | Scheme, suffix cases, inclusive length, controls and exact signed bytes. |
| `test_image_reference_requires_valid_hostname` | Distinguishes a legal rooted DNS name from an empty trailing label. |
| `test_inline_reference_signatures` | All four media signatures across multiple decode blocks and invalid parameter/whitespace/container cases. |
| `test_text_single_rejects_incompatible_annotation` (2) | Checks HTTP status, rows and usage after incompatible tags or spans. |
| `test_reopen_checks_existing_image_layout` | Checks rejection and absence of a successor for an explicitly inconsistent stored image. |
| `test_connector_inline_size_before_database` (2) | Counts statements before a mapped image is rejected through predict or webhook. |
| `test_media_error_responses_and_logs` | Signed-image query canary across transport, auth, typed validation, conflict and private-media replacement errors. |
| `test_relabel_diagnostic_uses_field_metadata` | Distinguishes naming an invalid category field from returning its submitted private value. |
| `test_old_nested_receipt_cannot_authorize_replacement` | Real legacy receipt, equivalent current alias, changed media conflict and persisted usage. |

**Browser run history.** Two intermediate full runs overlapped PostgreSQL testing and finished with 183/184 and 182/184. The SLA badge assertion timed out on the first run. The second timed out on the annotators screen and on the labeling journey’s accuracy display. The SLA test passed on its own, and the complete two-worker Playwright suite passed 184/184 after PostgreSQL testing finished. No browser test was edited or disabled.

**Conclusion:** G4 fails the specified launch contracts. Running `python -m pytest tests/test_g4_verification.py -m xfail --runxfail -q --timeout=120` produced **8 failures, 5 deselected**. The default regression suite result includes those documented expected failures. Reopen the gate when the four P1s pass without expected-failure marks and the two P2s have been resolved or explicitly accepted.

## G4 Fix — Four P1 Blockers + Two P2s

**Date:** 2026-11-26

**Baseline:** PostgreSQL 330 passed, 8 expected failures, 16 experiment cases deselected. Playwright 184 passed.

**Post:** PostgreSQL 344 passed, 0 expected failures, 16 experiment cases deselected. Playwright 184 passed.

### P1 fixes

1. Strict imports retain the presence of nonempty flat tags and spans through parsing. A strict text/single project returns 422 before scoring or charging. Label and prediction imports also check before returning a cached receipt. Legacy digest serialization and valid typed annotation formats are preserved.
2. The ASGI media-intake route matcher now includes prediction review/correction. Unsupported content encoding returns 415 before FastAPI validation; the same size, permit and read-deadline rules as label relabel apply.
3. Prediction review and reopen validate the locked source revision before creating a successor. Missing image content, an invalid URL or malformed inline media returns 409. The successor copies the validated source, and existing inline media remains reviewable after new inline imports are disabled.
4. Connector predict and webhook authenticate the connector token, then validate embedded image syntax, signatures and individual/aggregate decoded size before tenant or mapping SQL. Since field names are configurable, all embedded image values in the JSON envelope count toward the request budget. Project policy and source binding still use the authorized mapping under lock. All four connector budget cases observed zero database statements.

### P2 fixes

5. Relabel, verify and connector errors identify the invalid category without returning its value. Related connector diagnostics omit raw task and factor names.
6. HTTPS hostname validation accepts a single DNS root dot and rejects an empty label caused by additional trailing dots. The stored URL retains its original spelling.

### G4 verdict

**PASS.** All eight former expected failures pass as ordinary tests. The focused module passed all 19 cases, including six additional checks for aggregate budgets, corrupted source references and receipt replays. Backend mypy and frontend TypeScript passed. The frozen `jm_core.py` SHA-256 is `1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09`.

During an overlapping run, PostgreSQL pytest finished with 343 passed and one browser queue-navigation failure. Playwright finished with 182 passed and two timeouts in the sample-queue and throughput-chart tests. The queue-navigation test passed individually. Both full suites then passed when run sequentially with the same settings.

### Files changed

- Application: `labeling_router.py`, `modality.py`, `media_intake.py`, `label_studio.py`, `db/repository.py`.
- Regression tests: `tests/test_g4_verification.py`, `tests/test_modality_ingest.py`, `test_validation_fixes.py`.
- Session record: `docs/session_state.md`.

## Prompt 12 — Release Gate

**Date:** 27 November 2026
**Decision:** NO-GO. The authenticated scoring latency exceeds both local release limits.
**Baseline:** PostgreSQL 344 passed, 16 experiments deselected. Playwright 184 passed.
**Final:** PostgreSQL 17: 360 passed, 16 experiments deselected, including all 27 design scenarios and 16 release tests. Playwright: 196 passed in 6.5 minutes, including eight new spot tests and four new journeys. The browser suite passed after moving login and readiness into the page fixture so each spec gets the same setup. Both specs explicitly set their intended time budget.

### Part A — Findings and fixes

| Severity | Location | Finding and disposition |
|---|---|---|
| P1 | billing.py, paddle_transaction_url | An unrecognized sandbox flag selected the live transaction endpoint. Only explicit true/false values are accepted. A configuration error stops checkout before an intent is written. |
| P1 | jm_service.py, validate_production_config; docker-entrypoint.sh | An ENVIRONMENT-only production deployment skipped preflight. A malformed or incomplete price map could pass startup, and migration ran before configuration validation. Production now validates the four advertised tiers, mode, required settings, database and Fernet key before migration. |
| P1 | docker-entrypoint.sh; rate_limit.py, RateLimitHeaders | The default Uvicorn access line could record private searches in request targets. Deployed access events use a static route template and status. The raw access logger is disabled for the image. |
| P1 | db/tenant_lock.py:9, labeling_router.py:473, db/repository.py:254 | Existing PostgreSQL guard rows now take a single locking read. First creation still handles competing writers. The evidence query reuses a parameterized statement and reads current transaction data. The final native benchmark still exceeds both thresholds; this P1 is open. |
| P2 | jm_service.py, health | Pool exhaustion could outlast the container health deadline without a response. PostgreSQL readiness now returns a bounded 503 and recovers on the next successful probe. |
| P2 | frontend/src/screens/ScoredQueue.tsx | The full-project CSV button was hidden for text projects. Eligible reviewers can now download either modality. The image-specific notice remains scoped to image projects. |
| P2 | projects_router.py, list_projects | Membership role was missing from the summary used by the queue. The listing now returns the active role in the same query. The UI positively checks export eligibility and the API enforces it independently. |
| P2 | frontend/src/App.tsx, domain.tsx and screens/Projects.tsx | The directory performed a second paginated project fetch and could show a blank list during loading. The directory and sidebar share the account-scoped result, refresh on directory entry, and expose loading, empty and retry states. |
| P2 | account.py, domains; frontend/src/api.ts | Account Settings fetched an unbounded ORM result, including unused columns. Pages now default to 100 rows, cap at 200, and return X-Next-Offset. The client follows every page with the original credential and abort signal. |
| P2 | e2e/fix_round3.spec.ts, fix_state.spec.ts, ner_editor.spec.ts and tags_image.spec.ts | Four browser specifications could silently target port 8080 during a candidate run. They inherit the configured target and retain the explicit editor-specific overrides. |
| P2 | tests/e2e/modality_image.spec.ts | The pagination regression depended on another test having already created a project. It now creates both projects and waits for the actual final page before checking the result. |
| P2 | e2e/screens.spec.ts:43 and tests/e2e/release_flows.spec.ts | A fixed delay for the initial redirect and immediate assertions on asynchronous imports, detail reads and settings reloads produced false failures while the page was still loading. The checks now wait for the redirect or the scoped real HTTP response, then assert the rendered state. |
| P2 | tests/sprint0_browser_server.py:26 and tests/e2e/test_sprint0_extended.spec.ts:19 | The browser fixture used a separate health engine and opened a database connection for each operation on a single event loop. Readiness and business operations now share one isolated pool. Its worker setup has its own bounded startup budget, independent of feature assertions. |
| P3 | .dockerignore and Dockerfile | Root experiment and demo modules were included by the image copy. They are excluded from the build context, and an obsolete cache-bust comment was removed. |

Four P1 findings received changes. Three closed; scoring latency remains open. All nine P2 findings and the Docker packaging P3 were fixed. The browser test fixes also removed an import-order dependency in the release login fixture.

### Part B — Tests added

- 16 backend cases in tests/test_release_gate.py cover text and image signup through verification, signed payment notifications, minute and daily limits, streamed export, schema constraints and repeat migration, checkout configuration, SPA assets, export roles, tenant-scoped pagination, readiness, pool recovery, private access logs and production preflight.
- Eight browser spot checks and four multi-step journeys run against real API and PostgreSQL fixtures. The flows cover text CSV through review and export, embedded PNG through rendering and export, prediction acceptance and the project modality lock.
- Signup tests deliver actual messages to a private test Maildir. Successful provider checkout and delivery to a real inbox require sandbox/provider credentials. The opt-in checkout check reads the actual Paddle transaction and compares its price ID. Production checkout links are opaque transaction links.

### Part C — Release verification

- The 27 design scenarios plus two additional signup cases passed during the sweep. S4 also passed after restoring its existing database injection path.
- Mypy passed on the changed Python modules, including the release and Sprint 0 runners. The frontend production build and TypeScript checks passed.
- The Dockerfile, .dockerignore, Railway health path, entrypoint shell syntax, frontend bundle and downloadable client were checked. Docker and Podman were unavailable locally. Staging must build, boot and smoke-test the exact image.
- PostgreSQL migrations were rehearsed on an empty schema and a populated disposable schema. Checks include primary/foreign keys, named checks, uniques, indexes and retained rows. Rollback and restoration of a Railway backup are separate operator checks.
- The IMG gate and G4 cover bounded admission, connector pre-SQL rejection, strict text annotations, correction/reopen, media preservation, modality locking and export. The browser flows exercise real image decoding and text/image CSV downloads.
- The final 30 authenticated writes measured 153.45 ms median and 271.34 ms p95 against limits of 50 and 100 ms. Earlier native runs measured 166.69/335.02 and 268.97/638.78 ms. The earlier WSL measurement of 49.76/68.48 ms was on an intermediate candidate.
- Standalone confirmation on 27 November: two consecutive runs of `python -m tests.release_server --measure` used a disposable local PostgreSQL 17 instance. Each verified 30 timed writes after one warmup. Run 1 measured 153.09 ms median and 266.41 ms p95 (3,878 MiB available, 27% CPU before the run). Run 2 measured 151.51 ms median and 254.06 ms p95 (3,795 MiB available, 43% CPU before the run). Both prechecks found zero browser processes and zero competing test runners. Norton remained enabled. Both runs exceeded both limits.
- Norton quarantined the temporary timing helpers `p12_time_breakdown.py` and `dlj-p12-time-signoff.py` under `IDP.Generic` at 03:42:16 and 04:39:02 Pacific, respectively. The quarantine metadata gives no specific triggering operation. The normal benchmark completed before the second helper was quarantined. No fine-grained timing result was produced; both helpers were left in quarantine.
- Engine SHA-256: 1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09.
- Risks: [accepted_risks.md](quality/accepted_risks.md). Configuration, cutover and rollback: [release_checklist.md](quality/release_checklist.md).
- The 120-second Windows browser-fixture teardown timeout cleared on the successful full PostgreSQL run after process cleanup. The full browser rerun passed with the corrected shared login fixture. Release performance remains unverified on Railway. No production deployment was performed.

### Manual steps remaining

1. Take and restore-test the Railway and legacy-volume backups. Record the previous image and schema.
2. Install the persistent WEBHOOK_ENCRYPTION_KEY and other required secrets before starting the candidate.
3. Build and deploy the candidate to staging, then perform the provider, migration and latency smoke checks.
4. Coordinate the live PADDLE_SANDBOX=false switch, matching provider credentials and price map with the manual frontend sandbox-line removal, reviewed push and image deployment.
5. Enable DLJ_IMAGE_PROJECTS_ENABLED and verify capabilities and external-image review.
6. Enable DLJ_INLINE_IMAGES_ENABLED after the staging intake/export memory check.
7. Complete production health, checkout, delivery, isolation and data readbacks; take the post-deployment backup.

### Files changed

- Service and packaging: .dockerignore, Dockerfile, docker-entrypoint.sh, account.py, billing.py, db/repository.py, db/tenant_lock.py, jm_service.py, labeling_router.py, projects_router.py, rate_limit.py.
- Frontend: frontend/src/App.tsx, frontend/src/api.ts, frontend/src/domain.tsx, frontend/src/screens/Projects.tsx, frontend/src/screens/ScoredQueue.tsx.
- Tests: tests/test_release_gate.py, tests/release_server.py, tests/harness/fixtures/pg_schema.py, tests/e2e/release_fixture.ts, tests/e2e/release_spot.spec.ts, tests/e2e/release_flows.spec.ts, tests/e2e/modality_image.spec.ts, e2e/fix_round3.spec.ts, e2e/fix_state.spec.ts, e2e/ner_editor.spec.ts, e2e/tags_image.spec.ts.
- Browser regression fixes also touched e2e/screens.spec.ts, tests/sprint0_browser_server.py and tests/e2e/test_sprint0_extended.spec.ts.
- Operations: docs/quality/accepted_risks.md, docs/quality/release_checklist.md, docs/session_state.md.

## Prompt 12d — Scoring Latency Fix

**Date:** 27 November 2026
**Baseline latency:** 153 ms median / 271 ms p95 (previous release sign-off measurement).
**Post-fix latency:** 146.47 ms median / 300.61 ms p95, 30 committed writes after one warmup on native Windows PostgreSQL 17.
**Budget:** <50 ms median / <100 ms p95.
**Verdict:** FAIL. Functional verification passed. Scoring latency remains the launch blocker.

### Diagnostic findings

The benchmark is `python -m tests.release_server --measure`. It warms up once, sends 30 sequential authenticated one-item batches over loopback HTTP and checks that all 31 rows are pending. The signup-to-score pytest case additionally creates a schema, authenticates a user, verifies a label, reads its SLA and tears down the schema. The SQL counts below isolate the scoring transaction.

| Measurement | Original candidate | Revised candidate |
|---|---:|---:|
| Application SQL statements per warm write | 13 | 11 |
| Transaction control | one BEGIN and one COMMIT | one BEGIN and one COMMIT |
| Sum of mean PostgreSQL execution times for application statements | 3.16 ms | 2.96 ms |

The original transaction authenticated the active key, discovered the project, locked its tenant guard, read the billing binding, locked and revalidated the actor and payer in UUID order, re-read and locked the project, checked the replay receipt, loaded the engine, updated quota, inserted the label, updated the versioned engine, streamed revision-aware evidence and inserted the receipt. COMMIT preceded the response. The revised path combines project discovery with the guard lock and billing binding lookup with the sorted key locks. Credential reads on either side of locking serve distinct purposes. On first engine creation the repository rechecks the domain and engine. A newly used pooled connection can add three asyncpg type-discovery statements.

The call chain is `MediaIntake` → `require_tenant` (body validation and key digest lookup) → `require_project_tenant` / `resolve_entitlement` → `project_import_batch` (replay digest and modality validation) → `_ingest`. Ingest awaits `_prepare_engine`, quota reservation, `score_and_persist` and `_category_stats`. Engine scoring, state serialization and tier evaluation run in process. The handler adds the replay receipt and awaits `commit_write`. The benchmark uses no named annotator or typed content.

Native PostgreSQL 17 statement statistics and parameter-suppressed transaction logs measured the five most expensive original application statements at 1.030 ms for the label insert, 0.930 ms for the receipt insert, 0.178 ms for quota update, 0.167 ms for engine update and 0.147 ms for the evidence query. With statement logging on, the original HTTP median was 168.85 ms, about 165.7 ms above the sum of SQL means. Across 30 warm requests the median transaction span was 86 ms, with 7.30 ms median cumulative server parse, bind, execute and transaction-control time. Backend IDs confirmed connection pooling. PostgreSQL JIT was unavailable in this build.

HTTP client events correlated to the database log gave medians of 42.5 ms from sending the request body to BEGIN, 83 ms from BEGIN to COMMIT, 25 ms from COMMIT to client response headers and 2.5 ms from headers to body completion. One slow write had a 187 ms gap between the label insert and engine update. Phase medians are independent. A second diagnostic used the existing client workload with a separate native Uvicorn process. It measured 144.48 ms median and 202.75 ms p95. Its 11 SQL means summed to 2.96 ms, about 141.5 ms below the HTTP median. ASGI and PostgreSQL timestamps gave medians of 19.5 ms from ASGI start to receipt of the body, 6 ms from receipt to BEGIN, 64.5 ms from BEGIN to COMMIT and 1.5 ms from COMMIT to the first ASGI send.

With Chrome closed, the High performance plan measured 156.56/316.75 ms. Available memory stayed at or above 5,017 MiB and the Windows CPU performance counter averaged 23.2% of nominal during the benchmark process. The Balanced control measured 153.81/324.09 ms. Balanced was restored and the temporary scheme removed. Norton remained enabled. An explicit TCP listener and the pinned Uvicorn version also missed the budget. The release benchmark source was restored after the listener experiment.

The measured bottleneck is elapsed time outside SQL execution, including intervals between database calls and across HTTP processing. The traces do not identify a single host component or prove that Prompt 12a introduced the historical difference. Local Git refs, stash, worktrees and editor history did not yield the pre-12a scoring build. The 34.6/46.5 ms historical result lacks a comparable phase trace.

### Fixes applied

- `auth.py` discovers the project UUID and locks an existing owner tenant guard in one query. The guard subquery is restricted to the authenticated tenant. Missing guards and member writes follow their original locking paths. The project is re-read under lock after the keys.
- `db/entitlement.py` resolves an established billing binding and locks its actor/payer keys together in UUID order. The shared eligibility check and legacy single-candidate validation remain active. The query leads with the key table so the existing payer-lock regression check continues to observe the lock.

### Verification

- PostgreSQL: 360 passed, 16 experiment tests deselected. All 27 required scenario IDs passed (29 scenario-file cases).
- Playwright: 196 passed in 7.0 minutes. PostgreSQL, Playwright and the final benchmark ran sequentially.
- Both changed Python modules passed mypy. The unchanged evidence/payer-lock test and signup-to-score test passed individually. The complete suite covered authorization, quota, replay, revision evidence and commit-before-response.
- Frozen engine SHA-256: `1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09`.
- Files changed for 12d: `auth.py`, `db/entitlement.py`, `docs/session_state.md`.

## Prompt 12e — Scoring Latency Diagnostic + Fix

**Date:** 27 November 2026
**Baseline latency:** 150.85 ms median / 276.58 ms p95 (30 committed HTTP writes)
**Post-fix latency:** 140.29 ms median / 291.25 ms p95 (final run after all suites)
**Budget:** <50 ms median / <100 ms p95
**Verdict:** FAIL. Both limits were exceeded. The first post-change release run measured 143.89 / 298.36 ms. The final run again exceeded both limits. The pre-change run overlapped a type check. The two post-change signoff runs were isolated from type checks and suites, so the wall-time differences are descriptive rather than a controlled estimate of the code change.

### Layer breakdown (median, 30 writes)

The table compares instrumented loopback HTTP runs against an isolated PostgreSQL schema. Both runs exclude one cold write. The release numbers above come from the separate, uninstrumented `python -m tests.release_server --measure` entry point. Independent medians need not sum to the median total.

| Layer | Before fix (ms) | After fix (ms) |
|---|---:|---:|
| Rate limit and outer middleware, T0 → T2 | 0.20 | 0.23 |
| Media intake, including waiting for the body, T2 → T1 | 19.91 | 15.78 |
| Body parse, T1 → T4 | 0.89 | 1.03 |
| Validation, dependency setup and checkout through first SQL dispatch, T4 → T5 | 3.56 | 4.12 |
| Actor lookup through completion of require_tenant, T5 → T3 | 4.67 | 4.77 |
| Project authorization, scoring, persistence, evidence and receipt flush, T3 → T6 | 57.19 | 49.14 |
| Database commit through return of AsyncSession.commit, T6 → T7 | 3.41 | 2.89 |
| Response encoding, headers and final ASGI send, T7 → T8 | 1.28 | 1.37 |
| **Total inside ASGI, T0 → T8** | **88.25** | **82.83** |

### Root cause and limits of the measurement

- The largest application interval was project authorization through the final receipt flush. Within this interval, project authorization after actor lookup took 17.74 ms after the change. Driver work across the entire request, including network and client scheduling, measured 29.95 → 24.72 ms. The earlier PostgreSQL execution measurement of about 3 ms covers only time executing on the database server.
- The final diagnostic measured 13.13 ms median from the HTTP client to ASGI entry and 28.96 ms from final ASGI send to client completion. The latter interval reached 142.52 ms at p95. Timing the actual route in process before the change measured only 0.27 ms of media intake. The TCP measurement also includes the wait for body bytes. Across all layers, the post-change in-process diagnostic measured 59.32 ms median / 83.78 ms p95, compared with 63.44 / 77.67 ms before.
- A transport control sent the same request body on the existing loopback connection and returned the same response bytes. Without FastAPI routing, scoring, authorization or SQL, it took 52.66 ms median / 58.58 ms p95. HTTPX selected a direct connection pool. This isolates a transport/runtime contribution large enough to consume the median budget on this host. The measurements do not identify an individual OS component or security product, or establish the cause of the historical pre-12a difference.
- Warm SQL count fell from 11 to 10. The new diagnostic records T0–T8 for each write and checks that PostgreSQL commit completes before response headers. Rate limiting runs before media intake, JSON parsing precedes dependency resolution, and actor authentication itself executes the first SQL statement. The table uses that observed order.

### Warm owner write path and await boundaries

1. Uvicorn dispatches through CORS and `RateLimitHeaders` to `MediaIntake`. The small JSON body takes the bounded ASGI receive loop. Larger or undeclared bodies can also await a permit. FastAPI awaits body/JSON parsing using the replayed bytes.
2. `get_db` yields one async session. `require_tenant` awaits cached request JSON for pre-access validation and a scalar API-key lookup. `require_project_tenant` awaits the UUID/tenant-guard query, sorted actor/payer locking through `resolve_entitlement`, and a fresh project row lock. It rechecks status and records the locked project and payer in the request.
3. `project_import_batch` verifies its transaction and scope, computes the digest, awaits the receipt lookup, and validates all items. A matching receipt returns the committed result. A new request awaits `_ingest`. `_prepare_engine` awaits `load_or_create_engine` → `load_engine` → scoped engine SELECT. The measured workload already has its engine and category.
4. `reserve_label_capacity` checks the locked payer and updates counters. `score_and_persist` scores synchronously, flushes pending changes, and awaits the parameterized label/engine write. `_category_stats` awaits the scoped evidence stream and iterates its results before policy evaluation. The measured input has no typed attachment or annotator. Those branches retain their content and annotator writes and eligibility checks.
5. The handler stages the receipt, awaits `commit_write` → `AsyncSession.commit` (including ORM flush and database COMMIT), then returns the result. ASGI awaits headers/body sends and the session context handles cleanup. Validation, stale versions, duplicate keys and failed commits retain their rollback/error paths.

### Fixes applied

- `db/repository.py` combines the scored label insert and existing engine snapshot update in one PostgreSQL statement. The update depends on the label insert, checks tenant, domain, annotator and expected version, and returns only the engine ID and version. A retained ORM row is refreshed from the values just written. First-time engines retain their creation and conflict checks. The warm SQL sequence is actor lookup → UUID/tenant guard → payer and actor locks → domain lock → receipt lookup → engine lookup → payer counter update → scored label and versioned engine write → verified evidence → receipt insert. BEGIN and COMMIT are separate transaction operations.
- `tests/test_latency_diagnostic.py` adds request-owned ASGI, session and driver timing. It issues a real admin and project request, runs the release scoring payload 31 times, checks 31 durable pending items, and reports the 30 warm writes. Set `DLJ_LATENCY_TRANSPORT=tcp` to include Uvicorn, loopback HTTP and the byte-matched transport control.

### Functional verification

- PostgreSQL suite: **361 passed**, 16 experiment tests deselected.
- Playwright: **196 passed**. PostgreSQL, Playwright and the scenario selection ran in sequence.
- Scenarios: **27/27 IDs green** in the full suite (29 cases in the scenario files). The separate filter first returned 35 passed and one S28 failure with a teardown error. S28 timed out waiting for the intercepted signup confirmation. Repeating the complete filter in a fresh process returned **36 passed** without changes to code or timeouts.
- The focused signup-to-score test and both diagnostic transports passed. Authorization, quota, replay, evidence and commit-before-response regressions passed in the full suite.
- Mypy passed for both changed Python files. Frozen engine SHA-256: `1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09`.
- The unchanged TCP gate ran with `python -m tests.release_server --measure`. It returned exit 1 for latency after verifying the 31 committed labels.

### Files changed

- `db/repository.py`
- `tests/test_latency_diagnostic.py`
- `docs/session_state.md`

## Prompt 13 — Key Recovery + Find All Fix All

**Date** 27–28 November 2026
**Baseline** The preserved pre-change checkout recorded 360 PostgreSQL-suite cases passed, 1 failed and 16 experiments deselected. The failing export test exposed incorrect UTF-8 byte counting on Windows PostgreSQL. Playwright recorded 195 passed and 1 failed while advancing to the next label in the text lifecycle.
**Post** 369 PostgreSQL-suite cases passed, 16 experiments deselected. All 202 Playwright tests passed. The PostgreSQL and browser suites ran sequentially on Windows.

### Part A — Key Recovery Flow

Both public endpoints shipped. `POST /v1/auth/recover` returns the same acknowledgement for verified and unknown addresses and limits both to three requests per normalized mailbox per hour. The existing IP limiter also applies. A code is eligible only for the verified signup mailbox. The billing contact alone grants no access. Inactive, cleaned-up and reconciliation-pending credentials cannot be recovered through this route.

`POST /v1/auth/recover/confirm` locks the tenant and conditionally rotates the existing credential in one committed transaction. Only the SHA-256 digest and a 15-minute expiry are persisted in `api_keys.recovery_token_hash` and `api_keys.recovery_token_expires`. Requesting another code supersedes the previous one. Confirmation preserves the credential ID, project ownership, paid tier and subscription. The former key then receives 401. Admin rotation also invalidates an outstanding code.

A returning customer can recover from the signup conflict, Settings or the public guide. A Chromium test exercised signup, mailbox confirmation, recovery, replacement, refresh, project access and former-key rejection against the real API and PostgreSQL. The email provider was mocked at the send boundary and the test consumed the code from the rendered email. Live inbox delivery and live Paddle purchases were outside this verification.

### Part B — Sidebar Key Copy

Clicking the masked value or the keyboard-accessible Copy button copies the saved key. Successful copy shows a short confirmation. A denied clipboard leaves the input selected and offers Show for manual copying. The display conceals on window blur and navigation. Account changes invalidate stale feedback.

### Part C — Find All Fix All

| Severity | Location | First-hour failure and correction |
|---|---|---|
| P1 | `auth.py:109`, `frontend/src/screens/Signup.tsx:23` | Returning signup previously directed customers to support without a recovery flow. Added mailbox-proven rotation and self-service UI. |
| P1 | `frontend/src/components/SidebarKey.tsx:11` | A saved credential became inaccessible behind the sidebar mask. Added copy, reveal, feedback and manual fallback. |
| P1 | `projects_router.py:90`, `frontend/src/screens/Projects.tsx:13` | One-factor projects could be created but could not score. The form’s default factor names also disagreed with CSV parsing. Enforced the documented 2–20 factors and aligned form defaults with CSV headers. |
| P2 | `frontend/src/screens/Projects.tsx` | The create action silently returned for visitors without a key. Disabled that action and provided signup and recovery links. |
| P2 | `frontend/src/screens/Upload.tsx:66` | A report’s 200-row requirement blocked a valid small text CSV. A signed-in project can preview and explicitly import locally validated scoring rows when the report rejects the file. |
| P2 | `frontend/src/screens/ReviewCard.tsx:95` | The current label waited for unrelated queue and autonomy reads. Load the detail independently, fetch just two candidate IDs for normal next-item navigation, and keep the queue available after a verification. |
| P2 | `frontend/src/screens/Settings.tsx` | A failed domain list removed account usage and the upgrade controls. Retain the independently loaded account summary and provide a retry message. |
| P2 | `frontend/src/App.tsx:91` | Entering the first key reloaded the page during project discovery, and surrounding whitespace could invalidate a pasted key. Apply a first sign-in on Upload in place and trim on commit. |
| P2 | `labeling_router.py:1623` | Export measured database-encoded bytes. A Windows PostgreSQL database using WIN1252 undercounted non-ASCII UTF-8 output. Count the bytes in the export encoding. |
| P3 | `frontend/src/pages/GuidePage.tsx`, `frontend/src/screens/Settings.tsx` | Getting-started and account help omitted the available key-management paths. Added recovery, copy and first-project guidance and documented the public API and schema. |

Three P1s, six P2s and one P3 were fixed. Reviewed registration through scoring and verification, local key retention, project validation, CSV admission and row errors, trial/upgrade handling, browser interaction, recovery authorization, the public guide and downloadable client. Billing integration checks used the existing provider harness.

### Tests and verification

- Eight new PostgreSQL-suite cases (including one real Chromium recovery journey) and six new Playwright cases. Coverage includes single-use races, replacement/expiry, per-email limits, billing-contact isolation, copy failure, first CSV scoring and isolated account/tier failures.
- TypeScript and the frontend production build passed. mypy passed on the changed Python modules and fixtures. The backend modules in this checkout are at the repository root and under `db/`.
- Frozen engine SHA-256 verified as `1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09`.

### Files changed

- Backend and design — `auth.py`, `email_service.py`, `db/models.py`, `db/migrate.py`, `projects_router.py`, `labeling_router.py`, `docs/design/dlj_product_design_v1.md`, `docs/session_state.md`.
- Frontend — `frontend/src/App.tsx`, `frontend/src/api.ts`, `frontend/src/copyKey.ts`, `frontend/src/components/SidebarKey.tsx`, `frontend/src/pages/GuidePage.tsx`, `frontend/src/screens/Signup.tsx`, `Projects.tsx`, `ReviewCard.tsx`, `Settings.tsx`, `Upload.tsx` in the same screens directory, and the built `frontend/dist/index.html`.
- Tests — `tests/harness/test_key_recovery.py`, `tests/harness/browser/test_key_recovery_flow.py`, `tests/e2e/key_recovery.spec.ts`, `tests/harness/test_prompt_a_projects.py`, `tests/harness/test_prompt_e_webhooks.py`, `tests/harness/test_r2_fixes.py`, `tests/test_modality_schema.py`.

## Prompt 15 — Remove Paddle Sandbox Mode

**Date:** 2026-11-28
- Removed `Paddle.Environment.set('sandbox')` from frontend/index.html
- Rebuilt frontend/dist/
- Paddle checkout now hits production
- PW: 202 passed
- Engine hash: unchanged

## Prompt 14 — Full-Cycle Load Test

**Date:** 28 November 2026

**Baseline:** PostgreSQL 369 distinct cases passed across two processes. Playwright 202 passed in 6.7 minutes.

**Post:** PostgreSQL 369 passed in one run (40 minutes 15 seconds), with the live load test and 16 experiments deselected. Playwright 202 passed in 7.0 minutes. The live load test passed separately in 97.98 seconds.

### Test summary

Five concurrent customers each requested a fresh trial key through the admin API, created a project and submitted two waves of 50 distinct synthetic records in batches of ten. Each customer verified its first 20 scores, checked the pending queue and project ownership, and exported the project as JSONL. The workload offered 500 items and requested 100 verifications.

The test ran over HTTP against Uvicorn at `http://localhost:8080` with a disposable PostgreSQL 17 database. Each customer's scoring and verification requests used the same annotator, and learned queue ranking activated for all five after 20 verifications. The test reconciled export IDs, text, categories and confidence against scoring receipts and checked the stored verification metadata.

### Results

| Customer | Domain | Items scored | Verified | Exported | Scoring batch p50 | Status |
|---|---|---:|---:|---:|---:|---|
| 1 | Sentiment | 50 | 20 | 50 | 3,512.1 ms | PASS (trial cap) |
| 2 | Support | 50 | 20 | 50 | 3,438.5 ms | PASS (trial cap) |
| 3 | Moderation | 50 | 20 | 50 | 3,481.4 ms | PASS (trial cap) |
| 4 | Clinical | 50 | 20 | 50 | 3,383.3 ms | PASS (trial cap) |
| 5 | Invoice | 50 | 20 | 50 | 3,511.6 ms | PASS (trial cap) |

**Totals:** 250 scored, 100 verified, 250 exported, 5/5 exports reconciled and 1,065/1,065 assertions passed. Across the 25 successful ten-item HTTP batches, p50 was **3,481.4 ms** and nearest-rank p95 was **3,919.5 ms**. Per-customer median verification latency ranged from 2,291.0 to 2,372.3 ms.

**Rate limit hits:** 25. Every second-wave batch received HTTP 429 with the daily 50-label trial limit. All five customers continued to export. The run therefore has no successful second-wave latency sample.

### Issues found

The live load test found no application correctness failures. It used the shipped verification route `POST /v1/projects/{id}/labels/verify` with the label ID in the body. JSONL exports identify labels with `current_label_id` and `root_label_id`.

The first PostgreSQL baseline process on the disposable cluster passed 249 cases, failed two and then stopped on a 120-second timeout. A fresh process ran the two failures and every remaining case, passing all 120. The two retries covered independent connector processes and startup with an invalid database authority.

Mypy passed for the new test. After both final regression suites, the SHA-256 of `jm_core.py` was `1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09`.

### Files created

- `tests/test_full_cycle_load.py` — live HTTP test, customer data generators and console report. Set `ADMIN_API_KEY` and optionally `BASE_URL`, then run `python -m pytest tests/test_full_cycle_load.py -v -s --timeout=300`.
- Updated `docs/session_state.md` with the measurements and regression results.

## Prompt 15 — Railway Production Load Test

**Date:** 28 November 2026

**Target:** https://dlj.dakshineshwari.net

**No code modified.** The SHA-256 of `jm_core.py` matched the frozen value before and after the run: `1922316f0998df0d071318c8a82192c880890ff9dddfa62bf399f02f04469e09`.

### Admin key retrieval

The PowerShell login profile supplied both `ADMIN_API_KEY` and `DLJ_ADMIN_API_KEY`, each 43 characters long. The test used `ADMIN_API_KEY` directly and read the Railway target from `BASE_URL`.

### Results

| Customer | Domain | Items scored | Verified | Exported | Scoring batch p50 | Status |
|---|---|---:|---:|---:|---:|---|
| 1 | Sentiment | 50 | 20 | 50 | 1,021.1 ms | PASS |
| 2 | Support | 50 | 20 | 50 | 1,007.1 ms | PASS |
| 3 | Moderation | 50 | 20 | 50 | 987.3 ms | PASS |
| 4 | Clinical | 50 | 20 | 50 | 1,008.3 ms | PASS |
| 5 | Invoice | 50 | 20 | 50 | 1,005.2 ms | PASS |

The existing test passed in 36.30 seconds with the 600-second timeout. All 1,065 assertions passed. Across five tenants, 250 items scored, 100 were verified and all 250 appeared in the five exports. The 25 successful ten-item scoring batches had a p50 of 1,007.6 ms and a p95 of 1,258.1 ms.

### Railway vs Local comparison

| Successful ten-item HTTP batch | Local (Prompt 14) | Railway (Prompt 15) |
|---|---:|---:|
| Scoring p50 | 3.4814 s | 1.0076 s |
| Scoring p95 | 3.9195 s | 1.2581 s |

### Data verification

Each customer saw exactly one project during the test. After pytest completed, fresh GET requests authenticated with the sentiment customer's key returned the same project and 50 JSONL rows. All 50 IDs matched its scoring receipts and had valid categories and confidence values. Exactly 20 IDs matched its verification receipts, with an approval action, positive outcome, verification timestamp, verified review state and the expected annotator.

### Issues found

- The requested `/health` path returned HTTP 404. Railway's configured `/v1/health` returned HTTP 200 with healthy status, both databases connected and the engine hash verified.
- The daily trial cap produced 25 expected HTTP 429 responses, five per customer. All second-wave batches reached the cap, so second-wave scoring latency was unavailable. No request timed out.

## DLJ Video Demo Seed Script Generator

**Date:** 1 December 2026

### Generated

- `e2e/dlj_seed_project.js` — dependency-free beyond the repository's existing `@playwright/test`; creates the production project, imports and synchronously scores 51 label rows, verifies each returned score, prints queue/conservation/dashboard state, and opens the project dashboard with `rgi-api-key` in local storage.
- `e2e/dlj_seed_labels.csv` — manual-upload fallback with the same 17 ticket texts repeated for three annotators (51 rows).

### Exact API contracts used

- Authentication: `X-Api-Key: <DLJ_API_KEY>` on every API request.
- `POST /v1/projects`: `{name, public_domain_id, categories, factors, actions, content_type, label_schema}`. The script uses categories `Billing`, `Returns`, `Technical`; factors `model_confidence`, `item_difficulty`; actions `approve`, `reject`; and the `text`/`single` modality.
- `POST /v1/projects/{project_id}/labels/batch`: `{request_key, items}` where each item is `{label_id, category, annotator_id, factors, text, notes}`. This endpoint performs scoring synchronously and returns `{batch_size, results}`; there is no separate project-scoped score request.
- `POST /v1/projects/{project_id}/labels/verify`: `{label_id, actual_action, verified_outcome, annotator_id, reason, notes}`. The script confirms 42 rows (`verified_outcome: true`) and overrides the nine rows representing the three unanimous planted errors (`verified_outcome: false`).
- Read checks: `GET /v1/projects/{project_id}/labels/pending`, `/next-batch`, `/autonomy`, `/sla`, `/dashboard/overview`, `/dashboard/corrections`, `/dashboard/compounding`, and `/dashboard/iaa`.

### Assumptions and limitations

- The project name is fixed as requested; `public_domain_id` and all label IDs receive a run-specific suffix so repeated manual runs do not collide.
- A conceptual ticket is represented by three unique API label rows because `label_id` must be unique. `ProjectImportItem` has no `source_task_id`, so identical text plus distinct `annotator_id` values expresses unanimous labeling, but the IAA endpoint may not count the rows as overlapping tasks.
- A false verification records that the scored recommendation/outcome was wrong; it does not mutate the stored category. The verification reason records the expected category for each planted error.
- HTTP failures print status and response body and do not abort later independent calls. Dependent steps are explicitly skipped if project creation or synchronous scoring provides no usable ID/result.
- Verification uses the scoring response's recommendation as `actual_action` for confirmations and its opposite for overrides, matching the server's approve/reject semantics.
- `node -c e2e/dlj_seed_project.js` passed. CSV validation found 51 rows, 17 unique texts, three annotators, and exactly three rows per text. The script was not executed against production.

## DLJ Video Capture and Drift Helper

**Date:** 1 December 2026

### Generated

- `e2e/dlj_video_capture.js` — authenticates from environment variables, resolves the project's public domain through `GET /v1/projects/{id}`, records Scenes 2–4 in three headed 1920×1080 Playwright contexts, saves named WebM files and key screenshots, and pauses for Enter between scenes.
- `e2e/dlj_trigger_drift.js` — discovers the live factor schema, imports ten new Billing rows through the synchronous project batch endpoint, records ten false outcomes through the project verification endpoint, and prints the resulting autonomy tier.

### Hash routes discovered

- `/#/projects/{projectId}/queue` → `ScoredQueue`
- `/#/projects/{projectId}/review/{labelId}` → `ReviewCard`; smart review adds `?queue=smart`
- `/#/projects/{projectId}/dashboard` → `Dashboard`
- Other project routes in `App.tsx`: `/upload`, `/analytics`, `/annotators`, `/settings`, `/predictions`, and `/integrations` under the same project prefix.
- React uses `createHashRouter`. Sidebar `NavLink` elements navigate between Scored Queue and Dashboard. Each queue row's `Review →` link opens its detail; clicking the row itself does not navigate.

### Selectors and component origins

- Queue rows: `.table tbody tr` from `ScoredQueue`; review link role/name `Review →`; learning-value column role/name `Learning value`; smart-ranking checkbox role/name `Smart Queue`.
- Queue priority: Smart Queue calls `GET /v1/projects/{id}/next-batch` and renders highest centroid distance first. The UI has no explicit “flagged” badge; learning value is the visible prioritization signal.
- Review factors: heading `Factor signals` in `ReviewCard`; each `FactorBar` renders `.factor`, `.factor-top`, `.track`, and `.fill`. The number of bars is data-driven from `item.factors`.
- Override controls: comboboxes `Known outcome` and `Override action`, then button `Override (O)` in `ReviewCard`. The button submits immediately; there is no separate Confirm/Submit dialog. The script waits for the real `/labels/verify` response before continuing.
- Dashboard trajectory: heading `Compounding accuracy`, surrounding `.card.card-pad`, and Recharts `.recharts-responsive-container` in `Dashboard`.
- Governance: heading `Autonomy ladder`; `TierBadge` emits `.tier-green`, `.tier-amber`, or `.tier-red`.
- Trust status: `SLABadge` emits `.sla-badge` with `role="status"` and a `Quality SLA: ...` accessible name; Scene 4 captures it as the product's implemented trust indicator.
- Authentication: `App.tsx` reads `rgi-api-key` and `rgi-domain` from local storage during mount. `api.ts` sends `X-Api-Key`. With no key the SPA still renders and shows signup affordances; it does not redirect to a login page.

### Assumptions and limitations

- The capture script was syntax/static checked only and was not run against production. Live availability of pending rows could not be confirmed. Scenes 2 and 3 require at least two unverified rows because Scene 2 consumes one verification.
- The storyboard calls the selected row “flagged,” but the actual queue exposes Smart Queue learning value rather than a flag marker. The script enables Smart Queue and selects its top-ranked row.
- The storyboard calls for six factors, but the current frontend renders however many factor values the project stores. The known seed scripts use `model_confidence` and `item_difficulty`; the capture logs the actual rendered count instead of asserting six.
- Override success is represented by a successful API response followed by the review component's next-item/queue navigation. There is no confirmation animation or modal in current code.
- The compounding curve is cumulative verified accuracy. A false override can move it down rather than “tick up”; the chart still records the new evidence point.
- Ten false Billing outcomes do not guarantee GREEN→AMBER/RED. The helper prints success only when the live autonomy endpoint reports a demotion and otherwise warns not to claim the transition. Current policy depends on verified counts, rolling accuracy, and conservation windows.
- Both syntax checks passed: `node -c e2e/dlj_video_capture.js` and `node -c e2e/dlj_trigger_drift.js`.

## DLJ Video Capture Queue/Toggle/Drift Fixes

**Date:** 1 December 2026

### Fixes

- Added `e2e/dlj_seed_unverified.js`. It imports ten scored but unverified API rows: five Billing, three Returns, and two Technical. The first three Billing rows share one hero text and represent three annotators unanimously assigning the planted wrong category (Billing instead of Returns). It calls no verification endpoint and prints `X-Total-Count` from `GET /v1/projects/{id}/labels/pending`.
- Hardened `enableSmartQueue` in `e2e/dlj_video_capture.js`. It reads `isChecked()` first, does nothing when already enabled, clicks only when disabled state is false and checked state is false, and uses a DOM click fallback before asserting the resulting state.
- Reworked `e2e/dlj_trigger_drift.js` to calculate the required false-outcome volume from the live Billing `verified_count`. It discovers project factors, honors the 100-item batch limit, verifies every scored row false, checks autonomy after each batch, and stops as soon as RED appears.

### Tier and conservation rules discovered

- Tier assignment in `policy_engine.py`: RED when the conservation gate fails, accuracy is unavailable, or fewer than 30 outcomes exist; AUTONOMOUS at 200+ verified and at least 85% cumulative accuracy; GREEN at 100+ and at least 80%; otherwise AMBER.
- Rolling demotion uses the latest 50 category outcomes: AUTONOMOUS falls to GREEN below 83%; GREEN falls to AMBER below 75%. Accuracy-based demotion never directly produces RED.
- Category autonomy stats rebuild a separate `ConservationState` for each category from chronological verified evidence.
- Conservation uses a 400-outcome accuracy window. `baseline_accuracy` is established at category verification 400. Its short rate window contains 20 outcomes. L3 fails when short-window accuracy is below 85% of baseline; any failed gate forces RED. L2 fails below 70% of baseline. L1 uses aggregate `α·q·V` evidence.
- At the supplied Billing state (211 verified, 92.4%), the estimated correct count is 195. The deterministic RED calculation is `max(20, 400 - 211) = 189` consecutive false outcomes. This reaches 400 total at approximately 48.75% cumulative accuracy and leaves the last 20 outcomes at 0%, causing L3 rate failure. The earlier ten false outcomes could only demote AUTONOMOUS to GREEN because no per-category 400-outcome baseline existed yet.

### Verification

- `node -c e2e/dlj_seed_unverified.js` passed.
- `node -c e2e/dlj_video_capture.js` passed.
- `node -c e2e/dlj_trigger_drift.js` passed.
- No production API call or browser capture was executed during these fixes.

## JM-SERVICE Astra Review

- Date: 2026-12-03
- Status: PASS (plan and narrative review)
- Findings: 21 total (12 P1, 8 P2, 1 P3)
- P1 fixes applied: 12/12
- P2 fixes applied: 8/8
- P3: 1/1 HTML repair applied
- Cross-document sync: clean on strategy, both benchmark populations, all 14 external competitors and all five domain oracles. Narrative: docs/design/MCDM That Learns.md.
- HTML valid: yes (strict HTML5 parse; Edge 390px/1280px checks).
- Pricing consistency: all ten requested value checks and breakeven arithmetic pass. Builder $0.005, Volume $0.001, full Volume $0.004; $19 and 3,800 are historical scenario assumptions.
- Key gaps filled: 16 route contracts, Pydantic models, 12-table SQL, replay/idempotency, evidence validation, billing transitions, webhook/meter directions, deploy config, incident response and eight gated prompts.
- Files: docs/design/jm-service-Plan.md, docs/design/jm-service Plan.md (identical existing-name copy), docs/design/jm-service Plan.html, docs/design/MCDM That Learns.md, docs/design/jm-service-astra-findings.md.
- Verification: GAE 0.8.0 score/correction and tensor round-trip, Pydantic schema generation, PostgreSQL 17.9 transactional DDL, TOML parse, Markdown/HTML listings and evidence links.
- Remaining work: implement JM-1a–JM-7, run PostgreSQL 16 CI, validate each domain oracle independently, exercise signed test-mode billing and staging rollback/restore, and measure cost and availability before publishing commercial commitments.

## PADDLE-MIGRATION: Lemon Squeezy → Paddle

- Date: 2026-12-03
- Status: PASS (design documents and verification).
- Files updated: docs/design/jm-service-Plan.md, docs/design/jm-service Plan.md, docs/design/jm-service Plan.html, docs/design/jm-service-astra-findings.md, docs/design/dlj_product_design_v1.md and docs/session_state.md.
- Lemon Squeezy references remaining: 0 in the three active plan files. Across docs/design, 4 historical matching lines remain in the DLJ cutover note and the prior Astra review. The MCDM narrative contained no billing-provider references.
- Paddle references added: 136 net case-insensitive occurrences across the five edited design files, counting identifiers and URLs and excluding this log.
- DLJ migration note created: yes, in §9 of docs/design/dlj_product_design_v1.md. Production cutover, legacy subscriber inventory and first live invoice reconciliation are PLANNED before March 31, 2027.
- Key changes:
  - The legacy ls_customer_id mapping is tenants.paddle_customer_id in the JM design. The pre-edit DDL had a generic billing_accounts.customer_id.
  - PADDLE_API_KEY and PADDLE_WEBHOOK_SECRET are the deployment secrets replacing LEMON_SQUEEZY_* and the intervening STRIPE_* configuration.
  - The planned billing/lemon_squeezy.py adapter is billing/paddle.py. The reviewed plan previously called it stripe_adapter.py.
  - JM-4 now specifies the official Paddle Python SDK, signed inbound events, receipt-level usage metering, monthly usage charges, tier enforcement and sandbox invoice reconciliation.
- Verification: both Markdown copies are byte-identical. Strict HTML5 parsing passed. Billing table rows, SQL, package paths and billing paragraphs agree between Markdown and HTML. For 1,000 paid decisions the documented rates produce $5 Builder, $1 Volume or $4 Volume full before fees and tax.
- Open operational gates: validate JM's zero-base checkout and usage-only charge in Paddle sandbox, then complete DLJ's production checklist using verified subscriber and invoice records.

## DATA-SAFETY-INTEGRATION: Fable Design -> Plan + DLJ

- Date: 2026-12-03
- Status: PASS for design integration and document-contract verification. Product implementation is scheduled.
- Files read: docs/session_state.md, docs/design/jm-service-Plan.md and its Markdown/HTML mirrors, docs/design/industry_data_safety_patterns_v1.md, dlj_product_design_v1.md, dlj_annotation_ui_design_v2.md, dlj_arch_redesign_v1/v2.md, dlj_multimodal_design_v2/v3.md, dlj_post_track2_design_v1/v2.md, the discovered docs/quality/dlj_*.md reviews, docs/quality/accepted_risks.md, docs/astra_sweep_1_findings.md, docs/astra_sweep_2_findings.md and tests/harness/README.md. Source reviewed included jm_service.py, db/models.py, db/migrate.py, labeling_router.py, modality.py, label_studio.py, label_health/{api,ingest,analyze,render}.py, auth.py, billing.py, scheduler.py, frontend/src/screens/{Upload,HealthReport}.tsx and the Python/TypeScript file inventories.
- Files modified: docs/design/jm-service-Plan.md, docs/design/jm-service Plan.md, docs/design/jm-service Plan.html, docs/design/dlj_product_design_v1.md, docs/session_state.md.
- Files created: docs/design/dlj-design.md, docs/legal/dpa-template.md.
- JM: replaced the proposed freeform context and prior plan's case reference with a bounded reference_id plus reference_tags, strict native/compat validation and ledger exposure. Added tenant-level ZDR, nullable factors, DB-enforced retention, customer-side verification and checkpoint recovery.
- JM: added data-safety architecture, the five dakshineshwari-common modules, weekly delivery gates and seven executable safety prompts.
- DLJ: specified preprocessing across report/import/connector paths, tenant pseudonyms, residual PII checks, metadata-only reports, project consent, text expiry and self-hosted enforcement.
- DPA: three commitments for each product covering processing scope, tenant-private use with no content telemetry, and deletion.
- LOC delta: ~770 across both products (70 + 330 + 200 + 170). Seven safety prompts account for 470 implementation LOC and 57 new tests. Weekly cumulative estimate is 177 including the existing 120 base cases.
- Findings fixed: (1) actual hosted ScoreIn used case_ref and compat accepted a raw string; both now have a typed reference boundary. (2) Six factors are an example within a configured space. (3) An outcome alone cannot update geometry after factors are discarded; admitted ZDR updates require matched transient resupply and a full runtime checkpoint. Gate and paired JEV retain their receipt-based definitions. (4) Raw evidence remains in the customer's oracle. (5) DLJ projects use domains and uploads have multiple ingress/spooling paths, including legacy NER excerpt validation. (6) Historical data requires cleanup before a stripped-mode claim. (7) Hosted consent scopes only source text and requires TTL, withdrawal and safe restore. (8) Both estimates and test totals now reconcile. Prior Paddle cutover history remains in the consolidated design.
- Verification: reviewed modified JM sections, DLJ amendment and both DPA schedules; Markdown mirrors are byte-identical, HTML5 parses and amended body blocks match. Exercised documented Pydantic model boundaries, invalid extras, serialized compat and strict ZDR flag. Applied documented JM DDL on temporary PostgreSQL 17.9 and checked six allowed/forbidden retention combinations. PostgreSQL 16 CI, actual endpoint/retention tests, restore drills and enterprise legal review remain implementation gates.
- Prompts defined: JM-SAFE-1, JM-SAFE-2, JM-SAFE-3, JM-SAFE-4, DLJ-SAFE-1, DLJ-SAFE-2, DLJ-SAFE-3.

## PG-VERSION-FIX
- Date: 2026-12-03
- Status: PASS
- Fix: "PostgreSQL 16" -> "PostgreSQL 16 or later. CI tests against the current stable release."
- Files: jm-service-Plan.md, jm-service Plan.md (Markdown mirror), jm-service Plan.html

## JM-1a + SAFE-1 + SAFE-3-PII: Scaffold + Reference + PII Validator
- Date: 2026-12-03
- Status: PASS
- Files created: hosted/jm_hosted/__init__.py, hosted/jm_hosted/auth.py, hosted/jm_hosted/common/__init__.py, hosted/jm_hosted/common/pii_validator.py, hosted/jm_hosted/config.py, hosted/jm_hosted/main.py, hosted/jm_hosted/models.py, hosted/jm_hosted/routers/__init__.py, hosted/jm_hosted/routers/billing.py, hosted/jm_hosted/routers/compat.py, hosted/jm_hosted/routers/gate.py, hosted/jm_hosted/routers/health.py, hosted/jm_hosted/routers/jev.py, hosted/jm_hosted/routers/ledger.py, hosted/jm_hosted/routers/score.py, hosted/jm_hosted/routers/spaces.py, hosted/jm_hosted/routers/tenants.py, hosted/jm_hosted/routers/usage.py, hosted/jm_hosted/routers/verify.py, hosted/jm_hosted/routers/webhooks.py, hosted/jm_hosted/scoring/__init__.py, hosted/jm_hosted/scoring/scorer_wrapper.py, hosted/tests/__init__.py, hosted/tests/conftest.py, hosted/tests/test_health.py, hosted/tests/test_models.py, hosted/tests/test_pii_validator.py, hosted/tests/test_score.py, hosted/tests/test_spaces.py, hosted/pyproject.toml, hosted/requirements.lock
- Models defined: 27 Pydantic classes, including the shared Wire base and generic Page.
- Tests: 38 expected, 43 actual passed, 0 failed. One upstream Starlette TestClient deprecation warning.
- mypy: clean for 22 package files in strict mode; 7 test files clean with package config.
- Import isolation: PASS. Base hosted imports load no DLJ or legacy jm_service modules.
- PII patterns: email, SSN, phone, card with Luhn validation.
- False positive tests: coordinates, timestamps and bbox.
- Key decisions: in-memory store until JM-3; later router modules are unmounted stubs; GAE 0.8.0 and NumPy 1.26.4 pinned in an isolated hosted environment; fixture API keys only until JM-3.
- Open for JM-1b: scoring/oracle.py, gate.py and verify route.
- Open for SAFE-3 W2: audit chain module.
- Verification: all source and test files parsed and reviewed; scorer records separate live and cold actions; invalid request responses omit supplied values. Dependency lock generated from the isolated environment.

## P2: JM-1b + JM-2 — Scoring/Oracle/Gate/Verify + Compat
- Date: 2026-12-03
- Status: PASS
- Files created: hosted/jm_hosted/scoring/oracle.py, hosted/jm_hosted/scoring/gate.py, hosted/tests/p2_helpers.py, hosted/tests/test_verify.py, hosted/tests/test_gate.py, hosted/tests/test_compat.py.
- Files modified: hosted/jm_hosted/main.py, hosted/jm_hosted/routers/score.py, hosted/jm_hosted/routers/verify.py, hosted/jm_hosted/routers/gate.py, hosted/jm_hosted/routers/compat.py.
- Tests: 68 expected in the prompt; 75 actual passing (43 P1 + 32 P2), 0 failed. P2 adds 13 verification, 9 gate and 10 compat cases, counting the parametrized final-label case as two. One upstream Starlette TestClient deprecation warning.
- mypy: clean for 24 package files in strict mode and 11 test files with package config.
- Key decisions: preloaded receipt-scoped trusted evidence drives verdicts; untrusted caller action alone cannot establish success. The first final labels are recorded but held until the per-category gate opens at 20 verified scores. The in-memory lock serializes score, verify and gate writes/reads; JM-3 will add PostgreSQL transactions and production authentication. Standard-mode factors only; ZDR HMAC commitment and checkpoint verification remain for P4a. Operator ACT flag defaults false.
- Open for P3: PostgreSQL storage, Alembic migrations and production auth. Open for P4a: ZDR HMAC commitment and checkpoint verify path. Open for SAFE-3 W2: audit chain.
- Cumulative: 75 passing tests, Step 2 of 8.

## P3+P4a: Storage + ZDR
- Date: 2026-12-04
- Status: PASS (local SQLite gate; PostgreSQL staging rehearsal remains)
- P1/P2 pre-check: PASS (baseline: 75 tests).
- Package structure discovered: `hosted/jm_hosted/models.py`, `auth.py`, `main.py`, `scoring/{scorer_wrapper,oracle,gate}.py`, `routers/{spaces,score,verify,gate,compat}.py`; P1/P2 used `app.state` dictionaries and no Store class.
- Part A: five Alembic revisions, SQLAlchemy schema and async PostgresStore, database-backed score/verify/gate/space/compat transactions, Bearer auth and rate windows, operator tenant/key/usage routes, tenant-scoped audit hash chain. Fresh migration upgrade/downgrade exercised on SQLite; PostgreSQL offline DDL compiles.
- Part B: immutable tenant ZDR flag, versioned HMAC over canonical ordered float64 ScoreIn, SQL NULL decision factors and database CHECK, transient verify factor resupply, authenticated full scorer checkpoint and next-update replay across app restart. Held and NO_LABEL outcomes require no factors.
- New tests: 63 (Part A: 43, Part B: 20). Total suite: 138 passed, 0 failed (75 baseline + 63 new).
- mypy: clean, strict package check (36 source files).
- Files created: `hosted/alembic.ini`, `hosted/migrations/{__init__,env,schema}.py`, `hosted/migrations/script.py.mako`, `hosted/migrations/versions/{__init__,001_spaces,002_decisions,003_webhooks,004_usage,005_data_safety}.py`, `hosted/jm_hosted/db/{__init__,models}.py`, `hosted/jm_hosted/storage/{__init__,postgres,flows}.py`, `hosted/jm_hosted/middleware/{__init__,auth}.py`, `hosted/jm_hosted/safety/{__init__,audit,zdr}.py`, `hosted/jm_hosted/scoring/checkpoint.py`, `hosted/jm_hosted/routers/admin.py`, `hosted/tests/p3_helpers.py`, `hosted/tests/{test_migrations,test_store,test_auth,test_admin,test_audit,test_zdr}.py`.
- Files modified: `hosted/jm_hosted/{auth,main,models}.py`, `hosted/jm_hosted/routers/{spaces,score,verify,gate,compat,health}.py`, `hosted/tests/conftest.py`, `hosted/pyproject.toml`, `hosted/requirements.lock`.
- Open staging gates: run upgrade/downgrade and concurrent replay against PostgreSQL 16+ with separate connections; verify external audit head anchoring and authenticated customer-side evidence adapter. The five fresh-install revisions carry the final retention columns in 001/002; a legacy pre-safety 004 data backfill was not exercised because hosted had no prior database.

## P4b: Paddle Billing (JM-4)

- Date: 2026-12-04
- Status: PASS (local SQLite and mocked Paddle gate; provider staging remains)
- Pre-check: PASS (baseline: 138 tests). Discovered the existing `hosted/jm_hosted/{storage,db,middleware,safety,routers}` package and P3+P4a migrations 001-005 before changes.
- Billing: Paddle SDK raw-body signature verification and durable event deduplication, checkout intent and subscription binding, tier entitlements, Decimal receipt metering, month-close carry and batch sealing, lost-reply quarantine and provider transaction matching. New migration 006 stores checkout intents.
- Routers: signed `/v1/billing/events`, tenant `/v1/usage`, owner plan/checkout/portal routes; score transaction enforces Explorer quota, writable space, past-due status and frozen paid rate with an atomic outbox row. UTC month rollover inherits the effective plan.
- Audit chain: signed activation, cancellation and settlement events bind their event IDs to audit object IDs; tier changes and charge submissions append in their state transactions.
- New tests: 26 in `hosted/tests/test_billing.py` (mock Paddle only). Total suite: 164 passed, 0 failed (138 baseline + 26 new).
- mypy: clean, strict package check (41 source files).
- Files created: `hosted/jm_hosted/billing/{__init__,paddle,tiers,metering}.py`, `hosted/jm_hosted/worker.py`, `hosted/migrations/versions/006_checkout_intents.py`, `hosted/tests/test_billing.py`.
- Files modified: `hosted/jm_hosted/{db/models.py,main.py,middleware/auth.py,routers/admin.py,routers/billing.py,routers/usage.py,safety/audit.py,storage/flows.py}`, `hosted/{pyproject.toml,requirements.lock}`.
- Open staging gates: reconcile a real signed Paddle sandbox checkout and first usage-only invoice, confirm saved payment details and provider minimum, rehearse PostgreSQL concurrency and webhook ordering. The final cancellation bill and residual write-off path still needs a provider-backed policy and evidence before paid launch.

## P5: dakshineshwari-common Extraction (SAFE-4)

- Date: 2026-12-04
- Status: PASS (local wheel and refactor gate)
- Pre-check: PASS (baseline: 164 hosted tests from P4b).
- Extracted modules: `pii_validator`, `auth`, `tenant`, `billing/paddle`, `audit` into `dakshineshwari-common==0.1.0`. The wheel is `hosted/common/dist/dakshineshwari_common-0.1.0-py3-none-any.whl` and includes `py.typed`.
- Injection points: `KeyRepository`, `TenantStore` and optional `LifecycleStore`, `EventRepository`, `ChainStore`, and `PaddleConfig`; JM retains its own SQLAlchemy, FastAPI, tier and event-processing adapters. The common source has zero JM or DLJ imports.
- New tests: 7 in `hosted/common/tests/test_common.py`, including a clean-process import and DLJ-style repositories, secrets, fixed tariff and audit operation.
- Existing tests: 164 passed, matching baseline exactly. Total suite: 171 passed, 0 failed.
- mypy: clean in strict mode for 41 JM source files and 7 common source files.
- Files created: `hosted/common/pyproject.toml`, `hosted/common/.gitignore`, `hosted/common/src/dakshineshwari_common/__init__.py`, `pii_validator.py`, `auth.py`, `tenant.py`, `audit.py`, `py.typed`, `billing/__init__.py`, `billing/paddle.py` (the short names share that source directory), `hosted/common/tests/test_common.py`, and `hosted/common/dist/dakshineshwari_common-0.1.0-py3-none-any.whl`.
- Files modified: `hosted/jm_hosted/{common/pii_validator.py,middleware/auth.py,safety/audit.py,storage/postgres.py,billing/paddle.py,billing/metering.py,routers/admin.py,routers/billing.py,routers/score.py,routers/spaces.py}`, `hosted/{pyproject.toml,requirements.lock}`.
- DLJ consumer test: PASS with injected fake stores and distinct secrets; no DLJ application deployment was changed.
- Open: JM has no suspend/delete/purge implementation to extract yet; the common lifecycle contract delegates these operations to product stores. The private wheel must be published to the intended package index before non-editable installation outside this workspace.
## P6a: JEV + Ledger + Webhooks (JM-5)
- Date: 2026-12-04
- Status: PASS
- Pre-check: PASS (baseline: 171 tests)
- JEV: `hosted/jm_hosted/scoring/jev_measure.py`, `hosted/jm_hosted/routers/jev.py` (full + free report)
- Ledger: `hosted/jm_hosted/routers/ledger.py` (cursor pagination, HMAC-signed upper watermarks)
- Webhooks: `hosted/jm_hosted/routers/webhooks.py` (HTTPS/public validation, CRUD, Fernet-encrypted secrets)
- Delivery: `hosted/jm_hosted/worker.py` (retry schedule, leases, SKIP LOCKED, HMAC delivery)
- New tests: 21
- Total suite: 192 passed
- mypy: clean (`42` hosted source files)
- Files created:
  - `hosted/jm_hosted/scoring/jev_measure.py`
  - `hosted/jm_hosted/routers/jev.py`
  - `hosted/jm_hosted/routers/ledger.py`
  - `hosted/jm_hosted/routers/webhooks.py`
  - `hosted/tests/test_jev.py`
  - `hosted/tests/test_ledger.py`
  - `hosted/tests/test_webhooks.py`
  - `hosted/tests/test_delivery.py`
- Files modified:
  - `hosted/jm_hosted/main.py`
  - `hosted/jm_hosted/routers/verify.py`
  - `hosted/jm_hosted/storage/flows.py`
  - `hosted/jm_hosted/worker.py`
  - `hosted/pyproject.toml`

## DLJ Astra Sweep — Dec 4, 2026

- Date: 2026-12-04
- Status: PASS on the requested test, browser scenario and mypy gates.
- Baseline: 386 tests (385 passed, 1 failed). The full-cycle load test assumed a listening localhost server. S31 passed during this baseline run.
- S28/S32 fix: A late save response restored an older tag-input snapshot. The review card now keeps the current input through same-label reloads and expected successor navigation. All five unchanged browser scenarios passed, including the S31 assertions at lines 255 and 271.
- Findings: 4 P1, 12 P2, 1 P3 grouped by root cause across all eight dimensions.
- All fixed: NO. All P1 and P2 findings are fixed. One unused import remains under the P3 import-cleanup finding because changing the frozen engine would invalidate its startup checksum.
- Final: 393 tests passed, 0 failed, 0 skipped. Seven cases were added to the requested suite and two atomicity cases to the separate legacy suite.
- mypy: clean across 161 files. The frontend build and e2e TypeScript checks passed.
- Additional verification: Both migration dialects passed their applicable cases. Isolated loopback scoring latency was 38.52 ms median and 56.85 ms p95 over 30 committed writes.
- Package inventory, severity register and test details: [DLJ sweep report](quality/dlj_astra_sweep_2026-12-04.md).
- Files modified or created:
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

## P6b: DLJ Upload Preprocessor (DLJ-SAFE-1)
- Date: 2026-12-04
- Status: PASS
- Pre-check: PASS (DLJ baseline: 393 tests; common wheel: OK)
- Ingestion paths found: report uploads (`label_health/api.py:35`, `:185`); project batch imports (`labeling_router.py:655`, `:862`); single-item writes (`labeling_router.py:714`, `:948`); content edits (`labeling_router.py:1000`, `:1191`); Label Studio connector (`label_studio.py:500`, `:579`). Prediction imports (`labeling_router.py:1985`) also covered.
- Preprocessor: `safety/preprocessor.py`
- Functions: `strip_content`, `pseudonymize_annotator`, `validate_fields`; 41 allowlisted fields
- Paths wired: report CSV/JSON, project and legacy batches, single labels, content/relabel, Label Studio prediction/webhook; prediction imports and verification metadata also sanitized
- New tests: 35 (34 in `tests/test_preprocessor.py`, 1 in `tests/test_modality_ingest.py`)
- Total suite: 428 passed, 0 failed
- mypy: clean for changed Python modules and new tests; frontend build: PASS
- Files created: `safety/__init__.py`, `safety/preprocessor.py`, `tests/test_preprocessor.py`
- Files modified: `Dockerfile`, `db/repository.py`, `label_health/api.py`, `label_studio.py`, `labeling_router.py`, `frontend/src/screens/ReviewCard.tsx`, `tests/harness/contracts/test_export.py`, `tests/harness/contracts/test_labels.py`, `tests/harness/contracts/test_predictions.py`, `tests/harness/scenarios/test_s20_s27.py`, `tests/test_full_cycle_load.py`, `tests/test_img_gate.py`, `tests/test_modality_ingest.py`, `tests/test_notes_guidelines.py`, `tests/test_prelaunch.py`, `tests/test_release_gate.py`, `tests/test_sprint0_extended.py`, `docs/session_state.md`
- Note: Annotator aliases are consistent per tenant within a process. A persistent alias registry is needed for stable numbering across workers/restarts. Historical content cleanup remains separate from the new-write stripped default.
## P7a: Docs + Deploy + Vercel (JM-6 + JM-7)
- Date: 2026-12-04
- Status: PASS
- Pre-check: PASS (baseline: 192 tests; full suite passed)
- Docs: hosted/docs/api.md, hosted/docs/runbook.md
- Health: DB connectivity and Alembic revision `005_data_safety` checks verified
- Telemetry: structured request logging with endpoint, tier, status, and latency only
- Vercel adapter: hosted/adapters/vercel/src/index.ts
- New Python tests: 5
- Vercel tests: 5 passed
- Total Python suite: 197 passed
- mypy: clean (42 source files)
- TypeScript: clean
- Files created: hosted/docs/api.md, hosted/docs/runbook.md, hosted/tests/test_operations.py, hosted/adapters/vercel/package.json, hosted/adapters/vercel/package-lock.json, hosted/adapters/vercel/tsconfig.json, hosted/adapters/vercel/src/index.ts, hosted/adapters/vercel/test/provider.test.ts
- Files modified: hosted/jm_hosted/main.py

## P7b: DLJ Content Mode + Consent (DLJ-SAFE-2)
- Date: 2026-12-04
- Status: PASS
- Pre-check: PASS (DLJ baseline: 428 tests)
- Schema changes: `domains.content_consent`, `content_consent_at`, `content_ttl_days`, `content_withdrawn_at`; positive TTL CHECK; `retained_text` with label FK, UTC creation/expiry and expiry index. Existing inline migration pattern updated for PostgreSQL and SQLite.
- Consent routes: PATCH/DELETE/GET `/v1/projects/{project_id}/consent`, owner-only mutation; withdrawal blocks re-consent.
- Preprocessor updated: text retained only with project consent and request `include_text=true`; default remains stripped; opted-in text receives the same PII check and annotator pseudonymization.
- TTL purge: `db/content_retention.py` worker entry point; idempotent, read-time expiry enforced, withdrawal removes all retained text and scrubs legacy inline text while preserving label metadata. Revision copies keep the original expiry.
- Legacy readers: `labeling_router.py` detail, pending, smart batch, prediction list and export; `label_studio.py` span validation; `frontend/src/components/TextViewer.tsx` and `frontend/src/screens/ScoredQueue.tsx` show stripped content safely.
- New tests: 13 in `tests/test_content_consent.py`; existing preprocessor, browser, export, queue and pagination contracts updated.
- Total suite: 441 passed, 0 failed
- mypy: clean (13 checked source/test files); frontend build: PASS; migration regression tests: 6 passed, 1 PostgreSQL-only skip in the available environment.
- Files created: `db/content_retention.py`, `tests/test_content_consent.py`
- Files modified: `db/models.py`, `db/migrate.py`, `projects_router.py`, `safety/preprocessor.py`, `labeling_router.py`, `label_studio.py`, `frontend/src/components/TextViewer.tsx`, `frontend/src/screens/ScoredQueue.tsx`, `frontend/dist/index.html`, `tests/test_preprocessor.py`, `tests/harness/browser/test_browser_contracts.py`, `tests/harness/contracts/test_export.py`, `tests/test_prompt_f.py`, `tests/test_sprint0_extended.py`, `docs/session_state.md`

## P8: Integration Sweep (DLJ-SAFE-3) — LAUNCH GATE

- Date: 2026-12-04
- Status: FAIL. Launch decision: NO-GO.
- Prerequisites: P1, P2, P3+P4a, P4b, P5, P6a, P6b, P7a and P7b all have recorded passes.
- JM hosted and common: 197 passed, 0 failed, exit 0.
- DLJ: 441 passed, 0 failed, exit 0 on the full post-install run. The first run overlapped editable installation (440 passed, one spawned connector import failed). The isolated retry and full repeat passed.
- mypy: JM and common clean (49 files). DLJ failed (2 errors, 166 files), tests/test_modality_ingest.py:261 and :268.
- Frontend: DLJ TypeScript and production build passed. Vercel TypeScript and all 5 mock consumer tests passed.
- DLJ canary: upload, score and export traced with stripped and opted-in inputs. Anonymous JSON, HTML and PDF reports omitted the source marker. Historical notes still exported without consent.
- JM canary: durable score, fixture-backed verify and ledger exercised on SQLite and PostgreSQL. ZDR factors were SQL NULL and absent from both ledger event types. Ordinary pagination excluded the subsequent write.
- Tenant isolation: JM foreign ledger returned 404. Hosted webhook DELETE has an unscoped response lookup. DLJ project membership and owner-only consent traced.
- Deletion: DLJ live withdrawal purged source text. A restored pre-withdrawal backup served it after startup. Neither product demonstrated the complete 30-day tenant/request and backup erasure obligation.
- Migrations: hosted 001–006 round trip passed on SQLite and PostgreSQL. All 38 CHECK/FK definitions from the design were present on PostgreSQL. Fresh head still returns health 503. DLJ migration regression suite passed on each dialect with one opposite-dialect skip per run.
- Common wheel: editable install and imports passed. Seven packaged modules matched the source and contained zero cross-product imports.
- No-egress: offline score/verify supported. Full enterprise deployment unverified. Hosted worker requires Paddle credentials and enabled integrations can send outbound traffic.
- Findings: 6 P1, 7 P2, 0 P3. Product/test fixes: 0. Verification artifacts: [report, evidence and discovery inventory](quality/p8-integration-sweep.md) and this entry.
- NO-GO blockers: hosted readiness, hosted tenant erasure, DLJ request/backup erasure, hosted webhook isolation, production evidence ingestion and DLJ legacy export. The DLJ mypy gate also failed.

## Tracker Status

P1 ✅ P2 ✅ P3+P4a ✅ P4b ✅ P5 ✅ P6a ✅ P6b ✅ P7a ✅ P7b ✅ P8 ❌  
Astra sweep ✅ (prior recorded gate). P8 verification executed; launch approval withheld.

## P8 Fix: Launch Blocker Resolution

- Date: 2026-12-04
- Status: PASS
- Blockers fixed: 6/6. P2 findings fixed: 7/7. Original mypy errors fixed: 2/2.
- JM hosted and common: 197 baseline → 222 passed, zero failed or skipped. The full run enabled the disposable PostgreSQL migration and concurrency cases using the configured local PostgreSQL service.
- DLJ: 441 baseline → 474 passed, zero failed or skipped. Both full suites used the 120-second per-test timeout.
- Final mypy: clean on all 175 DLJ files and 55 hosted/common files. DLJ TypeScript and production build passed. Vercel TypeScript and all five adapter tests passed.

### Blocker verification

- P1 DLJ restored withdrawals. Withdrawal commits the project UUID and time to an independent journal before live erasure. Startup replays it before traffic and scrubs existing withdrawal flags. A pre-withdrawal backup was restored and the first detail read and stored retained text checked.
- P1 DLJ legacy exports. CSV and JSONL project span geometry and class, omit legacy note bodies and inline media, and read opted-in text through its live consent and expiry checks.
- P1 JM tenant erasure. The hosted lifecycle store records authorization and erases dependent product rows in a single transaction. The operator launchers replay the independent journal before serving or dispatching. Separate-tenant isolation, rollback, retry, provider intake races, and restore were exercised. DLJ also has a written-request path and restore replay. Terminal cancellations become due on day 22 under the documented seven-day backup policy.
- P1 webhook isolation. PATCH and DELETE return the row matched by the tenant and space predicates. A second tenant received 404 and the original hook remained active.
- P1 hosted readiness. The previously stale 005 check now follows migration 007, introduced for ledger snapshot ordering. Rehearsals cover an existing populated 006 database and a fresh head.
- P1 verification evidence. A scoped Ed25519 envelope binds each observation to the receipt, tenant, space, oracle policy, reference, time and action. Sandbox operators can supply a configured local fixture file. Production verifies the adapter signature.
- P2 coverage. Paid SQL-keyset ledger with signed commit watermark; both products' enterprise egress setting; route-template telemetry and unmatched-path redaction; physical TTL purge in hourly maintenance; durable tenant-scoped annotator aliases; fenced per-send webhook leases and all five retries; both modality-ingest mypy diagnostics fixed.

### Additional checks from final review

- Replayed a withdrawal against a physical pre-withdrawal backup and backfilled an older database withdrawal flag. A historical prediction retains only permitted metadata. The label and prediction detail, list, export and restore regressions exercise these paths.
- Withdrew consent between export preparation and the first byte, and between two streamed chunks. The first request was refused before transfer. The second transfer terminated after its first authorized chunk.
- Confirmed a later TTL increase cannot extend an existing shortened deadline. The physical purge filters in SQL, reads identifiers in bounded batches, and preserves metadata rows. A past TTL already overwritten before this fix requires historical records to reconstruct.
- Probed a real hosted Uvicorn process with PostgreSQL refusing connections. It returned 503 and emitted INFO route telemetry without the raw URL markers. Verified the disconnected API serves its local OpenAPI schema and disables CDN-backed documentation. Both release wheels built, and the P8 runtime modules were present. The DLJ CI install includes the matching shared package.

### Files created

- DLJ paths are relative to the repository root — `db/tenant_erasure.py`, `db/withdrawal.py`, `docs/enterprise-no-egress.md`, `docs/legal/dlj-tenant-erasure.md`, `docs/quality/p8-withdrawal-recovery.md`, `tests/test_annotator_aliases.py`, `tests/test_content_ttl.py`, `tests/test_enterprise_egress.py`, `tests/test_export_withdrawal.py`, `tests/test_prediction_withdrawal.py`, `tests/test_tenant_erasure.py`, `tests/test_withdrawal_recovery.py`.
- Hosted paths are relative to `hosted/` — `common/src/dakshineshwari_common/egress.py`, `docs/tenant-erasure.md`, `jm_hosted/purge.py`, `jm_hosted/scoring/evidence.py`, `jm_hosted/storage/erasure.py`, `jm_hosted/storage/purge.py`, `jm_hosted/webhook_destination.py`, `migrations/versions/007_ledger_snapshot.py`, `tests/test_p8_isolation.py`, `tests/test_signed_evidence.py`, `tests/test_tenant_purge.py`, `tests/test_uvicorn_telemetry.py`.

### Files modified

- DLJ paths are relative to the repository root — `.github/workflows/harness.yml`, `billing.py`, `db/content_retention.py`, `db/models.py`, `db/repository.py`, `docs/quality/p8-integration-sweep.md`, `docs/session_state.md`, `email_service.py`, `frontend/dist/index.html`, `frontend/index.html`, `jm_service.py`, `label_studio.py`, `labeling_router.py`, `projects_router.py`, `safety/preprocessor.py`, `scheduler.py`, `tests/harness/conftest.py`, `tests/harness/contracts/test_predictions.py`, `tests/harness/scenarios/test_s20_s27.py`, `tests/test_modality_ingest.py`, `tests/test_notes_guidelines.py`, `tests/test_preprocessor.py`, `webhook_security.py`.
- Hosted paths are relative to `hosted/` — `docs/api.md`, `docs/runbook.md`, `jm_hosted/billing/paddle.py`, `jm_hosted/db/models.py`, `jm_hosted/main.py`, `jm_hosted/models.py`, `jm_hosted/routers/health.py`, `jm_hosted/routers/ledger.py`, `jm_hosted/routers/verify.py`, `jm_hosted/routers/webhooks.py`, `jm_hosted/storage/flows.py`, `jm_hosted/storage/postgres.py`, `jm_hosted/worker.py`, `pyproject.toml`, `requirements.lock`, `tests/test_billing.py`, `tests/test_delivery.py`, `tests/test_ledger.py`, `tests/test_migrations.py`, `tests/test_operations.py`, `tests/test_webhooks.py`.

### Release decision

**LAUNCH GATE: GO for the verified software.** Deploy migration 007 from the hosted source checkout, provision the independent journals, configure trusted adapter keys, and enable the documented replay and retry commands. Drain legacy annotator writers on cutover. Prior aliases with no surviving digest mapping are reserved to protect historical attribution.

The live provider backup window, archive expiry and ingress log retention require operator evidence. No deployment or customer data erasure was performed. The DLJ day-22 cancellation schedule assumes at most seven more days of recoverability. [DLJ erasure procedure](legal/dlj-tenant-erasure.md) · [JM erasure procedure](../hosted/docs/tenant-erasure.md) · [Withdrawal recovery](quality/p8-withdrawal-recovery.md)

## B0: Code Inspection
- Date: 2026-12-04
- Status: FAIL (P1 found)
- Q1 score lock: YES, tenant and space `FOR UPDATE`
- Q2 first-of-month: (b), insert row if missing before metering
- Q3 pool size: unconfigured, SQLAlchemy default
- Q4 verify lock: YES, tenant then space `FOR UPDATE`
- Q5 idempotency: serialized replay returns 200; no `IntegrityError` catch
- Q6 cursor watermark: signed sequence watermark, acquired without explicit lock
- Q7 month-close lock: YES, tenant `FOR UPDATE`
- Q8 worker backpressure: SKIP LOCKED yes; five retries/dead-letter yes; queue cap no; lease expiry yes
- P1 count: 1
- P2 count: 1
- Findings file: docs/quality/b0-code-inspection.md

## A1: jm-sdk Package

- Date: 2026-12-04
- Status: PASS
- Package: `sdk/src/jm_sdk/`, synchronous `JMClient` with create_space, list_spaces, score, verify, gate, jev and usage.
- Models: Space, Score, Verification, Gate, GateView, Jev, Usage, LedgerEntry, Page, Reference and Ranked. Responses are frozen Pydantic models with forbidden extra fields.
- Errors: JMError, JMAPIError and typed authentication, quota, permission, missing resource, conflict, validation, rate limit, server, connection and timeout errors.
- Tests: 47 passed, zero failed, mocked HTTP.
- mypy: strict clean on all five SDK source files.
- Integration smoke: PASS. Hosted Score, Space and Verification response dictionaries parsed into SDK models.
- Package install: editable `jm-sdk==0.1.0` installed locally.
- Files created: `sdk/pyproject.toml`, `sdk/README.md`, `sdk/src/jm_sdk/__init__.py`, `sdk/src/jm_sdk/client.py`, `sdk/src/jm_sdk/models.py`, `sdk/src/jm_sdk/errors.py`, `sdk/src/jm_sdk/_http.py`, `sdk/src/jm_sdk/py.typed`, `sdk/tests/conftest.py`, `sdk/tests/test_client.py`.
- Production verify accepts optional signed evidence and transient factors for the hosted trust and ZDR contracts.

## A3: Cancel-Bill Fix + Spend Cap + Min-Charge

- Date: 2026-12-04
- Status: FAIL for live cutover; code gates PASS, Paddle cancellation charge acceptance remains unverified.
- Pre-check: 219 passed, 3 skipped, 0 failed (hosted and common).
- Cancellation: paid scoring freezes at signed cancellation intake; open batches, including the current month, are sealed and charged before Explorer access takes effect. Sub-cent residuals are written off. Lost replies remain quarantined and keep the account past due until provider reconciliation. Replays do not resubmit charges.
- Spend cap: `billing_accounts.spend_cap_usd` defaults to $50; owner PATCH can set a decimal amount or null. Paid scores above the cap receive 402, with a warning at the configured 80% threshold. The cap is checked before scoring and again after the usage lock.
- Min-charge: `MIN_CHARGE_CENTS` defaults to 1000 ($10). Deferred whole cents and fractional cents carry to the next billed month. Cancellation settles from one cent and writes off smaller amounts.
- Cross-webhook: signed events with foreign price/product IDs receive 200 and do not mutate JM billing state.
- Schema: migration `008_billing_guardrails` adds spend cap settings, write-off fields, and cancellation event linkage. Migration 004 remains frozen to its pre-A3 billing shape. A separate concurrent ledger change advanced the current head to 009 during this run.
- New tests: 12 billing guardrail tests; baseline 219 passed plus concurrent test additions yielded 233 passed, 3 skipped, 0 failed in the final hosted/common run.
- mypy: clean, 47 hosted source files.
- Files created: `hosted/migrations/versions/008_billing_guardrails.py`, `hosted/tests/test_billing_guardrails.py`.
- Files modified: `hosted/jm_hosted/billing/paddle.py`, `hosted/jm_hosted/billing/metering.py`, `hosted/jm_hosted/db/models.py`, `hosted/jm_hosted/routers/admin.py`, `hosted/jm_hosted/routers/billing.py`, `hosted/jm_hosted/routers/health.py`, `hosted/jm_hosted/safety/audit.py`, `hosted/jm_hosted/storage/flows.py`, `hosted/jm_hosted/worker.py`, `hosted/migrations/schema.py`, `hosted/migrations/versions/004_usage.py`, `hosted/tests/test_operations.py`, `hosted/docs/runbook.md`, `docs/session_state.md`.
- Live cutover caveat: Paddle sends `subscription.canceled` after the provider marks the subscription canceled, and its charge API forbids one-time charges on `past_due` subscriptions. Mocked tests verify local ordering and quarantine, not provider acceptance. Sandbox validation or a pre-cancel settlement flow remains required before enabling live cancellation billing.

## B0-FIX: Inspection Fixes

- Date: 2026-12-05
- Status: PASS for the B0 P1/P2 code and test gates. PostgreSQL migration execution was not available in this run; the applicable PostgreSQL test remained skipped.
- P1 fixes: Q1 score reads tenant and space/checkpoint without row locks during scoring; the required tenant lock for audit, quota and month-close is delayed to the short commit tail. Migration 009 replaces the ledger trigger's space row lock with a transaction-scoped advisory fence. Concurrent idempotency uses `ON CONFLICT DO NOTHING` plus a receipt re-read and returns 200 for matching payloads or 409 for conflicts. UTC billing month is chosen after the tenant fence.
- P2 fixes: Q3 PostgreSQL pool uses `DATABASE_POOL_SIZE` (default 20, positive integer) with `max_overflow=5`; SQLite and injected engines retain their existing pool behavior.
- New regression tests: 2 (`tests/test_b0_fix.py`), covering first-of-month scoring, sequential scores, replay/conflict status, usage count and pool configuration.
- Baseline: initial pre-edit run 228 passed, 2 failed, 3 skipped; the two failures came from concurrent A3 migration/readiness edits and were corrected in that workstream before the final run. Final count exceeds the initial passed count by 5.
- Total suite: 233 passed, 3 skipped, 0 failed (`hosted/tests/` and `hosted/common/tests/`, timeout 120 seconds).
- mypy: clean (`jm_hosted/`, 47 source files); all changed Python files checked individually. Alembic head is `009_ledger_advisory_fence`.
- Files modified: `hosted/jm_hosted/storage/flows.py`, `hosted/jm_hosted/storage/postgres.py`, `hosted/jm_hosted/routers/health.py`, `hosted/tests/test_operations.py`, `docs/session_state.md`.
- Files created: `hosted/migrations/versions/009_ledger_advisory_fence.py`, `hosted/tests/test_b0_fix.py`.
- Remaining verification: exercise migration 009 and concurrent score/verify/ledger behavior against PostgreSQL before the B1 load test. The tenant commit tail still serializes audit and billing writes by tenant; centroid reads do not hold that lock.

## A7: Self-Serve Signup

- Date: 2026-12-05
- Status: PASS
- Pre-check: 233 passed, 3 skipped, 0 failed (`hosted/tests/` and `hosted/common/tests/`).
- Endpoints: public, rate-limited `POST /v1/auth/register`, `POST /v1/auth/recover`, and `POST /v1/auth/recover/confirm`.
- Email: Resend via `RESEND_API_KEY`; `JM_RESEND_FROM` selects the verified sender. Registration emails the API key; recovery emails a 15-minute, single-use token.
- Security: 256-bit random owner keys and recovery tokens; only peppered HMAC hashes are persisted. Confirmation revokes old keys and returns the new key once. Registration reuses an existing email's tenant.
- Schema: migration `010_self_serve_auth` adds tenant recovery fields and durable, per-IP public rate windows. The global rate-limit table is outside the tenant erasure graph and is pruned by the worker.
- New tests: 12 signup tests (mocked mail; no live Resend calls). Baseline plus concurrent repository test additions yielded 261 passed, 4 skipped, 0 failed in the final hosted/common run.
- mypy: clean (`jm_hosted/`, 49 source files).
- Concurrency integration: verification delays observation-ledger and usage writes until after audit entry preparation, preserving the score/verify concurrency test while keeping all writes in one transaction.
- Files created: `hosted/jm_hosted/email.py`, `hosted/jm_hosted/routers/auth.py`, `hosted/migrations/versions/010_self_serve_auth.py`, `hosted/tests/test_signup.py`.
- Files modified: `hosted/jm_hosted/db/models.py`, `hosted/jm_hosted/main.py`, `hosted/jm_hosted/middleware/auth.py`, `hosted/jm_hosted/routers/health.py`, `hosted/jm_hosted/storage/flows.py`, `hosted/jm_hosted/storage/postgres.py`, `hosted/jm_hosted/worker.py`, `hosted/migrations/versions/001_spaces.py`, `hosted/tests/test_operations.py`, `hosted/docs/runbook.md`, `docs/session_state.md`.

## B1: Concurrent Unit Tests (Layer 1)

- Date: 2026-12-05
- Status: PASS
- Pre-check: B0-FIX PASS; baseline 233 passed, 3 skipped.
- Tests: 12/12 (C1-C12) against local PostgreSQL on port 5433, in an isolated Alembic-migrated schema.
- Deadlocks: 0; test timeouts: 0.
- H1 (score lock): NOT PRESENT in final code. C6 initially exposed tenant/ledger-fence blocking during parallel storage edits; the current verification transaction permits ten scores to finish before its held lock is released.
- H2 (first-of-month): NOT PRESENT. C7 and C8 confirmed one usage row and correct paid outbox counts.
- Total suite: 261 passed, 4 skipped, 0 failed (`hosted/tests/` and `hosted/common/tests/`).
- mypy: clean (`jm_hosted/`, 49 source files).
- File created: `hosted/tests/test_concurrency.py`.
- Note: concurrent self-service schema edits caused intermediate purge-test failures; the current purge module and final full suite passed. No application code was changed as part of B1 test authoring.

## B4: Recovery Tests (Layer 5)

- Date: 2026-12-05
- Status: PASS. Four PostgreSQL recovery scenarios passed; R2 is the permitted skip because DLJ startup withdrawal replay is covered by `tests/test_withdrawal_recovery.py` in the DLJ suite. Its restored-backup startup test passed separately (1 passed).
- Tests: 4 passed, 1 skipped of 5 (`hosted/tests/test_recovery.py`). Each active test used a disposable schema in local WSL2 PostgreSQL `jm_test` on port 5433; `tests/conftest.py` creates the database if absent and guards the localhost target.
- R1 restore: scorer state consistent after restore: YES. A logical snapshot after 100 decisions and 50 observations was restored after 10 further scores; restored counts, monthly usage, readiness, checkpoint revision and the next score all passed.
- R3 ZDR: checkpoint restore correct: YES. After 50 score/verify pairs and 10 further pairs, restoring the earlier signed checkpoint reproduced the expected next score, then verification advanced the restored revision and passed MAC/tensor validation.
- R4 rollback: 006 compatible: YES for score and verify, with decisions and observations preserved. Readiness returns 503 at 007 and 006 by design because the current app requires migration head; it does not return 200 on the old schema.
- R5 concurrent migration: advisory lock works: YES. Two Alembic upgrade processes both waited behind a held PostgreSQL advisory lock, then completed at the same final revision without partial migration. `hosted/migrations/env.py` now acquires that lock before reading the current revision and holds it through the migration transaction.
- Baseline: 233 passed, 3 skipped, 0 failed before B4 edits. Concurrent A7 and B1 additions entered the shared suite during this work.
- Total suite: 261 passed, 4 skipped, 0 failed (`hosted/tests/` and `hosted/common/tests/`, timeout 120 seconds).
- mypy: clean (`jm_hosted/`, 49 source files); changed test and migration files also checked individually.
- Files created: `hosted/tests/test_recovery.py`.
- Files modified: `hosted/tests/conftest.py`, `hosted/migrations/env.py`, `docs/session_state.md`.

## B5: Security Tests (Layer 6)

- Date: 2026-12-05
- Status: PASS
- Pre-check: 261 passed, 4 skipped, 0 failed (`hosted/tests/` and `hosted/common/tests/`).
- SEC1 isolation: YES. Five tenants scored 50 concurrent decisions in isolated migrated PostgreSQL; each had exactly 10 own decisions, one own observation, and zero cross-space rows. A foreign gate read returned 404.
- SEC2 revoked key: YES. Fifty pre-revocation scores returned 201; fifty post-revocation attempts returned immediate 401. The owner key still scored, and the decision count showed no revoked-key writes.
- SEC3 rate limit: YES. First 60 requests on one Explorer key returned 200, next 40 returned 429 with positive `Retry-After`; a second key remained usable and the first succeeded in the next simulated minute.
- SEC4 PII: YES. Of 1,000 score requests, 100 realistic PII tags returned 422 and 900 clean requests returned 201. No PII pattern appeared in captured application logs, new application log files, error responses, or the 900 persisted decision rows. Email/phone/SSN tags are rejected by the reference schema; a Luhn-valid card reaches the shared PII validator.
- Targeted tests: 4 passed; total suite: 265 passed, 4 skipped, 0 failed.
- mypy: clean (`jm_hosted/`, 49 source files; `tests/test_security.py`, 1 source file).
- File created: `hosted/tests/test_security.py`.
- File modified: `docs/session_state.md`.

## B2: Load Test Harness

- Date: 2026-12-05
- Status: PASS for harness implementation and offline tests; full sustained and paid delivery load remain unverified.
- Prerequisites: A1 and B1 PASS. Hosted/common baseline: 261 passed, 4 skipped, 0 failed.
- Harness tests: 19 passed, 0 failed; mypy clean across `load_tests/` (9 source files).
- Dry run: PARTIAL PASS against a disposable, Alembic-migrated local PostgreSQL database and live uvicorn API. S2, S8, and S12 passed; S2 replay returned HTTP 200 with the original receipt, S8 learned after 21 ZDR verifications, and S12 completed 10 scores and 5 verifications with score max 62 ms and verify max 47 ms. Local database, evidence fixture, and server were removed after the run.
- Sustained dry run: SKIPPED; this environment lacks two signed-activated Builder tenants and a public HTTPS webhook callback. No 30-minute latency or reconciliation claim is made.
- Automated scenario implementations: S1-S5, S8, S11, S12. Only S2, S8, S12 executed live here. S4/S5 report long-tail delivery as BLOCKED because the two-minute bound cannot prove 5m/12h retries or dead-letter.
- Manual scenarios documented: S6, S7, S9, S10.
- Files created: `load_tests/__init__.py`, `load_tests/config.py`, `load_tests/harness.py`, `load_tests/analysis.py`, `load_tests/webhook.py`, `load_tests/scenarios/__init__.py`, `load_tests/scenarios/sustained.py`, `load_tests/scenarios/stress.py`, `load_tests/requirements.txt`, `load_tests/README.md`, `load_tests/test_harness.py`, `load_tests/results/.gitignore`.
- Ready for Railway production run: NO until an operator token, two activated Builder test tenants, shared evidence source, public HTTPS webhook endpoint, and optional read-only outbox audit connection are configured. Use disposable tenants and the cleanup manifest.

## B3: Billing Correctness (Layer 4)

- Date: 2026-12-05
- Status: FAIL — live sandbox gate blocked by unmet A3 prerequisite and missing subscription/webhook setup; no billing code or sandbox charge was changed or submitted.
- Pre-check: A3 is recorded as `FAIL for live cutover`, not PASS. No A5/A6 completion entries are present. Hosted/common baseline passed: 265 passed, 4 skipped, 0 failed.
- Sandbox discovery: `PADDLE_API_KEY` is set. A read-only Paddle Sandbox lookup confirmed `pri_01m938gyv70pc71xmwb6x4qxt9` is recurring at $0/month and `pri_01m938ngte54445jf3s03tfpb7` is one-time at $0.01/unit; the first five subscription list entries were empty. `PADDLE_ENVIRONMENT`, `PADDLE_BASE_PRICE_ID`, `PADDLE_USAGE_PRICE_ID`, and `PADDLE_WEBHOOK_SECRET` are unset in this shell. Windows truststore injection was needed for TLS verification; default CA lookup failed.
- Tests: 0/10 against Paddle sandbox; no subscription, charge, cancellation, or signed webhook was exercised. Reconciliation: unverified. Cancellation order at Paddle: unverified. Cross-webhook isolation at Paddle: unverified.
- Charge-path finding: `PaddleGateway.charge` currently sends a noncatalog price tied to `PADDLE_USAGE_PRODUCT_ID`, with a batch marker in custom data. Paddle's documented charge API supports this noncatalog form as well as catalog `price_id`; the supplied price-only configuration requires a catalog migration. A direct price swap would remove the batch marker used for lost-reply reconciliation, so that migration needs a safe correlation design and provider-backed test before deployment.
- Total suite: 265 passed, 4 skipped. mypy: not rerun; no Python files changed. Files created: none. Files modified: `docs/session_state.md` only.

## B3: Billing Correctness (Layer 4) — Simulated Webhooks

- Date: 2026-12-05
- Status: PASS for local PostgreSQL and simulated Paddle webhook validation. The earlier B3 live-sandbox entry remains FAIL for its separate provider gate; live cutover is deferred to C1.
- Pre-check: A3 local code/test gate passed; A3 live Paddle cancellation acceptance remains unverified. Hosted/common baseline: 265 passed, 4 skipped.
- Tests: 10/10 new B1-B10 cases across `hosted/tests/test_billing_layer4_a.py` and `hosted/tests/test_billing_layer4_b.py`; existing `test_billing.py` preserved. Both files use isolated Alembic-migrated local PostgreSQL schemas, signed simulated webhook payloads, and fake Paddle gateways. No real Paddle API calls.
- Reconciliation: exact match — 1,000 distinct decisions, 1,000 meter_outbox rows, 1,000 scored usage, and a $5.00 deferred batch. The default $10 minimum correctly defers a $1.00 normal month close; two-month $0.50 + $9.50 carry seals at $10.00.
- Cancellation: local fake gateway observed charge attempt while account was frozen as past_due and before canceled/Explorer state; subcent $0.005 final balance was written off without charge. Provider acceptance of the charge is not asserted.
- Cross-webhook: signed foreign-price event returned 200 without a new billing event, usage change, or error log.
- Charge mock: noncatalog unit-price amount, product ID, and batch marker verified from the captured Paddle SDK operation; no network call made.
- Past-due: reads and verification continued; a later signed active `subscription.updated` event restored scoring. Fix applied to the hosted event handler with an allowlisted `SUBSCRIPTION_REACTIVATED` audit operation.
- Spend cap: proportional $0.05/10-score boundary returned 402 on score 11; raising the cap reopened scoring.
- Total suite: 275 passed, 4 skipped, 0 failed. Targeted B1-B5 rerun after final month-boundary helper edit: 5 passed. mypy: clean (`jm_hosted/`, 49 source files; both new test files checked).
- Files created: `hosted/tests/test_billing_layer4_a.py`, `hosted/tests/test_billing_layer4_b.py`.
- Files modified: `hosted/jm_hosted/billing/paddle.py`, `hosted/jm_hosted/safety/audit.py`, `docs/session_state.md`.

## B-FIX: Phase B Consolidation

- Date: 2026-12-05
- Status: PASS for the local Phase B code/test gate; live provider and environment-backed validation remain open for Phase C.
- P1 fixes verified: score does not lock the space during scoring (B0-FIX); active subscription update restores scoring after past-due (B3).
- P2 fixes verified: PostgreSQL pool defaults to 20 + 5 (B0-FIX); this sweep added payload-safe warnings for deferred Paddle events and quarantined charges.
- New findings: P2 silent billing failure diagnostics, fixed. P3 future migration drift and narrower restore/load/security coverage are documented as validation limits in `docs/quality/b-fix-phase-b-consolidation.md`.
- Architectural invariants: score/verify lock placement, cancellation order, decimal metering, PII validation, and absence of embedded credentials checked; no new violations found.
- Migration chain: intact through `010_self_serve_auth`, one Alembic head; each revision has upgrade/downgrade.
- mypy: clean, 49 hosted source files.
- Full suite: 276 passed, 4 skipped, 0 failed (baseline 275 passed, 4 skipped).
- Files modified: `hosted/jm_hosted/billing/paddle.py`, `hosted/jm_hosted/billing/metering.py`, `hosted/tests/test_billing.py`, `docs/session_state.md`.
- File created: `docs/quality/b-fix-phase-b-consolidation.md`.
- PHASE B COMPLETE: YES for local code/test baseline.
- Ready for Phase C: YES, to run provider-backed billing, sustained load, and physical restore validation. Production launch remains blocked until those pass.

## C1-DEPLOY: Shared Railway Image — Local Rehearsal

- Date: 2026-12-05
- Status: PASS for local code and PostgreSQL rehearsal. Railway deployment: NOT PERFORMED at user request; no image was built on this machine.
- Architecture: single Uvicorn process, JM mounted at `/jm`, existing DLJ routes at `/`. `JM_HOSTED_ENABLED` defaults off so the existing DLJ startup remains active until the JM prerequisites are configured.
- JM schema created: YES in disposable local PostgreSQL database `jm_c1_rehearsal_20261205`; 18 JM tables including `jm_alembic_version` reside in `jm`. DLJ's 30 `public` tables and schema fingerprint were unchanged by JM migration. DLJ does not use `public.alembic_version`.
- JM Alembic version table: `jm.jm_alembic_version`; JM migrations: through `010_self_serve_auth`, one head, with new `000_jm_schema` prelude.
- DLJ regression: 474 passed, 0 failed (same count as baseline). Root deployment tests: 17 passed. A synthetic-load fixture UUID could trigger a false SSN match in 7.3% of sampled runs; changed its random suffix to letters and the focused case passed.
- JM smoke: 281 passed, 4 skipped, 0 failed (baseline 276 passed, 4 skipped). Hosted mypy: clean; combined entrypoint mypy: clean with imports followed silently.
- Combined startup: local Uvicorn returned HTTP 200 on DLJ `/v1/health` and JM `/jm/health`. JM tenant, space and score writes landed in `jm`; DLJ's `public.api_keys` row count stayed unchanged. Independent local erasure journal initialization and replay succeeded.
- Local rehearsal databases: `jm_c1_rehearsal_20261205` and `jm_c1_erasure_20261205` remain on localhost:5433 for review; no production database was touched.
- Deployment prerequisites: configure a separate durable `JM_PURGE_JOURNAL_URL`, `JM_DB_SCHEMA=jm`, `JM_ENV=production`, other hosted secrets/evidence keys, and Railway access. Keep live Paddle billing disabled until its provider-backed cancellation gate passes. See `hosted/docs/railway-shared-deploy.md`.
- Files created: `combined_app.py`, `hosted/migrations/versions/000_jm_schema.py`, `hosted/jm_hosted/storage/schema.py`, `hosted/tests/test_schema_isolation.py`, `hosted/tests/test_mount_auth.py`, `hosted/docs/railway-shared-deploy.md`.
- Files modified: `Dockerfile`, `requirements.txt`, `docker-entrypoint.sh`, `test_deployment.py`, `tests/test_full_cycle_load.py`, `hosted/migrations/env.py`, `hosted/migrations/versions/001_spaces.py`, `hosted/jm_hosted/storage/postgres.py`, `hosted/jm_hosted/storage/flows.py`, `hosted/jm_hosted/routers/health.py`, `hosted/jm_hosted/middleware/auth.py`, `docs/session_state.md`.

## C6-TIERS: Three-Tier Flat Billing

- Date: 2026-12-05
- Status: PASS for local code and test validation; live Paddle price migration remains a deployment prerequisite.
- Plans: Free $0/month, 10,000 decisions and 1 space; Pro $19/month, 50,000 decisions and 5 spaces; Scale $49/month, 250,000 decisions and 25 spaces. Scores at the cap return a top-level `429` body with `decision_limit_reached`, plan, limit and upgrade URL. New scores create no usage-charge outbox rows.
- New env vars: `PADDLE_FREE_PRICE_ID`, `PADDLE_PRO_PRICE_ID`, `PADDLE_SCALE_PRICE_ID`. Removed runtime env vars: `PADDLE_BASE_PRICE_ID`, `PADDLE_USAGE_PRODUCT_ID`.
- Migration: `011_c6_plans` maps `explorer` to `free`, `builder` to `pro`, and `volume`, `volume_full`, `enterprise` to `scale`. Historical metering tables remain for existing records and erasure. Readiness expects revision 011. The downgrade maps Scale to Volume because the three legacy Scale variants cannot be reconstructed.
- New tests: plan price/cap/space policy, all three decision boundaries, replay and rollback at cap, concurrent last slot, checkout price selection, rollover before activation, zero usage charges, and flat entitlement usage response. Obsolete tests for cent carry, sealed batches, usage charge retries, spend caps and volume qualification were removed or replaced.
- Full suite: 287 passed, 4 skipped, 0 failed (`hosted/tests` and `hosted/common/tests`). Prior local C1 baseline: 281 passed, 4 skipped. The initial precheck overlapped parallel edits and was not a valid before-change baseline.
- mypy: clean (`jm_hosted/`: 51 files; `dakshineshwari_common/`: 8 files). `git diff --check`: clean.
- Files modified: `hosted/common/src/dakshineshwari_common/billing/paddle.py`; `hosted/jm_hosted/billing/{tiers,paddle,metering}.py`; `hosted/jm_hosted/db/models.py`; `hosted/jm_hosted/main.py`; `hosted/jm_hosted/middleware/auth.py`; `hosted/jm_hosted/models.py`; `hosted/jm_hosted/routers/{admin,auth,health,jev,ledger,usage,webhooks}.py`; `hosted/jm_hosted/storage/{flows,postgres}.py`; `hosted/jm_hosted/worker.py`; `hosted/migrations/{schema.py,versions/004_usage.py}`; billing, concurrency, migration, recovery, admin, ledger, operations, isolation, signup and tenant purge tests; `hosted/docs/{api,runbook,railway-shared-deploy,tenant-erasure}.md`; both Markdown copies and the HTML copy of `jm-service Plan`.
- File created: `hosted/migrations/versions/011_c6_plans.py`. No files removed.
- Deployment prerequisite: migrate existing paid Paddle subscriptions to their Pro or Scale catalog prices and validate signed activation, cancellation and plan changes in Paddle Sandbox. The database migration does not alter provider subscriptions; no live Paddle calls were made in this task.

## C7-REGISTER: Self-Serve Registration

- Date: 2026-12-05
- Status: PASS for local validation; no deployment performed.
- Endpoint: `POST /register` in hosted JM, exposed as `POST /jm/register` by the combined app.
- Auth: no API key or operator token required. The existing operator `/v1/tenants` route retains its token check.
- Rate limit: 5 requests per socket peer IP per rolling hour, held in process memory; invalid requests count and a blocked request returns `429` with `Retry-After`.
- Response: one-time raw `jm_sk_` owner key, UUID `tenant_id`, `tier=free`, `decisions_per_month=10000`, `spaces=1`; successful responses use `Cache-Control: no-store`.
- Provisioning: shared atomic tenant/owner-key helper reused by operator and public routes. Email format and case-insensitive duplicates are checked; duplicates return `409` with `email already registered`.
- New tests: `test_register_returns_free_owner_key_once`, `test_register_duplicate_email_is_conflict`, `test_register_rejects_existing_operator_email_case_insensitively`, `test_register_invalid_email_is_422`, `test_register_empty_body_is_422`, `test_registered_owner_key_can_score`, `test_register_sixth_request_from_same_ip_is_429`, `test_register_invalid_requests_also_consume_ip_limit`, `test_mounted_registration_stays_public`, and `test_public_jm_registration_reaches_combined_route`.
- Full hosted suite: 289 passed, 4 skipped, 0 failed (baseline: 280 passed, 4 skipped). Combined app tests: 5 passed. mypy: clean, 52 hosted source files. `git diff --check`: clean.
- Files created: `hosted/jm_hosted/routers/register.py`, `hosted/tests/test_register.py`.
- Files modified: `combined_app.py`, `hosted/jm_hosted/routers/admin.py`, `hosted/jm_hosted/main.py`, `hosted/jm_hosted/middleware/auth.py`, `hosted/tests/test_mount_auth.py`, `tests/test_combined_app.py`, `hosted/docs/api.md`, `docs/session_state.md`.
- Security limit: this immediate-key route does not verify mailbox ownership, so its email is an unverified account identifier. The requested in-memory IP throttle is per process and relies on the socket peer IP; a shared limit and trusted proxy configuration are needed if deployment spans replicas or proxies.

## C8-DIAG: Railway checkpoint key unavailable

- Date: 2026-12-05
- Status: DIAGNOSED; read-only code investigation, no deployed environment inspected or code changed.
- Cause: `hosted/jm_hosted/storage/flows.py:35-37` reads `ZDR_MASTER_KEY` from the process environment, encodes it as UTF-8, and returns HTTP 503 `Checkpoint key unavailable` when the result is shorter than 32 bytes. `CURSOR_SIGNING_KEY` does not satisfy this check.
- Signing/checkpoint environment reads: `ZDR_MASTER_KEY` in `hosted/jm_hosted/storage/flows.py:35` for space checkpoint MACs and ZDR commitments; `CURSOR_SIGNING_KEY` in `hosted/jm_hosted/routers/ledger.py:36` for ledger cursor HMACs. The ledger key is stripped and also requires at least 32 UTF-8 bytes. Other key settings in hosted are for API keys, Paddle, evidence, and webhook encryption, not the space checkpoint.
- Loading: `hosted/jm_hosted/main.py` does not load or store the checkpoint key in `app.state`. `_secret()` reads `ZDR_MASTER_KEY` when a database-backed space is created, restored, scored, or verified. Health checks database revision only and can return `ok` while this key is absent.
- Required Railway value: set `ZDR_MASTER_KEY` to a stable secret string of at least 32 UTF-8 bytes in the JM service environment and restart/redeploy the process so it sees the variable. No base64 or hex decoding is performed; the literal environment string is used as HMAC key bytes. Use the same value across replicas. If existing spaces or ZDR decisions were signed with an earlier value, restore that exact value; changing it invalidates their checkpoint MACs and ZDR commitments. A 37-character `CURSOR_SIGNING_KEY` is sufficient for cursors if it remains at least 32 bytes after stripping, but has no effect on space creation.

## C9-DIAG: Verify + Usage Diagnostics

- Date: 2026-12-05
- Status: DIAGNOSED from source; no application or SDK code changed and no Railway request made.
- `signed_evidence`: required for every production verify, regardless of `free`/`pro`/`scale` plan or `oracle_policy`. `hosted/jm_hosted/storage/flows.py:241` calls `resolve_evidence`; `hosted/jm_hosted/scoring/evidence.py:76-81` returns 422 `Signed evidence required` whenever the envelope is absent and `JM_ENV` is neither `development` nor `sandbox`. The only unsigned paths use a preloaded development fixture or sandbox evidence file; there is no production free-tier/default-policy exception. `oracle_policy` is a required arbitrary space name, not a built-in `default` bypass.
- Envelope fields: `key_id`, `state` (`pending`, `review`, `immature`, `ambiguous`, `success`), `successful_action` (executed action for success, null otherwise), and `signature` (128 lowercase hex characters, Ed25519 signature). The outer verify request also supplies `receipt_id`, `evidence_id`, aware `observed_at`, and `executed_action`; ZDR may require original `factors` when learning.
- Signature: the customer-side adapter signs canonical ASCII JSON with sorted keys, `ensure_ascii=True`, compact separators, and fields `protocol=jm-evidence-v1`, `key_id`, `tenant_id`, `space_id`, `receipt_id`, `reference_id`, `oracle_policy`, `evidence_id`, UTC `observed_at` with microseconds, `executed_action`, `state`, and `successful_action`. The adapter holds an Ed25519 private key. The server reads its raw 32-byte public key as 64 hex digits from `JM_EVIDENCE_PUBLIC_KEYS[tenant_id][oracle_policy][key_id]` (see `hosted/jm_hosted/scoring/evidence.py:59-68` and `hosted/docs/api.md`).
- SDK auto-generation: signing can be packaged into the SDK only after it has the full claims and a customer-held private key. The current server has no self-service evidence-key registration API; a newly generated key would still need its public key provisioned in `JM_EVIDENCE_PUBLIC_KEYS` on each replica. The SDK cannot make unsigned production verification work alone.
- Quickstart recommendation: introduce an explicit `self_report_v1` free-tier oracle policy and an unsigned outcome contract, authenticated to an owner/verifier key. Pass the resolved plan into evidence resolution and create a separately identified self-reported evidence path; do not silently treat an absent signature as verified success. The current `VerifyIn` has no unsigned `state`/`successful_action` fields, so merely removing the 422 is insufficient. Decide explicitly whether self-reported final labels may open the conservation gate or update centroids; otherwise an unsigned quickstart can record `NO_LABEL` but cannot demonstrate a learning/open gate. A stronger alternative is self-service public-key registration plus SDK signing, retaining independent signed evidence.
- Server Usage plan values: exactly `Literal["free", "pro", "scale"]` in `hosted/jm_hosted/models.py:11,121`, with the same three tier keys in `hosted/jm_hosted/billing/tiers.py:10-25`. `hosted/jm_hosted/routers/usage.py` emits `free` for its in-memory fallback and a current or stored plan for database-backed usage. `graph-attention-engine-v50/graph_attention_engine/hosted/models.py:92` still lists legacy plans and needs its `Usage.plan` Literal updated to these three values in the GAE repo.

## C10-EVIDENCE: Optional Signed Evidence + Per-Space Policy

- Date: 2026-12-05
- Status: PASS for local hosted code, migration and tests; no Railway deployment or live PostgreSQL migration performed.
- Baseline: 289 passed, 4 skipped. Migration: `012_evidence_policy`, with `spaces.evidence_policy` default `reported` and `observations.evidence_source` default `attested` for legacy rows; both columns have database CHECK constraints. Existing observation response JSON is backfilled for ledger/replay compatibility. SQLite upgrade and downgrade roundtrip passed; PostgreSQL migration SQL compiled offline.
- Evidence policy: `reported` (default) accepts unsigned successful-action self-reports, which can open the gate and update centroids. `attested_only` rejects every unsigned verify with 422, including in development. Signed evidence is validated under either policy. The stored space policy is passed into the resolver; no client-supplied evidence source is accepted.
- Evidence source: server-set `reported` or `attested` in the observation row, verification response and ledger's stored verification data. Idempotent exact replay returns the saved response; conflicting evidence and a second final judgment return 409.
- Gate: final labels in the most recent 100 issued scores carry `reported_count`, `attested_count`, and `evidence_basis` (`reported`, `attested`, or `mixed`). Empty categories show the space policy as their basis. The 20-label conservation threshold is unchanged.
- Time guard: observations more than 24 hours in the future return 422; the existing score-time-to-current-time validation remains in force.
- New tests: 11 in `hosted/tests/test_evidence_policy.py` (reported and attested paths, mixed gate, defaults, invalid policy, learning, replay conflict, future time and legacy migration backfill). Existing signed evidence and migration contract tests were updated for per-space policy and new columns/checks.
- Full suite: 300 passed, 4 skipped (`hosted/tests/`, `--timeout=120`), up 11 from baseline. Focused evidence tests: 11 passed with `--timeout=60`. Hosted mypy: clean (52 package files; 53 including new test). `git diff --check`: clean.
- Files created: `hosted/migrations/versions/012_evidence_policy.py`, `hosted/tests/test_evidence_policy.py`. Files modified for C10: `hosted/jm_hosted/{models.py,db/models.py,scoring/evidence.py,scoring/gate.py,storage/flows.py,routers/spaces.py,routers/verify.py,routers/gate.py,routers/health.py}`, `hosted/migrations/versions/{001_spaces.py,002_decisions.py}`, `hosted/tests/{test_signed_evidence.py,test_migrations.py,test_operations.py}`, `hosted/docs/{api.md,runbook.md,railway-shared-deploy.md}`, `docs/session_state.md`.
- Rollback note: migration downgrade removes the new columns but retains provenance in observation response JSON so a later upgrade does not relabel reported evidence as attested. Deploying the older strict response model against those downgraded rows would require a separate compatibility plan.
- GAE SDK TODO (separate repo/prompt; not changed here): update `Usage.plan` to `free`/`pro`/`scale` and update strict `SpaceConfig`, `Space`, `Gate`, and `Verification` response models for the new evidence fields. Until then, SDK parsing of new server responses remains incompatible.

## C11-AUDIT: Space Quota + Env Var Startup Validation

- Date: 2026-12-05
- Status: PASS (local hosted API, SQLite and PostgreSQL).
- Baseline: `python -m pytest tests/ -q --timeout=120 --tb=no` in `hosted/` returned 300 passed, 4 skipped.
- Space quota issues found: every tenant space row counted for the lifetime of a tenant. There was no deletion route or deletion state. The SQLite creation path lacked an effective transaction fence, the fixture and direct repository insert bypassed quota, and durable creation returned HTTP 429 for a plan conflict.
- Space quota fixes: owners can use `DELETE /v1/spaces/{space_id}` (shared deployment prefix `/jm`). A successful deletion returns 204 and releases the slot and name in one transaction. A repeated or foreign delete returns 404. A scorer or verifier key cannot delete. Creation at capacity returns 409 with the plan, limit, and remedy. Identical active creates still replay successfully at capacity.
- Paid tier transitions: a callback before the first score of a new UTC month could update zero usage rows, leaving the old quota in effect. An active subscription update also used an unrecognized audit operation and rolled back. Activation, update and cancellation now create or update the current entitlement row under the tenant lock, preserve existing counters, and accept the subscription-update audit operation.
- Tenant lifecycle: limits apply to tenant ID across keys, restarts, and months. `POST /register` creates a Free tenant and rejects a duplicate email. Email registration/recovery operates on the existing account. A new API key does not reset capacity. A downgrade preserves existing spaces and blocks additional creates while usage is at or above the new cap. Active spaces belonging to other tenants never count.
- Storage: migration `013_space_deletion` adds nullable `spaces.deleted_at` and a unique active (tenant, name) index. Existing rows stay active. Owner usage and the create gate share the active-count query. Deletion disables subscriptions for that space, clears any billing writable-space selection, and records `SPACE_DELETE`. Checkpoints, historical decisions, monthly usage and audit records survive. The tenant erasure procedure still includes archived rows. Downgrade refuses to expose previously deleted spaces.
- Startup validation: added to the lifespan in `hosted/jm_hosted/main.py`, using a validated settings snapshot. The `start-api` replay launcher and shared Railway entrypoint preflight configuration before replay or migration. Only the explicitly selected in-memory development fixture bypasses deployment validation.
- Health endpoint: `/health` (shared path `/jm/health`) reports 503 with `{"status":"misconfigured","missing":[...]}` for missing or invalid settings if startup is bypassed. Successful startup still requires a query against the product database at migration head for readiness to return 200. A database outage or stale revision returns 503 `unavailable`. The shared Railway DLJ probe is a separate endpoint.
- Env vars classified: 7 required, 19 optional for the standalone hosted API, counting settings-model fields, dynamic Paddle names, and shared egress policy. Shared cutover additionally requires `JM_HOSTED_ENABLED=true` and the otherwise optional `JM_ENV=production`. These counts exclude DLJ settings, test-only database controls and unused runbook suggestions.

### Quota source inventory

Paths and line numbers below refer to the pre-change scan under `hosted/`.

| File and line(s) | What the code checked or reported | Value |
|---|---|---|
| `jm_hosted/billing/tiers.py:17,21–25` | Per-plan maximum active spaces | Free 1, Pro 5, Scale 25 |
| `jm_hosted/storage/flows.py:75–89` | Replayed by tenant/name, resolved the effective current plan, then compared all tenant rows to `max_spaces` | Reject at count >= 1/5/25, formerly 429 |
| `jm_hosted/routers/admin.py:108–113` | Reported tenant row count and plan maximum | Same unfiltered count, 1/5/25 |
| `jm_hosted/routers/register.py:76` | Returned initial Free entitlements | 1 space, 10,000 decisions/month |
| `jm_hosted/routers/spaces.py:26–36`, `jm_hosted/storage/postgres.py:236–238` | Fixture name replay and lower-level repository insert | Both allowed unlimited distinct inserts |
| `jm_hosted/storage/flows.py:100`, `jm_hosted/routers/spaces.py:39,43,45` | List pagination | Default 50, accepted 1–100 per page |
| `jm_hosted/storage/flows.py:179`, `jm_hosted/models.py:132`, `jm_hosted/routers/usage.py:21,29` | Tenant fence for monthly scoring and decision quota in responses | Free 10,000, Pro 50,000, Scale 250,000 decisions/month |
| `tests/test_billing.py:42,126–145,163,226,340` | Usage, space creation boundary, reported maximum, policy tuples, and Free score quota | Free usage 10,000; spaces 1/5/25; prices 0/1900/4900 cents |
| `tests/test_spaces.py:7–8`, `tests/test_concurrency.py:379` | Space shape limits and ledger pagination | 32 categories, 32 actions, 64 factors; 50 ledger events per page |

### Required deployment settings

| Variable | Minimum requirement and consumers |
|---|---|
| `DATABASE_URL` | Supported product database URL. Use the existing PostgreSQL product database on Railway. The hosted tests also exercise SQLite. Used by store construction, migrations, worker and purge. |
| `KEY_PEPPER` | Nonblank, at least 16 UTF-8 bytes. Keep the same literal secret across replicas and restarts for existing API key hashes and recovery. Used in auth middleware, owner provisioning, key creation, and recovery. |
| `ZDR_MASTER_KEY` | Nonblank, at least 32 UTF-8 bytes. Preserve the exact secret for existing checkpoint MACs and ZDR commitments. |
| `CURSOR_SIGNING_KEY` | At least 32 UTF-8 bytes after trimming surrounding whitespace. Keep it stable across replicas for signed ledger cursors. |
| `OPERATOR_TOKEN` | Nonblank ASCII bearer credential. Required by operator tenant provisioning. |
| `JM_DB_SCHEMA` | Exactly `jm`. PostgreSQL uses this search path and `jm.jm_alembic_version`. SQLite uses its local version table. |
| `JM_PURGE_JOURNAL_URL` | Supported URL for a separate durable database. An in-memory SQLite journal or the product database is rejected. Initialize the journal and replay outstanding erasures before serving traffic. |

Before the change, authentication and provisioning read `KEY_PEPPER` in `middleware/auth.py:28,44`, `routers/admin.py:57,83`, and `routers/auth.py:54`. Operator provisioning read `OPERATOR_TOKEN` in `routers/admin.py:67`. Checkpoint and commitment handling read `ZDR_MASTER_KEY` in `storage/flows.py:35`, and pagination read `CURSOR_SIGNING_KEY` in `routers/ledger.py:36`. `DATABASE_URL` came from the settings model, `purge.py:37`, and `worker.py:121`. `storage/schema.py:8` and `storage/postgres.py:60` read schema and journal configuration. The old health handler queried the product database revision only and could return 200 without usable secrets.

### Optional configuration inventory

| Variables | Consumers and behavior when absent |
|---|---|
| `PADDLE_API_KEY`, `PADDLE_WEBHOOK_SECRET`, `PADDLE_ENVIRONMENT`, `PADDLE_FREE_PRICE_ID`, `PADDLE_PRO_PRICE_ID`, `PADDLE_SCALE_PRICE_ID` | `billing/paddle.py`, `billing/tiers.py`, `routers/billing.py`, `worker.py`. Provider checkout/portal needs a key, callbacks need a valid signature, and paid checkout needs its catalog price. Provider environment defaults to production. Local Free usage and quotas continue without Paddle. |
| `RESEND_API_KEY`, `JM_RESEND_FROM` | `email.py`, `routers/auth.py`. The email-based flow requires delivery credentials. The sender has a built-in default. The direct `/register` route does not require email delivery. |
| `HOOK_ENCRYPTION_KEY` | `main.py`, `routers/webhooks.py`, `worker.py`. Configure the same valid Fernet key on the API and worker for outbound webhooks. Without it creation is unavailable and delivery pauses. Removed the transient per-process encryption-key fallback. |
| `JM_EVIDENCE_PUBLIC_KEYS`, `JM_SANDBOX_EVIDENCE_FILE` | `scoring/evidence.py`. The registry is required for signed evidence. A configured sandbox file can supply fixture outcomes. Reported spaces support unsigned observations. |
| `DATABASE_POOL_SIZE`, `RAILWAY_ENVIRONMENT` | `storage/postgres.py`, `storage/database_url.py`. PostgreSQL pool size defaults to 20 and must be positive. Railway detection influences the default SSL setting. |
| `JM_ENV`, `JM_VERSION`, `PORT`, `CORS_ORIGINS`, `LOG_LEVEL` | `config.py`, API construction and purge launcher. Defaults are development, 0.1.0, 8000, an empty origin list, and INFO respectively. The shared Railway cutover explicitly enforces production. |
| `ENTERPRISE_NO_EGRESS` | Shared `dakshineshwari_common/egress.py`, used by the API, billing, email, webhooks and worker. Defaults to false. |

`PUBLIC_BASE_URL` and `MIN_CHARGE_CENTS` have no consumers in the hosted API or its bundled common package. No hosted localhost or minimum-charge behavior depends on either name.

### Verification

- Reviewed the changed quota checks, active-space read/write predicates, delete transaction, migration, settings loader, auth paths, health probe and both launch paths. Required credentials and schema selection come from application/store state during requests. Independent CLI processes load their own configuration.
- New tests in `test_space_lifecycle.py`: `test_deletion_frees_quota_and_name`, `test_only_owning_tenant_owner_can_delete`, `test_fixture_space_quota_and_delete`, and `test_railway_schema_upgrade_and_space_lifecycle`. The PostgreSQL rehearsal migrates a disposable database, starts the production-configured app twice, and checks the active row, tombstone and revision directly.
- Extended `test_tier_space_creation_boundary` to create all 1/5/25 spaces through HTTP before checking the next request. Added `test_concurrent_creates_share_one_free_slot` for SQLite and PostgreSQL.
- Added `test_subscription_updates_space_entitlement_before_first_monthly_score` covering signed activation with no current-month row, a subsequent Pro-to-Scale change, preserved scored usage, and six active spaces. Adapted the existing wrong-space receipt isolation test to use a paid tenant with two active spaces.
- New tests in `test_startup_config.py`: `test_missing_setting_blocks_startup` (all seven names individually), `test_all_errors_reported_at_startup_and_readiness`, `test_invalid_values_reported_together`, `test_required_settings_are_snapshotted`, `test_optional_paddle_key_can_be_absent`, and `test_lifespan_loads_environment_at_startup`.

- Full suite: 322 passed, 1 skipped, 0 failed (`hosted/tests/`, 120-second timeout, both PostgreSQL test URL switches set to the guarded local test database). The single skip delegates DLJ withdrawal recovery to its own suite, which passed all 5 tests. The root service, combined-app, and deployment checks passed all 53 tests. Pytest emitted dependency deprecation warnings.
- mypy: clean, 52 hosted package source files. A static scan reconciled all 26 configuration names and found no direct required-variable environment lookups in request handlers, authentication middleware or storage flows.
- A separate local smoke check verified optional email and webhook disablement, healthy readiness, durable webhook retirement, hidden ledger access and the deletion audit event. Verification was local; deployment and migration of the live Railway service remain pending.

## C13: Operator set-tier + production E2E harness

- Date: 2026-12-06
- Status: PASS for local implementation; live JM round-trips await deployment and test credentials.
- Pre-check: hosted baseline 319 passed, 4 skipped, 0 failed. No prior blocker for local implementation.
- Operator route: `POST /jm/v1/admin/set-tier` (standalone `/v1/admin/set-tier`) uses the existing constant-time operator bearer check, validates free/pro/scale and tenant existence, locks the tenant, clears pending billing state, reuses `_record_plan`, and appends `OPERATOR_TIER_OVERRIDE`. Existing Paddle subscription and customer IDs remain unchanged.
- Usage: `/jm/v1/usage` now returns `tenant_id` in both database and in-memory modes.
- E2E harness: `e2e_production/harness.py`, JM API and billing round-trips, DLJ read-only smoke, sequential runner, README, and offline harness tests. JM scripts use the installed SDK contract, create and remove a temporary space when needed, and the billing script restores the original tier in a finalizer. Windows TLS uses the OS trust store when `truststore` is installed.
- Test count delta: +8 hosted tests; 327 passed, 4 skipped, 0 failed. Offline harness: 2 passed. Root combined-app tests: 5 passed. Live read-only DLJ smoke: 7 checks passed, 0 failed.
- mypy: clean for 52 hosted source files and 7 E2E source files. `git diff --check` clean.
- Files created: `e2e_production/__init__.py`, `harness.py`, `test_jm_billing.py`, `test_jm_api.py`, `test_dlj_smoke.py`, `run_all.py`, `README.md`, `test_harness_unit.py`.
- Files modified: `hosted/jm_hosted/routers/admin.py`, `middleware/auth.py`, `routers/usage.py`, `models.py`, `safety/audit.py`, `hosted/tests/test_admin.py`, and this session state.
- Live JM API/billing tests were not run: this shell has no `JM_API_KEY` or `OPERATOR_TOKEN`, and the new operator route has not been deployed by this change.

## C14-CHECKOUT-DIAG: Paddle checkout validation

- Date: 2026-12-06
- Status: PASS for the local fix; a live Paddle checkout retry remains to confirm the provider response.
- Diagnosis: the request explicitly sent `status=ready` for an automatic transaction with a customer but no address. Paddle's create-transaction contract says to omit status and let it create a draft until checkout collects the address; setting `ready` is not the supported way to start this flow. This is the inferred cause of the reported 400 because the original provider field errors were not available. A live account also requires an approved default payment link; the new diagnostics will identify that distinct provider error if it exists.
- SDK: installed package is `paddle-python-sdk==1.20.0` (`pip show paddle-billing` has no package by that name). Its `ApiError` has `error_type`, `error_code`, `detail`, `docs_url`, `field_errors`, and `response`.
- Fix: `PaddleGateway.create_checkout` no longer sets `status=ready`; it retains automatic collection, customer ID, price ID, and tenant/plan custom data. The checkout route returns HTTP 502 with Paddle's parsed code, detail, field errors, documentation URL, status, and request ID. Both the gateway and route log those parsed diagnostics without dumping the raw request or response body.
- Tests: 3 new offline checkout tests; hosted suite 330 passed, 4 skipped, 0 failed (previous 327 passed, 4 skipped). Tests assert the serialized SDK payload omits status and address, and that a synthetic provider validation error yields field-level diagnostics without creating a checkout intent.
- mypy: clean for `jm_hosted/billing/paddle.py` and `jm_hosted/routers/admin.py`. `git diff --check` clean.
- Files created: `hosted/tests/test_checkout_validation.py`.
- Files modified: `hosted/jm_hosted/billing/paddle.py`, `hosted/jm_hosted/routers/admin.py`, and this session state.
- Deployment/live provider call: not performed in this task; retry the Pro checkout after deployment to confirm Paddle's returned URL or inspect the new 502 details.

## C15: PII gate hardening

- Date: 2026-12-06
- Status: PASS. The pending live Paddle checkout retry from C14 was not a blocker for local security work.
- Shared validator: added IBAN detection with MOD-97 check digits, UK National Insurance format, context-gated US passport detection plus the current letter-and-eight-digit format, Visa/Mastercard/Amex issuer and Luhn checks, international phone numbers, and valid birth dates paired with name-like text. Existing SSN, email, and Unicode normalization remain active.
- False-positive controls: checksum/issuer checks and contextual date/passport matching; business references, Paddle transaction IDs, timestamps, invalid IBANs, and invalid card numbers remain accepted.
- New tests: 25 in `hosted/tests/test_pii_validation.py`, including a score-route rejection and a clean invoice score. Hosted full suite: 355 passed, 4 skipped, 0 failed (previous 330 passed, 4 skipped). Common package: 7 passed.
- mypy: `common/src/dakshineshwari_common/pii_validator.py` clean.
- Files created: `hosted/tests/test_pii_validation.py`.
- Files modified: `hosted/common/src/dakshineshwari_common/pii_validator.py`.

## C16: DLJ structured access logging

- Date: 2026-12-06
- Status: PASS.
- Middleware: `combined_app.py` logs non-JM requests through `dlj.telemetry` as JSON with route-template endpoint, method, status code, and `perf_counter` latency. It excludes `/v1/health`; `/jm/` requests continue to use only the JM telemetry logger. It never logs bodies, headers, query parameters, or path parameter values.
- Test delta: 1 new combined-app test covering DLJ success and error responses, route templates, omitted secrets, JM isolation, and health exclusion. Root DLJ full suite: 485 passed, 0 failed.
- mypy: `combined_app.py` clean with the exact project command after adding `mypy_path = "hosted"` and a narrow missing-stub override for `gae.*` in `pyproject.toml`.
- Files modified: `combined_app.py`, `tests/test_combined_app.py`, `pyproject.toml`, and this session state.
- Verification: `git diff --check` clean; final changed functions and tests reviewed line by line.

## C17: JM tenant IP allowlist

- Date: 2026-12-06
- Status: PASS locally.
- Migration: `014_ip_allowlist` adds nullable PostgreSQL `TEXT[]` (`JSON` on SQLite) to `billing_accounts`. `NULL` and `[]` allow all. Migration `004_usage` excludes the later column when constructing tables from current metadata. Readiness now expects revision `014`.
- Enforcement: after Bearer authentication, JM checks `request.client.host` against the tenant's CIDRs with `ipaddress`. Nonmatches return 403. Owner-only GET/POST `/v1/tenants/{tenant_id}/ip-allowlist` normalize CIDRs, cap requests at 20 entries, and clear with `[]`.
- Tests: 9 new allowlist tests plus 1 new migration column case. Hosted and common full suite: 372 passed, 4 skipped, 0 failed (prior 355 hosted plus 7 common passed). The rollback test now asserts readiness is 503 at revision `013` and 200 after restoring `014`.
- mypy: clean for all 52 hosted package source files. `git diff --check` clean.
- Files created: `hosted/migrations/versions/014_ip_allowlist.py`, `hosted/tests/test_ip_allowlist.py`.
- Files modified: `hosted/jm_hosted/db/models.py`, `middleware/auth.py`, `routers/admin.py`, `routers/health.py`, `hosted/migrations/versions/004_usage.py`, `hosted/tests/test_migrations.py`, `test_operations.py`, `test_space_lifecycle.py`.
- Deployment note: Railway must configure trusted ingress proxy addresses so Uvicorn populates `request.client.host` with the real client IP. Do not trust arbitrary forwarded headers. No live Railway allowlist test was run.

## C18: DLJ tier rate-limit parity

- Date: 2026-12-06
- Status: PASS locally.
- Coverage: 103 DLJ `/v1` routes inventoried. Shared `RateLimitHeaders` enforces one budget per valid API key on ordinary routes; 12 media routes take that same budget after media admission in `require_tenant`, preserving pre-database media rejection. Unknown keys use a per-IP, per-path budget, including media routes after admission. Existing narrower public and sensitive-route limits remain in force.
- Tier budgets: trial/Starter 60, Professional 300, Business 600, Scale 1200 requests per minute. Responses include `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`, and `Retry-After` on 429.
- Tests: 9 new rate-limit tests. Final root full suite: 494 passed, 0 failed (prior 485 plus 9). The focused rate-limit file passed 9/9.
- mypy: clean for all 8 changed root source files. `git diff --check` clean.
- Files created: `tests/test_dlj_rate_limit.py`.
- Files modified: `rate_limit.py`, `media_intake.py`, `auth.py`, `jm_service.py`, `analytics_router.py`, `dashboard_router.py`, `label_studio.py`, `labeling_router.py`.

## PROXY-TRUST: Uvicorn forwarded client IPs

- Date: 2026-12-06
- Status: PASS.
- Added `--forwarded-allow-ips="${UVICORN_FORWARDED_ALLOW_IPS:-127.0.0.1}"` to both Uvicorn exec lines in `docker-entrypoint.sh` (combined JM/DLJ and standalone DLJ).
- Verification: two flag occurrences; Git Bash `bash -n docker-entrypoint.sh` passed; `git diff --check` clean.

## JM-FIX-1: Scoring & Gate Correctness

- Date: 2026-12-07
- Status: PASS locally.
- Baseline: 375 passed, 4 skipped → 384 passed, 4 skipped (+9 tests).
- Files modified: `hosted/jm_hosted/storage/flows.py`, `hosted/jm_hosted/routers/jev.py`, `hosted/jm_hosted/db/models.py`, `hosted/jm_hosted/routers/health.py`, `hosted/tests/test_operations.py`, `hosted/tests/test_space_lifecycle.py`, `pyproject.toml`, `docs/session_state.md`.
- Files created: `hosted/migrations/versions/016_gate_window_index.py`, `hosted/tests/test_scoring_scale.py`.
- P1 fixes: 1A PASS — score and verify fetch the latest 100 decisions in the category and final observations for only those receipts, preserving `alpha*q*V >= theta_min`; 1B PASS — the database gate endpoint uses the same bounded query for every category; 1C PASS — JEV computes its unchanged lifetime response with one SQL aggregate rather than materializing decisions and observations in application memory; 1D PASS — ledger already used `LIMIT limit+1` and `next_cursor` without a total `COUNT(*)`, confirmed by a regression test.
- Migration 016 adds `(space_id, category, scored_at DESC, receipt_id DESC)` to bound gate index work. Readiness expects revision `016_gate_window_index`. A query plan test confirms index use on SQLite.
- Verification: `python -m pytest tests/ -q --timeout=120 --tb=short` from `hosted/`: 384 passed, 4 skipped; `python -m pytest tests/test_scoring_scale.py -q --timeout=120`: 9 passed; `python -m mypy hosted/jm_hosted/ --config-file pyproject.toml`: 53 source files clean; `git diff --check`: clean. Final changed functions and migration reviewed line by line.
- Scale note: JEV now transfers a constant-size aggregate result but still scans scoped database rows on each request. Incremental lifetime counters would remove that remaining database work if JEV request volume becomes high.

## CDK-C21: Synthetic Data Generator

- Date: 2026-12-07
- Status: PASS.
- Baseline before changes: root 494 passed; hosted 372 passed, 7 failed, 4 skipped. The hosted baseline failures were health/readiness assertions returning 503.
- Fixtures: 42 JSON files (40 experiment fixtures, schema, manifest), 11,386,384 bytes. EX-1 has 1,000 cases per dealer; EX-2 has 500 per dealer; EX-7 has 1,200 across the group. All 41 manifest-listed file hashes verified.
- Tests: 8 focused fixture tests passed; root regression 502 passed; hosted regression 384 passed, 4 skipped; mypy clean for `experiments/cdk/generate.py`.
- Files created: `experiments/cdk/__init__.py`, `experiments/cdk/generate.py`, `tests/cdk/__init__.py`, `tests/cdk/test_fixtures.py`, `fixtures/cdk/schema.json`, `fixtures/cdk/manifest.json`, and `fixtures/cdk/{honda_dallas,bmw_scottsdale,rural_chevy,ford_midsize,new_toyota}/EX-{1,2,3,4,5,6,7,8}.json` (40 files).
- Manifest hash: sha256 `4b9dba58fbdf4834d84d2fc991785c6b9405da03060c32c6c0cfd67f3e9c1c7b`.
- Generator review: all functions read line by line. Replayed seed 21, checked the 40 fixture paths, factor and action contracts, chronology, EX-5 joins, stable replay, seed variation, and EX-3 matched vehicle factors. No scorer calls or hosted endpoints were added.

## DLJ-FIX-1: Restore, Migrations & Retention (find-all-fix-all)

- Date: 2026-12-07
- Status: FAIL at baseline. Implementation stopped per the baseline gate.
- DLJ root baseline: 501 passed, 1 failed. No post-change run.
- Failure: `tests/harness/test_key_recovery.py::test_recovery_limit_uses_normalized_email_for_everyone` raised `TimeoutError` at line 101 on `POST /v1/auth/recover`. The traceback reaches `auth.py:119` and asyncpg connection establishment. The request did not return a response for the test to check.
- Hosted baseline: 384 passed, 4 skipped, 0 failed.
- P1 fixes 01 and 02, P2 fixes 03–07 and 58, and P3 fix 68: pending. For 01 the user authorized updating conflicting tests to require explicit first-install provisioning and refusal on restore without a journal.
- Files modified: `docs/session_state.md`. Files created: none. Mypy: not run because no Python files changed.

## DLJ-FIX-1: Restore, Migrations & Retention (find-all-fix-all)

- Date: 2026-12-07
- Status: PASS locally.
- DLJ root baseline: 502 passed → 515 passed (+13). The baseline rerun included the recovery rate-limit test. No exclusion was needed.
- Hosted regression: 384 passed, 4 skipped, 0 failed.
- P1 01 PASS. The erasure and withdrawal openers require explicit provisioning. A separate SQLite checkpoint verifies journal identity and the append high-water mark and advances in the journal-write transaction. The entrypoint delegates admission to the DLJ lifespan. Existing journal tables and historical entries remain readable after offline enrollment using an independently verified digest. Deployment procedure: [journal provisioning](legal/dlj-tenant-erasure.md#provision-the-deletion-journal).
- P1 02 PASS. Withdrawal pages through 64 label IDs and their spans at a time and clears inline media in SQL. All scrub work and the consent change commit together. The 135-row fixture contains over 8 MiB of inline media and stayed below the 4 MiB Python-allocation ceiling.
- P2 03 PASS. Startup reads withdrawal journal pages, commits per project and skips scrub versions already applied. A two-project interruption test verified rollback and restart, and existing restore tests cover pre-withdrawal backups.
- P2 04 and 05 PASS. Startup serializes migration ownership and records completion transactionally. Nullability DDL uses the catalog. SQLite rebuilds preserve dependent rows and validate row counts and foreign keys. Tests exercised PostgreSQL with a label reader open and SQLite with retained text, content and prediction references.
- P2 06 and 07 PASS. Successful signup confirmation deletes the proof and personal fields. Indexed cleanup removes expired or previously consumed proofs and expired import receipts in bounded batches. Label and prediction imports share project-locked key expiry handling.
- P2 58 PASS. Retained chunks hold the consent fence through the send with a five-second timeout. A global budget permits eight concurrent exports alongside the existing per-project limit of two. The stalled-consumer test verifies withdrawal completes and the lease is released.
- P3 68 PASS. Fresh and enrolled erasure journals have an index on tenant and receipt time. Tenant replay enumerates at most 128 distinct IDs per page. The query-plan test checks the deadline index on an enrolled legacy journal.
- Files modified: `auth.py`, `db/migrate.py`, `db/models.py`, `db/tenant_erasure.py`, `db/withdrawal.py`, `docker-entrypoint.sh`, `labeling_router.py`, `scheduler.py`, `docs/legal/dlj-tenant-erasure.md`, `docs/quality/p8-withdrawal-recovery.md`, `docs/session_state.md`, `tests/harness/conftest.py`, `tests/release_server.py`, `tests/sprint0_browser_server.py`, `tests/test_latency_diagnostic.py`, `tests/test_release_gate.py`, `tests/test_tenant_erasure.py`, `tests/test_withdrawal_recovery.py`.
- Files created: `db/journal_checkpoint.py`, `db/retention_cleanup.py`, `tests/test_restore_retention.py`.
- Mypy: clean after individual Python edits and across `db/ auth.py labeling_router.py` (14 source files). Focused suite: 13 passed. Final review compared the function bodies in modified Python files with HEAD and traced the changed paths against the nine audit entries.

- SWEEP-JM: Saved the [standalone hosted audit](design/jm_audit_v1.md) for revision `aa372b7` with all 59 findings (8 P1, 36 P2, 15 P3), seven fix prompts and coverage of 74 files.

## DLJ journal first-boot provisioning

- Date: 2026-12-07. Status: PASS locally.
- With `DLJ_JOURNAL_CHECKPOINT_DIR` configured, DLJ lifespan provisions a missing tenant erasure or withdrawal journal before replay, then verifies each journal against its checkpoint. A product-database `dlj_journal_admission` row records completed admission. Once present, a missing journal or checkpoint fails startup rather than being recreated. The production checkpoint-directory guard remains in `db/journal_checkpoint.py`.
- Fresh provisioning is permitted only before the product admission row exists. A product backup predating this change cannot independently establish whether a journal was previously provisioned; that historical ambiguity remains and requires operator verification of a genuinely fresh installation.
- Targeted tests: 11 passed, including two new cases for first boot, repeat boot, and refusal after either journal and checkpoint are removed. DLJ root: 517 passed (prior 515, +2). Hosted regression: 384 passed, 4 skipped. Mypy: clean for `db/journal_checkpoint.py`, `db/tenant_erasure.py`, `db/withdrawal.py`, and `jm_service.py`. `git diff --check` passed.
- Modified: `jm_service.py`, `tests/test_tenant_erasure.py`, `docs/session_state.md`. Final review read the complete changed functions and confirmed provisioning precedes both replays, existing checkpoints use `open_verified`, and admitted databases do not recreate missing journals.

## DLJ legacy journal enrollment at startup

- Date: 2026-12-07. Status: PASS locally.
- On first admission with `DLJ_JOURNAL_CHECKPOINT_DIR` configured, a missing journal and checkpoint are provisioned fresh; an existing SQLite journal without a checkpoint is SHA-256 hashed and enrolled through `initialize_journal(trusted_sha256=...)` or `withdrawal.initialize(..., trusted_sha256=...)`. A journal and checkpoint pair uses `open_verified`; a checkpoint without its journal fails. Both journal types follow the same branch. `journal_checkpoint.provision()` and the production guard are unchanged.
- The product `dlj_journal_admission` row still prevents enrollment after first admission. The same-file SHA-256 confirms the journal did not change between hashing and enrollment; it is not an independent historical witness. A product backup predating first admission still requires operator assurance that this is the intended legacy journal and no earlier erased intent was lost.
- Tests: targeted tenant-erasure file 15 passed (four new parameter cases). DLJ root 521 passed (prior 517, +4). Hosted 384 passed, 4 skipped. Mypy clean on `jm_service.py`, `db/tenant_erasure.py`, `db/withdrawal.py`, `db/journal_checkpoint.py`. `git diff --check` clean.
- Modified: `jm_service.py`, `tests/test_tenant_erasure.py`, `docs/session_state.md`. Final review read the complete changed admission function and new test function line by line and checked all four file/checkpoint combinations for both journals.

## JM-FIX-2: Month Init + Logging + Workers + Billing Reconciliation

- Date: 2026-12-08
- Status: FAIL at the pre-change baseline gate.
- Hosted baseline: pytest exited 1 on timeout during the 1,000-request PII scoring workload in hosted/tests/test_security.py (SEC4). Captured output showed 201 and 422 score responses and a main-thread stack in asyncpg/SSL write. Pytest exited before the suite summary. No post-change run.
- Root baseline: pytest printed a failure at the position corresponding to tests/harness/scenarios/test_s28_s32.py::test_s30_domain_switch_with_detail_search_bulk_in_flight_duplicated_public_ids. After several minutes without further output, the run was interrupted. The assertion traceback and final counts were unavailable. Root regression was not run.
- The baseline invocations overlapped on this machine. These results do not establish either failure's cause or whether it recurs in isolation.
- P1 fixes 04, 05, 06, 07 and 08: pending at baseline.
- Files modified: docs/session_state.md. Files created: none.
- Mypy: clean on the unmodified hosted package (53 source files).

## DLJ-FIX-2: Scoring, Revisions & Connector Batches (find-all-fix-all)

- Date: 2026-12-08
- Status: FAIL at baseline. Implementation stopped per the requested baseline gate.
- DLJ root baseline: 520 passed, 1 failed. No post-change run.
- Failure: `tests/harness/scenarios/test_s28_s32.py::test_s28_late_signup_after_same_tab_or_cross_tab_rotation` timed out at line 35. Playwright waited 30 seconds for the page reload to reach the load event.
- Hosted baseline: 384 passed, 4 skipped, 0 failed.
- P1 fixes 08 and 09: pending.
- P2 fixes 10, 11, 12, 13, 14, 15, 57 and 61: pending.
- Files modified by this task: `docs/session_state.md`. Files created: none.
- Mypy: not run because no Python files changed.

## CDK-C22: EX-1, EX-4, EX-8 Paired Replay

- Date: 2026-12-08
- Status: PASS for implementation, artifact generation and regression checks.
- Root baseline: 521 passed -> 528 passed. CDK baseline: 8 passed -> 15 passed, including all 7 new single-space tests. Hosted baseline and regression: 384 passed, 4 skipped each.
- Experiments run: EX-1, EX-4 and EX-8 completed across all five rooftops on the fixed seed panel 21, 22 and 23. The CLI seed selects the first seed of the panel.
- EX-1: Across 15,000 matched appointments per arm, learning produced an 80.97% simulated show rate and 57.63% action accuracy. Frozen produced 79.25% and 80.55%, respectively.
- EX-4: Across 4,710 mature leads per arm, learning produced 17.52% conversion and 67.75% action accuracy. Frozen produced 18.68% and 81.46%, respectively. The denominator includes deferrals and unsuccessful leads.
- EX-8: All 30 paired holiday comparisons were censored. The longest interval had 53 decisions, below the 150 needed for three complete 50-case windows. No recovery-time ratio was estimable.
- Replay: Used the installed GAE 0.9.2 direct score/update interface. Both arms rank eligible actions before the receipt enters the maturity queue. The simulator supplies evaluation labels. Only supported successful executed actions update eligible learning arms. Frozen centroids remained unchanged. Each series documents the replay conservation gate and contains per-category gate state, counts, coordinate changes and paired uncertainty.
- Files created: experiments/cdk/replay.py, experiments/cdk/run.py, tests/cdk/test_single_space.py.
- Artifacts: artifacts/cdk/seed-21/EX-1/series.json, artifacts/cdk/seed-21/EX-1/chart.png, artifacts/cdk/seed-21/EX-4/series.json, artifacts/cdk/seed-21/EX-4/chart.png, artifacts/cdk/seed-21/EX-8/series.json, artifacts/cdk/seed-21/EX-8/chart.png, artifacts/cdk/seed-21/manifest.json.
- mypy: clean across all four experiments/cdk source files. Reviewed both runner modules, inspected the three rendered charts and verified all six artifact hashes.

## DLJ-FIX-2: Scoring, Revisions & Connector Batches (find-all-fix-all)

- Date: 2026-12-08
- Status: PASS
- DLJ root baseline: 522 passed, 6 deselected -> 545 passed, 0 failed in the unfiltered suite. The requested `-k "not test_s28"` excluded five tests in `test_s28_s32.py` and one S28 rerun because of the known Playwright reload timeout. All six ran in final verification. This change adds 17 test cases.
- Hosted regression: baseline 384 passed, 4 skipped, 0 failed. The same committed hosted tree repeated at 384 passed, 4 skipped. The final shared working tree, including 21 additional hosted cases from concurrent work, passed 405 with 4 skipped and 0 failed. This change touched no hosted files.
- P1 fixes: 08 PASS. An indexed projection maintains effective evidence and lifetime totals, and scoring reads bounded first and last windows per category. A 10,000-observation correction matched ordered replay, PostgreSQL used the window indexes, and both batch routes read the gate snapshot once. 09 PASS. Established PostgreSQL projects score independently and settle quota atomically under a commit-time entitlement check. The concurrent-project, cancellation and in-flight erasure tests passed. Initial provisioning and new alias allocation retain their respective serialization.
- P2 fixes: 10 and 13 PASS for effective-revision reads, single-query heads, and controlled errors for missing links and cycles. 11 PASS for the 100-task prediction limit, 30-second DB deadline, atomic rollback and task-ID retry. 12 PASS for indexed 409/503 batch responses and rollback. 14 PASS for both retention-flag replay orders and original TTL preservation. 15 PASS for stable aliases during key rotation and after retiring the old key. 57 and 61 PASS for vocabulary-checked edits and explicit custom rejection actions.
- Files modified: `auth.py`, `db/connection.py`, `db/entitlement.py`, `db/migrate.py`, `db/models.py`, `db/repository.py`, `label_studio.py`, `labeling_router.py`, `safety/preprocessor.py`, `trial_guard.py`, `tests/harness/browser/test_browser_contracts.py`, `tests/harness/scenarios/test_s28_s32.py`, `tests/test_content_ttl.py`, `tests/test_prelaunch.py`, `docs/session_state.md`.
- Files created: `db/evidence_schema.py`, `safety/rotate_alias_keys.py`, `tests/test_scoring_batches.py`, `tests/test_scoring_scale.py`.
- mypy: clean on the five requested modules and all 18 changed Python files.
- Review: compared all 281 function bodies against the starting revision and reviewed the 66 new or changed bodies against the audit. Existing assertion expressions were preserved. Browser fixture tags and SQL observers were updated for the new vocabulary and lock behavior.
- Review boundaries: P1 implementation `1acc345`, P1 migration and erasure coverage `9a050dc`, P2 implementation `929eaac`. Follow-up commits cover connector retry selection, category lookup scope and test fixtures.

## JM-FIX-2: Month Init + Logging + Workers + Billing Reconciliation

- Date: 2026-12-08
- Status: PASS locally.
- Hosted baseline: 384 passed, 4 skipped -> 405 passed, 4 skipped (+21). The baseline and final regressions each ran hosted first, then DLJ.
- Root regression: 545 passed. The pre-change baseline was 528 passed. Concurrent DLJ work added 17 root cases during this task.
- P1 04 PASS. Score, final verification and billing initialize the usage month under the tenant lock. Six PostgreSQL cases checked first verification and concurrent scoring across all three tiers, including counters and 10K/50K/250K quotas.
- P1 05 PASS. The log handler uses one writer, one coalesced wakeup, a separate PostgreSQL pool, up to 1,000 queued rows plus one 50-row batch, a drop count, and a two-second default shutdown deadline. Tests exercised threaded producers, a stalled write, deadline cancellation, timer flush and PostgreSQL pool isolation.
- P1 06 PASS. Invalid delivery ciphertext reaches dead letter through the attempt and lease fence. Poll failures roll back and retry with a delay capped at 60 seconds. Tests covered recovery and backoff reset, a corrupt delivery followed by a successful delivery, and a rejected database event alongside a valid one.
- P1 07 PASS. Migration 017 adds indexed due times, attempt fencing and a terminal review flag. A worker claims up to 100 events for five minutes. Unresolved callbacks enter review after ten claims. Tests checked forward progress with 105 deferred callbacks, duplicate intake and terminal review eligibility.
- P1 08 PASS. Migration 017 backfills typed provider watermarks in pages of 256 processed events. Processing advances a primary-key row for each applicable stream (up to two for a transaction linked to a subscription). Strictly newer timestamps advance the row. Tests covered empty and 512-event histories, stale and equal timestamps, pre-binding cancellation, backfill and deletion.
- Files modified: hosted/jm_hosted/billing/metering.py, hosted/jm_hosted/billing/paddle.py, hosted/jm_hosted/db/models.py, hosted/jm_hosted/logging_handler.py, hosted/jm_hosted/routers/health.py, hosted/jm_hosted/storage/flows.py, hosted/jm_hosted/storage/postgres.py, hosted/jm_hosted/worker.py, hosted/migrations/versions/004_usage.py, hosted/tests/test_operations.py, hosted/tests/test_space_lifecycle.py, docs/session_state.md.
- Files created: hosted/migrations/versions/017_billing_reconciliation.py, hosted/tests/test_month_boundary.py, hosted/tests/test_log_writer.py, hosted/tests/test_worker_resilience.py, hosted/tests/test_billing_watermark.py.
- Review: checked the final modified files against findings 04–08. The two hardcoded readiness/migration test revision values track head 017. Revision 004 excludes the new fields when it copies current metadata to create the historical schema.
- Mypy: clean across 53 hosted source files. Production migration and deployment are pending.

## JM-FIX-3: P2 Batch — Storage, Safety & Middleware (find-all-fix-all)

- Date: 2026-12-08
- Status: FAIL at the pre-change hosted baseline. Implementation stopped at the requested baseline gate.
- Hosted baseline: `python -m pytest tests/ -q --timeout=120` in `hosted/` exited 1. Pytest emitted a failure marker before the 120-second timeout in `tests/test_security.py::test_sec4_pii_requests_leave_no_logs_responses_or_rows`. The timeout dump showed the main thread in an asyncpg SSL write during the multi-key scoring workload. The process exited before the failure summary, so the earlier failure's identity, final totals and underlying cause are unconfirmed.
- Root regression and mypy: not run. Findings and test delta: audit incomplete, zero fixes or tests applied.
- Files modified by JM-FIX-3: `docs/session_state.md` only. Files created: none.
- Confirmed contract for resumption: one shared fixed-minute budget per tenant across all keys, Free 60, Pro 600, Scale 3,000. Update the multi-key load test accordingly. Operator set-tier already validates the requested tier, writes the billing state and appends its audit operation in the same transaction.

## DLJ-FIX-3: Webhook Dispatch & Maintenance (find-all-fix-all)

- Date: 2026-12-08
- Status: FAIL at the pre-change baseline. Stopped implementation as requested.
- DLJ root baseline: 538 passed, 6 deselected, 1 setup error. The requested `-k "not test_s28"` excluded six cases for the known Playwright flake. No post-change run.
- Baseline error: `tests/harness/test_prompt_e_webhooks.py::test_worker_crash_after_fourth_attempt_never_sends_a_fifth`. The `wire` fixture timed out while asyncpg waited for the PostgreSQL SSL negotiation response. The test body did not execute. Pytest reported 7:39:02 elapsed across an observed clock gap.
- Hosted baseline: 405 passed, 4 skipped, 0 failed.
- P1 fixes: 16 pending.
- P2 fixes: 17, 18, 19, 20, 21, 59 and 66 pending.
- Confirmed API contract for implementation: return 202 by default from the test-delivery endpoint and update the six existing 201 expectations. Keep the event ID and delivery ID.
- Files modified by this task: `docs/session_state.md`.
- Files created: none.
- mypy: not run. No Python files changed.

## CDK-C23: EX-5 Fixed Operations Fan-Out

- Date: 2026-12-08
- Status: FAIL at the pre-change baseline. Implementation stopped as requested.
- Root baseline: 538 passed, 1 failed, 6 deselected with `-k "not test_s28"`. In `tests/harness/test_prompt_a_projects.py::test_roles_by_payer_access_matrix[cancelled-reviewer]`, asyncpg raised `TimeoutError` while opening a PostgreSQL connection.
- CDK baseline: 15 passed. Hosted baseline: 405 passed, 4 skipped.
- EX-5 was not run. Per-space accuracy and the scheduling delta are unmeasured. No new source, test, or artifact files were created. Post-change regressions and mypy were not run.

## JM-FIX-3: P2 Batch — Storage, Safety & Middleware (find-all-fix-all)

- Date: 2026-12-08
- Status: FAIL at the DLJ pre-change baseline. Both baselines ran sequentially before any edits.
- Hosted baseline: 404 passed, 4 skipped, 1 deselected, 0 failed in 572.30s. The requested `-k "not test_sec4_pii"` excluded `test_sec4_pii_requests_leave_no_logs_responses_or_rows` for the known asyncpg SSL timeout.
- DLJ root baseline: 544 passed, 1 failed in 1202.06s. The unfiltered run failed in `tests/harness/scenarios/test_s28_s32.py::test_s30_domain_switch_with_detail_search_bulk_in_flight_duplicated_public_ids`. AnyIO surfaced `ConnectionResetError: [WinError 10054]` from the Windows asyncio proactor during `self._sock.shutdown(socket.SHUT_RDWR)`. The traceback does not identify the peer that reset the connection.
- Findings: the baseline stop condition prevented completion of the audit and fixes. P2/P3 totals and post-change test counts are pending.
- Files modified by this run: `docs/session_state.md`. Files created in the repository: none. Source and test changes: zero.
- Mypy and post-change regressions: not run.

## CDK-C23: EX-5 Fixed Operations Fan-Out

- Date: 2026-12-08
- Status: PASS for EX-5. All root cases passed across the regression and its targeted retry.
- Root baseline: 527 passed, 18 deselected using `-k "not test_s28 and not test_roles_by_payer_access_matrix"`. The two patterns excluded 6 S28 cases and 12 role-by-payer cases. The earlier failed baseline is recorded above.
- Root regression: 552 collected without exclusions (527 baseline passes + 18 restored cases + 7 new tests). The full invocation had 542 passed and 10 database setup errors while PostgreSQL reported shutdown. All 10 affected prelaunch/preprocessor tests passed on a targeted retry after hosted completed.
- CDK tests: 15 baseline -> 22 passed, including all 7 EX-5 tests. Hosted regression: 405 passed, 4 skipped, matching baseline. Mypy: clean across 5 CDK source files.
- Seed 21 per-space accuracy for both schedules: upsell 389/700 (55.57%), dispatch 537/700 (76.71%), parts 99/700 (14.14%). Weighted aggregate 1,025/2,100 (48.81%). Fan-out minus sequential: 0.00 percentage points. All 6,300 paired actions agreed across seeds 21, 22 and 23.
- Evidence routing: on the chronological held-out 20% of seed 21 repair orders, connected minus upsell-only match rates were 0.00 pp for upsell, -6.43 pp for dispatch and +1.43 pp for parts. The connected arm did not improve all three KPIs. Measurements concern decision quality on fictional data.
- Files created: `experiments/cdk/fan_out.py`, `tests/cdk/test_fan_out.py`. Modified: `experiments/cdk/run.py` for authorized EX-5 dispatch and this session state.
- Artifacts in `artifacts/cdk/seed-21/EX-5/`: `upsell_series.json`, `dispatch_series.json`, `parts_series.json`, `aggregate_chart.png`, `manifest.json`. Verified all four output hashes and inspected the rendered chart.
- Review: traced each function, the per-space clocks and scorer allocation, the barrier after scoring a linked order, receipt-specific verification and retry, gate snapshots, and held-out centroid immutability. Executed `python -m experiments.cdk.run --experiments 5 --seed 21`.

## DLJ-FIX-3: Webhook Dispatch & Maintenance (find-all-fix-all)

- Date: 2026-12-08
- Status: PASS
- DLJ root baseline: 538 passed -> 559 passed, 7 deselected, 0 failed. The Playwright filter `not test_s28` deselected six cases. The known asyncpg SSL setup timeout described as `test_webhook_recovery` is collected as `tests/harness/test_prompt_e_webhooks.py::test_worker_crash_after_fourth_attempt_never_sends_a_fifth`. The baseline and final root runs kept the requested `-k` expression and explicitly deselected that node. This work added 14 webhook tests. Seven additional tests in `tests/cdk/test_fan_out.py` appeared independently between baseline and final collection.
- Hosted regression: 405 passed, 4 skipped at baseline -> 405 passed, 4 skipped, 0 failed. This change is confined to DLJ root.
- P1 fix: 16 PASS. Four continuously replenished send slots share a database lease budget across workers, with one send in flight per endpoint. The 200-delivery/10-endpoint test verified FIFO and continued fast-endpoint progress with both a stalled receiver and blocked maintenance.
- P2 fixes: 17, 18, 19 PASS. Claims serve the least-recently-served eligible endpoint. Retries use bounded jitter, capped Retry-After and durable cooldown. Each endpoint earns two send permits per second with burst capacity four. Terminal history and orphan events are pruned outside the claim transaction in separately committed pages (30 days and 256 rows per table per page by default). The 10,000-delivery test verified bounded deletes and continued claims.
- P2 fixes: 20, 21 PASS. Identical configuration updates preserve work. Destination changes fence old leases. Health uses an indexed latest-attempt lookup on the requested endpoint page. The mounted test endpoint commits the event and delivery and returns HTTP 202 with both IDs. All six previous 201 expectations now assert 202. Production registration and sending require a public HTTPS destination on port 443, including a fresh address check at send time.
- P2 fixes: 59, 66 PASS. Individual maintenance jobs acquire renewable database leases and resume when due after restarts. Versioned per-project wrapping keys support legacy Fernet ciphertext and in-place rewrapping. A missing wrapping key leaves a queued delivery pending without spending a receiver attempt. HMAC-SHA256 still signs the exact stored body. The rotation procedure is in the product design.
- Backpressure policy: while a failing endpoint has 1,000 open deliveries, further business events remain in the event ledger. The endpoint skips those deliveries and exposes the count in `skipped_while_backlogged`. Other subscribers continue normally.
- Additional scheduler audit coverage: trial email is claimed per key, sent outside the database transaction, and retried with the same provider idempotency key. Added indexes for the cancellation watermark and subscription lookup.
- Files modified: `scheduler.py`, `db/migrate.py`, `db/models.py`, `db/repository.py`, `email_service.py`, `webhook_router.py`, `webhook_security.py`, `test_scheduler.py`, `tests/harness/test_prompt_e_webhooks.py`, `tests/test_prompt_f.py`, `docs/design/dlj_product_design_v1.md`, `docs/session_state.md`.
- Files created: `db/webhook_store.py`, `tests/test_webhook_dispatch.py`, `tests/test_webhook_lifecycle.py`.
- mypy: clean after individual Python edits and in the combined 13-file check. The mounted router is `webhook_router.py` and the transactional event producer is `db/repository.py`. Those are the implementation paths checked for the two `routers/` paths named in the prompt.
- Verification: 15 selected dispatch, migration, retry and lifecycle checks also passed on SQLite. Reviewed the final Python files against the audit and the endpoint contract. Commits `6b402d0` (P1) and `317a53e` (remaining implementation, tests and operating contract).

## JM-FIX-3: P2 Batch — Storage, Safety & Middleware (find-all-fix-all)

- Date: 2026-12-08
- Status: PASS
- Findings: 30 addressed (24 P2, 6 P3). The [hosted findings report](../hosted/docs/jm_fix_3_findings.md) records the original file, line, evidence, impact, fix and regression coverage. JM-09 was already fixed by migration 016. JM-33 is confirmed policy and is excluded from the defect count.
- Hosted baseline: 405 passed, 4 skipped, 0 reruns. Final: 444 passed, 4 skipped, 0 reruns. Net change: +39 passing tests. The PII workload ran in both suites.
- Root regression: 566 passed at baseline (0 reruns) → 566 passed, 0 failures, 0 reruns.
- Contract: Free/Pro/Scale share 60/600/3,000 authenticated requests per UTC minute across all keys of a tenant. The load test alternates two keys and checks both the common ceiling and a separate tenant’s independent allowance.
- Late outcomes: a final outside the latest 100 category issuances is persisted and counted exactly once, including replay. With an open gate, that final leaves the scorer checkpoint and revision unchanged. The test exercises the HTTP verification path. Scoring, training eligibility and conservation formulas are preserved.
- Existing contracts: set-tier validates and audits in one transaction. Paid tenants retain read-only JEV access while past due. Direct ledger callers resolve current entitlement from the database when there is no middleware snapshot. These last two cases surfaced in the first post-change hosted run (438 passed, 2 failed, 4 skipped, 2 reruns) and were fixed before final verification.
- Migration: 018 is required to preserve outstanding per-key usage when switching to a shared tenant primary key, index case-folded email and cleanup, and retain checkout operation and historical subscription identities. A canonical email collision stops the upgrade for explicit resolution. Local PostgreSQL and SQLite regression fixtures exercised the migration. Deployment was outside this run.
- Files modified: `hosted/migrations/versions/001_spaces.py`, `hosted/migrations/versions/004_usage.py`, `hosted/jm_hosted/db/models.py`, `hosted/jm_hosted/billing/metering.py`, `hosted/jm_hosted/common/pii_validator.py`, `hosted/jm_hosted/safety/audit.py`, `hosted/jm_hosted/scoring/gate.py`, `hosted/jm_hosted/models.py`, `hosted/jm_hosted/storage/purge.py`, `hosted/jm_hosted/storage/postgres.py`, `hosted/jm_hosted/routers/register.py`, `hosted/jm_hosted/billing/paddle.py`, `hosted/jm_hosted/middleware/auth.py`, `hosted/jm_hosted/storage/flows.py`, `hosted/jm_hosted/routers/usage.py`, `hosted/jm_hosted/routers/jev.py`, `hosted/jm_hosted/routers/ledger.py`, `hosted/jm_hosted/routers/webhooks.py`, `hosted/jm_hosted/routers/spaces.py`, `hosted/jm_hosted/routers/verify.py`, `hosted/jm_hosted/routers/compat.py`, `hosted/jm_hosted/routers/score.py`, `hosted/jm_hosted/routers/admin.py`, `hosted/jm_hosted/worker.py`, `hosted/jm_hosted/routers/health.py`, `hosted/tests/test_auth.py`, `hosted/tests/test_security.py`, `hosted/tests/test_recovery.py`, `hosted/tests/test_billing.py`, `hosted/tests/test_checkout_validation.py`, `hosted/tests/test_billing_layer4_a.py`, `hosted/tests/test_tenant_purge.py`, `hosted/tests/test_operations.py`, `hosted/tests/test_space_lifecycle.py`, `hosted/docs/api.md`, `docs/session_state.md`.
- Files created: `hosted/migrations/versions/018_tenant_admission.py`, `hosted/tests/test_admission_and_usage.py`, `hosted/tests/test_admission_postgres.py`, `hosted/tests/test_checkout_reconciliation.py`, `hosted/docs/jm_fix_3_findings.md`.
- Review: reread the final modified functions and checked the 100-issuance gate, checkpoint, billing reconciliation, tenant lock order, shared rate windows, pagination and disclosure boundaries.
- mypy: clean across 53 hosted source files. Ran `python -m mypy hosted/jm_hosted/ --config-file pyproject.toml` after each file change.

## CDK-C24: EX-6 Fleet Transfer

- Date: 2026-12-08
- Status: PASS for implementation and regression verification. The prespecified hypotheses of higher initial action accuracy and earlier local gate opening were not supported by the dealer fixtures.
- Root: 566 passed at baseline -> 571 passed (0 reruns in either suite). Five new EX-6 tests passed.
- Hosted: 444 passed, 4 skipped at baseline -> 459 passed, 4 skipped (0 reruns in either suite). The shared hosted suite grew between collections. C24 changed no hosted files. All four baseline/regression invocations used the unfiltered §2 command.
- Findings: tested manual equal-rooftop aggregation with permuted named axes, supported and unsupported coordinates, fresh warm/cold initialization, source and target isolation, and gate-opening measurement on a controlled stream. Only each executed action's mature, supported outcome within the conservation window can update the scorer. A frozen snapshot scores the same panel at every checkpoint without issuing local receipts.
- Decisions: four AIVA source scorers complete their simulated historical streams before Toyota onboarding. Each contributes one quarter to the prior, substituting 0.5 for unsupported coordinates. The JSON records source tensors, update counts and coordinate coverage. Use the first 400 chronological Toyota cases per seed for local learning and the final 100 for evaluation. The mismatch sensitivity substitutes the 45 designated Rural Chevy cases for its 135 matched cases while retaining the other three dealers.
- Results: first category gate opened at 73, 79 and 76 local decisions for seeds 21, 22 and 23 respectively, identical across matched-transfer, cold and mismatch arms. Mean panel accuracy before target feedback was 57.67% matched transfer, 84.33% cold and 53.67% mismatch. After 400 local decisions it was 52.33%, 50.67% and 48.67% respectively. The absolute matched-versus-cold gap narrowed on every seed. Final paired mean difference +1.67 percentage points, descriptive 95% t interval [-20.87, +24.21]. The positive-control gate test uses a deliberately helpful prior and is separate from these measured results.
- Files modified: experiments/cdk/run.py and docs/session_state.md.
- Files created: experiments/cdk/fleet_transfer.py, tests/cdk/test_fleet_transfer.py, artifacts/cdk/seed-21/EX-6/series.json, chart.png and manifest.json (all three artifacts in EX-6).
- Verification: ran the requested EX-6 CLI, verified output SHA-256 hashes, inspected the chart and reviewed every function in the changed Python files. Confirmed disjoint local and panel IDs, 100 panel scores per checkpoint, and empty/closed initial gates.
- Migrations: none.
- mypy: clean for all three changed Python files.

## DLJ-FIX-4: Analytics, Queues, Billing & Lifecycle (find-all-fix-all)

- Date: 2026-12-08
- Status: PASS
- Root: 597 passed (reruns: 0). Baseline 566 passed, 0 reruns. Added 26 regression cases. Five CDK fleet-transfer cases appeared independently between runs.
- Hosted: 459 passed, 4 skipped (reruns: 0). Baseline 444 passed, 4 skipped, 0 reruns. Fifteen additional hosted tests appeared independently. This work changed DLJ root only.
- Findings 22 and 23: PASS. Confusion groups the original/current category pairs in SQL and preserves human and prediction attribution. Both agreement endpoints select a bounded set of annotators before grouping shared ratings.
- Findings 24–31: PASS. Daily and lifetime throughput use indexed projections of original scoring events, with interval corrections for out-of-order writes and date boundaries. Compounding preserves the final accuracy within a point budget. Sampling persists deterministic ranks by project and engine geometry. Pending supports indexed keyset reads and optional totals. Prediction summaries project consent-checked previews in SQL. Non-overlap is nullable. The project list uses scoped indexed existence checks.
- Findings 32–34 and 65: PASS. POST reserves one purchase before calling Paddle. GET retrieves it. Signed transaction creation reconciles a lost response. Expiry alone cannot release a payable operation. A signed cancellation or an applied purchase closes it. Subscription occurrence time determines purchase eligibility and a freshly signed redelivery can apply a delayed event. The signing tolerance defaults to 300 seconds. Unique configured price IDs take precedence across line items, with single-product-name compatibility for historical payloads without price IDs.
- Findings 35 and 36: PASS. Verified the notice claim, idempotent email and short transactions from FIX-3. Retained its subscription and cancellation indexes. At 100K subscriptions and audit rows, each indexed lookup touched four shared blocks. An applied duplicate made two primary-key queries and zero historical key lookups.
- Findings 63 and 70: PASS. Degenerate kappa is null and the pair reports raw agreement and overlap. Missing or unreadable engine snapshots pause SLA availability and set a repair flag. Restoring a qualifying snapshot re-enables an eligible project. Scoring, learning and conservation thresholds are unchanged.
- Scale verification: In a disposable PostgreSQL schema, an indexed 50-row keyset page visited 52, 53 and 53 shared blocks at 10K, 100K and 1M pending labels. Three concurrent confusion requests over 1M verified observations returned 73 bytes each. The application process used 18.53 MiB above its starting RSS during those requests. A window of one returned 255 points with final count 1,000,000 and accuracy 0.5. In sparse and dense 512-annotator projects the 32-name page was 15,727 and 13,327 bytes respectively. The first warmup rank build took 61.05 s for 1M pending labels. The cursor page containing ranks 999,951–1,000,000 took 0.453 s. Cache construction still scales with backlog when the engine geometry changes. The seven-day throughput read took one shared block at 10K, 100K and 1M historical scores, with an unchanged two-event window and exact lifetime totals. The final project-list query used the existing unique domain/label index and read 5, 7 and 7 label blocks for an empty and populated project at the same sizes. The initial unordered existence probe reached 11,369 blocks at 1M.
- Decisions made: Preserve existing offsets and default pending count headers. The default agreement page has 24 annotators and up to eight category matrices. Named filters expose additional detail. The POST operation key is optional for existing callers. A new checkout with an uncertain provider result stays reserved until reconciliation. Paddle destinations must subscribe to transaction.created and transaction.canceled alongside the subscription events. Validation used local provider fixtures.
- Migrations: Revision 4. Ran the upgrade entry point against disposable SQLite. Tested downgrade and re-upgrade with existing scores, and the two-process PostgreSQL S25 scenario. The new index expressions and rollup triggers have PostgreSQL and SQLite implementations.
- Additional verification: The frontend production build passed. All 32 standalone billing/account checks passed after moving two synthetic purchase timestamps inside their actual checkout intervals. Both database dialects exercised the new analytics and billing cases. An intermediate root run caught a disconnected-mode caller of the checkout getter. Response-header injection now preserves that caller's signature and its regression passes.
- Files modified: `analytics_router.py`, `billing.py`, `dashboard_router.py`, `db/migrate.py`, `db/models.py`, `docs/design/dlj_annotation_ui_design_v2.md`, `docs/design/dlj_product_design_v1.md`, `docs/session_state.md`, `frontend/dist/index.html`, `frontend/src/api.ts`, `frontend/src/pages/AnalyticsPage.tsx`, `frontend/src/pages/PredictionReviewPage.tsx`, `labeling_router.py`, `projects_router.py`, `test_account.py`, `test_billing.py`, `test_billing_fixes.py`, `test_ops_e2e.py`, `tests/harness/contracts/test_billing.py`, `tests/harness/fixtures/factory.py`, `tests/harness/scenarios/test_s01_s06.py`, `tests/harness/scenarios/test_s07_s14.py`, `tests/harness/test_r2_fixes.py`, `tests/test_prediction_withdrawal.py`, `tests/test_prelaunch.py`, `tests/test_release_gate.py`.
- Files created: `db/agreement.py`, `db/analytics_schema.py`, `tests/test_analytics_queue_scale.py`, `tests/test_checkout_lifecycle.py`.
- mypy: clean across all 23 changed Python files. Checked each Python edit individually and ran the combined check.

## JM-FIX-4: Remaining hosted audit findings

- Date: 2026-12-08
- Status: PASS (local implementation and regression).
- Root: 566 passed at baseline (0 reruns). Final unfiltered run: 597 passed, 0 reruns. Other work added 31 root cases. The first full root regression had 596 passed, 1 failed and 2 reruns on an intermediate root checkout signature. The affected disconnected-checkout case passed directly after the concurrent signature change. S25 also passed independently. The standalone integration suite passed all 31 cases with an isolated, migrated SQLite labeling database and configured withdrawal journal. Earlier standalone setup attempts lacked the journal and then the migrated schema.
- Hosted: 444 passed, 4 skipped at baseline (0 reruns). First full regression: 459 passed, 4 skipped, 0 reruns. Final full regression: 461 passed, 2 skipped, 0 reruns, including 15 new cases and two existing PostgreSQL erasure races enabled against the local test database. The remaining skips were the separately configured PostgreSQL migration fixture and a DLJ-only restore scenario.
- Scope: Compared all 59 numbered audit entries with FIX-1, FIX-2 and the FIX-3 findings ledger. FIX-3 included 29 numbered defects and one additional snapshot issue. Its ledger separately verified JM-09 and the JM-33 learning policy. Twenty numbered entries remained.
- JM-17: API, worker and independent journal PostgreSQL pools have separate size, overflow and acquisition time limits. The runbook accounts for concurrent replicas, the single log writer and dedicated replay connections.
- JM-23, JM-24: Revision 019 backfills event-to-binding hashes in keyset pages and indexes them. Intake records bindings in the event transaction. Erasure preserves the independent binding journal, removes legacy cancellation FK holders before matching events, and serializes startup replays. The operator queue reads 256 ordered tombstones per page.
- JM-27, JM-37, JM-50, JM-51: Billing polls independently of four bounded delivery loops. The shared HTTP client preserves pinned-IP and TLS host validation with a total send deadline. Worker startup validates dispatch keys. New hook envelopes use tenant-derived wrapping keys and a key identifier. Legacy tokens remain readable and the rotation command rewraps stored secrets. Separate indexed pages handle pending cancellation and expired leases. The worker prunes 30-day log history without new writes. Terminal webhook records retain the existing investigation policy.
- JM-32, JM-42, JM-43, JM-47, JM-48: Revision 012 restores persisted JSON provenance and rejects rollback that loses an attested-only policy. Revision 019 repairs earlier mismatches. Historical table definitions are frozen. The PostgreSQL namespace and journal provisioning locks precede first DDL. Readiness checks the hosted head, and the runbook stages a drained single-version cutover. Autogeneration includes the tenant and operational metadata collections and limits reflection to owned tables.
- JM-40, JM-45, JM-46: Cache the evidence registry by configuration and decoded public keys with bounded capacity. The log handler exposes its last committed flush alongside the existing drop count and shutdown deadline. Checkpoints carry the master-key version and score/verify retries use the version recorded at issuance. The rotation command verifies existing MACs and re-signs checkpoints without modifying the scorer revision or decision commitments.
- JM-52, JM-53, JM-55, JM-59: Signup reserves an inactive key and activates the newest reservation once, within 15 minutes, following successful delivery. Retries recover from an interrupted send. Production journal enrollment is explicit, records a deployment identity, rejects product/journal aliases, and validates before replay. Paddle intake limits the exact signed byte stream to 1 MiB and validates nested fields before catalog filtering.
- Decisions: JM-44 deferred under §3 because enterprise entitlements and dealer topology require a product decision. Retail plan limits and scorer/gate rules were preserved. Kept the existing emailed-key contract and the tested empty, unadmitted SQLite development bootstrap. Production restore of a pre-enrollment backup uses the independently recorded journal UUID. Month rollover paths still resolve entitlement through the shared initializer.
- Migration: 019_hosted_operations, implemented in hosted/jm_hosted/db/migrate.py and registered in the existing hosted Alembic chain after 018. The root db/migrate.py belongs to DLJ. Both migration directions were exercised locally. Deployment and fleet capacity measurements remain outside this run.
- Verification: A populated SQLite 018→019→018→019 round trip retained 520 indexed event bindings. On a 20,000-row delivery history, SQLite used the hook/state index for pending cancellation and the partial lease-expiry index for expired work. Two simultaneous PostgreSQL first migrations and two independent journal enrollments converged. Two replays completed, a second hostname for the product database was refused, and PostgreSQL autogeneration reported no new upgrade operations at head. A worker lifecycle check ran billing with four blocked delivery slots sharing one client and verified cleanup on cancellation.
- Review: Checked the final hosted implementation and migration paths against the audit, including legacy data, tenant isolation, provider-event ownership, retry and commit ordering, key selection and restore admission. The first focused rollback fixture encountered revision 018's existing guard for an unbound historical subscription. The fixture now binds the subscription before exercising revision 012.
- mypy: Clean across all 28 changed Python files after individual and combined checks.
- Files modified: `docs/session_state.md`, `hosted/docs/runbook.md`, `hosted/docs/tenant-erasure.md`, `hosted/jm_hosted/config.py`, `hosted/jm_hosted/db/models.py`, `hosted/jm_hosted/logging_handler.py`, `hosted/jm_hosted/purge.py`, `hosted/jm_hosted/routers/auth.py`, `hosted/jm_hosted/routers/billing.py`, `hosted/jm_hosted/routers/health.py`, `hosted/jm_hosted/routers/webhooks.py`, `hosted/jm_hosted/scoring/evidence.py`, `hosted/jm_hosted/storage/database_url.py`, `hosted/jm_hosted/storage/erasure.py`, `hosted/jm_hosted/storage/flows.py`, `hosted/jm_hosted/storage/postgres.py`, `hosted/jm_hosted/storage/purge.py`, `hosted/jm_hosted/worker.py`, `hosted/migrations/env.py`, `hosted/migrations/schema.py`, `hosted/migrations/versions/007_ledger_snapshot.py`, `hosted/migrations/versions/012_evidence_policy.py`, `hosted/tests/test_operations.py`, `hosted/tests/test_space_lifecycle.py`, `hosted/tests/test_tenant_purge.py`.
- Files created: `hosted/jm_hosted/db/migrate.py`, `hosted/jm_hosted/rotate_keys.py`, `hosted/jm_hosted/safety/hook_keys.py`, `hosted/migrations/historical_tables.py`, `hosted/migrations/versions/019_hosted_operations.py`, `hosted/tests/test_hosted_operations.py`.

## CDK-C25: Parts inventory, pricing and recall outreach

- Date: 2026-12-09
- Status: PASS for implementation, regressions and reproducibility. The fixtures did not demonstrate strict dead-stock or appraisal-dispersion reduction.
- Root: 597 passed (4 reruns) at baseline → 604 passed (2 reruns), zero failures. CDK: 27 → 34 passed, including all seven new focused tests.
- Hosted: 459 passed, 4 skipped in the default baseline. With the local PostgreSQL purge concurrency fixture enabled, baseline and final were each 461 passed, 2 skipped, zero reruns.
- EX-2: Mean group fill was 42.05% learning versus 39.87% control, with 275.3 versus 286.3 stockout dealer-days per seed. Fill improved on all three seeds. Both policies finished with $0 dead stock. C21 supplies four parts categories and no SKU catalog or costs. Each category is one stocked item at a synthetic $1/unit, and all four had demand within the trailing 90 days. The ledger uses shared C21 demand and 1–7 day supplier leads, 275 warm-up days, and a final 90-day measurement window. Control replenishes inventory position to a fixed par of 12. Learning uses targets of 6, 12 or 18.
- EX-3: The agreed protocol uses C21 appraisal band midpoints in USD, observed net proceeds for sold-case error and 90 days for unsold time to sale. Across 858 complete matched triples, mean within-vehicle SD was $21.52 learning versus $0 control. The three learning seed values were $0, $17.92 and $46.64. The frozen middle band has an identical midpoint for every appraiser of a matched vehicle. Six incomplete vehicle groups were omitted only from dispersion. Mean sold-case absolute error was $1,022.76 versus $1,839.98, below twice control on every seed. Mean time to sale was 29.43 versus 56.94 days, counting all 2,580 appraisals per arm, including 233 versus 563 unsold.
- EX-7: Each seed replayed 1,200 eligible vehicles with the same remedy availability and required-notice assumption. Across 3,600 contacts per arm, learning produced 1,358 bookings (37.72%) and 923 completions (25.64%). Round-robin control produced 1,266 bookings (35.17%) and 865 completions (24.03%). Seed 23 completion was 0.50 percentage points lower with learning. The series retains every seed and separate dealer/channel numerators, denominators, rates and paired uncertainty.
- Evidence: Both arms select before outcome disclosure. Learning uses SDK CompoundingScorer with C22's recent-category gate on schema-ordered factors. Successful executed actions train only on supported, mature receipts. Parts uses the first realized same-item demand after lead time. Pricing uses an observed sale within 10% of net proceeds. Recall uses a booked and completed remedy. Each series records gate snapshots, abstentions, unsupported and unresolved evidence. Mean action accuracy (learning/control) was 38.05%/40.68% for EX-2, 70.93%/27.98% for EX-3 and 59.83%/42.78% for EX-7.
- Files modified: `experiments/cdk/run.py`, `docs/session_state.md`.
- Files created: `experiments/cdk/inventory.py`, `experiments/cdk/business.py`, `experiments/cdk/business_export.py`, `tests/cdk/test_parts_pricing_recall.py`.
- Artifacts: `artifacts/cdk/seed-21/EX-2/`, `artifacts/cdk/seed-21/EX-3/` and `artifacts/cdk/seed-21/EX-7/` each contain `series.json`, `chart.png` and `manifest.json`. The CLI seed selects the panel 21, 22 and 23. Manifests record fixture and output hashes, generator version, Git revision, source hashes and dependency versions.
- Verification: Read the five changed Python files, inspected all three charts and checked accounting, denominators and completion bounds across all 45 dealer/seed/experiment combinations. An independent replay reproduced all nine output files byte-for-byte.
- Migrations: none.
- mypy: clean on all five changed Python files, both with the project configuration and with the requested skipped-import flags.

## DLJ-FIX-5 — Auth, reports, legacy, rate limiting and client fixes

- Date: 2026-12-09
- Status: PASS. The request enumerated 27 distinct findings. All 27 are addressed. Deferred items: none.
- Root: 604 passed at baseline (2 reruns). The initial invocation timed out before producing a count. The repeated unfiltered baseline completed. Final unfiltered run: 624 passed, 0 failed, 0 reruns. Added 20 regression cases.
- Hosted: 461 passed, 2 skipped, 0 reruns at baseline and final verification. Both runs included the PostgreSQL erasure tests.
- DLJ-37, 38, 39, 64, 71, 73: PASS. Startup warns about per-worker counters and restart resets. Anonymous budgets use route templates. Auth and rate admission share a request-scoped key identity and tier. Locked billing operations reread current database state. Enterprise has a 600 RPM budget. Access logging reuses the matched route and omits health probes.
- DLJ-40, 41, 42, 43: PASS. Media model validation follows authentication. Project-management writes check membership before payer resolution and recheck under lock. Invitation acceptance enforces the issuer's current authority, including the owner-only admin rule. Consent enablement rechecks the locked actor and credential.
- DLJ-44, 45, 46, 47, 48: PASS. The CSV parser enforces 10,000 rows and 64 factor columns before pandas allocation. JSON checks record counts before expansion. Invalid nested input returns 422 and malformed multipart returns 400. The 60-second timeout kills and reaps the report subprocess before releasing its slot. The report's reverification count uses a top-two probability gap below 0.1. Learning, scoring and conservation gate decisions retain their existing semantics.
- DLJ-49, 50, 51, 52, 53: PASS. The client honors Retry-After up to 60 seconds with exponential fallback. Fingerprinted bundles have one-year immutable caching and the index revalidates. The legacy SQLite single-writer limitation is documented. Legacy domain pages default to 50 and allow up to 200. PostgreSQL pool size is configurable with DLJ_DB_POOL_SIZE, default 5 per process.
- DLJ-54: PASS. Five concurrent customers exercise the HTTP path. Overall successful-batch p95 must be below 500 ms and last-batch p95 below twice first-batch p95. Trial quota responses are recorded separately. A standalone run measured 425.3 ms with all 1,065 journey assertions passing. An intermediate full run measured 615.7 ms and 512.2 ms while other verification was running. Both latency assertions passed on the first attempt in the final suite. PostgreSQL batches coalesce label and snapshot writes under the existing project lock. The batch regression compares scores, counters and versions against single-item requests and checks rollback on conflict.
- DLJ-56, 60, 62, 67, 69, 72: PASS. Factor names use the PII validator. Prediction keys include project ID, canonical import hash and UTC epoch minute. A caller can supply the original minute when retrying across a minute boundary. Legacy scoring logs and rejects non-finite factors with 422. Invalid legacy connector configuration produces DEGRADED health and can be repaired before import. The compatibility test explicitly opts in to retained text. Streaming upload summaries return chunk_count and release acknowledged receipts. UploadError retains the uncertain chunk and its key.
- Verification: Root and hosted suites passed without exclusions. Targeted checks covered cancellation and child reaping, malformed multipart, PDF output, actor cleanup races, report metadata projection, PostgreSQL batch rollback and the advisory SQLite path. Static asset headers and an overridden PostgreSQL pool size were checked locally.
- Files modified: `auth.py`, `rate_limit.py`, `combined_app.py`, `projects_router.py`, `label_health/api.py`, `label_health/analyze.py`, `safety/preprocessor.py`, `backend/static/dlj_client.py`, `jm_service.py`, `db/connection.py`, `label_studio.py`, `labeling_router.py`, `db/repository.py`, `test_tasks.py`, `tests/test_full_cycle_load.py`, `tests/test_dlj_rate_limit.py`, `tests/test_combined_app.py`, `tests/harness/scenarios/test_s01_s06.py`, `tests/test_preprocessor.py`, `tests/test_prompt_f.py`, `docs/codex_prompt_guidelines.md`, `docs/session_state.md`.
- Files created: `tests/test_dlj_fix_5.py`.
- Migrations: none. Frontend source files changed: none.
- mypy: clean on all 21 changed Python files using both the project configuration and `--follow-imports=skip --no-error-summary`.


## Entity Memory Design Review + Execution Plan (Astra)

- Date: 2026-12-10
- Input: `docs/design/jm_entity_memory_design_v2.md`
- Output: `docs/design/jm_entity_memory_design_v3.md`
- Output: `docs/design/entity_memory_execution_plan_v1.md`
- GBrain research: entity pages separate the current synthesis from dated evidence, expose typed links through scoped MCP tools, and support scheduled enrichment. JM applies ordered factor extraction, receipt-bound scoring, centroid learning and its conservation gate. Sources are linked in v3 §1.
- Blockers found: 16. All have design resolutions and implementation acceptance tests in v3. All 15 Fable findings remain incorporated.
- Warnings found: 4. Pilot latency/cache benefit, interpretation of sparse or imputed evidence, deployed process/pool capacity, and residual privacy obligations require deployment evidence.
- Execution plan: 13 prompts across 4 phases, including the five-day MVP target, SDK work and coordination with the CDK and DLJ lanes.
- Root tests: 624 collected, unchanged. The requested unfiltered run had 623 passed and 1 failed. `tests/test_full_cycle_load.py::test_full_cycle_load` measured scoring-batch p95 of 1,021.9 ms against a 500 ms limit. It passed on the first isolated retry with the same assertions. All 624 distinct tests passed across the two runs.
- Hosted tests: 461 passed, 2 skipped, unchanged. Included the PostgreSQL erasure tests.
- CDK tests: 34 passed, unchanged.
- Design verification: PostgreSQL 17.11 executed the three SQL blocks in a rolled-back temporary schema. Three invalid writes failed their guards. A 10,000-event timestamp-tie fixture produced an index scan of 51 rows for a 50-item timeline page. SQLite 3.42 accepted the translated table/index changes after the real 019 migration with all three prior triggers intact and a clean foreign-key check. The proposed request union passed six input cases and eight sample Pydantic schema exports.
- Files created: the two design documents above. File modified: `docs/session_state.md`. No Python changes or applied product migrations. mypy skipped as requested.

## CDK-C26 — Static Demo Screens

Date: 2026-12-10. Status: PASS locally. The copy to rgi-site and the Pages deployment are manual.

### What was built

- React 18, TypeScript and Vite app in `experiments/cdk/frontend/`, with a production base of `/cdk/`. Hash routes support reload and browser history.
- Screen 1 shows five fictional rooftops, service mix, attendance numerators and denominators, per-experiment volumes and business metrics with sample SD across seeds. Gate counts summarize final learning checkpoints across categories, appraisers and seeds. Available service-category gates can be inspected individually.
- Screen 3 overlays the EX-6 transfer, cold-start and mismatched-source curves on the same evaluation panel. Gate opening occurred at 73, 79 and 76 local decisions for all three arms on seeds 21, 22 and 23. The result is labeled inconclusive.
- Screen 4 provides eight experiment questions with seed-averaged metrics, comparison policies, evidence windows, caveats, charts, source manifests and downloadable series. EX-8 explicitly reports that none of 30 paired breaks yielded a recovery-time ratio.
- `experiments/cdk/build_static_data.py` packages static data before each production build. The artifacts in `seed-21/` already contain observations from seeds 21, 22 and 23. EX-1, EX-4 and EX-8 use the shared run manifest. EX-5 combines the three surface series for a single download and preserves the original files. The builder warns on hash drift, reports missing evidence and retires stale generated copies when sources disappear.
- Added five Python tests in `tests/cdk/test_static_screens.py` and nine browser tests across six Playwright spec files. The deployed app reads bundled data and same-origin assets.

### Verification

| Suite | Baseline | Final |
| --- | --- | --- |
| Root | 624 passed, 1 rerun | 629 passed, 0 reruns |
| Hosted | 461 passed, 2 skipped | 461 passed, 2 skipped |
| CDK | 34 passed | 39 passed, including all 5 new pipeline tests |
| Frontend | New package | TypeScript clean, Vite production build clean, Playwright 9 passed |
| mypy | New files | Clean on the pipeline and its Python tests |

- The first final root invocation recorded 628 passes and one latency failure. The existing five-customer test measured 2,464.9 ms p95 against its 500 ms limit, with all 1,065 functional assertions passing. The isolated full rerun passed on its first attempt at every test with the same benchmark and threshold.
- Verified all 18 original chart and series file hashes through the six source manifests in the final distribution. The eight canonical chart URLs, versioned evidence downloads, hashed CSS and JS, and index are present.
- Reviewed the pipeline, React components, TypeScript contracts, Playwright selectors and tests against the published artifacts. Inspected all three desktop screens and the 400px dark fleet screen. Browser checks exercised blocked external requests, deep-link reloads, history, a single-column mobile grid, dark first paint and text contrast. Playwright uses two workers after the initial six-worker run hit navigation timeouts.
- Verified `npm install`, clean-lockfile installation with `npm ci`, Chromium installation, standalone type checking and production preview. The build and browser cache checks used the approved Windows permissions after sandbox access errors.
- Migrations: none.

### Deploy instructions

From jm-service, copy the verified production files to the rgi-site checkout, then deploy from that checkout:

```sh
cp -r experiments/cdk/frontend/dist/* <rgi-site>/src/cdk/
cd <rgi-site> && npx wrangler pages deploy src --project-name rgi
```

After publication, open `/cdk/#screen1`, reload `/cdk/#screen3`, and verify a fingerprinted asset and an evidence download under `/cdk/`.

## JM v2 Reframe (Astra follow-up)

- Date: 2026-12-10
- Input: `jm_entity_memory_design_v3.md` + `entity_memory_execution_plan_v1.md`
- Output: `docs/design/jm_v2_design_v1.md`
- Output: `docs/design/jm_v2_execution_plan_v1.md`
- Reframe: Entity Memory → JM v2 product upgrade. The native API remains `/v1/`, with the mounted equivalent `/jm/v1/`.
- Prompt count: JM-V2-00 through JM-V2-14, 15 prompts including the announcement and paired NHAMCS evaluation.
- Phases: v2.0 (5-day MVP) → v2.1 → v2.2 → v2.3. Sections 12–19 separately specify JM v3, with four post-v2.3 prompts and approximately 45 tests.
- Design decisions: v2 records optional agent attribution. V3 introduces registered learning partitions, durable bounded propagation, and a tenant evidence floor separate from its hard ACT authorization-rate ceiling. The v3 schema includes the three required domain tables and the supporting transactional state.
- Evaluation: historical NHAMCS accuracy was 48.1% across five seeds. The v2 result is pending JM-V2-14. The checked-in evals source is `../rgi-site/src/evals/index.html`; the requested `rgi_evals_v15.html` was not found in the searched locations. The plan provides for generating that versioned copy from the reviewed source.
- Validation: read back both documents, checked headings, IDs, prerequisites, local links, 125 planned v2 proof cases/groups and the prior findings. Eight Pydantic payload checks passed, including legacy raw serialization. The example tenant query returned 2% for 2/100 and null for an empty denominator.
- Root/Hosted/CDK tests: unchanged, design-only prompt. Suites were not rerun. Prior review recorded 624 distinct root tests passing across the suite and an isolated load-test retry, 461 hosted passed with 2 skipped, and 34 CDK passed. mypy skipped because no Python files were created or modified.

## JM v3 enterprise-agent market review

- Date: 2026-12-10
- Compared primary product documentation for Aera, Palantir, Hexagon/Milo, Glean, Microsoft Agent 365 and OpenAI Frontier. Added findings, source links and pilot acceptance examples to §20 of `docs/design/jm_v2_design_v1.md` and recorded the estimate boundary in `docs/design/jm_v2_execution_plan_v1.md`.
- Recommend execution/outcome records, read-only policy previews and a freshness precondition for ACT on critical inputs. Prioritize searchable verified precedents after the pilot. Vendor claims were reviewed from documentation; products were not benchmarked. No application code changed.

## JM v3 design review — five gaps closed

- Date: 2026-12-10
- Updated `docs/design/jm_v2_design_v1.md` in place. Consolidated the vendor comparison, three pilot additions and post-pilot precedent search in §20, with their storage, admission, API and qualification implications. Retired market exclusivity as external positioning.
- §6.5 defines Dream scheduling, per-tenant leases, bounded pages, jittered retries, alerting, erasure and shutdown. §14.1 models sync/deferred costs and the shared chain caps. The 0.150 ms timeline seek is a prior measurement; propagation latency and lock times are estimates pending qualification.
- §15.1 specifies independent agent/global centroids. Agents share authorized committed facts and pooled gate evidence. §18.1 specifies aggregate-only raw scoring, caller-side verified windows, conservative admission, data exclusions and prospective migration/backfill. Current hosted factor-redacted ZDR still persists receipt metadata.
- Corrected the §20 anchor and prompt pre-reads in `docs/design/jm_v2_execution_plan_v1.md`. The existing prompt count is unchanged. Strict aggregate-only ZDR and the three pilot extensions require separate sizing.
- Verification: read both documents end to end, checked numbered section targets, local links and anchors, all requested vendor rows and the v3 prompt mappings. Enumerated the effect-page bound across three hops (9 pages, at most 85 modeled healthy-path DB trips). No new files or runtime changes. Application tests and mypy were not run for this documentation-only revision.

## JM v2/v3 execution plan consolidation

- Date: 2026-12-10
- Updated `docs/design/jm_v2_execution_plan_v1.md` in place and synchronized ticket references, release allocations and the v3 schedule in `docs/design/jm_v2_design_v1.md`.
- Five consolidations reduce 19 prompts to 14 across ten slots. Final IDs are JM-V2-00 through JM-V2-10 and JM-V3-01 through JM-V3-03. Slots 1, 4, 6 and 9 each run two sessions with separate file ownership and a serial integration check.
- The previous 28–32 day range becomes a 23-working-day itemized schedule (17 for v2 and 6 for v3). The roughly 22-day target requires saving one working day. Estimated coverage is 125 v2 and 45 v3 proof groups, 170 total.
- Verification: reread the updated plan, checked sequential IDs, dependencies, parallel joins, section targets, schedule arithmetic and coverage totals. This revision changed Markdown only. Application tests and mypy were not run.

## CDK-C27 — CDK-Specific Sales Demo + Live Scoring

Date: 2026-12-10. Local release verification: PASS. Production publication and the Railway rehearsal are pending.

### What was built

- Five hash routes in `experiments/cdk/frontend/`. The landing page opens at `#gap`. Existing C26 deep links resolve to their corresponding screens.
- The Gap links CDK’s measurement question and scheduling figure to their original publications. Solera’s no-show estimate, the Piazza case study and NADA’s repair-order revenue benchmark have separate attributions.
- Five Rooftops compares actual EX-1 attendance counts, policy accuracy and gates by service type. The factor ranking uses the mean final spread between slot centroids across observed service types and seeds. It is a descriptive measure of model separation. Each rooftop shows its own simulated attendance difference at an illustrative $200 contribution per incremental job, plus the Phase 1 annual assumptions of $48K scheduling and $20K CRM.
- Live Scoring supports six editable factors, five fictional dealers and four service types. Explicit live selection sends score and verify requests to the adapter. Receipt-bound Ed25519 evidence, stable retry keys, one concurrent operation, Retry-After handling and revision-matched centroid reads protect the demonstration. Twenty bundled synthetic replay cases cover every selector combination. Each displays its fixed inputs and distinguishes partial live results from the replay.
- Transfer shows New Toyota’s first open category gate at 73, 79 and 76 decisions across seeds. Cold start reached the gate at those same counts. Evidence connects eight CDK questions to the C26 comparisons, windows, charts, manifests and series downloads. EX-5 shows how a repair-order event reaches upsell, dispatch and parts, including the limits of a decline as evidence.
- Added 10 browser tests and 11 Python tests to the C26 counts. The adapter rehearsal in `experiments/cdk/live_adapter_test.py` also runs independently.

### Strategic positioning

The demo answers “How will we measure success?” with incremental attended appointments, cost per no-show avoided, local service-type accuracy and a visible gate. CDK’s published 25% figure measures appointment scheduling in Modern Retail. The $1M+ annual missed-revenue estimate comes from Solera via Car Dealership Guy. Vendor product pages establish what each source reports about outcomes. Honda’s morning-fleet ratio and BMW’s Saturday/weekday split are pilot hypotheses. Rural Chevy actually closed two of four category gates on all three seeds. [CDK’s published question](https://www.cdkglobal.com/insights/evaluate-ai-dealerships-focus-outcomes-not-features) · [CDK scheduling figure](https://www.cdkglobal.com/media-center/cdk-showcases-automotive-retail-leadership-nada-2026) · [Solera and Piazza reporting](https://news.dealershipguy.com/p/broken-service-scheduling-is-costing-dealers-big-time-here-s-how-some-are-closing-the-gaps)

A local rehearsal ran 24 synthetic appointments against the hosted in-memory routes through the adapter. Median score time was 15.5 ms. The complete score, verify and gate loop measured 40.3 ms median and 63.1 ms p95. The twentieth confirmed appointment opened its gate and changed the prior-attendance coordinate from 0.50000 to 0.50500. The no-show returned NO_LABEL and left the centroid unchanged. Railway latency, the dedicated tenant’s remaining quota and the production evidence-key registration still need a deployed rehearsal.

### Verification

| Suite | C26 / pre-check | C27 final |
| --- | --- | --- |
| Root | 629 passed, 1 rerun | 640 passed, zero reruns |
| Hosted | 461 passed, 2 skipped | 461 passed, 2 skipped, zero reruns |
| CDK | 39 passed | 50 passed |
| Playwright | 9 passed | 19 passed |
| Frontend | — | npm install, Chromium install, TypeScript and Vite build passed |
| mypy | — | Clean on all seven changed Python files |

The initial concurrent hosted baseline timed out before pytest printed a summary. Its isolated full retry passed. Browser coverage includes all five routes at 400px, dark first paint and contrast, history, offline replay and adapter failures. Reviewed the source, distribution and five rendered screens. The built app contains local synthetic data and chart assets. Live Scoring is the sole application fetch site. The bundle scan found no server credentials. Verified all 18 original output hashes and all 33 packaged evidence assets. Final SHA-256 values were `07ce7e6a449e67381c31055166169e53fc3a8c91eb43a4e9aa7d80965ddc5567` for the JS bundle and `7732edd1a4c880da1c91a845f34fa5e2667280c3bb4baa06a0afb7b88d63a98b` for the stylesheet. No migrations.

### Deploy

1. Use a dedicated synthetic JM tenant and space. Give the space the 20 category names formed as `{dealer}__{service}` using the IDs in `experiments/cdk/live_adapter.py`. Set actions to `morning, afternoon, next_day` and use the six named factors in `FACTORS`. Configure the `cdk-attendance` oracle policy and `attested_only` evidence policy. Register the Ed25519 public key under this tenant, policy and key ID in `JM_EVIDENCE_PUBLIC_KEYS`.
2. On Railway set `CDK_DEMO_SPACE_ID`, `CDK_DEMO_TENANT_ID`, `CDK_DEMO_API_KEY` (dedicated tenant with score, verify and gate access), and `CDK_DEMO_EVIDENCE_PRIVATE_KEY` (32-byte Ed25519 private seed in hex). `CDK_DEMO_KEY_ID` defaults to `demo`. `CDK_DEMO_POLICY` defaults to `cdk-attendance`. `CDK_DEMO_FRONTEND_ORIGIN` defaults to `https://rgi.dakshineshwari.net`. The adapter uses the co-hosted `/jm` API by default. `CDK_DEMO_JM_URL` can override its base URL.
3. Build the normal JM image from this revision. Build the CDK overlay from the repository root using `docker build -f experiments/cdk/Dockerfile --build-arg JM_BASE_IMAGE=<jm-image-reference> -t jm-cdk .`. Deploy that image to the same Railway service with `JM_HOSTED_ENABLED=true`, one process and one replica. It retains the JM migration entrypoint and adds the two demo routes through `experiments.cdk.serve:app`. The 512-receipt adapter cache is process-local. After restart or eviction an unavailable receipt falls back to replay. The co-hosted ASGI routes and CORS preflight were checked locally. The overlay image was not built here because Docker was unavailable.
4. Set the public `VITE_CDK_ADAPTER_ORIGIN` to the Railway HTTPS origin before `npm run build` in `experiments/cdk/frontend/`, or route `/cdk/live/*` to the adapter on the site’s own origin. Copy `experiments/cdk/frontend/dist/` into `rgi-site/src/cdk/`, then run `npx wrangler pages deploy src --project-name rgi` in rgi-site. Rehearse one scored appointment and signed verification against the dedicated space before the meeting. One loop normally consumes three hosted API calls and one scored decision.

## CDK-C28 — Technology evaluator review

2026-12-10 · **STOPPED at the root baseline.** C27 recorded 640 root, 50 CDK, 461 hosted (2 skipped), and 19 Playwright passes. The fresh C27 browser baseline passed all 19 tests. The fresh root baseline finished with 639 passed, 1 failed and 1 rerun. In `tests/test_full_cycle_load.py::test_full_cycle_load`, scoring-batch p95 measured 614.7 ms and 600.9 ms against the 500 ms limit. Section 2 of `docs/codex_prompt_guidelines.md` requires a stop after both attempts fail. C28 hosted and final root verification are outstanding.

**Prepared in isolation.** The following changes exist in the draft. The jm-service implementation and its fixtures remain at their pre-check versions.

| Gap | Draft resolution |
| --- | --- |
| 1. DMS integration | An inline SVG follows the scheduler webhook, scoring adapter, signed repair-order outcome, and gated centroid update. It stacks vertically at phone width. |
| 2. Factor names | Six pilot field names are shared by fixture generation, replay and the adapter. A read-only lookup binds them to the configured space’s existing axes for score and verify. |
| 3. Verification | A timeline traces a 10:14 repair-order opening or the proposed 10:30 no-show flag. The demo keeps both attendance controls. |
| 4. Rooftop groups | A local Shared/Independent switch persists during navigation. The pooled final EX-1 windows are OPEN on all three seeds. Independent mode shows Rural Chevy CLOSED and the other four stores OPEN. Only shared mode shows the transfer comparison. |
| 5. Transfer positioning | The three-arm chart and seed table explain a group-informed recommendation on day one. New Toyota and cold start both reached their first open gate after 73 decisions on seed 21. |
| 6. Pricing | An illustrative $149/month pilot card covers included volume, overage, term and the requested email inquiry. |
| 7. Predictive Service | A sourced comparison distinguishes component-failure prediction from slot selection, attendance and follow-up. |
| 8. AIVA call flow | The same diagram shows JM returning its recommendation to AIVA and the customer confirming before the DMS event. |
| 9. Service categories | Seven repair-order categories appear in the selector, generated fixtures and 35 recorded rooftop/service combinations. Receipts disclose a shared service bucket when a legacy space needs one. |

The isolated rehearsal passed 54 CDK tests and 23 Playwright tests. TypeScript, Vite and mypy also passed in staging. A final CSS adjustment and its accent-border assertion were prepared after the browser run. The full repository verification and deployment remain pending. The historical evidence downloads retain their published schemas and hashes. No migrations.

The staged source, fixtures and replay are in `%TEMP%/cdk-c28-stage-kngo7g89/`. Its `c28-source.patch` contains the 32 source and test files and passed `git apply --check --ignore-space-change` against the pre-check tree. Generated data can be reproduced from that source with `python -m experiments.cdk.generate --seed 21 --out fixtures/cdk`, `python -m experiments.cdk.capture_live_replay`, and the frontend build.

## JM-V2-01 — Entity tables, DTOs, admission and migration 020

- Date: 2026-12-10
- Status: PASS
- Branch: `jm-v2-01-entities`
- JM-V2-00 merge base: `c386903` (V2-00 announcement merge into `main`)
- Implementation commit: `94a95b7`
- Files created: `hosted/migrations/versions/020_entities.py`, `hosted/jm_hosted/entities/__init__.py`, `hosted/jm_hosted/entities/contracts.py`, `hosted/jm_hosted/routers/entities.py`, `hosted/tests/test_entities.py`
- Files modified: `combined_app.py`, hosted entity models/main/score/verify/ZDR/oracle/flows, purge integration, migration readiness, and migration lifecycle tests
- Migration: `020_entities`, reversible and reported as the sole Alembic head
- Entity proof tests: 14 passed (migration up/down/idempotency/preservation, CRUD/cascade, links, config, and score/verify admission)
- Admission compatibility: confirmed; raw score/verify calls without `entity_id` retain their existing behavior and entity-backed receipts append scored/verified timeline events
- Erasure compatibility: entity timeline/config/link rows are tenant-scoped in purge and cascade-safe
- Root final: 598 passed
- Hosted final: 475 passed, 4 skipped
- CDK coverage included in root: 54 passed
- Mypy: clean on all 16 changed Python modules/test files
- Merge readiness: clean for Slot 2; no credentials, `.env` files, or secrets staged

## JM v2/v3 impact review against the JM and GAE working checkouts

- Date: 2026-12-10
- Reviewed JM main at `317a53e` plus local hosted and CDK changes, and the sibling `graph-attention-engine-v50` checkout at `a81782c` plus its local public SDK and LangChain changes. Updated the master design and execution plan in place. No runtime files edited.
- Slot 1 requires a reproducible shared checkout. JM HEAD contains migrations through 016. The working tree provides 017–019 and reports a single `019_hosted_operations` Alembic head. The design still allocates 020 after 019.
- Slot 5 now covers both clients. A hosted attested Gate payload produced three extra-field validation errors in standalone `jm_sdk` and parsed in GAE’s public client. A callback probe deliberately opposed local and hosted choices. Hosted recommended `skip` and the callback sent `use` as executed. The plan requires authoritative execution and stable receipt-bound evidence. The server engine pin (0.8.0) and public client distribution (0.9.2) have independent qualification.
- A deterministic 40-update replay including restoration at revision 20 produced the same ranked history and final checkpoint digest under both installed GAE distributions (`bc323a8a3f960608c93780790c7c4e558b5dc1c9cecc45e1d95575d8441a1991`). Three sample admission checks also agreed. This is fixture-specific evidence.
- Added C27 raw scoring and signed-retry compatibility, scoped tensor reads for agent partitions, the distinction between spread and displacement, and EX-5/EX-6 evidence limits. The NHAMCS plan now audits category routing as well as feature timestamps and keeps the 48.1% historical result separate from the consolidated comparator.
- Verification: root 640 passed; CDK 50 passed (included in root); JM SDK 47 passed; GAE 1,462 passed, 1 skipped. Full hosted on the shared 0.9.2 interpreter: 459 passed, 4 skipped. Both optional PostgreSQL purge races passed in a separate run. Hosted score and signed-evidence tests with the 0.8.0 scorer: 16 passed using the shared environment’s test dependencies; the standalone pinned venv lacks SQLAlchemy. Full production-pinned regression remains a release qualification step.
- Confirmed both saved documents match the reviewed edits. The schedule retains 14 prompts in 10 slots. Slot 5 may require re-estimation for a separate client release.

## JM-V2 Slot 1 baseline preparation

- 2026-12-10. The shared JM snapshot includes the complete hosted 017–019 migration chain and runtime, JM design and plan, and the C21–C27 CDK fixtures, sources, tests and published experiment artifacts. It was assembled in a separate worktree to preserve the staged C28 draft and unrelated DLJ edits.
- The standalone SDK now accepts the typed gate evidence fields and the verification envelope that contains them. The sibling GAE checkout binds default hosted verification to the action issued on the same receipt and preserves an explicit action override. The verification entry records the exact JM commit and suite results.

## JM-V2 Slot 1 qualification

- Date: 2026-12-10. The requested migrations, design, plan and C21–C27 snapshot commit is `9aff1aaa9abb4e28b5a96f72dbd5c9ec6d565b1d`. Qualification commit `9567516eca2346e35d684687b6c45c3a4ffd7263` also includes the fresh-worktree frontend build instructions and typing corrections. Alembic reports one head, `019_hosted_operations`.
- Standalone SDK: `sdk/src/jm_sdk/models.py` accepts `evidence_basis`, `reported_count` and `attested_count` on Gate and `evidence_source` on Verification. In `sdk/tests/test_client.py`, `test_get_gate_accepts_hosted_evidence_fields` checks hosted gate decoding and `test_verify_accepts_hosted_evidence_source_and_gate` checks the nested verification response. Earlier responses without these optional fields still decode.
- Companion GAE checkout: `../graph-attention-engine-v50/graph_attention_engine/integrations/langchain/callback.py` associates the hosted action with its own receipt. In `../graph-attention-engine-v50/tests/test_public_langchain_integration.py`, `test_verify_uses_hosted_receipt_action_when_local_choice_differs` checks local `use` against hosted `skip`, and `test_verify_preserves_explicit_hosted_action_override` checks the caller's executed-action override. The fix is in the sibling source checkout and has not been released or committed to GAE.
- Full suites on the qualified JM snapshot: root 594 passed, hosted 461 passed and 2 skipped with engine 0.8.0, standalone SDK 49 passed. The sibling GAE suite had 1,464 passed and 1 skipped. Mypy passed on all 83 Python files in the JM snapshot and both changed GAE files. The root count is for committed C27 scope. The working tree's 644-test baseline also included separate DLJ and C28 work.
- Fresh worktrees must build the root application's browser assets in `frontend/` (`npm ci`, then `npm run build`) before the root suite. The full root run passed after that build. The hosted migration lifecycle case passed individually and in the final full hosted run.
- Slot 1 ready — both parallel sessions can start from commit 9567516eca2346e35d684687b6c45c3a4ffd7263

## CDK-C28 — Completion after the authorized load-test rerun

2026-12-10 · **PASS with one authorized performance-test exception.** Applied the 32-file draft patch, regenerated the synthetic fixtures and all 35 dealer/service replays, and built the five-screen demo. All nine resolutions listed above are in the working implementation.

| Verification | Result |
| --- | --- |
| Root, all tests | 643 passed. Only `tests/test_full_cycle_load.py::test_full_cycle_load` failed across both attempts (batch p95 of 534.4 ms and 603.1 ms against 500 ms). |
| Isolated load test | 1 passed. Batch p95 was 311.0 ms over 25 successful batches. All 1,065 journey assertions passed. |
| Root, authorized deselection | 643 passed, 1 deselected, 0 reruns. |
| Hosted, including local PostgreSQL coverage | 461 passed, 2 skipped, 0 reruns. |
| CDK Python | 54 passed (C27 had 50). |
| Frontend | 23 Playwright tests passed (C27 had 19), including the final pricing-card border check. TypeScript and the production build passed. |
| mypy | Clean on all 10 changed Python modules and test files. |

The root rerun used `--deselect=tests/test_full_cycle_load.py::test_full_cycle_load`. The 500 ms assertion remains in the suite. Pricing is illustrative and dealer-dollar figures are modeled. The group view pools synthetic evidence for display. Actual gates remain local to the configured service bucket. The DMS timeline describes the proposed pilot integration.

The C28 commit updates the demo source, regenerated fixtures, browser bundle and tests. The CDK JSON fixtures and archived evidence use explicit LF checkout rules to preserve their hashes. All 66 source evidence/fixture files were checked against Git’s checkout filters, including all 41 data hashes in the generated fixture manifest. No migrations. The deployable output is in `experiments/cdk/frontend/dist/`.

## JM-V2-02 — Entity CRUD + Factor Maps

- Date: 2026-12-10
- Status: PASS
- Branch: `jm-v2-02-crud`
- Implementation commit: `33fdc0b`
- Base: JM-V2-01 merge at `900a67e`
- Files created: `hosted/migrations/versions/021_entity_crud.py`, `hosted/jm_hosted/entities/entity_models.py`, `hosted/jm_hosted/safety/entity_keys.py`, `hosted/jm_hosted/scoring/entity_factors.py`, `hosted/tests/test_entity_api.py`, `hosted/tests/test_entity_factors.py`
- Files modified: hosted entity router/contracts/models, config/main, migration HEAD/purge integration, migration lifecycle/purge tests
- Migration: 021_entity_crud, additive and reversible; Alembic reports it as the sole head
- Proof tests: 13 new entity API/factor tests passed; legacy entity suite 14 passed; impacted hosted migration/purge suite 47 passed, 2 skipped; combined app 6 passed; CDK 54 passed
- Hosted full run: 488 passed, 4 skipped, 0 failed after the new-table purge fixture was seeded
- Factor map compilation: confirmed exact category/type axes, explicit normalization, clipping/defaults, boolean mapping, and immutable first revision
- ZDR denial: confirmed at the router for persistent entity writes
- Feature flag: `entity_features_enabled` defaults OFF; per-tenant fixture enablement is supported
- CAS, atomic batch rollback, sealed state/metadata, signed cursors, bounded timeline paging, and `/batch` route ordering: confirmed by proof tests
- Merge readiness: clean after committing this branch; no credentials, `.env` files, or secrets staged

## JM-V2-03 — Entity Scoring + Verification

- Date: 2026-12-11
- Status: PASS
- Branch: `jm-v2-03-scoring`
- Implementation commit: `ac97838`
- Baseline before edits: Hosted 488 passed, 4 skipped; CDK 54 passed. The initial root run reported 575 passed, 23 failed and 21 errors because the fresh checkout's frontend bundle was stale; after the documented `npm ci`/`npm run build` prerequisite, the root suite was rerun successfully.
- Final tests: Root 598 passed; Hosted 497 passed, 4 skipped; CDK 54 passed. New entity-scoring proof suite: 9 passed. Focused replay/compatibility suite: 78 passed.
- Files created: `hosted/migrations/versions/022_entity_scoring.py`, `hosted/jm_hosted/storage/entity_snapshot.py`, `hosted/tests/test_entity_scoring.py`
- Files modified: `hosted/jm_hosted/db/migrate.py`, `hosted/jm_hosted/db/models.py`, `hosted/jm_hosted/models.py`, `hosted/jm_hosted/routers/score.py`, `hosted/jm_hosted/scoring/oracle.py`, `hosted/jm_hosted/storage/flows.py`, `hosted/tests/test_operations.py`, `hosted/tests/test_space_lifecycle.py`
- Migration: `022_entity_scoring`, reversible; Alembic reports it as the sole head.
- Raw compatibility: confirmed. Requests without `entity_id` retain the raw vector path; missing factors are rejected explicitly while existing valid responses remain unchanged.
- Entity replay: confirmed for current-map, historical immutable snapshot, and raw paths. Verification opens the sealed issuance vector rather than mutable entity state. Snapshot, timeline, audit and metering writes share the DB transaction; the in-memory path rolls back receipt, usage and timeline state on failure.
- ZDR: entity-backed scoring is denied for ZDR tenants; raw/ZDR commitment behavior remains available.
- Slot 4 contract: published in `hosted/jm_hosted/storage/entity_snapshot.py`: revision-keyed authoritative snapshots, cache-off baseline, post-commit invalidation/erasure-fence requirement, and scoped read semantics.
- Mypy: clean on all 11 changed Python modules/test files.
- Merge readiness: clean for Slot 4; frontend `dist/index.html` remains an untracked-by-this-change generated build side effect and was intentionally not staged.
