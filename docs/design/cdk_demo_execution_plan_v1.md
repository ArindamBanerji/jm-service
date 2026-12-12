# CDK Fixed Operations demo — prompt-by-prompt execution plan v1

Dispatch these six tickets from `jm-service`. The [design](cdk_demo_design_v1.md) defines the contracts, expected values and evidence policy. The [scenario catalog](cdk_demo_scenarios_complete_v1.md) supplies the scripts. Complete scenario work inside `experiments/cdk/` and `tests/cdk/`. Each ticket records its results in session state. Hosted JM, the CDK archive and Trmeric are upstream dependencies.

| Prompt | Model / effort | Dependency | Days | New Python | New Playwright |
|---|---|---|---:|---:|---:|
| CDK-D01 · Contracts and deterministic fixtures | Astra / high | Start | 2 | 5 | 0 |
| CDK-D02 · Acquisition, diagnosis and recall experiments | Astra / high | CDK-D01 | 3 | 6 | 0 |
| CDK-D03 · Holdout ledger and parts preparation experiments | Astra / high | CDK-D01 | 2 | 5 | 0 |
| CDK-D04 · Hosted adapter and live event delivery | Astra / high | CDK-D01 | 2 | 6 | 0 |
| CDK-D05 · Static export, overview and five scenario screens | Luna / high | CDK-D02, CDK-D03 | 3 | 1 | 15 |
| CDK-D06 · Integration and release qualification | Astra / high | CDK-D04, CDK-D05 | 1 | 2 | 5 |
| **Total** | **6 prompts** | | **13 engineer-days** | **25** | **20** |

**Elapsed schedule.** With two sessions: days 1–2 D01, days 3–5 D02 alongside D03 on days 3–4, days 5–6 D04, days 6–8 D05, day 9 D06. Critical path D01 → D02 → D05 → D06. D02/03/04 can all start against D01's frozen contracts in separate worktrees. D04 owns live routing, D05 owns browser integration against a mock of that contract. D06 joins them. Use isolated databases, output roots and preview ports. Return parallel session entries to the integrator to append serially.

## Common instructions to send with every prompt

1. Read `docs/session_state.md`, `docs/codex_prompt_guidelines.md`, the design and the relevant catalog scenario in full. Record HEAD, git status, engine version/import path and actual baseline counts. Preserve existing work in the checkout. Read each file before editing. The documented webhook ordering blocker is resolved. The final unfiltered root run passed all 657 tests after an earlier post-fix run exceeded the 500 ms scoring-batch p95 limit. The CDK axes and the root baseline are ready for D01. The last recorded hosted result is 461 passed, 2 skipped. The 54-test CDK root subset, six experiment-local CDK tests and 29 CDK browser tests have different collection roots. Trmeric is a reference implementation. Record it separately when checked.
2. Run the baseline below per project guidelines. Keep existing assertions and stop/record persistent failures per the standing instructions. Use independent suite runs, especially for scoring latency. Keep credentials out of fixtures, process output and client assets. CI uses synthetic fixtures and a mock JM server. Do not install or upgrade the hosted engine as part of these prompts.
3. For every changed Python file run `python -m mypy <file> --config-file pyproject.toml`, then repeat for the complete changed-file list at handoff. Run the ticket-specific commands plus the applicable common regressions. For frontend changes run strict TypeScript, production build and the full browser suite. Review changed functions, fixture lineage, permission boundaries and results before recording proof counts. Test counts are planned additions; report actual collected deltas.
4. Pin numbers from design §4 as **catalog** fixtures. Compute the **run** side from the actual seeded experiment. Store observed deltas, ties, censored runs and missing evidence. Unit/browser tests may assert an exact illustrative target in a MODELED fixture. For empirical results they assert provenance, invariants and metrics derived from raw records. A missed empirical hypothesis is a result to report.

From the repository root, run:

~~~powershell
python -m pytest tests/ -q --timeout=120 --reruns 1 --reruns-delay 2
Push-Location hosted
python -m pytest tests/ -q --timeout=120 --reruns 1 --reruns-delay 2
Pop-Location
python -m pytest tests/cdk/ -q --timeout=120
python -m pytest experiments/cdk/ -q --timeout=120
~~~

Browser verification from `experiments/cdk/frontend/`: `npm ci`, `npx tsc --noEmit`, `npm run build`, `npx playwright test`. On fresh machines install the matching Playwright Chromium binary. Keep preview production-like, with no dev proxy. The module and test paths below are proposed deliverables. Each ticket owns its new test file so parallel branches never contend for one registry or test module.

### Handoff commands

