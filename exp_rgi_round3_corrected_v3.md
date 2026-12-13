# RGI Round 3 — corrected v3 analysis

The archived clinical and wine partitions use simulated chronology. The invoice outcomes are simulated event flags. Fresh tests use an independent synthetic generator. Intervals are paired 95% percentile bootstraps clustered by case or target supplier, conditional on the fitted arms. Repeated seed appearances stay together. Small supplier counts limit generalization.

## Corrected Round 2 comparisons

Mean split macro recall on 40 initialization cases, five 20-case batches and 60 held out. Comparisons within a row isolate continued learning.

| Initialization | Frozen / verdict / explicit (%) | Explicit minus frozen (pp, estimate / lower / upper) | Explicit minus verdict |
|---|---|---|---|
| binary | 46.04 / 48.62 / 51.85 | 5.81 / 1.58 / 10.12 | 3.23 / -0.34 / 6.88 |
| explicit | 51.99 / 53.09 / 55.31 | 3.32 / -1.52 / 8.04 | 2.21 / -1.24 / 5.78 |

The separate history sweep uses pooled macro recall. The zero-history frozen scorer always chose the first action. Positive errors avoided means fewer errors with explicit feedback.

| Dataset / view / history | Frozen / verdict / explicit / incremental logistic (%) | Explicit minus frozen (pp, 95% CI) | Errors avoided per 1,000 (95% CI) | Explicit minus verdict (pp, 95% CI) |
|---|---|---|---|---|
| synthetic/native/0 | 25.00 / 32.76 / 48.18 / 37.61 | 23.18 / 19.29 / 26.91 | 256.67 / 165.31 / 348.86 | 15.42 / 10.95 / 19.71 |
| synthetic/native/100 | 52.24 / 51.88 / 53.27 / 48.34 | 1.03 / -3.33 / 5.18 | 8.33 / -34.49 / 49.12 | 1.39 / -1.57 / 4.24 |
| synthetic/extracted/50 | 57.56 / 59.15 / 67.30 / 50.03 | 9.74 / 5.63 / 13.92 | 95.00 / 53.99 / 135.54 | 8.15 / 5.45 / 10.82 |
| synthetic/extracted/100 | 66.98 / 69.96 / 72.90 / 48.35 | 5.92 / 2.53 / 9.31 | 58.33 / 25.16 / 92.41 | 2.94 / 0.41 / 5.42 |
| synthetic/noisy/100 | 53.81 / 55.94 / 57.94 / 43.89 | 4.13 / 1.13 / 7.07 | 40.00 / 10.00 / 70.50 | 2.00 / -0.15 / 4.30 |
| synthetic/missing/100 | 60.53 / 65.31 / 65.80 / 40.59 | 5.27 / 1.90 / 8.60 | 51.67 / 18.61 / 83.60 | 0.48 / -1.05 / 2.00 |
| invoice/native/500 | 60.77 / 60.95 / 63.73 / 55.76 | 2.96 / 0.75 / 4.28 | -6.32 / -12.30 / -0.55 | 2.77 / 0.86 / 3.82 |
| invoice/native/1000 | 76.68 / 75.81 / 75.40 / 56.28 | -1.28 / -2.07 / 2.00 | -1.41 / -12.81 / 5.80 | -0.41 / -1.46 / 0.61 |

The invoice history-1,000 comparison has seven target supplier clusters. The results establish neither a universal history threshold nor a general ceiling on feature extraction.

## Initialization and continuation

Macro recall after 100 history cases. The first and second columns freeze the scorer immediately. The remaining learner columns use the identical subsequent stream.

