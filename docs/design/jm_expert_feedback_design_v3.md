# JM Expert Feedback Loop — Design Document v3

**Date:** December 12, 2026
**Status:** Architecture reviewed against hosted JM at 305b19b and installed GAE 0.10.0. Implementation and pilot qualification are planned.
**Depends on:** JM v2 design (jm_v2_design_v1.md), RL Architecture (rl_architecture_outreach_v6_2_v12.md), GAE 0.10.0 (GLVQScorer)
**Target:** JM v3.2

---

## 1. Thesis

Expert feedback is not an input channel. It is a correction signal that flows through reward functions.

The Thoughtworks model (Elliott, Dec 2026) treats expert judgment as direct training data: an expert marks up a draft, the corrections become the learning signal. This scales linearly with expert effort. Every decision needs an expert. The expert becomes the bottleneck. The system learns what the expert says, not what the world confirms.

The RGI model inverts this. The expert is one of three signal sources, and the least preferred one. The system learns from what happens (implicit outcomes), from relative preferences when it needs guidance (preference pairs), and from explicit corrections only when the conservation gate demands it (binary verify). The reward function — not the expert — drives the centroid update. The regime detector drives the investigation budget and the AE trigger. Expert effort decreases as the system calibrates; in the Thoughtworks model, expert effort is constant.

### The opening number: expert effort decays from 100% toward a floor

| Phase | Decisions | Expert effort | Signal source | Why effort drops |
|---|---|---|---|---|
| Cold start | 0 – N₀ | 100% | Binary verify | Gate CLOSED everywhere |
| Calibration | N₀ – N_inflection | 60–80% | Verify + first outcomes | Categories opening |
| Convergence | N_inflection – ~5×N_inflection | 10–20% | Outcomes + preference pairs | Implicit signal dominates |
| Steady state | 5×N_inflection + | audit floor + drift bursts | Outcomes (passive) + audit | Only drift triggers active sampling |

N₀ ≈ 50 and N_inflection ≈ 330 in the clinical triage domain (EXP-RL-DIRECT). Other domains will differ. The phases are structural; the specific decision counts are domain-dependent.

**Effort floor.** For a reporting interval with N eligible receipts, compute the minimum invited fraction as |audit ∪ mandatory review ∪ drift burst ∪ support replenishment| / N. At 2% uniform invitation the expected audit component is 2%; realized completions depend on response. For long-tail categories review can remain above 50%. Report actual reviewer time and unique reviewed receipts separately.

**Prerequisite.** Effort can fall once independent evidence satisfies the category and tenant gates. Accuracy alone cannot predict gate opening.

The scorer selects actions from geometry (G1). During cold start a final verification can accumulate evidence while the gate is closed. Hosted verification recomputes the gate including that final and mutates geometry only for an eligible in-window receipt with an OPEN gate. Apply the same guard to live feedback geometry. Automation remains subject to the additional autonomy and tenant limits.

---

## 2. Why Direct Expert Input Is Wrong

### 2.1 The Thoughtworks approach

Elliott's "judgment checkpoints" insert an expert at four points: (1) the AI produces a draft, (2) the expert marks it up, (3) the diff becomes training data, (4) the system fades scaffolding as it learns. This is DAgger (Dataset Aggregation, Ross et al. 2011) — interactive imitation learning.

DAgger has three problems in production. Note that gated-query DAgger variants (SafeDAgger, ThriftyDAgger) partially address expert cost, but none address noise or availability:

**Expert noise.** Two experts mark up the same draft differently. DAgger has no mechanism to detect or resolve expert disagreement — it treats both as ground truth and the system oscillates. JM v1's binary verify has the same vulnerability (two physicians override the same case differently → contradictory centroid pulls). JM v3.2's preference pairs and regime detection (OSCILLATING regime, §4) provide the missing mechanism: when contradictory signals produce directional oscillation, the system detects it and requests preference pairs to disambiguate rather than blindly averaging.

**Expert cost.** Every decision needs an expert review. At 50 decisions/day across 10 categories, that's 500 expert-minutes/day. The cost never decreases to zero. There is no mechanism tied to convergence detection.

**Expert availability.** The expert is a single point of failure. If the expert is unavailable, the system stops learning. If the expert changes (turnover), the new expert's preferences conflict with the old expert's training data.

### 2.2 The RGI approach

The expert is the most expensive, least scalable, and most noisy signal source. Use them last:

| Priority | Signal source | Expert cost | Signal quality | When to use |
|---|---|---|---|---|
| 1 | Implicit outcomes | Zero | High (what actually happened), but confounded — outcome depends on action taken | Always — passive collection |
| 2 | Preference pairs | Low (comparison, not generation) | Medium (1 bit + margin resolution per pair) | When regime is DRIFTING or OSCILLATING |
| 3 | Binary verify | High (generation or override) | log₂(n_actions) bits per override | When gate is CLOSED and no other signal exists |

The reward function consumes all three. The conservation gate counts only binary verify and outcome-derived labels toward α, q, V (§8.1). Preference pairs improve centroid geometry but do not count as gate evidence — they rank two actions for one receipt without establishing its realized outcome.

---

## 3. Three Signal Types — Formal Specification

### 3.1 Binary verify (existing, JM v1)

The current `verify()` endpoint. Expert confirms or overrides.

