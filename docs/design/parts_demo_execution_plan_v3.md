# Parts Intelligence demo | Execution plan v3

Build the dealership buyer's frontend on the running S2P service. Its first useful interaction is opening the three waiting rotor ROs and seeing which source can keep the promise. Its proof is the same receipt visible at issue, verification, supplier history and performance. [Design and acceptance examples](parts_intelligence_design_v4.md)

| Work order | Depends on | Model / reasoning | Time box | New test functions | Cumulative |
|---|---|---|---|---:|---:|
| P0a · Foundation, COMPLETE | S2P `b5e76f4`, verified in JM `b20cbac` | astra / high | complete | 8 passed | 8 |
| P0b · Preview and evidence projections | P0a SQLite ledger and four mounted routes | astra / high | 4 h | 8 | 16 |
| P1 · Frontend shell and Dashboard | P0b API and seed manifest | astra / high | 2–4 h | 8 | 24 |
| P2 · Order Triage and Supplier Intel | P1 shell, P0a issue/verify and P0b entity contracts | sol / high | 3–4 h | 8 | 32 |
| P3 · Evidence, Inventory and Performance | P2 issued and verified receipt | astra / high | 3–4 h | 8 | 40 |
| P4 · Tour, distribution and release | All six tabs and nine cards | sol / high | 2–4 h | 10 | 50 |
| Release · Railway Option A | P4 and cloud build context | sol / high | 2–4 h | deployment smoke | 50 |
| Future · Option B qualification | Standalone Railway AGE test service | astra / high | 2–4 h | database and integration smoke | 50 |

Paths below start at the named repository. Each prompt ends with updated `jm-service/docs/session_state.md`, actual test counts, checks run, dependency revisions and any blockers. Follow the section 7 commit protocol for the work owned by that prompt in each edited repository. Test counts refer to distinct functions. A second viewport adds coverage to the same function.

## P0a — Backend foundation · COMPLETE

S2P `b5e76f4` implemented the (6,4,5) parts scorer, five fixtures, SQLite receipts and POST score/verify plus GET gate/health. Verification is recorded in `jm-service@b20cbac`. The 30-order replay gave 29 confirmations, one override and one learning update. Brakes opened with 20 finals and 95% agreement. Each other category had two finals. Receipt replay, gate state, entity offset and learned probabilities survived restart. Eight parts tests and 125 targeted invoice regressions passed. All 26 full-suite failures reproduced before P0a.

## P0b — Complete read projections and seed orchestration

**Model and dependency.** astra / high, backend only, after P0a. The local SQLite demo can proceed independently of production AGE qualification.

**Read first.** Read `jm-service/docs/session_state.md`, design v4 §§3–9 and the P0a verification record. In `s2p-copilot` read `backend/app/domains/parts/scorer.py` and trace the `decisions`, `finals` and `model` tables, write transaction, checkpoint restore, gate query and supplier residual query. Then read the parts config, mounted parts router, invoice preview router, five parts fixtures and `backend/tests/test_parts_{config,score}.py`. Run the eight existing tests against a disposable file.

**Build.** Implement dashboard/orders/suppliers/inventory/evidence/performance previews and scoped supplier entity reads from the ledger and catalog. Add quote eligibility, seed progress, historical cohorts and donor provenance from design §6. Keep the 30-order baseline independent of historical cohorts. Use stable issue keys and evidence IDs with the implemented POST score/verify contracts. Capture final-label and money denominators separately. Provide a read-only manifest or protected adapter for pending orders, partial receipts and resumed seed operations. Verify any added policy hold against actual learning behavior.

**Add eight backend functions.** Cover (1) six dashboard categories and read-only GETs, (2) partial seed resume plus the reference gate distribution, (3) fitment/warranty exclusions and eligible quotes, (4) supplier offset, deterioration and zero-history display, (5) scoped donor context with zero inherited local finals, (6) aging/core pagination and dollar reconciliation, (7) chronological evidence with cold/learned pairs and partial windows, (8) editable economics including reversals and zero adoption.

**Verify.** From `s2p-copilot/backend`, run `python -m pytest tests -q -k parts` and the P0a score/preview/composite-gate regressions. On port 8002 issue and verify through HTTP, restart against the same SQLite file, and read back the receipt, revision, gate and supplier context. Read every preview twice and check the issuance count. Expect 16 cumulative parts tests. Record contracts, actual totals, source revisions and restart results in session state and run `git diff --check`.