| Dataset / features | History replay, frozen | Means, frozen | Means + verdict | Means + explicit | Running mean | Standardized online | Batch / standardized batch |
|---|---:|---:|---:|---:|---:|---:|---|
| synthetic/native | 52.24 | 94.11 | 93.93 | 93.93 | 94.39 | 59.10 | 75.58 / 90.88 |
| synthetic/extracted | 66.98 | 87.12 | 88.44 | 88.28 | 90.10 | 58.74 | 77.69 / 86.69 |
| synthetic/missing | 60.53 | 76.17 | 76.82 | 76.65 | 78.67 | 47.11 | 62.79 / 74.04 |
| synthetic/noisy | 53.81 | 77.59 | 78.08 | 77.93 | 78.89 | 53.24 | 62.45 / 71.46 |
| synthetic/ablated | 61.23 | 80.97 | 81.67 | 81.49 | 83.48 | 51.44 | 68.74 / 80.20 |
| synthetic/paraphrase | 61.23 | 80.97 | 81.67 | 81.49 | 83.48 | 51.44 | 68.74 / 80.20 |
| synthetic/missing_block | 58.31 | 71.93 | 73.08 | 73.23 | 75.54 | 45.83 | 60.43 / 74.11 |
| nhamcs/native | 34.90 | 38.77 | 40.91 | 36.72 | 41.32 | 34.09 | 33.65 / 34.37 |
| invoice/native | 50.00 | 76.64 | 74.57 | 74.61 | 76.60 | 52.45 | 50.00 / 56.95 |
| fresh/native | 63.62 | 69.11 | 70.83 | 72.81 | 71.84 | 48.58 | 58.47 / 68.62 |

Neutral, replayed, empirical and shrunken starts were cloned. Kappa is four action-pooled training pseudo-observations. Empty unshrunk cells use 0.5. The counter ablation copies only native step counters into a fresh empirical scorer. The crossed experiment uses one ProfileScorer prototype per cell for comparability. The NHAMCS protection experiment retains the historical GLVQ scorer. All sweeps share future panels across feasible budgets. The independent generator alone supplies 5,000 historical rows.

Ablation removes the two literal lab cues. The synonym replacement is deliberately unrecognized by the fixed extractor. Both therefore neutralize the same feature on those rows. The missing-block view removes vital signs, lab and concern together. These remain template sensitivity tests.

## Selection, permission and completion

Archived top-30% membership. The after-shift panel perturbs the first factor and supplies no new labels.

| Domain | Frozen correct / selected | Explicit correct / selected | Shared | Net correct on shared | Net correct from entries/exits | Explicit action mix in archived order |
|---|---|---|---:|---:|---:|---|
| before | 124/180 | 155/180 | 91 | 1 | 30 | [20, 0, 133, 27] |
| after | 103/180 | 149/180 | 79 | -1 | 47 | [26, 0, 114, 40] |

Archived action order is discharge, monitor, escalate, refer_specialist. Each synthetic arm had 600 OPEN and 600 SHADOW decisions. Synthetic calibration and training together provided 35 earlier decisions per category. Learned wine had 600 OPEN and 600 PROPOSE. No archived arm reached ACT. NHAMCS has one pooled category.

| Explicit, after shift, 80% target | Method | Coverage (%) | Selected accuracy (%) | Splits breaching / total |
|---|---|---:|---:|---|
| Archived | pooled | 39.67 | 72.27 | 6/10 |
| Fresh | pooled | 73.38 | 75.13 | 1/1 |
| Archived | per_action | 35.67 | 89.25 | 1/10 |
| Fresh | per_action | 70.75 | 75.97 | 1/1 |

In the controlled authorization trial (zero-based issuance indices), ACT began at 80. Disabling admin authorization gave PROPOSE. Deterioration revoked ACT at 165 and recovery restored it at 292. There were 12 simulated errors while authorized. No real case was completed.

## Recurrence

The archived correction-only lookup fixed 293 and introduced 1,064 errors at each dose on 1,360 appearances of 364 invoices, three suppliers and one problem type. Round 3 uses every reviewed action and reserves two entire suppliers per split. The unseen cohort overlaps the different-supplier cells. All-eligible and dose-matched denominators, confirmations and pending decisions are in the JSON.

| Matched at 25, unseen suppliers | Fixed | Introduced | Net benefit per 1,000 (95% CI) | Costly misses |
|---|---:|---:|---|---:|
| frozen | 0 | 0 | 0.00 / 0.00 / 0.00 | 118 |
| category | 87 | 39 | 21.37 / 1.03 / 64.63 | 95 |
| correction_lookup | 0 | 0 | 0.00 / 0.00 / 0.00 | 118 |
| pair_estimate | 0 | 0 | 0.00 / 0.00 / 0.00 | 118 |
| entity_memory | 0 | 0 | 0.00 / 0.00 / 0.00 | 118 |
| combined | 87 | 39 | 21.37 / 1.03 / 64.63 | 95 |