**API.** POST /v1/spaces/{space_id}/verify takes receipt_id, evidence_id, observed_at, executed_action and policy-dependent signed evidence. The service resolves and adjudicates the outcome. A provisional NO_LABEL can precede one final. Each eligible final contributes once; verification uses the issuance vector, recommended action, confidence and resolved ground truth. Preserve the existing scorer's confirm pull, override push/pull, clipping, decay and gated no-op paths.

**Signal characteristics:**
- Override carries up to log₂(n_actions) bits (names the correct action)
- Confirm carries 1 bit (correct / incorrect)
- Requires expert availability at verification time

### 3.2 Preference pairs (new, JM v3.2)

An authorized reviewer compares the two highest ranked actions on one issued receipt.

**Same-case top two.** Bind the two distinct actions to the immutable ranked response, preserving its tie order.

**API:** `POST /v1/spaces/{space_id}/verify_preference`
```json
{
  "receipt_id": "...",
  "winner_action": "escalate",
  "loser_action": "monitor",
  "margin": 0.8,
  "annotator_id": "reviewer_7",
  "assignment_id": "00000000-0000-4000-8000-000000000007"
}
```

Changed from v2: preference is anchored to a single receipt (one decision context), not two separate receipts. The expert sees the top-2 actions for that case and picks the better one.

**Centroid update: proposed Bradley–Terry extension to GLVQScorer.**

Use a one-sided Bradley–Terry surrogate on the closest prototype of each named action. Compute both gradients on the same pre-update geometry.

```
# Bradley-Terry likelihood
Δd = ‖f - μ_{c,loser}‖² - ‖f - μ_{c,winner}‖²
σ_bt = sigmoid(Δd / τ)

# Self-limiting weight: vanishes once the preference is already satisfied
w = (1 - σ_bt)

# Soft margin label: m_target = (1 + margin) / 2
# A satisfied soft target has zero effective weight after clamping.
w = (1 + margin) / 2 - σ_bt

# Updates on separate action centroids
μ_{c,winner} ← μ_{c,winner} + η_pref · max(w, 0) · (2/τ) · (f - μ_{c,winner})
μ_{c,loser}  ← μ_{c,loser}  - η_pref · max(w, 0) · (2/τ) · (f - μ_{c,loser})

where η_pref = 0.005  (tuned for 2/τ = 20 at τ = 0.1)
```

Key properties:
- **Self-limiting:** w → 0 once the scorer already agrees with the preference. No unbounded push.
- **Separate centroids:** winner and loser are distinct action prototypes. No single μ_c confusion.
- **Pair weight.** Use the preference weight above. Only the separate verified GLVQ override path multiplies repulsion by penalty_ratio.
- **Bounded coordinates.** Project both results into [0,1]. Repulsion can leave the observed convex hull.
- **GAE extension required.** Installed GAE 0.10.0 exposes `GLVQScorer.update(f, category_index, action_index, correct, gt_action_index=None, confidence=None)`. It uses distance ratios over (d+ + d−)², override-weighted repulsion and verification counters. There is no learn method. Add a geometry-only preference operation taking explicit winner, loser, margin and learning rate. Share factor checks, nearest-index selection (first on ties) and projection. Use a stable sigmoid, finite margin in [0,1] (omitted = 1), freeze/pause guards and displacement reporting. Leave verified, correct, decision and decay counts untouched.
- Hosted uses a three-axis ProfileScorer checkpoint. Share the numerical kernel on views with a singleton prototype axis. Persist the existing shape, revision and MAC. Native GLVQ uses four axes. Qualify an explicitly pinned extended wheel before enabling the adapter. Historical scorers and receipts retain their engine/version identity.

**Gate integration:** Preference pairs do NOT count as gate observations. They improve centroid geometry but are not independently verified outcomes. The gate requires binary verify or outcome-derived labels.

**Pair selection (conservation-driven active sampling):**
```
# Configurable per space
MARGIN_SAFE = 0.10
MARGIN_BOUNDARY = 0.05

def should_request_preference(regime, gate_status_c, accuracy_c, q_required):
    if q_required is None or q_required > 1 or accuracy_c is None:
        return False  # independent review supplies missing support
    if gate_status_c == OPEN and accuracy_c > q_required + MARGIN_SAFE:
        return False
    if regime in (DRIFTING, OSCILLATING):
        return True
    if abs(accuracy_c - q_required) < MARGIN_BOUNDARY:
        return True
    return False
```

Maximum 3 preference requests per annotator per session (cognitive load bound). Annotator ID is required (§7.1) for disagreement attribution.

### 3.3 Implicit outcomes (new, JM v3.2 — via v3.1 connectors)

Observe what actually happened without asking anyone.

**API:** `POST /v1/spaces/{space_id}/observe_outcome`
```json
{
  "receipt_id": "...",
  "outcome": {
    "metric": "resolution_time_hours",
    "value": 4.2,
    "direction": "lower_is_better"
  },
  "source": "hubspot",
  "source_event_id": "evt_7",
  "execution_evidence_id": "execution_4",
  "metric_version": 1,
  "observed_at": "2026-12-12T08:00:00Z"
}
```

The contract freezes the ranking method, units and cohort. Each observation records the sequence watermark of the historical sample used to compute its rank.

