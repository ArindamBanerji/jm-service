# JM Enterprise Brain — Accumulated Expertise in Use
## Design Document v3 (Fable + Astra reviewed) · December 24, 2026

---

## The Problem

> **Execution status (Astra-validated).** The original review is retained below for traceability. Wherever a proposal conflicts with a validated note, use the validated note and work orders at the end. Screenshot counts and checkmarks in the original are reviewer observations, not a fresh inspection of production. The percentages, gate counts and productivity claims in the journey are illustrative targets until reproduced. This review used the local checkout.

Enterprise Brain accumulates expertise through a Score → Verify → Learn loop.
The product today shows the MECHANICS of accumulation (gates, decisions, feedback)
but never shows the PAYOFF — the moment accumulated expertise makes a new decision
better than it would have been without it.

A visitor to the landing page or the product sees:
- 5 decisions, 0 verified, all gates CLOSED, accuracy "—"
- No visual of expertise growing over time
- No indication that Entity Memory influenced a scoring result
- No way to see that a new team member or entity benefits from prior learning

**The gap:** the product tells you HOW it learns but never shows you THAT it learned.

---

## What "Using Accumulated Expertise" Means

Three distinct moments where accumulated expertise manifests:

### Moment 1: Better Scores Over Time (System-Level)

**Measurement (Astra-validated).** Report agreement with final judgments and its denominator. A rise, fall or plateau is a valid result. Gate opening also depends on coverage, sample size, the conservation check and forced closure. The existing Overview already draws a time-axis sparkline. See `hosted/jm_hosted/scoring/gate.py:27–49` and `jm-frontend/src/pages/SpaceDetailPage.tsx:33–54,94–96,136–141`.

After 200 verified decisions, the scorer's centroids have been pulled toward
accurate patterns. New decisions score against these refined centroids.

**What the user should see:**
- Accuracy trajectory: a curve climbing from ~60% (early, random centroids)
  to ~82% (refined centroids) as verified outcomes accumulate
- Gate transitions: categories earning OPEN status as accuracy crosses θ
- The gap between "decision 10" quality and "decision 200" quality

**What exists today:** Gate tab shows current status (OPEN/CLOSED) but no
trajectory. Conservation history shows signal vs threshold over time, but
not accuracy vs decision count. The Overview tab shows a single accuracy
number with no history.

### Moment 2: Per-Entity Learned Patterns (Entity-Level)

**Measurement (Astra-validated).** Hosted memory tracks scalar verified outcome quality. It can adjust the confidence of the already-selected action. A zero offset can coexist with substantial history. Neither per-factor effects nor improved action selection follow from these fields. See `hosted/jm_hosted/entity_memory.py:17–31,62–73`, `hosted/jm_hosted/routers/score.py:158–183` and `hosted/jm_hosted/routers/verify.py:124–129`.

Entity Memory (κ=5 shrinkage) stores per-entity {count, sum, sum²}.
After enough observations, an entity's scoring diverges from the global mean.

