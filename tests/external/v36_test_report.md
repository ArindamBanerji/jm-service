# JM v3.6 external acceptance report

December 21, 2026. Railway deployment `b9f438b7f9c3` recovered and remained healthy through cleanup. Of 138 distinct live cases, **135 passed, one failed, and two were skipped**. The failing contract concerns date routing for a space with neither effective date.

## Final results

Counts use the last observed result for each case. The logs include the complete post-deployment runs and the focused reruns.

| API section | Tenant | Passed | Failed | Skipped |
| --- | --- | ---: | ---: | ---: |
| A · Core API | KEY_1, fresh registration, demo key for the usage limit only | 18 | 0 | 2 |
| B · Expert feedback and verification | KEY_1 | 15 | 0 | 0 |
| C · Decision chaining | KEY_1, KEY_2 for tenant isolation | 12 | 0 | 0 |
| D · Policy routing | KEY_3 for single-space cases, KEY_1 for multiple spaces | 9 | 1 | 0 |
| E · Cohort monitor | KEY_4 | 10 | 0 | 0 |
| F · Transfer | KEY_1, isolated registration for empty readiness, KEY_2 for tenant isolation | 8 | 0 | 0 |
| G · GLVQ scorer | Isolated registration | 8 | 0 | 0 |
| H · Product shell, docs, health and assets | Public endpoints and KEY_1 | 5 | 0 | 0 |
| I · Cross-feature workflows | KEY_1 for multiple spaces, isolated registration for single-space cases | 5 | 0 | 0 |
| **API total** | | **90** | **1** | **2** |

| Chromium section | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Product spot checks | 12 | 0 | 0 |
| Product flows | 8 | 0 | 0 |
| Brain demo spot checks | 12 | 0 | 0 |
| Brain demo flows | 8 | 0 | 0 |
| Expert demo | 5 | 0 | 0 |
| **Browser total** | **45** | **0** | **0** |

The production shell and both published Hugging Face pages ran in Chromium. Product checks used KEY_2. Demo flows that needed live tenants used KEY_1. The checks covered the real chain handoff, policy-boundary selection, transfer, scenario steps, and comparison playback. The non-exempt demo key was used only for read-only usage requests, which reached the expected 429.

## Production incident and fix

1. After the requested deployment wait, Railway health returned 200 and all four dedicated tenant inventories were empty. The initial 93-case API attempt recorded 25 passes, 61 failures and nine pytest errors, including teardown errors. Railway returned 502 across unrelated endpoints during that run.
2. Railway reported deployment `fbf973d38c` as `CRASHED`. Its startup logs showed `feedback.replay_queued_feedback(app)` calling `_apply_db_feedback`, followed by `fastapi.exceptions.HTTPException: 404: Space not found` and `Application startup failed. Exiting.` Soft deletion retains feedback records. Startup enumerated those pending records without checking whether their space was active.
3. Hotfix `b9f438b` selects active spaces by tenant and space ID. Startup replay rechecks eligibility under the write lock and skips a space deleted since enumeration. Ordinary request errors retain their existing behavior. The change requires no migration or deletion of historical records. A database-backed restart test verified that another active space’s pending correction was applied once and that the deleted space’s correction stayed pending. All nine feedback persistence tests passed. [Replay implementation](../../hosted/jm_hosted/routers/feedback.py) · [Restart regression test](../../hosted/tests/test_feedback_persistence.py)
4. Pushed the isolated hotfix to main. Railway reported `SUCCESS` for `b9f438b7f9c3`. Authenticated deep health returned 200 and completed create, score, and delete in approximately 160, 709, and 137 ms. Removed the one KEY_1 space left by the outage. A separate probe created four spaces simultaneously on KEY_1 and removed all four.
5. Reran all 93 API and 45 browser cases. Corrected F05 to check the actual transfer provenance and recipient history, then verified it with a 50-verification donor. Scoped DF01’s Score button to the scoring form to disambiguate it from the tab. Both corrected cases passed on Railway and Hugging Face. API requests used counter-derived UUID idempotency headers, counter-based evidence and reference IDs, and UTC timestamps with six fractional digits and a Z suffix.

## Remaining acceptance gaps

| Case | Observed result | Classification |
| --- | --- | --- |
| D05 · Fully undated space | A sole undated space returned HTTP 404, `No policy covers this date`, for both 1900-01-01 and 2099-12-31. The focused pytest rerun confirmed the failure. | Product contract mismatch. The current selector excludes spaces with neither date, and the existing legacy-policy test explicitly expects 404. The requested acceptance rule expects this space to cover all dates. One-sided and adjacent dated policies passed. [Selector](../../hosted/jm_hosted/policy.py) · [Legacy contract test](../../hosted/tests/test_policy_routing.py) |
| A12 · Webhook CRUD | HTTP 403, `Full analytics requires an eligible plan`. | Expected plan restriction. Successful webhook CRUD was unverified on the supplied free-tier tenants. |
| A13 · Entity importance | HTTP 404, `Entity features are not enabled`. | Deployment feature restriction. A successful entity importance read was unverified. |

Cohort alert tests demonstrated same-run shadow divergence after overrides and clearing after recovery. A separate 24-hour accuracy-drop comparison requires server-issued historical receipts and was not exercised on the freshly emptied tenants. The feedback tests measured a preference shift after open-gate corrections and preserved the verified count on closed-gate reviews. They do not establish a population-level accuracy lift. Propagation supplied a factor to a subsequently scored target receipt. The chain verification itself did not create a target receipt. Feature discovery used published OpenAPI operations.

## Evidence and cleanup

- [API tests](jm_v36_api_tests.py) · [API run and rerun output](api_test_results.txt)
- [Chromium tests](jm_v36_browser_tests.py) · [Browser run and rerun output](browser_test_results.txt)
- [Screenshot directory](screenshots/) contains 45 JPEGs named by case ID and scenario. Verified each JPEG and matched its ID to the 45 collected browser cases.
- Pytest collected 138 cases. Mypy passed on all four external Python modules and on the production feedback router. Git whitespace checks passed.
- The final cleanup listed zero spaces under each of KEY_1, KEY_2, KEY_3, and KEY_4. The API module also checked empty inventories for its fresh registrations. Test accounts remain registered. No demo-tenant space was modified. Final authenticated deep health returned 200 `ok` on the same successful deployment.

To reproduce, supply `JM_TEST_BASE_URL` with the Railway `/jm` base, `JM_TEST_KEY_1` through `JM_TEST_KEY_4`, and `JM_DEMO_KEY` through the environment. Start with empty dedicated tenants and run the two modules serially with `python -m pytest <module> -v --timeout=300`. Each suite releases the spaces it creates.