**Quality normalization: per-category rolling quantile rank.**

v2 used `(baseline - value) / baseline`, which is fragile (near-zero division, asymmetric scaling, confounded by case difficulty). v3 uses a quantile rank within the category's outcome history:

```
F̂(v) = (number strictly below v + 0.5 × number tied with v) / number of prior observations
quality = 2 · F̂(v) - 1    # maps to [-1, 1], 0 = median outcome

# Direction correction
if direction == "lower_is_better":
    quality = -quality     # lower values → positive quality
```

Properties:
- Scale-free — works identically for resolution times (hours) and accuracy rates (0-1)
- Symmetric — equal sensitivity to improvements and degradations
- Self-calibrating — baseline is the empirical distribution, not a fixed number
- Requires ≥ 20 observations before first update (bootstrap period)

**Outcome-derived shadow update.** Use the executed action and issuance factors; proposed base rates are 0.05 for attraction and 0.01 for repulsion. Clip resulting coordinates to [0,1]. Require a qualified contract and §12.1 eligibility. Replay never accrues a second update.
```
if quality > significance_threshold:
    # Good outcome: attract the chosen action's centroid
    μ_{c,a} ← μ_{c,a} + η_confirm · |quality| · (f - μ_{c,a})
    
elif quality < -significance_threshold:
    # Bad outcome: NO attraction. Repulsion or skip.
    # A bad outcome names no alternative action, so attraction toward f
    # would pull the centroid toward the bad case (v2 sign error).
    # Option A: skip (conservative — no update on bad outcomes)
    # Option B: repel the chosen action's centroid
    μ_{c,a} ← μ_{c,a} - η_override · |quality| · (f - μ_{c,a})
    # Use Option B only after ≥ 50 outcome observations (sufficient statistics)
    
else:
    no update (within noise band)
```

**Gate integration.** Independently validated eligible outcomes may enter the effective-label projection in §8.1. Rank alone measures relative performance. A v3.1 entity ingest or connector replay has no scoring, learning or ACT side effects. The v3.2 connector must make a separately authorized observation on an existing receipt under its versioned metric contract.

**Known limitations:**
- Outcomes are observed only for the action taken. There is no counterfactual (what would have happened under a different action). The loop is self-confirming for near-deterministic selection (τ = 0.1). This is an inherent limitation of observational data.
- In clinical triage, the outcome is affected by the triage decision (treatment effect). Quality is a composite of decision quality and downstream care quality. Flag this per-domain.
- Nightly connector syncs produce batches of outcomes. Process them in decision-time order, not arrival-time order, to avoid regime detector artifacts.

**Outcome metric contract (one immutable version per space).** Example proposed owner request. Admission validates source and the named label mapping against an approved registry. A shadow-only mapping produces diagnostics until the owner approves a new active version.
```json
{
  "outcome_metrics": [
    {
      "name": "resolution_time_hours",
      "direction": "lower_is_better",
      "units": "hours",
      "source": "hubspot",
      "maturity_delay_seconds": 86400,
      "max_lateness_seconds": 604800,
      "primary_label_mapping": "shadow_only",
      "significance_threshold": 0.1,
      "bootstrap_min": 20
    }
  ]
}
```

---

## 4. Regime Detection — Replacing Δ/Δ'

v2's displacement-based regime detector was mathematically inert (Fable finding B1: DELTA_HIGH=0.05 unreachable after initial updates; Δ' telescopes to single-sample noise). v3 replaces it entirely with three scale-free statistics that require no per-space threshold calibration.

### 4.1 Three detection statistics

For each category c, maintain a rolling window of W=20 centroid updates. After each update, compute:

**Stat 1: Net-to-path ratio (NPR).** Scale-free regime separator.
```
net = ‖μ_{c}(t) - μ_{c}(t-W)‖₂           — net displacement over window
path = Σ_{i=t-W+1}^{t} ‖μ_{c}(i) - μ_{c}(i-1)‖₂  — total path length

NPR = net / path   if path > 0, else 0
```
- NPR ≈ 1.0: directional movement (calibration or drift)
- NPR ≈ 1/√W ≈ 0.22: random walk (stationary noise)
- NPR ≈ 0: oscillation (alternating pulls cancel out)

**Stat 2: Residual trend (CUSUM).** Detects sustained mean shift against a pre-update reference.
```
r_t = ‖f_t - μ_{c,a}(t-1)‖₂ / √d        — normalized residual (d = n_factors)
S_t = max(0, S_{t-1} + r_t - r̄ - k)     — upper CUSUM
S̄_t = max(0, S̄_{t-1} + r̄ - r_t - k)   — lower CUSUM

where r̄ and σ_r are frozen from 100 preceding observations (§12.1)
      k = 0.5 · σ_r   (slack parameter, half a standard deviation)
      h = 4.0 · σ_r   (starting threshold; validate empirically)
```
- S_t > h: upward shift detected (residuals growing = drift or new distribution)
- S̄_t > h: downward shift detected (residuals shrinking = convergence)
- Both below h: stationary