**What the user should see:**
- Entity list with decision counts and κ-convergence status
- Per-entity factor profiles showing how they differ from the global mean
  ("Entity acme-corp: Documentation quality +0.3 above mean, Timing risk
  −0.2 below mean — based on 47 verified decisions")
- When scoring a new decision for a known entity: "Entity Memory applied —
  47 prior decisions shaped this recommendation"

**What exists today:** Entity Memory backend stores the stats. The Entities
tab exists in the space detail. BUT:
- Does the Entities tab show entity stats or just list entity IDs?
- Does the score endpoint return entity memory metadata?
- Does the UI surface entity influence on a scoring result?

### Moment 3: Transfer to New Entities/Members (Fleet-Level)

**Attribution (Astra-validated).** An unseen string subject gets zero entity offset. It can use the already-trained space scorer. A team member, a persistent UUID entity and a scalar memory subject are different concepts. Explicit donor pooling and global-mean seeding are demonstrated in the CDK experiment. Reserve fleet-transfer comparisons for that labeled simulation. See `hosted/jm_hosted/routers/score.py:95–104,158–171`, `hosted/jm_hosted/entity_memory.py:173–189` and `experiments/cdk/fleet_experiment.py:100–128`.

A new entity (or a new team member scoring for the first time) benefits from
the global mean, which was shaped by all prior verified outcomes.

**What the user should see:**
- New entity's first score is already informed by fleet expertise
  (not random — κ/(κ+0) = 100% fleet prior on first decision)
- Side-by-side: "Your first decision vs a cold-start first decision"
- As local outcomes accumulate, the entity's profile diverges from fleet

**What exists today:** Entity Memory does κ-shrinkage toward global mean.
But there's no UI moment that says "this new entity benefited from
accumulated fleet expertise."

---

## Gaps (Architectural + UI)

### GAP 1: No Mature Demo State (Data)

**CONFIRMED (Astra-validated) for the proposed reproducible product journey.** Use a versioned, isolated pair of spaces and a deterministic stream with independent synthetic truth. Generate actual score and verification events. A count-only skip loses partially completed verifications. The server assigns the receipt ID and returns the saved response for an identical score replay. Verification matches receipt, evidence ID, time and contents. A conflicting 409 is an error. The SDK copilot seeder targets different services. See `hosted/jm_hosted/routers/score.py:130–142,184–196`, `hosted/jm_hosted/routers/verify.py:69–96`, `hosted/jm_hosted/storage/flows.py:590–599,849–860` and sibling `../copilot-sdk/scripts/preseed_all_copilots.py:116–136`.

| What | Detail |
|---|---|
| Problem | Demo space has 5 decisions, 0 verified, all gates CLOSED |
| Impact | Product looks empty; no screenshot can show compounding |
| Fix | Seeder script creating TWO spaces: (1) mature space with 200 decisions, 150 verified, 4/9 gates OPEN, 3 entities with 30-80 decisions each; (2) early-stage space with 30 decisions, 10 verified, all gates CLOSED. Dashboard screenshot shows both stages side by side. |
| Effort | Backend script, ~1h |
| Architectural risk | Low — same mechanism as preseed_all_copilots.py. MUST be idempotent: check decisions count before seeding, or use deterministic receipt UUIDs and handle 409 conflicts. Running twice must NOT create 400 decisions. |

### GAP 2: No Accuracy Trajectory (Frontend)

**PARTIALLY WRONG (Astra-validated).** Both the API and chart exist. The space-scoped dashboard timeline returns the most recent 100 **issued** decisions and restarts its running numerator and denominator inside that slice. Its timestamp is issuance time and its verdict is the current final verdict, so it cannot reconstruct what was known at each past verification. Keep it for conservation. Build a final-verification series for the two accuracy views. See `hosted/jm_hosted/routers/features.py:25–30`, `hosted/jm_hosted/routers/dashboard.py:150–156,166–183` and `jm-frontend/src/pages/SpaceDetailPage.tsx:94–96,141,181–197`.

**Storage (Astra-validated).** Memory holds issued decisions, final verdicts by receipt, and timestamped observation responses keyed by receipt/evidence. SQL joins decisions to observations by receipt. Observations hold verdict and verified_at, lack space_id, and enforce a unique final label per receipt. No literal observations index on (space_id, verified_at) exists. Ledger verification events already materialize verified_at as at with a space/time ordering index. Start with those indexes and check the production-dialect query plan. See `hosted/jm_hosted/routers/score.py:189–205`, `hosted/jm_hosted/routers/verify.py:124–143`, `hosted/jm_hosted/db/models.py:226–242,465–489`, `hosted/migrations/historical_tables.py:89–100,114` and `hosted/migrations/versions/007_ledger_snapshot.py:16,33`.

| What | Detail |
|---|---|
| Problem | No chart showing accuracy improving over time |
| Impact | The compounding curve — the core product claim — has no visual proof |
| Fix | Line chart in Overview tab with BOTH views: (1) cumulative accuracy over all verified decisions (the learning arc — for landing page), (2) rolling accuracy over last 50 decisions (operational health — for daily use). Small-multiple or toggle, not dual-axis. |
| Data source | Decision receipts already have timestamps + correct/incorrect. Rolling window of last 50. |
| Effort | Frontend component, ~2h |
| Architectural risk | Low — data exists in receipts, just needs aggregation endpoint |
| Backend need | `GET /v1/spaces/{space_id}/accuracy-history` returning [{decision_count, accuracy, timestamp}]. Add index on (space_id, verified_at) in migration. Cache with 60s TTL on tab load. |

### GAP 3: Entity Memory Provenance Not Surfaced (Frontend Only)

**PARTIALLY WRONG (Astra-validated).** The score contract already includes entity_offset, entity_count and nullable entity_stats. For a scalar memory subject both backends call get_offset and get_stats, emit count/mean when available and clamp the top probability after ranking. A new issue computes these values, while an idempotent replay returns the issuance snapshot. The raw offset is not necessarily the realized confidence change after clamping. See `hosted/jm_hosted/models.py:132–134`, `hosted/jm_hosted/routers/score.py:41–47,95–98,135–142,158–183` and `hosted/jm_hosted/storage/flows.py:598–599,641–654,731`.

**Delivery (Astra-validated).** Full ledger score rows already expose the saved Score under data. Render provenance from that snapshot on expanded receipts. Recent-only fallback lacks full details. The onboarding result is another consumer, but its request omits entity_id. Do not fetch today's entity detail to reconstruct yesterday's offset or show a fleet badge on an unkeyed request. Current kappa is configurable on the store and missing legacy fields can acquire model defaults on read. Prefer count, mean and signed raw offset on receipts. Reserve exact local weight for the entity detail response. See `hosted/jm_hosted/routers/ledger.py:82–91,119–135`, `jm-frontend/src/pages/Decisions.tsx:57–84,165,228`, `jm-frontend/src/pages/data.tsx:155–170`, `jm-frontend/src/pages/OnboardingPage.tsx:37,123–126,167–169` and `hosted/jm_hosted/entity_memory.py:49–53`.

| What | Detail |
|---|---|
| Problem | Score response ALREADY returns `entity_offset`, `entity_count`, and `entity_stats` — but the frontend doesn't display them |
| Impact | User can't see accumulated expertise at work on individual decisions |
| Fix | Frontend only: show "Entity Memory: 47 prior decisions (κ weight: 0.10)" badge on score result card, using existing response fields |
| Backend | NONE NEEDED — `score.py` already calls `entity_memory.get_offset()` and `entity_memory.get_stats()` during scoring. Fields already on the Score response model. |
| Effort | Frontend only, ~1h |
| Architectural risk | NONE — data already flows; just not displayed |

### GAP 4: Entities Tab Content (Frontend — verify)

**ALREADY SOLVED (Astra-validated) for inspection.** The routed panel renders sortable name, count, mean, offset, last update and quality-shift alerts. Detail shows the local shrinkage weight, recent quality trend and a confirmed reset. Dashboard also renders a memory summary. Clarify the labels: count means quality-bearing observations and weight means n/(n+κ). At n=47, κ=5 this is 90.4% local. The remaining 9.6% is population weight. Mean quality is not classification accuracy. Do not promise top factor from scalar statistics. See `jm-frontend/src/pages/SpaceDetailPage.tsx:460,480`, `jm-frontend/src/pages/EntityMemoryPanel.tsx:14–23,46–55,61–75`, `hosted/jm_hosted/routers/entity_memory.py:38–45,68–74` and `hosted/jm_hosted/routers/verify.py:127–129`.

| What | Detail |
|---|---|
| Problem | Unknown — does the Entities tab show per-entity stats or just IDs? |
| Impact | If it's just a list of IDs, it doesn't tell the expertise story |
| Fix | If needed: show per-entity {decision_count, accuracy, top_factor, κ_status} |
| Effort | Depends on what exists — could be 0h (already there) or 3h (new component) |
| Architectural risk | None — Entity Memory backend has the data |

### GAP 5: No "Better Than Cold Start" Indicator (Backend)

**PARTIALLY WRONG (Astra-validated).** For each new ordinary score the baseline uses the same input and category with a fresh scorer initialized from the configured prior (default neutral centroids). The SQL path scores before loading learned state. Partitioned scoring uses its own prior/live pair. Replay returns the stored score. The comparison therefore measures action agreement for configured baseline versus learned scorer, not an entity-memory ablation. cold_action is stored internally, outside the public Score model. See `hosted/jm_hosted/routers/score.py:135–142,158–171,196–205`, `hosted/jm_hosted/scoring/scorer_wrapper.py:32–52`, `hosted/jm_hosted/storage/flows.py:283–286,598–617,731`, `hosted/jm_hosted/db/models.py:226` and `hosted/jm_hosted/models.py:119–134`.

**Corrected fix (Astra-validated).** Consume the existing GET /v1/spaces/{space_id}/jev. Both backends use paired final resolved actions and report scored, paired, coverage, cold accuracy, learned accuracy and delta. Respect je_v1 entitlement and owner access. A changed recommendation alone is not evidence of improved accuracy. Show sample size, missing pairs and signed percentage-point difference, including zero or negative results. This lifetime comparison does not establish day-one transfer. See `hosted/jm_hosted/routers/jev.py:19–42,45–64`, `hosted/jm_hosted/scoring/jev_measure.py:25–38` and `hosted/jm_hosted/main.py:380`.

| What | Detail |
|---|---|
| Problem | No way to show the counterfactual: "without accumulated expertise, this would have scored X; with it, it scored Y" |
| Impact | The transfer moment (Moment 3) has no proof |
| Fix | `cold_action` (without-entity-memory baseline) is ALREADY COMPUTED per score call (score.py:160). Batch script: read existing decisions, compare `recommended_action` vs `cold_action` across N decisions. No re-scoring needed. |
| Effort | Script only, ~30min |
| Architectural risk | NONE — `cold_action` already exists in every score result. Batch script just aggregates it. Static chart for landing page. |

---

## User Journey (6 Steps)

**Approved interpretation (Astra-validated).** Retain the sequence as a storyboard. Replace the Step 5 target with the measured series, Step 5b with a saved keyed receipt, and Step 6 with paired space-level JEV. Label the least experienced space as a separate synthetic example. An individual's first decision cannot have 55% or 82% empirical accuracy. Use optional, separately labeled CDK evidence for the donor-seeding story. Sources: Gap 2, Gap 3 and Gap 5 above, plus `experiments/cdk/fleet_experiment.py:112–128`.

### Step 1: Sign Up
**Screen:** Welcome
**What they see:** Register, get API key, free tier (10K decisions/month)
**Screenshot:** 01_welcome.png ✅ (exists)

### Step 2: Create a Decision Space
**Screen:** Dashboard
**What they see:** Name the space, define categories + factors + actions
**Screenshot:** 03_dashboard.png ✅ (exists)

### Step 3: Score Decisions
**Screen:** Space detail + code snippet
**What they see:** POST /score with 6 factors → recommendation with confidence
**Screenshot:** 09_space_detail.png ✅ (exists) + code snippet (exists on page)

### Step 4: Verify & Learn
**Screen:** Expert Panel
**What they see:** Uncertainty-first queue, endorse or override, system learns
**Screenshot:** 05b_expert.png ✅ (exists)

### Step 5: Watch Expertise Build
**Screen:** Space Overview (with accuracy trajectory chart — GAP 2)
**What they see:** Accuracy curve climbing 60% → 82%, gates transitioning
  CLOSED → OPEN as categories earn automation scope
**Screenshot:** ⚠️ NEEDS GAP 2 FIXED + GAP 1 (mature demo data)

### Step 5b: Expertise Visible in Every Score
**Screen:** Score result with Entity Memory provenance (GAP 3)
**What they see:** Ongoing scores show "Entity Memory: 47 prior decisions"
  badge — the system remembers and applies what it learned.
**Screenshot:** ⚠️ NEEDS GAP 3 FIXED + GAP 1 (mature demo data)

### Step 6: Onboard Instantly — The Transfer Moment
**Screen:** Split view: new entity's first decision vs cold-start baseline
**What they see:** A brand-new entity (new store, new analyst, new client)
  scores accurately on decision #1 because fleet expertise seeded it.
  Left: cold-start (no prior knowledge) → 55% accuracy.
  Right: fleet-seeded (κ-shrinkage from 200+ verified decisions) → 82%.
  "Your institutional expertise transferred in zero time."
**This is the climax** — not "the system remembers" but "your next person
  was productive from day one."
**Screenshot:** ⚠️ NEEDS GAP 5 (batch counterfactual) + GAP 1 (2 demo spaces)
**Implementation:** GAP 5 as a BATCH ANALYSIS (not per-call):
  Score 20 decisions with entity memory vs without. Static comparison chart.
  No runtime cost. One chart that proves the product claim.

---

## Landing Page Integration (LP-21)

**Copy and screen corrections (Astra-validated).** Steps 1–2 use the registration and onboarding forms. Step 4 should describe confirming an observed outcome or recording a correction. Endorse displays guidance and does not verify an outcome. In Steps 5–6 caption the measured count, denominator, evidence source and comparison window. The original promotional copy below is illustrative. Sources: `jm-frontend/src/components/shared/ApiProvider.tsx:214–228,237`, `jm-frontend/src/pages/OnboardingPage.tsx:118–132,176–180`, `jm-frontend/src/pages/ExpertPanelPage.tsx:224–228,420` and `hosted/jm_hosted/routers/jev.py:36–42`.

After gaps are fixed and screenshots captured:

```
Section: "Your First 10 Minutes"
Layout: Numbered steps, alternating left/right screenshot + description
Steps 1-4: existing screenshots, minimal text
Step 5: NEW — accuracy trajectory screenshot + "Watch your system get smarter"
Step 6: NEW — Entity Memory provenance screenshot + "Every new decision
  benefits from everything your team has verified"
```

Position between the architecture section and pricing.
~200 words of copy. 6 compressed JPEG thumbnails. ~40KB added to page.

---

## Implementation Priority

**Superseded estimate (Astra-validated).** Dispatch the six work orders at the end. The original estimate predates validation of the SDK contract, evidence signing and existing analytics.

| Priority | Gap | Effort | Dep |
|---|---|---|---|
| 1 | GAP 1: Demo seeder | 1h | None |
| 2 | GAP 2: Accuracy trajectory chart + endpoint | 3h | GAP 1 (needs data) |
| 3 | GAP 3: Entity Memory provenance in UI (frontend only — backend done) | 1h | GAP 1 (needs entities) |
| 4 | GAP 4: Verify Entities tab content | 0-3h | GAP 1 (needs entities) |
| 5 | GAP 5: Cold-start counterfactual (batch script, cold_action exists) | 30min | GAP 1 |
| — | Screenshot capture + LP-21 | 2h | GAPs 1-4 |

**Total: 1 Codex prompt (Astra/high), ~1 day + LP-21 update (~2h manual)**
Effort reduced from v1: GAP 3 is frontend-only (backend already done),
GAP 5 uses existing cold_action field (no re-scoring). Net savings ~3h.

---

## HF Demo Consistency (from Fable review)

**Select A (Astra-validated).** The offline route already exists at brain_demo.html#sample. Its tour currently replays three cases and an illustrative closed gate. Extend renderSample with a sanitized snapshot of the same mature demo run and retain the return-to-live control. No public owner key is needed. See `experiments/je-demo/brain_demo.html:260,331,2554–2575,2611–2613,2629` and `tests/hf-demo/brain-demo.spec.ts:56`.

The landing page journey shows a mature product state. If a visitor clicks
"Try the interactive demo" and lands on the HF demo (brain_demo.html), they
see a cold state — contradicting the journey screenshots. Options:
- **A. HF demo's "Use demo data" mode pre-loads mature state** (simulated,
  no real API calls). The guided tour walks through a mature space.
