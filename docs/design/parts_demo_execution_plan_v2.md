# Parts Intelligence demo | Execution plan v2

Build the dealership buyer's frontend on the running S2P service. Its first useful interaction is opening the three waiting rotor ROs and seeing which source can keep the promise. Its proof is the same receipt visible at issue, verification, supplier history and performance. [Design and acceptance examples](parts_intelligence_design_v3.md)

| Work order | Depends on | Model / reasoning | Time box | New test functions | Cumulative |
|---|---|---|---|---:|---:|
| P0 · S2P backend extensions | Existing S2P and SDK checkouts | astra / high | 4 h | 16 | 16 |
| P1 · Frontend shell and Dashboard | P0 API and seed manifest | astra / high | 2–4 h | 8 | 24 |
| P2 · Order Triage and Supplier Intel | P1 shell, P0 issue/outcome/entity contracts | sol / high | 3–4 h | 8 | 32 |
| P3 · Evidence, Inventory and Performance | P2 issued and verified receipt | astra / high | 3–4 h | 8 | 40 |
| P4 · Tour, distribution and release | All six tabs and nine cards | sol / high | 2–4 h | 10 | 50 |

Paths below start at the named repository. Each prompt ends with updated `jm-service/docs/session_state.md`, actual test counts, checks run, dependency revisions and any blockers. Follow the section 7 commit protocol for the work owned by that prompt in each edited repository. Test counts refer to distinct functions. A second viewport adds coverage to the same function.

## P0 — S2P backend extensions

**Model and dependency.** astra / high. Backend only. Complete the API and an HTTP score→outcome→inspection smoke before handing the contract to P1.

**Read first.** Read `jm-service/docs/session_state.md` and design v3 §§3–7. In `s2p-copilot`, read `backend/app/main.py`, `domains/s2p/config.py`, `routers/s2p.py`, `routers/s2p_preview.py`, and `framework/{composite_gate,intervention_controls,audit}.py` (last three directories under `backend/app`). Inspect supplier profile services, all three S2P fixture files and `backend/tests/conftest.py`. In `copilot-sdk`, read `copilot_sdk/scoring/scorer.py`, the graph-store interface, `backend/{scoring_router,conservation_router}.py` under `copilot_sdk` and the DecisionStore migration design. Record current invoice dimensions, route behavior and regression commands.

**Build.**

1. Add `PartsIntelligenceConfig`, ordered 6×4×5 preset, 4:1 penalty, loader and independent parts scorer/provider in the S2P app. Inject scoped graph, mutable controls, audit and entity projections. Parameterize invoice-specific action validation and protected action with backward-compatible defaults. Confirm the learn path actually uses the parts CSM and local evidence when mutating centroids.
2. Add exactly the five fixtures specified in v3 under `s2p-copilot/data/`. Include the 30-SKU catalog with the order manifest. Validate foreign keys, counts, time order, cost totals and input ranges. Put the historical cohorts and dated outcomes needed for all nine cards in these versioned fixtures. Materialize their history under separate authorized scopes.
3. Mount score/outcome and dashboard/orders/suppliers/inventory/evidence/performance previews plus entity reads under `/api/parts`. Implement the request and result tables in §6, read-only projections, seed resume and evidence uniqueness. Preserve the independently executed action on overrides. Bind learned/cold predictions at issue. Use distinct authorization for donor summaries. Support the full demo with the dealership's purchasing channel closed to writes.
4. Build the parts projections for 14-day cores, aged dispositions, verified-count accuracy, paired JEV and editable economics. Expose numerator, denominator, dollars, UTC times, source and as-of date. Provide a disposable graph-backed development/test instance with reproducible startup and reset instructions in the session handoff.

**Add 16 backend tests** in `backend/tests/test_parts_*.py`. Cover (1) ordered axes, preset and 120 finite coordinates, (2) all fixture counts, references and money reconciliation, (3) thirty real score calls with resulting graph records, (4) replay/conflict/concurrent issuance, (5) pending→final and actual override evidence, (6) duplicate final and interrupted-write recovery, (7) closed gate observes finals and leaves centroids intact, (8) passing local support/conservation allows a real update and manual freeze prevents it, (9) donor/local and invoice/parts isolation, (10) supplier offset and restart recovery, (11) invalid fitment, warranty and missing quotes, (12) six dashboard categories, manifest resume and side-effect-free GETs, (13) supplier comparison, declining history and unknown entity, (14) inventory/core pagination and posted totals, (15) evidence links, chronological partial windows and paired JEV including empty sets, (16) sensitivity calculations, attribution exclusions and zero adoption.