**Stat 3: Directional consistency (lag-1 cosine).** Detects oscillation in direction, which ‖·‖ discards.
```
d_t = μ_{c}(t) - μ_{c}(t-1)              — displacement vector
cos_t = d_t · d_{t-1} / (‖d_t‖ · ‖d_{t-1}‖)  — lag-1 cosine similarity

C̄ = EMA(cos_t, α=0.15)                   — smoothed directional consistency
```
- C̄ > 0.5: consistent direction (calibration or drift)
- C̄ ∈ [-0.2, 0.5]: random direction (stationary)
- C̄ < -0.2: alternating direction (oscillation — two experts, conflicting signals)

### 4.2 Regime classification

```
def classify_regime(NPR, S_t, S̄_t, C̄, h):
    if C̄ < -0.2:
        return OSCILLATING        # directional reversal dominates
    if S_t > h:
        if NPR > 0.6:
            return DRIFTING        # sustained directional shift
        else:
            return CALIBRATING     # large residuals, no net movement = learning
    if S̄_t > h and NPR < 0.15:
        return CONVERGED           # residuals shrinking, no net movement
    if NPR > 0.6 and S_t < h:
        return CALIBRATING         # directional movement, residuals stable
    return STATIONARY              # none of the above — normal operation
```

Five regimes (added STATIONARY for the gap between CONVERGED and CALIBRATING). Hysteresis: a regime holds for at least 5 updates before reclassification (dwell time).

**Properties vs v2:**
- No per-space thresholds to calibrate (NPR and cosine are scale-free)
- Estimate in-control run length and detection delay on held-out traces. Adaptive baselines, sampling and autocorrelation change textbook run lengths.
- Oscillation detected in direction, not magnitude
- No dead-code regimes — all five are reachable under normal operation

### 4.3 Integration with enrichment controller and AE

```
def compute_budget(confidence, regime):
    base = learned_controller_budget(confidence)
    adjustment = {
        CALIBRATING: -0.3,
        CONVERGED: 0.0,
        STATIONARY: 0.0,
        DRIFTING: +0.5,
        OSCILLATING: +0.7,
    }[regime]
    return clip(base + adjustment, 1.0, max_reads)
```

AE trigger: proposes variant when regime is DRIFTING for ≥ 10 consecutive updates. Suppresses when regime transitions from DRIFTING to CALIBRATING (self-correcting).

---

## 5. The Expert Effort Decay Function

The four-phase decay is in §1. The mechanism:

**Phase 1 — Cold start (0 – N₀).** Gate CLOSED on all categories. Binary verify only. Expert reviews every decision. Outcomes begin arriving but bootstrap_min not yet met.

**Phase 2 — Calibration.** Some categories meet the hosted support and signal thresholds. Approved outcomes may contribute under §8.1 once mature and bootstrapped. Sample near-boundary cases. The 60–80% effort range is a pilot hypothesis.

**Phase 3 — Convergence (N_inflection – ~5×N_inflection).** The pilot hypothesis is 10–20% expert effort if most categories open and qualified outcomes provide most labels. Uniform audits continue alongside required reviews.

**Phase 4 — Steady state.** Measure the union of audit, support and drift workloads (§1). Single-digit effort is a hypothesis for high-volume categories with mature, independently validated outcomes.

**The audit stream.** Independently invite an issuance-time uniform sample (default 2% per space) across all regimes. Evaluate accuracy on this cohort separately from targeted reviews. Report invitations, completion and missingness by category.

**Contrast with Thoughtworks:** Expert effort is constant at ~100% in every phase. DAgger's "fading" reduces scaffolding but NOT review volume.

---

## 6. Mathematical Specification

### 6.1 Centroid update — per-action, all three signal types

The centroid tensor is category × action × factor. Each update acts on one or two specific action centroids μ_{c,a}, not on a category-level μ_c.

```
Binary verify (confirm):
    μ_{c, executed_action} ← μ_{c, executed_action} + η_confirm · (f - μ_{c, executed_action})

Binary verify (override, schematic; delegate to existing update):
    push the recommended action and pull the resolved action with the configured rates and guards

Preference pair (RSLVQ):
    Δd = ‖f - μ_{c,loser}‖² - ‖f - μ_{c,winner}‖²
    w = max(0, (1+margin)/2 - sigmoid(Δd/τ))
    μ_{c,winner} ← μ_{c,winner} + η_pref · w · (2/τ) · (f - μ_{c,winner})
    μ_{c,loser}  ← μ_{c,loser}  - η_pref · w · (2/τ) · (f - μ_{c,loser})

Outcome (positive quality):
    μ_{c, taken_action} ← μ_{c, taken_action} + η_confirm · |quality| · (f - μ_{c, taken_action})

Outcome (negative quality, after bootstrap):
    μ_{c, taken_action} ← μ_{c, taken_action} - η_override · |quality| · (f - μ_{c, taken_action})
```

**Per-receipt precedence.** Verify immediately. Stage auxiliary signals until the configured maturity deadline. Under a receipt lock accept at most one training preference and one primary outcome. Extra votes and secondary metrics are diagnostic. Within a batch process preference before outcome. A final verify suppresses outcome learning and takes precedence in gate reads. Keep outcome geometry in an epoch-versioned shadow checkpoint until a finalization policy qualifies. A late superior label invalidates that checkpoint; rebuild it in deterministic order from its prior and surviving eligible effects before use. Preserve issued responses. Never attempt inverse SGD.