Unseen cohort: 770 unique invoices, 7 suppliers, 2246 appearances. A combined-minus-frozen benefit on unseen suppliers can come entirely from category learning. Scoped pair memory has no opportunity to act on an unknown supplier.

## Review budgets, escalation and drift

| Archive | Initial / full / uncertainty / equal-cost random macro (%) | Uncertainty minus random (pp, 95% CI) | Reviews including initialization |
|---|---|---|---|
| wine | 93.57 / 95.26 / 95.15 / 94.67 | 0.49 / -0.93 / 1.92 | 60 vs 118 |
| nhamcs | 36.71 / 34.27 / 33.49 / 36.09 | -2.60 / -4.06 / -1.23 | 105 vs 200 |

Withdraw NHAMCS review savings. Wine's reduced review count met the earlier full-review bounds. Equal-cost superiority is a separate contrast. Round 3 also tests initialization and a 50% absolute recall floor for every action.

| NHAMCS history | Replay minus unchanged explicit GLVQ, discharge / escalate / monitor (pp) | Escalation interval |
|---|---|---|
| 50 | -2.40 / 7.62 / 0.00 | 7.62 / 4.12 / 11.56 |
| 100 | -0.93 / 4.76 / 0.00 | 4.76 / 2.02 / 8.16 |
| 250 | -0.53 / 2.38 / 0.00 | 2.38 / 0.50 / 4.65 |
| 500 | -1.46 / 6.19 / 0.00 | 6.19 / 2.95 / 9.81 |

Replay uses older verified cases and adds zero fresh labels. Clipping, class protection and checkpoint rollback each have a separate unchanged control.

| Delayed-feedback regime | Arm | Shift recovery elapsed cases (five seeds) | Return recovery elapsed cases | Mean old-regime retention at end (%) |
|---|---|---|---|---:|
| feature | frozen | 540 / unrecovered / unrecovered / unrecovered / unrecovered | 60 / 260 / 60 / 180 / 160 | 65.50 |
| feature | explicit | 540 / unrecovered / unrecovered / 460 / 560 | 260 / 220 / unrecovered / 340 / 260 | 73.10 |
| feature | stream_mean | unrecovered / unrecovered / unrecovered / 440 / unrecovered | 260 / 220 / 120 / 200 / 160 | 69.00 |
| rule | frozen | unrecovered / unrecovered / unrecovered / unrecovered / unrecovered | 60 / 260 / 60 / 180 / 160 | 65.50 |
| rule | explicit | unrecovered / unrecovered / unrecovered / unrecovered / unrecovered | unrecovered / 380 / unrecovered / unrecovered / unrecovered | 61.10 |
| rule | stream_mean | unrecovered / unrecovered / unrecovered / unrecovered / unrecovered | 320 / unrecovered / unrecovered / 360 / unrecovered | 54.80 |

Recovery is three consecutive 20-case windows at ≥90% of the arm's average pre-shift accuracy. Elapsed cases measure time to satisfy the criterion, including when an arm never materially deteriorates. Delayed labels arrive two windows later.

## Claim decisions

Intervals below give estimate / lower / upper. Publish refers only to the stated experimental scope.