- **B. HF demo links to the live product** with the seeded demo spaces,
  using the demo API key. Real data, real API.
- **C. HF demo stays as-is** (score from scratch) but the journey section
  on the landing page labels screenshots as "after 200 verified decisions."

Recommend **B** — the demo key already exists, and the seeded spaces would
show real accumulated expertise. The HF demo just needs to default to the
mature space instead of creating a new one.

## Drift Tab as Trust Signal (from Fable review)

**Evidence requirement (Astra-validated).** Caption the actual state and observation window, including insufficient evidence. A decision count does not establish stability. The drift surface and gate history are separate views (`jm-frontend/src/pages/SpaceDetailPage.tsx:181–197,473–480`).

The Drift tab showing "distribution stable" after 200 decisions is worth
a callout in the journey — not a numbered step, but a caption under step 5:
"The system also monitors its own reliability — distribution drift detection
runs continuously, alerting you if the data shifts."

---

## Astra Architecture Findings (resolved questions)

**Historical review (Astra-validated).** The four statements below are retained as the v3 review record. The validated replacements are in Gaps 1–5. Use the work orders below for dispatch.

1. **GAP 3 backend is DONE.** `score.py` already calls `entity_memory.get_offset()`
   and `entity_memory.get_stats()` during scoring. Response model already has
   `entity_offset`, `entity_count`, `entity_stats` fields. Frontend-only change.