**Stationary mean.** Under attraction-only updates, the centroid converges to the η-weighted mean of observed factor vectors for that action: E[μ*] = Σ E[η_i · f_i] / Σ E[η_i]. The stationary variance is E‖μ - μ*‖² ≈ η · σ² · d / 2, with a 1/η ≈ 20-update time constant at η = 0.05.

### 6.2 Regime state vector (per category)

```
State_c = {
    update_buffer: RingBuffer(W=20),   — last 20 (displacement_vector, residual, action_index)
    outcome_buffer: RingBuffer(50),     — last 50 quality scores
    preference_buffer: RingBuffer(20),  — last 20 (margin, annotator_id)
    
    # Computed statistics (§4.1)
    NPR: float,                         — net-to-path ratio
    S: float,                           — upper CUSUM
    S_bar: float,                       — lower CUSUM
    C_bar: float,                       — smoothed lag-1 cosine
    
    regime: enum {CALIBRATING, CONVERGED, STATIONARY, DRIFTING, OSCILLATING},
    regime_held_for: int,               — dwell counter
}
```

Update on each committed nonzero displacement. Partition by tenant, space, agent/global, epoch and category. Reset on axis, engine or semantic epoch change.

### 6.3 Active sampling policy

```
MARGIN_SAFE = 0.10
MARGIN_BOUNDARY = 0.05
AUDIT_RATE = 0.02         — uniform random audit floor

def should_request_feedback(state_c, gate_status_c, accuracy_c, q_required, rng):
    # Uniform audit: always at AUDIT_RATE regardless of regime
    if rng.random() < AUDIT_RATE:
        return "audit_verify"     # binary verify, not preference
    
    if q_required is None or q_required > 1 or accuracy_c is None:
        return "support_verify"

    # Never preference-sample OPEN categories well above threshold
    if gate_status_c == OPEN and accuracy_c > q_required + MARGIN_SAFE:
        return None
    
    if state_c.regime == OSCILLATING:
        return "preference"       # disambiguate conflicting signals
    if state_c.regime == DRIFTING:
        return "preference"       # calibrate against shifting distribution
    if abs(accuracy_c - q_required) < MARGIN_BOUNDARY:
        return "preference"       # near-boundary: refine geometry
    
    return None
```

Use q from the hosted issuance window and q_required in accuracy units (§8.1). Track audit nonresponse separately.

### 6.4 Enrichment budget

Same as §4.3. No change needed from v2 beyond using regime instead of Δ'.

---

## 7. Storage Changes (JM hosted)

### 7.1 Hosted migration and storage contract

Reserve **030_feedback** after Slot 13's planned 029. The inspected hosted versions end at 022_entity_scoring. At dispatch resolve the actual single Alembic head, set its exact revision ID as parent and renumber if 030 is occupied. Use hosted schema translation, uuid_type, timestamp and JSONB/SQLite variants. Upgrade starts empty and disabled. Downgrade in reverse FK order after export or explicit disposal of pilot data.

| Relation | Keys, columns and access path |
|---|---|
| outcome_metrics | PK (tenant_id,space_id,version,metric_name), units, direction, maturity delay, threshold [0,1], integer bootstrap_min in [20,100], trusted source, primary-label mapping and epoch. Freeze on first accepted sample under the same lock. One designated primary metric per partition/category/epoch. |
| preference_observations | UUID PK, scoped receipt FK, opaque reviewer digest, action pair, margin, assignment ID, observed_at, payload digest and sealed response. Unique (receipt_id,reviewer_digest). First accepted training vote wins receipt CAS. Exclude free-text context. |
| outcome_observations | UUID PK, scoped receipt and metric version FKs, source event ID, execution evidence reference, measured/received times, sealed finite value, frozen rank and reason. Unique receipt/metric and scoped source-event/metric. Index partition/category/metric/admission sequence. |
| feedback_effects | Scoped receipt PK, primary outcome, effective label source, preference effect ID, status, revision and epoch. Serialize first effect/replacement per receipt and deduplicate worker retries. |
| category_dynamics | PK (tenant,space,epoch,partition,category), revision, sealed bounded rings, residual baseline, statistics, regime, dwell and proposal watermark. Use a reserved non-null global partition. |
| feedback_assignments | UUID PK, scoped receipt, reason, selection probability, policy version, reviewer/session digest, expiry and disposition. Unique receipt/reason/policy. Index pending claims by scope/deadline/ID. |

Use composite cascading receipt FKs to decisions(tenant_id,space_id,receipt_id), adding a named unique parent index if needed. Use spaces(tenant_id,id) for scoped space FKs. Derive category/partition from the authorized receipt. On each write-owning relation persist the UUID request key, canonical digest, actor scope and sealed response, with a unique index on (tenant_id, space_id, actor_scope, request_key). A semantic duplicate under a new key returns the canonical observation when the payload agrees. Serialize the natural-key and request-key checks with the insert. Index child purge paths. Seal sensitive payloads under tenant-versioned keys.

Fence admission, replay, pages, leases and commit against master §7. Purge votes, outcomes, assignments, effects, samples, buffers and queued proposals before releasing the barrier. Recompute summaries from surviving receipts. Replay journals and reconcile barriers before restore readiness. Shared tensor influence follows the master aggregate policy. Deny persistent feedback for ZDR. Keep case data out of logs.

