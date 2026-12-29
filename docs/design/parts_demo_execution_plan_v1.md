# Parts Intelligence demo | Execution plan v1

**Four independently assignable sessions, 2–4 hours each.** Run P1 → P2 → P3 → P4 on the same checkout. Each work order ends with working software, tests and a session-state entry. The deliverable is one self-contained `experiments/cdk/parts_demo.html`. Test code and fixtures used only for testing may live outside the shipped file.

The design of record is [Parts Intelligence v2](parts_intelligence_design_v2.md). Its nine cards passed the scenario review before this plan was written. Scenario numbers, evidence definitions, money formulas and supplier/part counts refer to that version. Use the CDK scheduling demo as the navigation companion. Keep the dealer workday, receipts and decisions front and center.

| Session | Model / reasoning | Owner of the deliverable | Added test functions | Cumulative |
|---|---|---|---:|---:|
| P1 | astra / high | Runtime, fixtures, API and Dashboard | 8 | 8 |
| P2 | sol / high | Buyer journey and supplier intelligence | 8 | 16 |
| P3 | astra / high | Evidence, inventory and financial attribution | 8 | 24 |
| P4 | sol / high | Tour, accessibility, distribution and release checks | 10 | 34 |

Counts are acceptance targets for distinct pytest functions. Browser matrices may produce more cases. By P4, at least 24 of the 34 functions must drive Chromium through Playwright. Count live-service checks separately from offline tests; report skipped checks with their reason. Each session owns the listed features and may repair regressions it introduces. Deploying or submitting real dealer orders is outside these work orders.

## Prompt P1 — Foundation, Dashboard and live JM adapter

**Model and time.** astra, high reasoning, 3–4 hours.

**Pre-checks.** From jm-service read `docs/session_state.md`, `docs/design/parts_intelligence_design_v2.md` (especially §§3, 5–7), `experiments/cdk/cdk_demo.html`, `experiments/je-demo/je_quickstart.py`, `hosted/jm_hosted/models/__init__.py`, `scoring/gate.py` under that package and its routers for spaces, score, verify, entity memory, accuracy history and JEV. Inspect `tests/cdk/test_static_screens.py`, `experiments/cdk/live_adapter_test.py` and the installed browser-test pattern. Check the existing demo files and working tree before editing.

**Build.** Create the single-file shell with six labeled tabs, steel-blue tokens, OS and manual dark mode, responsive layout and accessible tab/panel associations. Dashboard must be usable on first paint. Show the three-bay rotor shortage, six gate rows, top flags and inventory snapshot. Build keyboard navigation and the shared selected-order state. P2 and P3 own the remaining panel bodies.

Embed the 12 fictional suppliers, 30 priceable SKU records, scoped entity keys, dated quotes and immutable outcome fixtures from v2. The local rehearsal has 30 dated orders; its mode badge is always visible. Implement connect, create/reuse, idempotent score, receipt-bound verify, gate, JEV and the read helpers. Support a browser refresh between issue and verify, reconnect without creating another space, tab contention, 401, feature-denied 403, 429 with Retry-After, network failure and user cancellation. Use session memory for the key, scoped nonsecret progress for resume and a unique demo-instance name for read-back. Only an explicitly connected demo space receives synthetic writes. The first connected load seeds 20 brakes plus two orders in each remaining category. Read actual responses and release the UI while seeding.

**Tests and verification.** Start `tests/cdk/test_parts_demo.py` with a disposable loopback static server, session-isolated browser storage and observable requests. Eight functions: (1) valid shell, unique IDs and six switchable panels, (2) 12 suppliers/30 SKUs/30 seed orders and category counts, (3) instant keyless dashboard, (4) connect/create and correct score header/payload, (5) 30 independent issued receipts and 30 matching finalizations, (6) interrupted seed resumes with the same receipt/key, (7) simultaneous tabs or reloads avoid duplicate issuance, (8) visible retry/denied states and no key in persistent storage. Keep at least five as Playwright flows. Validate HTML using the repo's validator or an HTML5 parser and verify that the shipped file makes no asset/CDN requests.