2. **GAP 5 is simpler than designed.** `cold_action` (without-entity-memory baseline)
   is already computed per score call (score.py:160). Batch script just reads existing
   decisions and compares `recommended_action` vs `cold_action`. No re-scoring.
3. **Seeder must be idempotent.** Check decision count before seeding. Deterministic
   receipt UUIDs with 409 handling.
4. **Accuracy-history needs an index.** Add `(space_id, verified_at)` index in migration.
   Cache 60s on tab load. Fine at demo scale without index; needed for production.

## Remaining Open Questions

**Closed (Astra-validated).** Gap 4 identifies the existing table/detail and their fields. Work order 3 specifies a toggle sharing a single count-based axis. The original questions are retained below.

1. What does the Entities tab currently show? (Need to check deployed UI or code)
2. Accuracy trajectory: both cumulative AND rolling, as small-multiple (Fable recommendation)

---

*Expertise-in-Use Design v3 · December 24, 2026*
*5 gaps (2 smaller than expected — backend work already done). 6-step journey.*
*Climax: "New entity, day one, accurate from the start." 1 Codex prompt, ~1 day.*

## Additional findings and risks (Astra-validated)

| Decision | Evidence and mitigation |
|---|---|
| Expose evidence where people work | Conservation history already plots signal and threshold by category. Feedback has correction history and counts, onboarding distinguishes learned from recorded, and the expert queue warns about sparse entities. Link from the new panels to these views. Use the recorded verdict and learned flag separately. The existing gate timeline reconstructs prefixes with the current finals map, so use “current evidence for these bookings” rather than dating a historical gate transition from it. `jm-frontend/src/pages/SpaceDetailPage.tsx:181–197`, `jm-frontend/src/pages/SpaceActions.tsx:35–39,74–93`, `jm-frontend/src/pages/OnboardingPage.tsx:176–180`, `jm-frontend/src/pages/ExpertPanelPage.tsx:194`, `hosted/jm_hosted/routers/dashboard.py:166–181`. |
| Avoid mixing entity identities | The separate dashboard UUID entity detail can report factor importance. It uses a scorer projection or event-derived fallback. Those results have a different identity and evidence basis from scalar memory keyed by a string. Keep the two displays independent. `hosted/jm_hosted/routers/dashboard.py:388–423,504–517`, `hosted/jm_hosted/routers/score.py:95–104`. |
| Seed through the real API | Score and verify each accept one request. The batch endpoint handles entity records. Plan 230 score calls, 160 verifies and two space creations plus inspection and retries. Each memory subject needs a non-UUID ID and final **signed, quality-bearing** evidence. Unsigned quality is rejected even with a reported policy. Use an isolated test oracle and the existing signing contract. Never reuse an owner key in a public page. `hosted/jm_hosted/routers/score.py:41–47,95–98`, `hosted/jm_hosted/routers/verify.py:48,127–129`, `hosted/jm_hosted/routers/entities.py:206`, `hosted/jm_hosted/scoring/evidence.py:103–118,131–150`, `hosted/tests/test_entity_step_change.py:74–81`. |
| Reuse data builders selectively | The 301-receipt export test clones a single scored decision. The dashboard helper can construct 200+ decisions and final verdicts directly, and CDK has a 200-opportunity replay stream. These are useful volume/trajectory inputs. None of those helpers creates the required two hosted spaces with signed observations and entity stats through the API. Use the real score→verify test pattern for integration and validate learner state after seeding. `hosted/tests/test_export.py:40–49`, `hosted/tests/test_dashboard.py:28–40`, `tests/cdk/test_single_space.py:16,63`, `hosted/tests/p2_helpers.py:13–33`. |
| Keep demo runs isolated and resumable | Dedicated synthetic tenant, reserved names with fixture version, positive target-tenant/base-URL check, a manifest of owned space IDs and configuration fingerprints. On an unrecognized existing space stop before writes. Persist the exact request, stable idempotency key and signed observation (including its timestamp) before sending. On restart replay identical bytes and recover the server-issued receipt ID. Stop on 409 conflicts. Inspect completed counts per space, category and entity. Do not reset a shared space. `hosted/jm_hosted/routers/spaces.py:60–72`, `hosted/jm_hosted/storage/flows.py:364–380`, `hosted/jm_hosted/routers/score.py:132–142,184–196`, `hosted/jm_hosted/routers/verify.py:69–96`. |
| Budget and admission | Preflight two available spaces, three memory subjects, eligible features and 230 remaining monthly decisions. Free has one space. Pro includes Entity Memory and has 15 spaces and 200K monthly decisions. The tenant-wide 60-second request window allows 10/min on Free, 100/min on Starter and 1,000/min on Pro. Pace requests, honor Retry-After for admission, stop on monthly exhaustion or plan denial; preserve the manifest. Local tests should use isolated fixtures, without depending on an exemption in the production design. `hosted/jm_hosted/billing/tiers.py:26–32,60–65`, `hosted/jm_hosted/billing/feature_gate.py:15,35`, `hosted/jm_hosted/middleware/tenant_rate.py:12,37–56,64–74`, `hosted/jm_hosted/routers/score.py:143–155`. |
| Preserve clients, old receipts and access | Adding an optional field server-side can break strict clients. The local SDK rejects extra keys and validates the whole score response. Its Score is already behind the server; the previous CDK run recorded three resulting failures (`docs/session_state.md:6154`). Use the existing server fields and add backwards-readable SDK models for those fields, keeping old defaults and unrelated validation. Treat an absent snapshot or zero count with no stats as “no recorded quality history available”; it cannot distinguish an old row from an unkeyed score. Preserve ledger restrictions, JEV entitlements and recent-only fallback. `sdk/src/jm_sdk/models.py:16,143–151`, `sdk/src/jm_sdk/client.py:130`, `hosted/jm_hosted/models.py:121–134`, `hosted/jm_hosted/routers/ledger.py:62–91,132–135`, `hosted/jm_hosted/routers/jev.py:58–64`, `jm-frontend/src/pages/Decisions.tsx:65–79`. |
| History query and privacy | No migration is required for correctness. Join final verification ledger events to observations and tenant-scoped decisions, enforce workspace access before aggregation, return only counts, rates and times. Inspect EXPLAIN on a large tenant before considering another index. Avoid putting subjects, factors, signed payloads, keys or internal receipt IDs into public replay assets. `hosted/jm_hosted/db/models.py:465–489`, `hosted/migrations/versions/007_ledger_snapshot.py:28–38`, `hosted/jm_hosted/routers/ledger.py:93–105,118–135`. |