### 7.2 New API endpoints

```
POST /v1/spaces/{space_id}/verify_preference    — same-case top-2 preference
POST /v1/spaces/{space_id}/observe_outcome       — implicit outcome from connector
POST /v1/spaces/{space_id}/outcome_metrics       — define metrics (before first outcome)
GET  /v1/spaces/{space_id}/dynamics              — regime state per category
GET  /v1/spaces/{space_id}/feedback_summary      — effort stats, regime breakdown, audit rate
GET  /v1/spaces/{space_id}/suggest_preference    — get a receipt + top-2 actions to present
```

### 7.3 SDK changes

```python
client.verify_preference(space_id, receipt_id, winner_action, loser_action, assignment_id=assignment_id, margin=1.0, idempotency_key=key)
client.observe_outcome(space_id, receipt_id, metric, value, metric_version=1, direction=direction, source=source, source_event_id=event_id, execution_evidence_id=execution_id, observed_at=observed_at, idempotency_key=key)
client.define_outcome_metric(space_id, metric_contract, expected_version=0, idempotency_key=key)
client.get_dynamics(space_id)
client.get_feedback_summary(space_id)
client.suggest_preference(space_id, category=None)
```

---

## 8. Integration with Existing Architecture

### 8.1 Conservation gate — signal integration

Hosted scoring/gate.py::category_gate sorts by (scored_at, receipt_id) and takes the latest 100 issued receipts per category. I counts issuances, V counts distinct final labels, C counts confirmations. α=V/I, q=C/V, signal=αqV, θ=23.53/(αV). Empty support closes the gate. OPEN requires V≥20 and signal≥θ. Wilson autonomy rules and master §§15–16 partition/tenant ceilings still apply. For sampling use q_required=θ/(αV) when defined; absent support or q_required>1 calls for independent verification.

| Signal | Contribution for an issued receipt |
|---|---|
| Verify or audit verify | CONFIRM adds one to V and C. OVERRIDE adds one to V. NO_LABEL and exact replays add neither. |
| Preference, duplicate, immature, neutral, expired or secondary metric | None. |
| Qualified primary outcome | Require execution evidence, frozen metric mapping, bootstrap, maturity and independent provenance. Favorable execution of the recommendation can confirm; an unfavorable result can mark it incorrect only if the approved mapping validates this inference. A bad outcome following a different action cannot label the original recommendation. Never infer an unobserved successful alternative. |

Select one effective source per receipt, final verify first, otherwise admitted primary outcome. Retain reported/attested provenance and enforce attested_only. Update pooled tenant sums once under the same fence. No synthetic verification, double billing or duplicate webhook. Outcome gate credit remains shadow-only until validation against independently reviewed labels.

RL architecture §§3.4/3.6 describes G-REL (0.7× rolling baseline) and G-RATE (W=20, 0.85× threshold) as additional vetoes. The inspected hosted function implements the absolute floor and support minimum. Consume qualified deployment guards where present; explicitly report absolute-only status otherwise. Three-layer pilot qualification requires all three. Regime cannot authorize or revoke autonomy.

### 8.2 Enrichment controller

Gains regime input (§4.3). Adjustment is additive and bounded: ±0.7 reads maximum.

### 8.3 AgentEvolver

Proposes variant when DRIFTING for ≥ 10 consecutive updates. Suppresses when transitioning to CALIBRATING.

### 8.4 LangChain callback

`JudgmentMemoryCallback` gains `on_outcome(receipt_id, metric, value, direction)` for chains that produce measurable outcomes. Preference pairs require UI and are collected via the API.

---

## 9. What This Is NOT

1. **Not a human-in-the-loop system.** The expert provides observations. The centroid makes decisions within conservation bounds.

2. **Not DAgger / imitation learning.** We don't learn to imitate the expert. We learn centroid geometry from verified outcomes. Expert correction is one type of observation with specific noise characteristics. (Note: attraction toward expert-confirmed cases IS supervised learning from expert labels. The distinction is that supervision is one of three signal sources, governed by the conservation gate, and decays in volume as the system calibrates.)

3. **Not RLHF.** RLHF trains a reward model from preferences and uses it to fine-tune a generative model. JM's centroid geometry serves as both the reward model (it maps factor vectors to action probabilities) and the action selector — no generative model in the loop. The centroid update μ ← μ + η(f - μ) is SGD on ½‖f - μ‖², so "gradient-based" is accurate. The distinction from RLHF is that there is no separate model being fine-tuned — the update target IS the action selector.

4. **Not the Thoughtworks model.** Expert effort decays. The regime detector tells you when the system has calibrated. DAgger has no equivalent.

5. **Preference objective.** The pair loss is a one-sided soft-target Bradley–Terry surrogate on squared distances. RSLVQ motivates likelihood-based prototype learning. The exact extension and its differences from the shipped GLVQ margin update are specified in §3.2.

---

## 10. Competitive Positioning