Run `python -m pytest tests/cdk/test_parts_demo.py -q --timeout=120` and `git diff --check`. Additionally run a real create → score → verify → gate → JEV cycle against a disposable local hosted service or an authorized demo tenant. Record status, receipt counts, gate and availability of paid reads. Test doubles cover fault injection only. If credentials prevent a remote check, run the local HTTP smoke and record which environment passed. Target ≤20,000 shipped bytes at handoff. Append the fixture version, seed manifest format, test counts and remaining panels to `docs/session_state.md`.

## Prompt P2 — Order Triage and Supplier Intel

**Model and time.** sol, high reasoning, 3–4 hours.

**Pre-checks.** Read `docs/session_state.md`, `docs/design/parts_intelligence_design_v2.md` §§2–6 and the P1 implementation in `experiments/cdk/parts_demo.html` and `tests/cdk/test_parts_demo.py`. Inspect `hosted/jm_hosted/entity_memory.py`, its router and the P1 live smoke result. Re-run the eight P1 checks. Use P1's adapter, instance identity and shared selection.

**Build.** Open Dashboard's flagged order directly in Order Triage. Provide part, quantity, customer/pay type, quote validity, three dated quotes, eligibility reasons, five raw/normalized factor values and the proposed action. Make Score, buyer review and outcome verification separate interactions. Hold preview alternatives locally; only the selected order gets a receipt. Show why a retail/fleet toggle changes costs without changing the SKU. Implement cards 1, 2, 3, 4, 6 and 8. Use the Monday rush calculation, OEM-only warranty policy, matured quality comparison and actual realized-volume pricing from v2.

In Supplier Intel compare two vendors on the same application and route. Show the order-15 drop with denominators, the new vendor's zero local count, and group context from seven distinct donor rooftops. The receiving space keeps its own gate. Display entity count/offset when available. The cross-store demonstration uses labeled replay data. Implement cold start, missing history and inadequate support as legitimate outcomes. A positive receipt or a buyer pressing Accept does not by itself verify delivery quality.

**Tests and verification.** Add eight Playwright functions: (1) retail versus fleet expected-cost switch, (2) three eligible-source quotes with only one issue and Monday rush arithmetic, (3) warranty alternate suppression and customer-pay comparison, (4) verify uses actual matured outcome and preserves receipt identity, (5) the 38/40 → 41/50 drop on PO 15 opens review independently of gate status, (6) compare suppliers and display a real offset or explicit zero-history state, (7) Store #7 sees seven donor sources, zero local support and a closed local gate, (8) fleet quote changes from $300 to $400 monthly gross at 200 units. Include inadequate-fitment and unavailable-entity assertions in these flows.

Run the cumulative suite (16 functions), a connected score/verify/inspection using the P1 smoke and `git diff --check`. Check the same receipt in Order Triage and its linked supplier. Record any divergence between a returned live action and the scripted replay. Target ≤30,000 bytes. Append results and links to the implemented cards to `docs/session_state.md`.

## Prompt P3 — Evidence, Inventory and Performance

**Model and time.** astra, high reasoning, 3–4 hours.

**Pre-checks.** Read `docs/session_state.md`, `docs/design/parts_intelligence_design_v2.md` §§3–8, `experiments/cdk/parts_demo.html`, `tests/cdk/test_parts_demo.py` and the hosted gate, accuracy-history, JEV and entity-memory response models. Run the 16 existing checks. Locate P2's receipt/action mapping before adding any disposition controls.

**Build.** Complete the remaining three tabs. Evidence displays local category support, open/closed status, evidence basis, score→verification trail, learned flag and revision. Scenario 9 shows a changed filter mix, a watch and a distinct category-gate decision. Read actual verification-count history and paired JEV in live mode. Support partial rolling windows and null paired metrics.

Implement inventory cards 5 and 7. Keep age since last sale separate from forward days supply. Include line-level return eligibility, supplier allowance, seasonal hold, write-off approval and linkable outcomes. Generate the 340-line aging pool deterministically from compact seeds. Keep all 23 cores independently identifiable through manifest and credit. In Performance, implement the §7 editable five-store model, reconcile at unrounded precision, and display posted, reversed and projected entries separately. Add the simulated fixture ledger, accessible table view, live/replay labels and all six complete navigation destinations.

