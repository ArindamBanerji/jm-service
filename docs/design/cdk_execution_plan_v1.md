# CDK dealer pilot execution plan

The first deliverable is a reproducible comparison on fictional dealer data. The five store names describe scenarios. A pilot with CDK would require separate access to dealer workflows and a prospective comparison. Publish a failed or inconclusive hypothesis with the same artifacts as a positive result.

## Repository and measurement contract

Keep the CDK harness in `jm-service/experiments/cdk/` with its tests in `jm-service/tests/cdk/`. The choice is driven by the hosted integration in C23 and C27. The actual CompoundingScorer lives in the sibling SDK at `copilot-sdk/copilot_sdk/scoring/scorer.py`. It wraps GAE ProfileScorer. Pin the SDK checkout and compatible GAE release in an isolated experiment environment. Hosted JM pins its own GAE dependency and calls ProfileScorer directly. Run hosted tests in the hosted environment and exchange fixture JSON across the boundary.

C21 supplies all experiments. C22 supplies the paired replay and chart exporter used by C23–C25. C26 consumes their signed-off output manifests. C27 adds an optional live path. Python commands below run from jm-service unless another working directory is given. The commands and file names are deliverables for the implementing prompts.

For every arm, score before revealing the outcome. Freeze feature normalization, action ordering, time splits and seed lists before evaluation. Replay the same scenario and random draws for competing policies. The simulator may use per-action potential outcomes to compare policies. Only the executed action’s mature evidence enters learning. For SDK runs, call score then learn on the returned decision ID with a supported verified action and outcome. Keep the evaluation oracle separate from the training interface. Count abstentions, unsupported labels and unresolved cases. Report action accuracy against simulator truth separately from realized business KPIs.

Write `artifacts/cdk/<run>/EX-n/{series.json,chart.png}` with units, denominator, dealer, arm, seed, window, numerators, sample sizes and gate state. Record fixture and output hashes, generator version, code revision, dependency versions and CLI in a run manifest. Summarize paired differences across a fixed panel of seeds with uncertainty. Keep adverse seeds. Expose both aggregate and store-level results. The acceptance tests below are fixture-level expectations and do not establish dealer ROI.

## Prompt C21 · CDK synthetic data generator

**Sol, high reasoning. Dependencies:** none. **Pre-checks:** read the revised HTML, SDK DomainPreset and CompoundingScorer constructor, hosted models, scorer_wrapper.vector, oracle.adjudicate and scoring/gate.py. Confirm the six AIVA inputs in the proposal and record categorical encodings and units before generating data.

Generate JSON at `fixtures/cdk/<dealer>/EX-n.json` for Honda Dallas, BMW Scottsdale, Rural Chevy, Ford Midsize and New Toyota (40 files plus schema and manifest). New Toyota appears in all fixtures but remains unseen during transfer training. Include a stable case ID, occurrence and maturity times, allowed actions, normalized finite factors, policy-independent environment state, and separate evaluation labels. Use stable per-dealer, experiment and replicate seeds derived with a documented hash, UTC simulated clocks and stable serialization. Vary volume independently of calendar time. Generate different mixes for Honda and BMW, sparse Chevy categories, linked Ford repair orders and a held-out Toyota stream.

| Surface | Ordered factor contract | Example actions |
|---|---|---|
| AIVA (6) | requested time, vehicle age, service type, customer tenure, advisor load, prior attendance | offer morning, afternoon or next day |
| CRM (6) | inquiry source, lead age, prior contacts, response recency, inventory match, buying horizon | call, message, defer |
| Parts (5) | available stock, trailing demand, seasonal index, supplier lead time, job scope | reduce, hold or increase stock |
| Pricing (5) | age, mileage, condition, market comparable, recon estimate | low, middle or high appraisal band |
| Upsell (5) | service due, vehicle age, work scope, prior acceptance, visit budget | offer standalone, offer bundle, defer |
| Dispatch (5) | certification match, job complexity, bay availability, queue load, planned scope | eligible specialist, generalist or reschedule |
| Recall (4) | remedy availability, contactability, prior attempts, days open | offer permitted phone, text or email follow-up |