| Claim | Scope and units | Estimate and 95% interval | Verdict | Decision |
|---|---|---|---|---|
| means/frozen vs history/frozen | Synthetic text, inspected splits, 100 history; macro pp | 20.14 / 15.84 / 24.06 | supported | publish |
| means/explicit vs means/frozen | Synthetic text, inspected splits, 100 history; macro pp | 1.15 / 0.20 / 2.17 | supported | publish |
| means/stream_mean vs means/frozen | Synthetic text, inspected splits, 100 history; macro pp | 2.97 / 1.16 / 4.85 | supported | publish |
| means/frozen vs history/frozen | Fresh generator, 100 history; macro pp | 5.49 / 1.24 / 9.65 | supported | publish |
| means/explicit vs means/frozen | Fresh generator, 100 history; macro pp | 3.70 / 1.53 / 5.99 | supported | publish |
| means/explicit vs batch_standardized | Fresh generator, 100 history; macro pp | 4.19 / -0.76 / 8.86 | inconclusive | publish |
| means/stream_mean vs means/frozen | Fresh generator, 100 history; macro pp | 2.73 / -1.26 / 6.59 | inconclusive | publish |
| means/stream_mean vs online_standardized | Fresh generator, 100 history; macro pp | 23.26 / 17.78 / 29.01 | supported | publish |
| means/stream_mean vs batch_standardized | Fresh generator, 100 history; macro pp | 3.22 / -1.42 / 7.82 | inconclusive | publish |
| Replay improves escalation recall over unchanged explicit GLVQ | NHAMCS, 500 history; pp | 6.19 / 2.95 / 9.81 | supported | publish |
| 5% uncertainty reviews improve macro recall over equal-cost random | NHAMCS; pp | -2.60 / -4.06 / -1.23 | contradicted | hold |
| combined reduces errors vs frozen on held-out suppliers | Simulated invoice flags; errors avoided/1,000 | 21.37 / 1.03 / 64.63 | supported | publish |
| category reduces errors vs frozen on held-out suppliers | Simulated invoice flags; errors avoided/1,000 | 21.37 / 1.03 / 64.63 | supported | publish |
| category reduces errors on the same supplier/problem vs frozen | Simulated invoice flags; errors avoided/1,000 | 61.13 / 22.92 / 131.82 | supported | publish |
| pair_estimate reduces errors on the same supplier/problem vs frozen | Simulated invoice flags; errors avoided/1,000 | 0.69 / -54.55 / 44.78 | inconclusive | publish |
| combined reduces errors on the same supplier/problem vs frozen | Simulated invoice flags; errors avoided/1,000 | -144.23 / -427.27 / -2.08 | contradicted | publish |
| Explicit feedback improves macro recall over frozen | Independent synthetic feature drift, all three phases; macro pp | 5.15 / 4.16 / 6.18 | supported | publish |
| Explicit feedback improves macro recall over frozen | Independent synthetic rule drift, all three phases; macro pp | 1.73 / 0.59 / 2.91 | supported | publish |
| Customer impact or actual labor savings | Operational deployment | Unavailable | untested | hold |
| Real autonomous safety | Operational deployment | Unavailable | untested | hold |
| Verified invoice resolutions | Operational deployment | Unavailable | untested | hold |
| Recorded application comparator | Operational deployment | Unavailable | untested | hold |
| 5,000 historical cases on supplied observational datasets | Operational deployment | Unavailable | untested | hold |

Hold production changes. Keep category/action means and streaming verified means as simple experimental comparators. Require fresh operational evidence, positive gain over matched alternatives, and action-level protections before promotion.

### Additional checks on the decision

In the archived NHAMCS review comparison, escalation recall was 17.34% at initialization, 4.33% with full review and 3.72% with 5% uncertainty review. Monitor recall remained zero. Round 2 GLVQ explicit minus frozen escalation recall at history 500 was -3.81 / -6.88 / -1.11 pp.

At extracted history 100, escalation recall was 100.00% with replay-initialized explicit learning, 94.38% with mean-initialized explicit learning and 96.25% with running means. Aggregate initialization gains can conceal this trade-off.

On the fresh post-shift cohort, switching from pooled to per-action calibration at the 80% target changed candidate accuracy by 0.84 / -1.07 / 3.03 pp. Both methods breached the target. The policy trial reports simulated exposure only.

## Reproduction

From jm-service, in the matching Python environment:

```powershell
python -m pytest -q tests/test_rgi_round2.py test_rgi_round3.py
python rgi_round2_initialization_check.py --root .
python exp_rgi_round3_v1.py
python -m mypy exp_rgi_round3_v1.py rgi_round2_initialization_check.py test_rgi_round3.py --config-file pyproject.toml
```