| Dimension | Thoughtworks (Elliott) | RLHF (OpenAI et al.) | JM v3.2 (RGI) |
|---|---|---|---|
| Expert effort | Constant (~100%) | Front-loaded then zero | Decaying (100% → audit floor) |
| Signal types | Direct correction | Preference pairs | Three-signal (verify + preference + outcome) |
| Learning target | Imitate expert | Maximize reward model | Centroid geometry from mixed signals |
| Convergence detection | None (DAgger variants: limited) | Reward model accuracy | NPR + CUSUM + directional cosine |
| Active sampling | None | Uncertainty sampling | Conservation-gate + regime-driven |
| Model dependency | Tied to specific LLM | Tied to reward model + policy | Model-independent (geometry) |
| Auditability | Diff trail | Reward model (opaque) | Centroid displacement (inspectable) |
| Safety | Expert override | RLHF alignment | Conservation law + three-layer gate |
| Regime detection | None | None | Five regimes with empirical false-alarm and delay measurements |
| Self-confirming bias | Not addressed | Not addressed | Acknowledged (§3.3), mitigated by audit stream |

---

## 11. Implementation Sizing

| Component | Effort | Depends on |
|---|---|---|
| Preference API + storage + RSLVQ update via GLVQScorer | 3 days | JM v3.0 (entities), GAE 0.10.0 |
| Outcome API + storage + quantile normalization + metric contract | 2.5 days | JM v3.1 (connectors) |
| Regime detector (NPR + CUSUM + cosine + hysteresis) | 2.5 days | Preference + outcome APIs |
| Active sampling + audit stream + conservation integration | 1.5 days | Regime detector |
| Enrichment controller + AE extensions | 1 day | Regime detector |
| SDK + LangChain extensions | 1.5 days | All APIs |
| Integration testing (10 proof groups) | 2 days | All above |
| **Total** | **14 days** | JM v3.1 + GAE 0.10.0 |

---

## 12. Proof Groups (10)

1. **Preference update** — compare both displacements to the analytical clipped Bradley–Terry step including ties, projection and a satisfied margin. Every verification counter stays unchanged.
2. **Outcome quantile normalization** — validate signed midrank in both directions, including ties, bootstrap and frozen contract versions.
3. **Negative outcome repulsion** — check the direction on the executed action and require at least max(50, bootstrap_min) prior observations.
4. **Gate integration** — verify receipt-level replacement in I, V, C and trust counts; reproduce hosted gate results with the feature off. Report audit response bias separately.
5. **NPR regime detection** — synthetic displacement series correctly separated: NPR≈1 for drift, ≈0.22 for stationary, ≈0 for oscillation; measure CUSUM delay and in-control run length; cosine detects directional reversal
6. **Regime hysteresis** — regime holds for ≥ 5 updates; no rapid flipping between DRIFTING and CALIBRATING
7. **Active sampling + audit** — preference pairs requested for DRIFTING/OSCILLATING/near-boundary; audit stream fires at AUDIT_RATE regardless; OPEN+high-accuracy never preference-sampled
8. **Expert effort decay** — over 1000 synthetic decisions with outcomes, estimate review-rate change across phases with uncertainty; audit floor maintained; long-tail categories stay high
9. **Per-receipt step budget** — stage auxiliary signals, deduplicate every effect, and prove verify precedence under every arrival order, including late verify after shadow training (§6.1).
10. **Conservation gate integrity** — regime advisory never overrides gate; gate closes on insufficient support or signal; self-confirming bias measured using an independent audit stream

---

*v3 review history — Fable introduced the soft-target pair objective, corrected the outcome sign, proposed quantile normalization and five regimes, and separated preference evidence from gate support. The implementation contract above incorporates the hosted and GAE source review.*
*v2 — December 12, 2026. Fable review #1 incorporated.*
*v1 — December 12, 2026. First draft.*
*References: rl_architecture_outreach_v6_2_v12.md (§§3.4, 3.6), jm_v2_design_v1.md, Seo & Obermayer 2003 (RSLVQ), Ross et al. 2011 (DAgger).*

### 12.1 Implementation and qualification details

**API admission.** Both mounted and standalone routes follow the master §4 grants. Owner configures metrics by versioned CAS. A verifier with the assigned grant submits a pair; derive reviewer identity from the principal and require any supplied opaque reviewer token to match. Only a scoped connector may submit its registered metric and source. Owners read aggregate summaries for authorized partitions. GET suggest_preference pages existing assignments without changing quota. Allocate assignments under a worker transaction, at most three per reviewer per server-issued session. Both SDKs expose additive methods, preserve raw score signatures and historical bytes, and use strict standalone versus additive GAE models. The callback binds observed execution, UTC time and evidence to its original receipt and retries the same payload and key.

The three GETs use opaque signed, scope-bound cursors and return {items,next_cursor}; cap limit at 100. Dynamics items carry category, partition, epoch, regime, dwell, as-of revision, baseline size and nullable diagnostics during warm-up. Summary items carry eligible, invited, completed and expired counts, denominator interval and policy version. Suggestions contain assignment_id, receipt_id, category, two ranked actions and expiry. Restrict suggestion reads to the assigned reviewer and recheck receipt visibility on every page. Publish no raw factors, entity state or annotator names in summaries. Default feature flags are off. Use the server's existing role/error vocabulary on both mounts.