## P1 — Frontend shell and Dashboard

**Model and dependency.** astra / high. Start from P0b's runnable service and frozen API examples.

**Read first.** Read `jm-service/docs/session_state.md`, design v4 §§3, 5 and 6, `experiments/cdk/cdk_demo.html`, `tests/cdk/test_cdk_demo_e2e.py` and P0a/P0b parts routers and models. Start the disposable instance and inspect dashboard and orders before creating the page.

**Build.** Create `jm-service/experiments/cdk/parts_demo.html` with the six named tabs, keyboard navigation, dark preference/toggle and responsive layout. Configure the backend origin (development default localhost:8002, HTTPS proxy for hosting). Dashboard opens the shortage order and shows six local gates, stock at cost, flagged count and as-of date from `/api/parts/preview/dashboard`. Seed through `/api/parts/score` and `/api/parts/verify` from the server manifest. Use server progress and stable line keys. Distinguish first load, partial seed, resuming, empty results and service unavailable.

**Add eight functions** in `jm-service/tests/cdk/test_parts_demo.py`. Cover (1) six accessible tabs, (2) configurable origin and real dashboard response, (3) exactly 30 persisted seed decisions with the six-category distribution, (4) refresh and concurrent tabs leave counts unchanged, (5) interruption and resumable retry, (6) dashboard metrics reconcile to the API, (7) shortage opens the correct order context, (8) backend unavailable state followed by successful recovery. Drive normal flows with Playwright against the running service. Use a disposable service stop/start or transport failure only for the outage case.

**Verify.** From `jm-service`, run `python -m pytest tests/cdk/test_parts_demo.py -q` with the P0b service and the frontend on distinct local origins. Validate the HTML structure, inspect CORS and reconcile seed counts after a hard refresh. Open the page at 375 and 1440 px. Run `git diff --check`. Expect 24 cumulative functions.

## P2 — Order Triage and Supplier Intel

**Model and dependency.** sol / high. Requires the P1 shell and P0a score/verify and P0b entity reads.

**Read first.** Read `jm-service/docs/session_state.md`, design v4 cards 1–4, 6 and 8, the P1 page/tests and the P0a score/verify models and the P0b order, supplier and entity response models. Inspect the roster and an order with multiple dated quotes on the running service.

**Build.** Complete Dashboard→Order Triage for the Monday rush. Show comparable quotes, raw/normalized factors, gate reason, eligibility and customer-pay/fleet policy. Preview without issuing, submit one `/api/parts/score`, render the returned receipt and preserve it across tabs. Keep buyer choice and mature evidence independent. Supplier Intel compares the same SKU/route using `/api/parts/preview/suppliers` and `/api/parts/entity/{supplier_id}`. Show donor scope, local observations, actual offset and order-15 deterioration. Make the acquisition, OEM and fleet-pricing cards reachable.

**Add eight Playwright functions.** (1) Same pads, retail/fleet switch reproduces the two cost rankings, (2) three Monday quotes and a single issued receipt, (3) portal eligibility and mandatory OEM warranty sourcing, (4) one mature outcome joins to the issued receipt and keeps the executed action, (5) 38/40 → 41/50 on PO 15 opens supplier review, (6) comparable supplier offsets and zero-history state, (7) seven authorized donors with zero initial local finals on Store #7, (8) 200 filters/month shows $300 versus $400 monthly gross under the stated quotes.

**Verify.** Run `python -m pytest tests/cdk/test_parts_demo.py -q` from `jm-service` against the real S2P demo service. Follow one decision into its supplier read-back. Assert retries reuse the original receipt and historical cohort selection preserves local counts. Check v4's six relevant cards line by line. Run `git diff --check`. Expect 32 cumulative functions.

## P3 — Evidence, Inventory and Performance

**Model and dependency.** astra / high. Requires a P2 receipt and the P0b evidence, inventory and performance projections.

**Read first.** Read `jm-service/docs/session_state.md`, design v4 §§3–8, the P2 page/tests and the P0b preview schemas. Locate the original score, its independent final and the fixture records representing the aged stock and unposted cores.

**Build.** Add the Evidence drill-down from `/api/parts/preview/evidence`, including gate, verdict, learning applied and reason. Show the filter-surge watch and real category state. Use `/api/parts/preview/inventory` for aging buckets, disposition proposals, core due dates, unposted exposure and ledger drill-down. Consume `/api/parts/preview/performance` for paired JEV, rolling/cumulative accuracy and editable five-store economics. Display modeled opportunity and posted credit with their own units and provenance.