Use service-type categories and a documented time/holiday category mapping for EX-8 without changing factor dimensionality. Encode nominal values with a documented mapping and test sensitivity to ordering. Compute trailing inputs strictly as of score time. Apply hard eligibility rules before choosing an action. Simulate per-action delayed outcomes, cancellations, missing evidence, and cross-space references for EX-5. Emit 1,000 appointments per rooftop for EX-1, 500 parts decisions per rooftop for EX-2 and 1,200 eligible vehicles across the group for EX-7.

**Acceptance:** estimated +8 tests for inventory of files, exact factor axes, numeric bounds, action eligibility, evidence chronology, cross-space joins, byte-stable replay and different-seed variation. Verify with `python -m experiments.cdk.generate --seed 21 --out fixtures/cdk` and `python -m pytest tests/cdk/test_fixtures.py -q`.

## Prompt C22 · EX-1, EX-4 and EX-8

**Astra, high reasoning. Dependencies:** C21. **Pre-checks:** inspect fixture manifests, SDK score/learn and centroid access, its conservation result, and hosted category gate and autonomy rules. Document which gate produced each chart. A closed gate can still return a ranking.

Implement a paired replay runner and matplotlib exporter. EX-1 compares service-type show rates and action accuracy at matched scheduling opportunities against a frozen cold policy. Report per-dealer category support and the factor coordinates that changed. EX-4 compares 30-day sales per mature unique lead against a shared frozen follow-up rule, stratifying by channel and rooftop. Include deferrals and unsuccessful leads in the denominator. EX-8 injects the same break in two holiday periods. Compare continued learning with a fresh-prior arm at each break. Predefine recovery as three consecutive 50-case windows within five percentage points of pre-break accuracy. Report unrecovered runs as censored and compute a recovery-time ratio only when both times exist.

**Acceptance:** estimated +7 tests covering score-before-learn, frozen baseline immutability, paired improvement on learnable fixtures, thin-evidence gate closure with no update, rooftop differences, label maturity and recovery/censoring. Produce three JSON series and three PNGs. Verify with `python -m experiments.cdk.run --experiments 1,4,8 --seed 21` and `python -m pytest tests/cdk/test_single_space.py -q`.

## Prompt C23 · EX-5 fixed operations fan-out

**Astra, high reasoning. Dependencies:** C21 and C22. **Pre-checks:** inspect hosted routers for spaces, score and verify, evidence resolution, oracle, gate, idempotency and the migrated test-client fixture. Inspect C21’s repair-order IDs and C22’s output schema. Run against a disposable local JM instance.

Provision three spaces per arm for upsell, dispatch and parts. Save three score receipts before the work scope resolves. Route one business event to three receipt-specific verifications in the connected arm, and only to upsell in the control. For brakes accepted and fluid flush declined, derive the upsell label from the actual accepted service, dispatch from the observed executed assignment for that scope and parts from actual issue/return. A decline alone cannot establish either downstream action. Withhold unsupported evidence. Track (event, space, receipt) delivery state and retry just the missing receipt after partial failure. Use separate fixtures to warm each gate and separate held-out cases to measure generalization.

**Acceptance:** estimated +6 tests for isolation, independently grounded labels, incomplete evidence, replay after partial delivery, connected improvement on all three prespecified synthetic KPIs (scope match, assignment match, material match), and disconnected improvement confined to upsell on identical evaluation cases. Record verification counts, revisions and held-out paired differences in JSON and PNG. Verify from hosted with `python -m pytest tests/test_cdk_fanout.py -q --timeout=120`; regenerate from the root with `python -m experiments.cdk.run --experiments 5 --seed 21` using the disposable instance.

## Prompt C24 · EX-6 fleet transfer

**Astra, high reasoning. Dependencies:** C21 and C22. **Pre-checks:** inspect SDK bootstrap_centroids, get_centroid, category/action axes, C21 normalization and C22 frozen evaluation. Verify prior shape category × action × factor. Align by axis names before taking an unweighted mean over four trained source stores. Use the generic prior for coordinates without source support and publish coverage. Seed a fresh New Toyota scorer with the aggregate. Reset counts, evidence history, runtime and gate in both target arms. Use identical target learning streams. Cross-dealer use of real parameters would require separate authorization.