Use the same artifact layout in every ticket. D01 implements the shared on-disk contract in design §3. Each following command becomes available when its owning ticket lands. Initialize the two PowerShell variables below from the JM root before using the individual prompts.

~~~powershell
$fixtureRoot = Join-Path ([IO.Path]::GetTempPath()) ("cdk-fixed-" + [guid]::NewGuid())
$secondRoot = Join-Path ([IO.Path]::GetTempPath()) ("cdk-check-" + [guid]::NewGuid())
python -m experiments.cdk.fixed_ops.generate --seed 42 --output $fixtureRoot
python -m experiments.cdk.fixed_ops.generate --seed 42 --output $secondRoot
~~~

D02 and D03 each regenerate inputs in their own scratch root from the merged D01 commit. For integration, run these commands in one root after both branches merge. `--output` identifies the common root for both input discovery and scoped result writes. The exporter’s `--input` identifies that root. Without an explicit input it must use documented versioned source artifacts or fail with the regeneration command.

~~~powershell
python -m experiments.cdk.fixed_ops.acquisition --seed 42 --output $fixtureRoot
python -m experiments.cdk.fixed_ops.diagnosis --seed 42 --output $fixtureRoot
python -m experiments.cdk.fixed_ops.recall --seed 42 --output $fixtureRoot
python -m experiments.cdk.fixed_ops.ledger --seed 42 --output $fixtureRoot
python -m experiments.cdk.fixed_ops.acceptance --seed 42 --output $fixtureRoot
python -m experiments.cdk.fixed_ops.export_replay --seed 42 --input $fixtureRoot
~~~

## CDK-D01 — Contracts and deterministic fixtures

**Astra / high · 2 days · depends on shared checkout.**

**Scope.** Create `experiments/cdk/fixed_ops/{__init__,contracts,engine,generate}.py`, versioned fixed-ops synthetic inputs/manifests, and `tests/cdk/test_fixed_ops_data.py`. Own the shared issue/observe/snapshot implementation and its cold-start parity fixtures in the existing five proof groups. Define common event, receipt, snapshot and scenario-result shapes, plus the adapter URL/message contract from design §§2, 5–6. Keep existing `appointment_contract.py` as the legacy API. Freeze fixture IDs, case aliases, clocks, axes and prior/hash semantics at handoff. Copy the ordered category, action and factor lists from design §2. Assert tuple equality against the catalog-wide contracts, including factor order, before hashing. Attendance has 6 × 5 × 6 = 180 coordinates and acceptance has 6 × 4 × 6 = 144.

**Pre-check.** Inspect `generate.py`, `appointment_contract.py`, `build_static_data.py`, archived EX manifests and Trmeric’s exporter. Compare catalog §§3/4/12 for all five scenarios. Confirm baseline suite counts and separate local/hosted package versions.

**Build.** Generate five stores × 350, seed 42; donor/target and Pacific profiles; Honda prehistory and recall shock/control; Callahan December/January cohorts with preassigned holdouts; and 340 line-item flags with Lisa/Dave prehistory and separate safety examples. Expose reusable seeded sampling, as-of evidence, paired policy/feedback interfaces, a versioned pilot-gate configuration and byte-stable serialization. Export named seed substreams and denominators. No vendor data or external calls.

**Proof +5 Python.** Verify deterministic bytes, fleet cardinality, exact axes, no future information and disjoint cohort/holdout assignment (design §7). Post-check with `python -m experiments.cdk.fixed_ops.generate --seed 42 --output $fixtureRoot`, repeat to `$secondRoot` and compare relative paths and SHA-256 for every file. Run `python -m pytest tests/cdk/test_fixed_ops_data.py -q` and common checks. Deliver a frozen example envelope and deterministic fixture digest to all three consumers.

## CDK-D02 — Acquisition, diagnosis and recall experiments

**Astra / high · 3 days · depends on CDK-D01.**

**Scope.** Create `experiments/cdk/fixed_ops/{attendance,acquisition,diagnosis,recall}.py`, per-scenario artifacts and `tests/cdk/test_fixed_ops_attendance.py`. This ticket owns attendance fitting and gate timeline calculations. It can proceed independently of acceptance and the hosted router.

