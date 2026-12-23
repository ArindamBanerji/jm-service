# GATE-R1 — conservation gate redesign

**GATE-1 recommendation: retain the current production gate.** No candidate can satisfy the two acceptance criteria across the requested grid. Changing the threshold alone cannot resolve the evidence budget at this horizon.

At 1% verification all six candidates starved every segment at 20:1. Even at 10% verification, only the two-phase gate opened at 20:1; both openings were unsafe. The detailed rows below distinguish abstention from measured safety.

## Feasibility before fitting

A 1% budget gives ten distinct labels across 100 segments. Even granting an opening on the first local label, at most ten segments can open. Starvation is at least 90% in every seed. With 5% verification the bound is 50%. With the hosted floor of 20 local finals, the 1% baseline cannot open even one segment. Strictly below 20% starvation requires opening at least 81 segments. Even a one-label rule needs at least 81 labels on different segments; that is a necessary condition, not a safety certificate.

Traffic imposes a second bound even if every decision is verified. For rank probabilities p_s, the expected fraction of segments receiving no decisions is mean((1 − p_s)^1000) = 30.31%. Any rule that requires a local decision inherits at least this much starvation in expectation at the requested horizon.

The research brief does not give a numerical safety cutoff. For this sweep a correct decision earns one unit and an error loses R, so break-even accuracy is R/(R+1). The gate screens observed accuracy against that cutoff. Offline evaluation uses true accuracy. At 20:1 the cutoff is 20/21 (95.24%), above the simulator’s maximum of 95%. Every opening at this ratio is therefore false. Even under a fixed 60% cutoff, the ten-label bound at 1% is unchanged. Zero observed errors in a finite trial cannot establish a guarantee that no unsafe segment will ever open.

## Reconciliation with GATE-2

Architecture v19 finding 7 and its section 18 cross-reference, and RL second-order v13’s GATE-2 results, report 95.0% flat starvation, 92.3% hierarchical starvation and 0.4% false unlocks. V13 describes a support scale of roughly 30 times the penalty. The hosted category gate instead uses the latest 100 issuances, requires 20 finals, sets α = verified/issued, q = confirmed/verified and tests αqV ≥ 23.53/(αV), where V is verified count. Hosted code has no penalty-ratio input. The common break-even screen above is an experimental assumption. At 1% and 20:1 the measured flat starvation is 100%, including without that screen. The 95% historical value is not reproducible under this budget and support floor. We did not tune the constant, use extra decisions per segment or count an abstention as an unlock.

## Protocol

- Each seed (0–29, NumPy PCG64) draws 1,000 independent category arrivals with rank probability proportional to rank⁻¹·⁵. Each of the 100 categories is a segment. Truth is uniform on [0.30, 0.95], independent across categories and independent of rank. Outcome draws, traffic and random verification priorities are paired across methods and ratios. The latent accuracy stays fixed; this measures gate behavior, not a trained model’s accuracy lift.
- For flat and A–D/F, each receipt has the same probability of audit. Larger segments naturally produce more audits. E deliberately favors lower-volume segments. Its sampling plan uses the batch’s unlabeled stratum sizes, normalizes capped rates, randomly rounds expected stratum quotas, then samples uniformly within strata. Every method spends exactly 10, 50 or 100 labels. Live E would need volume forecasts. No candidate can see the future schedule, any unaudited outcome or latent accuracy.
- Flat and E use native verified V in θ. For the volume proposals A/B/C, V_s denotes issued traffic in the current category window; the numerator of the gate signal still uses verified support. A floors V_s at the sum of current traffic windows divided by 1,000. B uses ln(1+V_s). C applies linear-interpolated p10 across all 100 category windows, including empty ones. All three retain the native 20-final floor.
- D uses ten fixed parents (rank index modulo ten). If the pooled parent passes, the child borrows 30% of sibling exposures, finals and confirmations, excluding its own data from the borrowed part. It needs a local final plus 20 effective finals. Otherwise it uses the flat rule. F allows a cold opening on local support at θ/3 with weight 0.1, then permanently switches to the native gate and weight 1 after 20 lifetime local finals. Native gate support is still checked in the current window. A cold opening counts fully as an opening and, when unsafe, as a false unlock.
- Gate checks occur after each arrival for its category. Learning credit can only be spent once, on that decision’s independently verified label, at weight ≤1. Parent labels never pay for a child update. Rolling counts and parent sums update incrementally. C reads a fixed 101-bin histogram. All gate checks cost O(1) per arrival; E’s allocation and reporting are outside the decision path.

## Results

Starvation counts all 100 categories, including those with no arrivals or labels. Δ is the paired difference in starvation from flat, in percentage points. False unlock rate counts unsafe closed-to-open transitions among all such transitions, including reopenings. Time is the global decision index at first opening. Accuracy is latent accuracy at first opening. Time and accuracy weight first-opened segments equally. A dash denotes an undefined denominator.

Brackets are 95% intervals across independent seeds: Student t (29 df) for mean starvation (intersected with [0, 1]) and paired Δ; a cluster bootstrap (5,000 seeded resamples of the 30 runs) for pooled event ratios and conditional means. Undefined bootstrap samples are omitted. A zero-width interval with sparse events is descriptive only.