**Verify.** From `s2p-copilot/backend` run `python -m pytest tests -q -k parts`, then `python -m pytest tests/test_s2p_score_endpoint.py tests/test_s2p_preview.py tests/test_composite_gate.py tests/test_intervention_controls.py -q`. Repeat the affected SDK tests if a shared constructor or provider changes. With a disposable persistent graph, start the app on port 8002 using its development profile. Inspect OpenAPI and perform one HTTP issue, outcome and evidence read. Restart and read back the same receipt, entity count and revision. Record routes, local startup command, schema examples and test totals. Run `git diff --check` in each edited repo.

## P1 — Frontend shell and Dashboard

**Model and dependency.** astra / high. Start from P0's runnable service and frozen API examples.

**Read first.** Read `jm-service/docs/session_state.md`, design v3 §§3, 5 and 6, `experiments/cdk/cdk_demo.html`, `tests/cdk/test_cdk_demo_e2e.py` and P0's parts router/models. Start the disposable instance and inspect dashboard and orders before creating the page.

**Build.** Create `jm-service/experiments/cdk/parts_demo.html` with the six named tabs, keyboard navigation, dark preference/toggle and responsive layout. Configure the backend origin (development default localhost:8002, HTTPS proxy for hosting). Dashboard opens the shortage order and shows six local gates, stock at cost, flagged count and as-of date from `/api/parts/preview/dashboard`. Seed through `/api/parts/score` and `/api/parts/outcome` from the server manifest. Use server progress and stable line keys. Distinguish first load, partial seed, resuming, empty results and service unavailable.

**Add eight functions** in `jm-service/tests/cdk/test_parts_demo.py`. Cover (1) six accessible tabs, (2) configurable origin and real dashboard response, (3) exactly 30 persisted seed decisions with the six-category distribution, (4) refresh and concurrent tabs leave counts unchanged, (5) interruption and resumable retry, (6) dashboard metrics reconcile to the API, (7) shortage opens the correct order context, (8) backend unavailable state followed by successful recovery. Drive normal flows with Playwright against the running service. Use a disposable service stop/start or transport failure only for the outage case.

**Verify.** From `jm-service`, run `python -m pytest tests/cdk/test_parts_demo.py -q` with the P0 service and the frontend on distinct local origins. Validate the HTML structure, inspect CORS and reconcile seed counts after a hard refresh. Open the page at 375 and 1440 px. Run `git diff --check`. Expect 24 cumulative functions.

## P2 — Order Triage and Supplier Intel

**Model and dependency.** sol / high. Requires the P1 shell and P0 score, outcome and entity reads.

**Read first.** Read `jm-service/docs/session_state.md`, design v3 cards 1–4, 6 and 8, the P1 page/tests and the P0 score/outcome, orders, suppliers and entity response models. Inspect the roster and an order with multiple dated quotes on the running service.

**Build.** Complete Dashboard→Order Triage for the Monday rush. Show comparable quotes, raw/normalized factors, gate reason, eligibility and customer-pay/fleet policy. Preview without issuing, submit one `/api/parts/score`, render the returned receipt and preserve it across tabs. Keep buyer choice and mature evidence independent. Supplier Intel compares the same SKU/route using `/api/parts/preview/suppliers` and `/api/parts/entity/{supplier_id}`. Show donor scope, local observations, actual offset and order-15 deterioration. Make the acquisition, OEM and fleet-pricing cards reachable.

**Add eight Playwright functions.** (1) Same pads, retail/fleet switch reproduces the two cost rankings, (2) three Monday quotes and a single issued receipt, (3) portal eligibility and mandatory OEM warranty sourcing, (4) one mature outcome joins to the issued receipt and keeps the executed action, (5) 38/40 → 41/50 on PO 15 opens supplier review, (6) comparable supplier offsets and zero-history state, (7) seven authorized donors with zero initial local finals on Store #7, (8) 200 filters/month shows $300 versus $400 monthly gross under the stated quotes.