**Pre-check.** Verify D01 hashes. Inspect CDK EX-1, EX-6, EX-8, the archived appraisal EX-3, Trmeric’s EX-3 regime-break experiment and the hosted category gate. Read [acquisition](cdk_demo_scenarios_complete_v1.md#scenario-1), [diagnosis](cdk_demo_scenarios_complete_v1.md#scenario-2) and [recall](cdk_demo_scenarios_complete_v1.md#scenario-3). Record the existing four-source result before running the new group.

**Build.** Align donor centroids by named axes; compare cold vs 24-store prior on identical target feedback without borrowing local support. Produce same-booking rankings and the acquisition ramp. Fit two local profiles, measure all six ordered association strengths, and compare matched plateaus. Inject day-7 recall shock and evaluate six gate streams and lag, keeping the other five as controls. For each experiment export both the catalog panel and the independently calculated run, including pinned inputs and failed hypotheses. Follow design §§4.1–4.3 for all anchor values and the different detection-lag conventions.

**Proof +6 Python.** Donor isolation and aggregation; paired checkpoints/ramp/first gate; plateau identity; six-factor order and recommendation mapping; selective shock and detection delay; reopening and zero automation during closure. Post-check `python -m pytest tests/cdk/test_fixed_ops_attendance.py -q`. Run each of `python -m experiments.cdk.fixed_ops.acquisition`, `python -m experiments.cdk.fixed_ops.diagnosis` and `python -m experiments.cdk.fixed_ops.recall` with `--seed 42 --output $fixtureRoot`. Independently compare exports to input counts and authored targets, recording unsupported claims. Deliver three versioned result envelopes.

## CDK-D03 — Holdout ledger and parts preparation

**Astra / high · 2 days · depends on CDK-D01.**

**Scope.** Create `experiments/cdk/fixed_ops/{ledger,acceptance}.py`, their artifacts and `tests/cdk/test_fixed_ops_business.py`. Use the fixture/engine interfaces frozen by D01. Keep the attendance harness and adapter read-only.

**Pre-check.** Read [the CFO scenario](cdk_demo_scenarios_complete_v1.md#scenario-4) and [the acceptance scenario](cdk_demo_scenarios_complete_v1.md#scenario-5), design §§4.4–4.5, and the archived EX-5 receipt-specific RO outcome examples. Check that the 124 control IDs are fixed before any score, money is in cents and flags carry stable line IDs.

**Build.** Produce the one-month holdout estimate, raw counts, per-row methods, reconciliation and January zero week. Include the independent 90-day pre/post method as a labeled alternative with its required inputs. Use the separate acceptance space with actions in order: present_first, present_with_context, stage_parts_now, hold_parts_until_confirmed. Cover both presentation choices in the evaluation panel, Lisa’s stage_parts_now and Dave’s hold_parts_until_confirmed on separate RO lines, the safety bypass, chronological learner/frozen curves and shelf counts from physical parts movements. Maintain truthful observed-vs-modeled attribution and the no-suppression invariant under fallback.

**Proof +5 Python.** Zero scored holdouts; integer P&L/row/week reconciliation; unconditional safety rendering data; independent Lisa/Dave approvals/declines; 340-flag stage/use/return balance and curve provenance. Run `python -m pytest tests/cdk/test_fixed_ops_business.py -q` plus `python -m experiments.cdk.fixed_ops.ledger` and `python -m experiments.cdk.fixed_ops.acceptance` with `--seed 42 --output $fixtureRoot`. Recompute 56, $15,377.68 and ~$1,620 independently and reconcile line items to source IDs. Deliver two result envelopes.

## CDK-D04 — Hosted adapter and live event delivery

**Astra / high · 2 days · depends on CDK-D01.**

**Scope.** Create `experiments/cdk/fixed_ops/{api,spaces,events}.py`, `tests/cdk/test_fixed_ops_adapter.py`; mount from existing `experiments/cdk/live_adapter.py` and `serve.py` as needed. The demo owns its durable receipt/sequence store. Keep credentials and data out of hosted JM schema/migration changes.

**Pre-check.** Trace a real code path through C27/C28 score/verify, signed evidence, rate-limit/timeout handling and Trmeric’s HTTP fallback. Check the D01 event contract against actual JMClient and space/gate DTOs. Inspect allowed origin and adapter namespace; contract tests use a fake provider with an independent scope per decision type.

**Build.** Implement design §6: idempotent owner-run setup/reuse/cleanup, authorized six-factor score, line-aware verify, gates, ranking, paged ledger, snapshot, a scoped WebSocket with sequence/reconnect, and resume after uncertain commits. Require same-origin or explicitly allowed HTTPS client origin, bound concurrent hosted work and prevent browser-triggered provisioning. Reject holdouts before transport. Keep legacy routes and demo space intact. Stream only scoped, committed synthetic events. Establish D01-only fixtures for conformance until D02/D03 artifacts join.

**Proof +6 Python.** Cover the six adapter groups in design §7 including network failure mid-verification and cross-session subscription denial. Post-check `python -m pytest tests/cdk/test_fixed_ops_adapter.py tests/cdk/test_live_adapter.py experiments/cdk/live_adapter_test.py -q`. Start the isolated demo with the existing serve entry point and synthetic mocked upstream. Confirm live-to-replay labeling and exactly one receipt/effect on retry. Supply the route/mode matrix to D06.

## CDK-D05 — Meeting screens, static export and replay

**Luna / high · 3 days · depends on CDK-D02 and CDK-D03.**

**Scope.** Create `experiments/cdk/fixed_ops/export_replay.py`, `tests/cdk/test_fixed_ops_export.py`, `experiments/cdk/frontend/src/fixed-ops/` (typed loader, reducer, overview, five screens and five hero components) and `frontend/e2e/fixed-ops-{acquisition,diagnosis,recall,ledger,acceptance}.spec.ts` under the CDK experiment. Integrate `frontend/src/App.tsx`, the existing layout/tokens and `package.json` replay refresh command. Add the versioned bundled projections. Keep the existing archival export separate.

**Pre-check.** Require five source envelopes with catalog and measured branches; missing empirical evidence is a supported state. Check §4/§9/§12 **within each catalog scenario** against design §§4–5. Confirm Vite base, static preview, hash routing and frontend baselines. Exercise the existing five tabs before adding the overview.

**Build.** Implement the fleet overview and manual five-beat navigation. Build the transfer curves, paired slopes, six-track timeline, receipt ledger and shelf/staging cards according to the design. Source numerical claims from typed frames, including when a run is inconclusive. Bundle all meeting assets and render evidence labels/units, live-vs-replay badges, safety overrides, chart/table alternatives and mobile layouts. Target the frozen live HTTP/socket contract using mocks. Preserve old deep links and asset downloads.

**Proof +1 Python, +15 Playwright.** One deterministic export/claim provenance proof; three scenario-specific flows **for each** of 06/08/09/10/11 as allocated in design §7. Run `python -m experiments.cdk.fixed_ops.export_replay --seed 42 --input $fixtureRoot`, `python -m pytest tests/cdk/test_fixed_ops_export.py -q`, then the browser/build checks. Run the focused browser set with `npx playwright test fixed-ops-`. Compare all panel fields with raw artifacts and the §4 catalog acceptance tables. Produce a static preview that completes all five scenarios with the adapter stopped.

## CDK-D06 — Integration, qualification and handoff

**Astra / high · 1 day · depends on CDK-D04 and CDK-D05.**

**Scope.** Integrate CDK-only router/client/export wiring. Add `tests/cdk/test_fixed_ops_journeys.py`, `experiments/cdk/frontend/e2e/fixed-ops-cross.spec.ts` and minimal CDK release notes. Update Vite's development proxy for the live socket if necessary. Use existing application tests as comparison evidence; put fixes in the owning CDK modules.

**Pre-check.** Confirm all six routes and legacy aliases resolve under a built `/cdk/`, migrations/hosted pins untouched, no demo credentials or display aliases in wire payloads. Check 5 catalog-to-screen mappings, 5 manifests, 1,750 base rows, 24 separate donor IDs, unscored controls and acceptance scope. Review D02/D03 divergences before writing the handoff.

**Build and proof +2 Python, +5 Playwright.** Exercise complete appointment and acceptance issue→execute→verify journeys with independent namespaces. Browser coverage: overview/deep links/history; all APIs and sockets blocked in replay; mocked live/snapshot/socket interruption and recovery; missing/contradictory evidence; keyboard and dark mode at 400px. Retain all 29 original browser tests. Check zero receipts issued to controls, CLOSED prevents autonomous execution, all safety flags visible and actual vs modeled badges on every hero.

**Post-check.** Rebuild static data twice and verify hashes. Run `python -m pytest tests/cdk/test_fixed_ops_journeys.py -q`, all common root/hosted/CDK suites, mypy on every changed Python file, strict TypeScript, production build and full Playwright. Smoke the actual build at its subpath both with no adapter and with mocked live transport. Record package versions, source and artifact hashes, preview paths, actual counts, persistent failures and the five scenario screenshots. Provide the Pages publish-root check, previous dist rollback and optional Railway routing instructions from design §9. Publishing, use of production quota and real DMS enrollment require a separate operator action.

**Definition of done.** All five catalog scripts work end to end offline; attributed dollars and fees, parts conservation and gate timelines reconcile from exported records; legacy routes and evidence still work; live outcomes retain their originating receipt; no branch confuses attendance with acceptance; missing empirical claims are disclosed. The static release and hosted-service qualification each receive a separate status. A repeatable scoring-latency failure cannot be turned into a passing service qualification by a successful frontend build.