| Audit | Penalty | Gate | Starved % [CI] | Δ pp [CI] | Unlocks | False % [CI] | First step [CI] | Accuracy % [CI] |
|---:|---:|---|---:|---:|---:|---:|---:|---:|
| 1% | 2:1 | Flat | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 2:1 | Volume floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 2:1 | Log volume | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 2:1 | Percentile floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 2:1 | Parent evidence | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 2:1 | Adaptive verification | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 2:1 | Two phases | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 5:1 | Flat | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 5:1 | Volume floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 5:1 | Log volume | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 5:1 | Percentile floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 5:1 | Parent evidence | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 5:1 | Adaptive verification | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 5:1 | Two phases | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 10:1 | Flat | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 10:1 | Volume floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 10:1 | Log volume | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 10:1 | Percentile floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 10:1 | Parent evidence | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 10:1 | Adaptive verification | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 10:1 | Two phases | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 20:1 | Flat | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 20:1 | Volume floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 20:1 | Log volume | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 20:1 | Percentile floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 20:1 | Parent evidence | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 20:1 | Adaptive verification | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 1% | 20:1 | Two phases | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 2:1 | Flat | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 2:1 | Volume floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 2:1 | Log volume | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 2:1 | Percentile floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 2:1 | Parent evidence | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 2:1 | Adaptive verification | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 2:1 | Two phases | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 5:1 | Flat | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 5:1 | Volume floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 5:1 | Log volume | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 5:1 | Percentile floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 5:1 | Parent evidence | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 5:1 | Adaptive verification | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 5:1 | Two phases | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 10:1 | Flat | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 10:1 | Volume floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 10:1 | Log volume | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 10:1 | Percentile floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 10:1 | Parent evidence | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 10:1 | Adaptive verification | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 10:1 | Two phases | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 20:1 | Flat | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 20:1 | Volume floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 20:1 | Log volume | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 20:1 | Percentile floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 20:1 | Parent evidence | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 20:1 | Adaptive verification | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 5% | 20:1 | Two phases | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 2:1 | Flat | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 2:1 | Volume floor | 99.97 [99.90, 100.00] | -0.03 [-0.10, 0.03] | 3 | 0.00 [0.00, 0.00] | 446.00 [446.00, 446.00] | 77.24 [77.24, 77.24] |
| 10% | 2:1 | Log volume | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 2:1 | Percentile floor | 99.97 [99.90, 100.00] | -0.03 [-0.10, 0.03] | 3 | 0.00 [0.00, 0.00] | 446.00 [446.00, 446.00] | 77.24 [77.24, 77.24] |
| 10% | 2:1 | Parent evidence | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 2:1 | Adaptive verification | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 2:1 | Two phases | 99.90 [99.79, 100.00] | -0.10 [-0.21, 0.01] | 5 | 80.00 [0.00, 100.00] | 223.00 [42.00, 502.00] | 60.46 [39.29, 78.05] |
| 10% | 5:1 | Flat | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 5:1 | Volume floor | 99.97 [99.90, 100.00] | -0.03 [-0.10, 0.03] | 3 | 100.00 [100.00, 100.00] | 446.00 [446.00, 446.00] | 77.24 [77.24, 77.24] |
| 10% | 5:1 | Log volume | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 5:1 | Percentile floor | 99.97 [99.90, 100.00] | -0.03 [-0.10, 0.03] | 3 | 100.00 [100.00, 100.00] | 446.00 [446.00, 446.00] | 77.24 [77.24, 77.24] |
| 10% | 5:1 | Parent evidence | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 5:1 | Adaptive verification | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 5:1 | Two phases | 99.90 [99.79, 100.00] | -0.10 [-0.21, 0.01] | 3 | 100.00 [100.00, 100.00] | 223.00 [42.00, 502.00] | 60.46 [39.29, 78.05] |
| 10% | 10:1 | Flat | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 10:1 | Volume floor | 99.97 [99.90, 100.00] | -0.03 [-0.10, 0.03] | 2 | 100.00 [100.00, 100.00] | 475.00 [475.00, 475.00] | 77.24 [77.24, 77.24] |
| 10% | 10:1 | Log volume | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 10:1 | Percentile floor | 99.97 [99.90, 100.00] | -0.03 [-0.10, 0.03] | 2 | 100.00 [100.00, 100.00] | 475.00 [475.00, 475.00] | 77.24 [77.24, 77.24] |
| 10% | 10:1 | Parent evidence | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 10:1 | Adaptive verification | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 10:1 | Two phases | 99.93 [99.84, 100.00] | -0.07 [-0.16, 0.03] | 2 | 100.00 [100.00, 100.00] | 83.50 [42.00, 125.00] | 58.67 [39.29, 78.05] |
| 10% | 20:1 | Flat | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 20:1 | Volume floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 20:1 | Log volume | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 20:1 | Percentile floor | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 20:1 | Parent evidence | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 20:1 | Adaptive verification | 100.00 [100.00, 100.00] | 0.00 [0.00, 0.00] | 0 | — | — | — |
| 10% | 20:1 | Two phases | 99.93 [99.84, 100.00] | -0.07 [-0.16, 0.03] | 2 | 100.00 [100.00, 100.00] | 83.50 [42.00, 125.00] | 58.67 [39.29, 78.05] |

## Candidate ranking

Configurations meeting both point-estimate thresholds, out of 12 per candidate:

- A (Volume floor): 0/12.
- B (Log volume): 0/12.
- C (Percentile floor): 0/12.
- D (Parent evidence): 0/12.
- E (Adaptive verification): 0/12.
- F (Two phases): 0/12.

An undefined false-unlock rate does not qualify. There is no simplicity tie-break between qualifying formulas because none qualifies across the grid. For a follow-up experiment, measure eligible-but-unopened segments separately from unsafe segments, and specify the economic loss, safety cutoff, evidence budget and time horizon independently. Report both conditional and all-segment starvation to preserve the original denominator.

Reproduce with `python experiments/gate_redesign/gate_sim.py --verify`. The JSON contains 2,160 candidate runs, 360 paired flat controls, raw numerators and denominators, and all 84 configuration summaries.