**Add eight Playwright functions.** (1) Issue→evidence drill-down with actual revision or hold reason, (2) filter-surge watch with thin local support, (3) 340 aging lines tie to $47,000 with age and days supply separate, (4) disposition mix reconciles to $24,600 potential proceeds, (5) 23 cores tie to $2,760 exposure and the example's 18 posted credits to $2,160, (6) cumulative and partial/full rolling windows with dates and counts, (7) paired JEV coverage, correct percentage-point unit and empty result, (8) five-store economics reproduce $75,381.84/year and $114,476.40 one-time, with zero-adoption sensitivity.

**Verify.** Run `python -m pytest tests/cdk/test_parts_demo.py -q` from `jm-service`. Compare chart/table numerators to persisted final receipts. Reconcile one credit and its underlying AP event across Inventory, Evidence and Performance. Test first-load and historical cohorts individually. Run `git diff --check`. Expect 40 cumulative functions.

## P4 — Guided tour, publication links and release checks

**Model and dependency.** sol / high. Requires all six working tabs, nine scenario cards and the port-8002 service.

**Read first.** Read `jm-service/docs/session_state.md`, design v4 §§4, 6–8, `experiments/cdk/parts_demo.html`, its browser tests and the CDK companion. Locate the canonical fixed-ops/CDK landing pages and video brief using the current session handoff. Check the intended public HTTPS S2P origin/proxy and deployment owner's configuration.

**Build.** Implement the seven stops in the exact §6 order with Next, Back, End, Escape and focus restoration. Make all nine cards independently selectable. Add reciprocal scheduling/parts links, FO-06 brake pads, FO-07 retained buyer knowledge and the CDK-12 parts entry. Update the video brief with a 45-second scene 6B showing a pay-type switch, supplier evidence and the local gate. Capture from a labeled S2P-backed scenario. Complete responsive layouts, accessible chart tables, reduced motion and dark mode. Keep the frontend asset under 45,000 uncompressed UTF-8 bytes.

**Add ten functions**, at least eight browser-driven. Cover (1) seven tour targets in order, (2) backward navigation and Finish only on stop 7, (3) dismissal and focus restore, (4) all nine direct story entries, (5) reachable controls without body overflow at 375×812, (6) light/dark status legibility, (7) keyboard and reduced motion, (8) reciprocal navigation and linked page resolution, (9) byte budget plus HTML IDs/references, (10) end-to-end issue→verify→entity→evidence→performance with no page errors and no extra issued decisions from tour navigation.

**Verify.** Run `python -m pytest tests/cdk/test_parts_demo.py tests/cdk/test_cdk_demo_e2e.py -q` in `jm-service` and the P0a/P0b parts and invoice regressions in S2P. Walk the seven stops against the service at 1440×900 and 375×812. Verify browser data requests terminate at the configured S2P origin and a hosted page never silently selects visitor loopback. Check all nine cards against v4's review table. Measure bytes on disk, run `git diff --check` in each edited repository and report actual test counts and release dependencies. Target 50 distinct tests, including 34 frontend checks.

## After P4 — Release the HF demo with Railway Option A

**Model and dependency.** sol / high, after the P4 browser pass. Read design v4 §9, session state, the existing S2P Dockerfile and the release build's graph policy. Use Railway's cloud builder with the common parent of the four source directories. Select the existing Dockerfile, mount the S2P volume at `/var/lib/parts`, apply Option A variables and target port 8002. Configure the HF document's actual origin in CORS and use the Railway HTTPS origin for API calls.

**Release acceptance.** Require readiness, real browser preflight and successful issue/verify. On a fresh volume reconcile the 30 receipts, 29 confirmations, one override and one learning update. Display brakes OPEN and five categories collecting. Restart/redeploy on the same volume and repeat the receipt, gate, revision and entity read-back in §9. Check the invoice queue and a 375px HF walkthrough. Record the service revision and observed results before publishing the demo entry.

## Future verification — Qualify Railway Option B

**Model and dependency.** astra / high. Read design v4 §9 and the SDK production graph checks. Deploy the Railway Apache AGE template as a separate test service in the cloud. Follow §9's extension/version, Cypher create/read and restart-persistence checks. Record the outcome independently of the Option A release. Once the parts domain and canonical graph binding are authorized, test the S2P connection, donor traversal, access scoping, receipt-to-graph reconciliation and unchanged local gate counts. Promote only after these checks pass.