## Execution work orders (Astra-validated)

Estimates are engineering hours including focused tests. The paths below are repository-relative. New names specify proposed interfaces. Existing source locations and constraints are cited above.

1. **SDK score parity and evidence fixture, 3 h.** Update `sdk/src/jm_sdk/models.py` Score to accept the existing uncertainty, propagated-factor and three memory fields. Keep strict decoding for unknown fields and parse saved older payloads. Update `sdk/tests/test_client.py` with `test_score_current_hosted_shape` and `test_legacy_score_without_memory`. Run existing `tests/cdk/test_live_adapter.py` against a real local hosted response. Use the hosted signing fixture for seeder tests (`hosted/tests/test_entity_step_change.py:74–81`).
2. **Two-space data and evidence export, 6 h.** Create `scripts/seed_expertise_journey.py` with `seed_journey(client, fixture, journal) -> JourneySummary` and `fixtures/expertise_journey/v1.json` defining categories, factors, subjects and deterministic synthetic truths. Create a journal in a private run directory. Default CLI to local preflight, require explicit target and apply for writes. Mature target 200 scored / 150 final, three subjects with 50 quality observations each, nine categories with support concentrated in four. Early target 30 / 10 final. Submit in chronological batches, continue scoring after quality accumulates, and include holds/misses. Capture measured category gates, JEV, final counts and one redacted receipt. Validate the actual four-open/early-closed targets in the local demo; if they fail, diagnose support or evidence policy before publishing. A mixed-category dashboard can show CLOSED even with four OPEN (`hosted/jm_hosted/routers/dashboard.py:239–247`). Test in new `hosted/tests/test_expertise_journey_seed.py` with `test_resume_after_score_before_verify`, `test_identical_rerun_has_no_extra_decisions`, `test_unowned_space_and_conflict_abort`, `test_seed_respects_retry_after` and `test_mature_and_early_actual_counts`. Requires work 1 for SDK use.
3. **Verification-time trajectory, 7 h.** Implement `async def accuracy_history(space_id: UUID, request: Request, tenant: str = Depends(tenant_id), max_points: int = Query(200, ge=2, le=500)) -> AccuracyHistory` in new `hosted/jm_hosted/routers/accuracy_history.py`, register GET `/v1/spaces/{space_id}/accuracy-history` via `hosted/jm_hosted/routers/features.py` alongside the existing space-scoped dashboard routes. Define the response models in the new module. Return total_verified and points with verified_count, verified_at (UTC), cumulative_confirmed, cumulative_accuracy, rolling_n, rolling_confirmed and rolling_accuracy. Process only CONFIRM/OVERRIDE once per receipt, ordered by verified_at then receipt ID in both stores. Window is the current and previous 49 final labels, including partial windows; emit the first/last and evenly spaced ordinals if over max_points. Calculate windows over the full stream before sampling. One consistent DB read, empty points for no finals, scoped 404 for unknown/foreign space, dashboard-equivalent access. Preserve the existing timeline contract. Create `jm-frontend/src/components/shared/AccuracyHistoryChart.tsx`; integrate into OverviewTab in `jm-frontend/src/pages/SpaceDetailPage.tsx`, keep Gate history. Provide a cumulative/last-50 toggle. Horizontal axis is verified count; label both numerator and denominator, timestamp and window in an accessible table/tooltip. Use the existing scoped reader (30-second cache and retry/invalidation in `jm-frontend/src/pages/data.tsx:21–68`). Update `hosted/tests/test_dashboard.py`, `jm-frontend/tests/space-detail.spec.ts`; add `hosted/tests/test_accuracy_history.py` covering `test_verification_order_and_equal_times`, `test_no_label_and_duplicate_replay`, `test_late_label_and_last_50_across_sampling_boundary`, `test_history_sql_memory_parity`, `test_empty_and_cross_tenant_history`. Can start immediately.
4. **Receipt and entity explanation, 3 h.** Create `jm-frontend/src/components/shared/EntityMemoryProvenance.tsx`. Extend the optional snapshot fields in `jm-frontend/src/pages/data.tsx` and `jm-frontend/src/pages/OnboardingPage.tsx`. Render on `jm-frontend/src/pages/Decisions.tsx` expanded full score events and on an onboarding receipt only when recorded data supports it. Keep first-score onboarding unkeyed. Show quality count, signed offset and mean. For a positive count with zero offset say “No confidence adjustment”; suppress unsupported badges in recent-only results. Relabel count/weight in `jm-frontend/src/pages/EntityMemoryPanel.tsx`. Update `jm-frontend/tests/entity-memory.spec.ts`, `jm-frontend/tests/onboarding.spec.ts` and `jm-frontend/tests/space-detail.spec.ts` with `receipt uses the issued quality snapshot`, `zero offset keeps history visible`, `legacy and recent-only rows omit provenance` and `entity detail labels local weight`. Can start immediately.
5. **Paired comparison, 2 h.** Create `jm-frontend/src/components/shared/LearnedVsCold.tsx` and mount in OverviewTab. Consume /jev unchanged. Label the two arms “Learned space scorer” and “Configured starting scorer”; show paired count, fraction of issued decisions covered and percentage-point difference. Distinguish unavailable plan, empty evidence, read error and negative lift. Update `jm-frontend/tests/space-detail.spec.ts` with `paired comparison shows negative delta`, `no pairs yields no estimate`, `plan denial leaves overview usable`. Run existing `hosted/tests/test_jev.py` as the API contract. Can start immediately.
6. **Offline replay, screenshots and LP-21, 4 h.** From the measured run produce a sanitized static projection at `experiments/je-demo/expertise_journey_v1.js` (local bundled data, no authenticated runtime fetch). Wire it into renderSample in `experiments/je-demo/brain_demo.html`. Update `experiments/je-demo/brain.html` between architecture and pricing and add compressed assets under `experiments/je-demo/assets/expertise-journey/`. Reuse measured or newly captured frames; verify source files and labels rather than assuming the original screenshot checklist is current. Link to brain_demo.html#sample. Update `tests/hf-demo/brain-demo.spec.ts` with `mature replay works with API traffic blocked` and `tour exits to live setup`; configure a local static base for verification in `tests/hf-demo/playwright.config.ts` and `tests/hf-demo/suite.ts`. Both select the hosted origin today (`tests/hf-demo/playwright.config.ts:6`, `tests/hf-demo/suite.ts:3–6`). Compare displayed counts with the exported fixture and check mobile/dark and keyboard access. Depends on 2–5. Landing sources: `experiments/je-demo/brain_landing_versions.md:5–9`, `experiments/je-demo/brain.html:234,436`.