**Tests and verification.** Add eight functions, at least six driven by Playwright: (1) open/closed category evidence and learned flag from the receipt, (2) filter watch with unchanged independent category gates, (3) rolling partial window/cumulative toggle and null JEV coverage, (4) all four dispositions reconcile to 340 lines/$47,000 and human approval, (5) 14-day core escalation plus partial recovery and credit deduplication, (6) five-store base case and 1% sensitivity, (7) no backfill means zero capacity gain and an internal transfer earns zero group cash, (8) all six tabs handle empty, partial and populated data with correct source labels. Recalculate at least one item in each financial table outside the UI. Expected base-case totals are $17,171,460 annual spend, $75,381.84 recurring opportunity and $114,476.40 separately in one-time inventory opportunity.

Run the 24-function suite, read one live gate/history/JEV response and compare with the visible values, then run `git diff --check`. Target ≤40,000 bytes. Record the measured size, test counts and financial reconciliation in `docs/session_state.md`.

## Prompt P4 — Guided tour, publishing surfaces and release verification

**Model and time.** sol, high reasoning, 2–4 hours.

**Pre-checks.** Read `docs/session_state.md`, `docs/design/parts_intelligence_design_v2.md`, all of `experiments/cdk/parts_demo.html`, its tests, the scheduling demo and current published landing-page/source manifests. Run the 24 P1–P3 functions. Locate canonical editorial sources before editing. V1 names `fixedops_landing_v5.html`, `cdk_landing_v16.html` and `fixedops_video_brief_v3.md`. This checkout contains `experiments/cdk/cdk_landing_v10.html`; the wider workspace includes `../rgi-site/research/fixedops.html` and `../rgi-video-production/rgi_fixedops_video_brief_v3.md`. Confirm the published source/version mapping and relative destination URL. Record missing or separately owned targets, complete the independent changes, and avoid editing generated copies.

**Build.** Implement the seven stops in §6 with Back, Next, End, Escape, focus return and an explicit finish. Guided navigation must not transmit a PO or silently seed live data. Keep independent entry links for all nine cards. Add reciprocal scheduling/parts links, the two fixed-ops landing stories (FO-06 brake pad and FO-07 retained buyer knowledge), and a CDK-12 parts entry. Update the canonical video brief with a 45-second scene 6B showing the pay-type switch, supplier evidence and the gate. Verify the scene can be shot against the finished UI. Use a clearly labeled replay when recording.

Complete the responsive and keyboard pass at 375×812 and 1440×900 in light and dark. Include desktop/mobile accessible tab names, reduced-motion support, chart tables and no document overflow. Keep the file hand-editable and use compact generated fixtures to meet the byte cap.

**Tests and verification.** Add ten functions (at least eight Playwright): (1) all seven stop titles and target tabs in order, (2) Back/Next and Finish only on stop seven, (3) Escape/dismiss/focus restore, (4) unguided access to all nine stories, (5) narrow layout and reachability, (6) dark/light contrast and semantic status labels, (7) keyboard tab and reduced-motion walkthrough, (8) reciprocal page navigation and canonical site links, (9) UTF-8 bytes strictly below 45,000 plus HTML references/IDs, (10) full score→verify→evidence→performance journey and zero page errors. Expected total 34 distinct functions, at least 24 browser-driven. Run the cumulative suite and the existing CDK landing/scheduling navigation tests affected by links. Run the P1 live smoke again. Test link resolution from the intended directory/mount, including sibling-site links served from their own origin.

Measure the shipped file with `python -c "from pathlib import Path; p=Path('experiments/cdk/parts_demo.html'); print(p.stat().st_size); assert p.stat().st_size < 45000"`. Run `git diff --check` in each edited repository. Read every card against the nine-part quality checklist in the request. Append final source paths, bytes, counts, tested viewports, smoke environment, any unresolved publication inputs and the next release step to `docs/session_state.md`.