At decision 1, evaluate both priors on the same held-out panel before any target feedback. One single binary observation cannot estimate accuracy. Re-evaluate the unchanged panel at fixed local learning checkpoints without admitting it as training evidence. Include a mismatched source cohort as a negative-transfer sensitivity.

**Acceptance:** estimated +5 tests for axis alignment, source/target separation, empty local counts, higher initial accuracy on the prespecified matched fixture and a smaller absolute gap at the final checkpoint. Publish both curves with uncertainty and the mismatch result. Verify with `python -m experiments.cdk.run --experiments 6 --seed 21` and `python -m pytest tests/cdk/test_transfer.py -q`.

## Prompt C25 · EX-2, EX-3 and EX-7

**Sol, high reasoning. Dependencies:** C21 and C22. **Pre-checks:** inspect seasonal stock flows, pricing bands, recall eligibility, label maturity and chart schema. Agree on the aging threshold and valuation basis before running.

EX-2 replays identical demand and lead times for adaptive versus fixed reorder bands. Count inventory at cost after 90 days without demand, stockouts and fill rate. EX-3 uses three simulated appraisers on matched vehicles and a frozen appraisal rule. Measure within-vehicle dispersion plus error against net sale value and time to sale including unsold stock. EX-7 assigns permitted supplemental outreach channels under identical remedy availability and required notices. Report booking and 60-day completed remedies per eligible vehicle, with uncertainty by dealer and channel.

**Acceptance:** estimated +6 tests for inventory accounting, reduced dead stock without worse fill rate on the fixture, reduced matched-vehicle variance, bounded valuation error, channel-specific effectiveness and completion distinct from booking. Save one JSON series and PNG per experiment. Verify with `python -m experiments.cdk.run --experiments 2,3,7 --seed 21` and `python -m pytest tests/cdk/test_parts_pricing_recall.py -q`.

## Prompt C26 · Static demo screens 1, 3 and 4

**Sol, medium reasoning. Dependencies:** accepted manifests from C22–C25. **Pre-checks:** inspect rgi-site’s Pages build, existing routing and deploy scripts, C21 dealer IDs, all eight result schemas and the proposal’s four screen descriptions. Build React/Vite with base /cdk/ and package assets under the existing site’s /cdk/ output. Publish to https://rgi.dakshineshwari.net/cdk/ through its existing Pages deployment workflow.

Screen 1 lists five fictional rooftops with volume, service mix, show-rate numerator/denominator and gate state. Screen 3 compares matched axes and overlays transfer/control. Screen 4 links each question to an experiment, evidence window, caveat and downloadable series. Display inconclusive and missing results explicitly. Copy versioned manifests, JSON and PNGs into static assets during build. Validate hashes and exclude credentials and backend calls.

**Acceptance:** estimated +5 Playwright tests for the three screens, deep-link reload under /cdk/, and browsing with external network requests blocked. In the new frontend package run `npm ci`, `npm run build` and `npx playwright test`. After publication check /cdk/ and one hashed asset, then open a deep link and verify the displayed run ID.

## Prompt C27 · Optional live scoring screen 2

**Astra, high reasoning. Dependencies:** C26, demo tenant rate-limit upgrade, scoped keys and tested evidence policy. **Pre-checks:** inspect hosted score/verify payloads, quota and retry behavior, demo tenant space isolation, server-side credential storage and C26 replay bundle. Confirm a full rehearsal fits the actual request budget. Keep v1 usable if this milestone is deferred.

Add an explicitly selected live mode through a narrowly scoped server-side adapter. Score a synthetic appointment, display the returned receipt and rank, resolve supported evidence, then show the verdict, gate and learned flag. Bound concurrency and reuse the same idempotency key on retries. On 429 honor Retry-After. On timeout, auth failure or quota exhaustion, surface the last completed step and switch to the matching, visibly labeled precomputed replay. Keep credentials outside browser assets. Verify no duplicate learning after retry.

**Acceptance:** estimated +5 tests for a successful sequence, closed gate, retry/idempotency, failure-to-replay transition and no secrets in the static build. Run `python -m pytest tests/cdk/test_live_adapter.py -q` in jm-service and `npx playwright test live-loop.spec.ts` in the frontend. Rehearse once with authorized synthetic data before a live meeting.

Estimated total increase is 37 tests through C26 and 42 including C27. Record actual counts and artifact hashes at each milestone.