**Dispatch estimate:** 25 engineering hours. Start 1, 3, 4 and 5 independently, then 2 after 1. Finish with 6 and the integrated local journey. The original one-day estimate and HF option B above are superseded.

### Single consolidated implementation prompt (Astra-validated)

> Model Astra, high reasoning. Implement work orders 1–6 in this document, using the validated sections as the acceptance contract. Pre-read docs/session_state.md and this design; inspect the two scoring implementations, evidence resolver, gate, ledger schema and migration 007, dashboard timeline, JEV, SDK Score, Entity Memory panel, Decisions, Onboarding, Overview and HF sample tour at the cited lines. Reproduce the current SDK/hosted score mismatch locally. Implement receipt compatibility, the isolated resumable synthetic seeder, bounded verification-order history, receipt provenance, local-weight labels, paired JEV panel and shared offline evidence for HF/LP. Use a local paid-tier fixture with synthetic signed quality. Run the seeder twice and interrupt it once between issuance and verification. Compare API results against the saved fixture and capture a real expanded receipt. Report sample sizes, nulls, zero/negative deltas and actual gates. Deliver the source, tests, redacted fixture, local screenshots and session record.
>
> Verify from the repository root with `python -m pytest hosted/tests/test_score.py hosted/tests/test_entity_memory.py hosted/tests/test_dashboard.py hosted/tests/test_ledger.py hosted/tests/test_jev.py hosted/tests/test_accuracy_history.py hosted/tests/test_expertise_journey_seed.py -q --timeout=120`, `python -m pytest sdk/tests/test_client.py tests/cdk/test_live_adapter.py -q --timeout=120` (separate suite invocations if package roots collide), and `python -m mypy hosted/jm_hosted/routers/accuracy_history.py scripts/seed_expertise_journey.py --config-file pyproject.toml`. Run history parity on both memory and migrated SQL fixtures and inspect PostgreSQL EXPLAIN for a large history. In jm-frontend run `npx tsc --noEmit`, `npm run build`, and `npx playwright test tests/space-detail.spec.ts tests/entity-memory.spec.ts tests/onboarding.spec.ts tests/dashboard.spec.ts`. Serve experiments/je-demo on loopback, set the HF test base to it and run the sample-tour tests from tests/hf-demo with `npx playwright test brain-demo.spec.ts -g "mature replay|tour exits|demo data starts"`. Inspect the local LP and replay at phone and desktop widths in both themes. Run `git diff --check` and append measured outcomes and any outstanding failures to docs/session_state.md.