For evidence counting an inferred incorrect recommendation has no resolved alternative. Represent it internally as binary effective support with origin, correctness and nullable resolved action. Keep the existing verification response and ledger verdicts exclusively for adjudicated verifies. For attested-only spaces, source authentication alone is insufficient: pin an approved attester and bind its signature to tenant, space, receipt, metric version, execution, value, timestamps and event ID. Under unknown or revoked authority retain only permitted diagnostics. The source's metric policy must specify when its observation can diagnose recommendation correctness. With a stationary continuous metric scored against its own distribution, the positive and negative tails are roughly symmetric. Quantile rank alone cannot establish the expected improvement claimed in §1.

**Commit/replay.** Require a stable UUID Idempotency-Key header for writes. Return 201 on first insert and 200 with the saved response on exact authorized replay (metric definition returns its immutable version). Observation response carries observation_id, receipt_id, eligibility reason, effective source, geometry revision and applied flag. Bind a versioned digest to normalized semantic payload, principal and scope. Conflicting reuse yields 409, malformed/unsupported pair or timestamp 422, foreign receipt 404, denied grant 403, retired request key 410, active barrier retryable 503. Resolve erasure before replay. Use master §5 lock order and one transaction for deduplication, revision CAS, effective label, model MAC, audit and any outbox write. Preserve raw verify and tenant ZDR behavior. No preference changes a historical ranked response.

**Outcome clock.** Use the previous 100 mature observations of the same scoped metric version/category/partition/epoch. Sort a connector batch by decision time then receipt ID; serialize overlapping batches by committed admission sequence. Persist baseline sequence and computed quality before adding this sample, never recompute a historical rank on retry. Record late events as diagnostics after the contract deadline. Freeze units, bounds, label mapping, authorized source, lateness and maturity settings before activation. Require at least bootstrap_min prior samples for positive learning and max(50,bootstrap_min) for repulsion. Equality at the significance boundary yields no label or update. Unavailable executed action, stale epoch, suppressed subject or invalid evidence cannot train. Apply the master latest-100 and gate checks to every geometry mutation. An outcome can move only the executed prototype; it supplies no counterfactual. Audit-only evaluation measures label agreement and uncertainty separately from gate support.

**Regime worker.** Consume authenticated committed effects in scorer revision order, with the exact pre-update residual and actual post-projection displacement. Embed sparse action/prototype deltas in fixed C-order coordinates for that category. Skip zero movements for cosine/dwell, reset incompatible state and warm up with 20 movements and 100 prior residuals before issuing a drift proposal. Pin mean and standard deviation from that reference for a detector run; zero variance defers alarm pending a usable reference. Reset CUSUM after an alarm, initialize cosine from its first nonzero pair. Preserve the priority in §4.2 and require five committed movements in the current regime before transition. One AE proposal per sustained drift episode after ten consecutive drift classifications. Require shadow evaluation, promotion gate and rollback. Enrichment adjusts the existing learned read budget with deterministic rounding and its configured hard cap; measure read cost and accuracy against the frozen controller. RL-CTRL-2C's +6.8 points at 1.43 reads is the S2P comparator, not a feedback result.

Use Dream's fair shared queue, renewable leases, fenced cursor, per-tenant budgets, retry/backoff and dead-letter policy (§6.5 master). A crash before checkpoint rolls back both state and cursor; a duplicate revision is inert. Persist the sampling policy version and a keyed deterministic uniform draw per issuance before observing its outcome. Log eligible, invited, answered, declined and expired separately. A selected audit and a mandatory review on one receipt count as one human interaction. Report effort as unique reviewed receipts / eligible issuances plus actual reviewer minutes, with category coverage and confidence intervals. The floor in §1 budgets disjoint work; where streams overlap use the union. Independent invitations alone cannot correct missing responses. Qualify effort decay on frozen chronological holdouts across seeds, including low volume, drift bursts and poor coverage.

### 12.2 Review disposition

Master §§4–6 govern immutable issuance and epoch, §7 governs erase/restore, §8 governs the strict standalone and additive GAE clients, §§15–18 govern partition and tenant admission, and §21 governs source lineage. Hosted gate authority resides in hosted/jm_hosted/scoring/gate.py and storage/flows.py. The current plan contains 17 prompts through Slot 13. The [feedback plan](jm_feedback_execution_plan_v1.md) appends five JM slots and a separate GAE prerequisite. §11 is the original feature estimate; the dispatch estimate includes packaging, restore and integrated qualification.

## 13. Open Questions

| Founder decision | Behavior pending decision | Evidence needed |
|---|---|---|
| Which domain, metric, source and execution proof may contribute correctness labels or affect live geometry? | Keep outcomes shadow-only and retain independent final verification for production gates. | Signed metric contract, independent audit agreement by action, confounding review and reversal/rebuild rehearsal. |
| What audit completion, human time budget and maximum tolerated false alarms justify promotion per pilot? | Start at 2% uniform invitations plus required reviews; measure response, uncertainty and burden; no effort-reduction claim until qualified. | Representative chronological pilot including sparse strata, missing outcomes and drift bursts. |
| May named reviewer linkage persist, and for how long? | Admit opaque scoped assignments only with an approved retention horizon. Disable the channel where erasure or ZDR forbids attribution. | Owner-approved reviewer roles, TTL, deletion and restoration evidence. |
| Which release supplies the deployed relative/rate guard baselines and window policy? | Absolute-only deployments remain in shadow for the three-layer qualification. | Versioned reference implementation, replay vectors and owner sign-off on thresholds and restart behavior. |