**Verify.** Run `python -m pytest tests/cdk/test_parts_demo.py -q` from `jm-service` against the real S2P demo service. Follow one decision into its supplier read-back. Assert retries reuse the original receipt and historical cohort selection preserves local counts. Check v3's six relevant cards line by line. Run `git diff --check`. Expect 32 cumulative functions.

## P3 — Evidence, Inventory and Performance

**Model and dependency.** astra / high. Requires a P2 receipt and the P0 evidence, inventory and performance projections.

**Read first.** Read `jm-service/docs/session_state.md`, design v3 §§3–8, the P2 page/tests and the P0 preview schemas. Locate the original score, its independent final and the fixture records representing the aged stock and unposted cores.

**Build.** Add the Evidence drill-down from `/api/parts/preview/evidence`, including gate, verdict, learning applied and reason. Show the filter-surge watch and real category state. Use `/api/parts/preview/inventory` for aging buckets, disposition proposals, core due dates, unposted exposure and ledger drill-down. Consume `/api/parts/preview/performance` for paired JEV, rolling/cumulative accuracy and editable five-store economics. Display modeled opportunity and posted credit with their own units and provenance.

**Add eight Playwright functions.** (1) Issue→evidence drill-down with actual revision or hold reason, (2) filter-surge watch with thin local support, (3) 340 aging lines tie to $47,000 with age and days supply separate, (4) disposition mix reconciles to $24,600 potential proceeds, (5) 23 cores tie to $2,760 exposure and the example's 18 posted credits to $2,160, (6) cumulative and partial/full rolling windows with dates and counts, (7) paired JEV coverage, correct percentage-point unit and empty result, (8) five-store economics reproduce $75,381.84/year and $114,476.40 one-time, with zero-adoption sensitivity.

**Verify.** Run `python -m pytest tests/cdk/test_parts_demo.py -q` from `jm-service`. Compare chart/table numerators to persisted final receipts. Reconcile one credit and its underlying AP event across Inventory, Evidence and Performance. Test first-load and historical cohorts individually. Run `git diff --check`. Expect 40 cumulative functions.

## P4 — Guided tour, publication links and release checks

**Model and dependency.** sol / high. Requires all six working tabs, nine scenario cards and the port-8002 service.

**Read first.** Read `jm-service/docs/session_state.md`, design v3 §§4, 6–8, `experiments/cdk/parts_demo.html`, its browser tests and the CDK companion. Locate the canonical fixed-ops/CDK landing pages and video brief using the current session handoff. Check the intended public HTTPS S2P origin/proxy and deployment owner's configuration.

**Build.** Implement the seven stops in the exact §6 order with Next, Back, End, Escape and focus restoration. Make all nine cards independently selectable. Add reciprocal scheduling/parts links, FO-06 brake pads, FO-07 retained buyer knowledge and the CDK-12 parts entry. Update the video brief with a 45-second scene 6B showing a pay-type switch, supplier evidence and the local gate. Capture from a labeled S2P-backed scenario. Complete responsive layouts, accessible chart tables, reduced motion and dark mode. Keep the frontend asset under 45,000 uncompressed UTF-8 bytes.

**Add ten functions**, at least eight browser-driven. Cover (1) seven tour targets in order, (2) backward navigation and Finish only on stop 7, (3) dismissal and focus restore, (4) all nine direct story entries, (5) reachable controls without body overflow at 375×812, (6) light/dark status legibility, (7) keyboard and reduced motion, (8) reciprocal navigation and linked page resolution, (9) byte budget plus HTML IDs/references, (10) end-to-end issue→verify→entity→evidence→performance with no page errors and no extra issued decisions from tour navigation.

**Verify.** Run `python -m pytest tests/cdk/test_parts_demo.py tests/cdk/test_cdk_demo_e2e.py -q` in `jm-service` and P0's parts and invoice regressions in S2P. Walk the seven stops against the service at 1440×900 and 375×812. Verify browser data requests terminate at the configured S2P origin and a hosted page never silently selects visitor loopback. Check all nine cards against v3's review table. Measure bytes on disk, run `git diff --check` in each edited repository and report actual test counts and release dependencies. Target 50 distinct tests, including 34 frontend checks.
