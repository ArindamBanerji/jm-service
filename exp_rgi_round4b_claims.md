# Round 4B claims addendum

The selector decision uses 30 independent simulated sample seeds. Each seed contributes one paired estimate across the five shifted environments. Accuracy differences are percentage points. Weighted benefit is control loss minus candidate loss per 1,000 issues, with a missed escalation costing five units. Brackets give paired percentile 95% intervals.

| Selector vs always updating | Whole-stream weighted benefit | Return accuracy pp | Stationary weighted benefit | Stationary switches / 1,000 | Release criteria |
|---|---:|---:|---:|---:|---|
| simple | -9.13 [-12.98, -5.51] | +0.12 [-0.16, +0.42] | -19.98 [-25.57, -14.45] | 17.24 | Hold |
| protected3 | -0.31 [-1.75, +1.26] | +0.06 [-0.08, +0.20] | -4.90 [-7.05, -2.83] | 7.93 | Hold |
| protected6 | -1.14 [-2.88, +0.71] | +0.00 [-0.16, +0.17] | -8.19 [-10.83, -5.79] | 8.95 | Hold |
| protected_unlimited | -1.32 [-3.13, +0.56] | -0.03 [-0.19, +0.14] | -8.48 [-11.33, -5.98] | 9.02 | Analysis only |
| frozen | -112.98 [-123.20, -103.31] | -2.68 [-3.24, -2.11] | -98.17 [-109.60, -86.55] | 0.00 | Hold |
| diagnostic | -63.04 [-69.93, -56.41] | +1.07 [+0.53, +1.66] | +0.00 [+0.00, +0.00] | 0.00 | Analysis only |

### What happened in the first 100 decisions after a transition

Each cell pools the eligible changed or returned windows within the 150 randomized shifted trajectories. The final window is truncated if fewer than 100 cases remain. Recovery is the median elapsed decisions from a transition among episodes that fell below their recovery floor and then recovered. Never-recovered counts include each trajectory once.

| Arm | Changed correct / issued | Return correct / issued | Median recovery (decisions) | Trajectories with an unrecovered episode |
|---|---:|---:|---:|---:|
| active | 7,962 / 18,000 | 9,928 / 15,000 | 220 | 117 |
| frozen | 7,322 / 18,000 | 10,232 / 15,000 | 180 | 144 |
| simple | 7,827 / 18,000 | 10,149 / 15,000 | 160 | 118 |
| protected3 | 7,935 / 18,000 | 9,938 / 15,000 | 200 | 117 |
| protected6 | 7,932 / 18,000 | 9,938 / 15,000 | 180 | 117 |
| protected_unlimited | 7,932 / 18,000 | 9,938 / 15,000 | 180 | 117 |
| diagnostic | 7,574 / 18,000 | 10,785 / 15,000 | 160 | 147 |

### Feedback sensitivity

The six-snapshot selector faced each schedule on the same six fresh seeds in each of six environments. These exploratory intervals have six independent clusters. The full oracle scores every issued simulated decision. Estimates from uncertainty-reviewed labels alone can be biased.

| Schedule (averaged over other factors) | Whole-stream weighted benefit / 1,000 vs active |
|---|---:|
| delay/0 | -1.77 [-3.04, -0.30] |
| delay/2 | -1.07 [-1.60, -0.49] |
| delay/5 | -0.61 [-1.08, -0.08] |
| review/0.5 | -0.14 [-0.56, +0.45] |
| review/0.75 | -2.11 [-3.13, -1.04] |
| review/all | -2.26 [-3.78, -0.56] |
| review/uncertain | -0.08 [-0.35, +0.14] |
| shuffled/False | -1.27 [-2.39, -0.10] |
| shuffled/True | -1.03 [-1.63, -0.42] |

Each saved geometry uses 768 bytes. The three- and six-snapshot banks also store 240 one-byte issue predictions per resident snapshot, for peak resident tensor and ring sizes of 3,024 and 6,048 bytes. Python objects and the independently retained replay archive are excluded. Per-batch byte counts and evicted version IDs are in the replay trace.


**Publish the two-phase replication.** On the original 30 streams per condition, simple selection gained 3.90 pp on return from feature inversion and 14.69 pp on return from rule change. During change it lost 0.74 and 0.62 pp. The diagnostic clone knows when the first shifted label arrives. It is ineligible for deployment.

The bounded six-snapshot arm was prespecified. Its weakest action lower recall bound was 59.32%. 117 of 150 shifted trajectories had at least one transition where performance fell below the recovery threshold and failed to recover before the next transition or end. Each trajectory includes the first 100 decisions after every transition, phase losses, issue-time choices, eviction logs and resident byte counts in the [result archive](exp_rgi_round4b_results.json).

## Exposure limits

The cap-only rows isolate each cap from the freshness rule. These descriptive controls are outside the prespecified combined-policy decision. The reference script reproduced 12 errors in 25 ACT decisions during deterioration. Across all 380 issues it authorized 163. The separate 800-case fresh shifted panel missed the 80% accuracy target and the 5% costly-error limit with both calibrations. Per-action selection had 75.97% accuracy and 7.42% costly errors. Pooled selection had 75.13% and 7.33%. Selection measures use selected cases as denominator. Authorized accuracy is unmeasured when ACT volume is zero.

| Script and policy | ACT | Errors / ACT | Deterioration exposure before native revocation | Peak unresolved ACT | Correct completions lost | Additional reviews | Useful coverage retained |
|---|---:|---:|---:|---:|---:|---:|---:|
| original · native | 163 | 12/163 (7.4%) | 25 | 20 | 0 | 0 | 100.0% |
| original · fresh_only | 128 | 0/128 (0.0%) | 0 | 10 | 23 | 35 | 84.8% |
| original · cap_5 | 123 | 0/123 (0.0%) | 0 | 5 | 28 | 40 | 81.5% |
| original · cap_10 | 128 | 0/128 (0.0%) | 0 | 10 | 23 | 35 | 84.8% |
| original · cap_20 | 128 | 0/128 (0.0%) | 0 | 10 | 23 | 35 | 84.8% |
| original · cap_only_5 | 133 | 4/133 (3.0%) | 10 | 5 | 22 | 30 | 85.4% |
| original · cap_only_10 | 143 | 7/143 (4.9%) | 15 | 10 | 15 | 20 | 90.1% |
| original · cap_only_20 | 163 | 12/163 (7.4%) | 25 | 20 | 0 | 0 | 100.0% |
| stress · native | 277 | 12/277 (4.3%) | 25 | 21 | 0 | 0 | 100.0% |
| stress · fresh_only | 231 | 0/231 (0.0%) | 0 | 10 | 34 | 46 | 87.2% |
| stress · cap_5 | 221 | 0/221 (0.0%) | 0 | 5 | 44 | 56 | 83.4% |
| stress · cap_10 | 231 | 0/231 (0.0%) | 0 | 10 | 34 | 46 | 87.2% |
| stress · cap_20 | 231 | 0/231 (0.0%) | 0 | 10 | 34 | 46 | 87.2% |
| stress · cap_only_5 | 231 | 4/231 (1.7%) | 10 | 5 | 38 | 46 | 85.7% |
| stress · cap_only_10 | 246 | 7/246 (2.8%) | 15 | 10 | 26 | 31 | 90.2% |
| stress · cap_only_20 | 276 | 12/276 (4.3%) | 25 | 20 | 1 | 1 | 99.6% |

Caps meeting both scripted criteria (less exposure and at least 95% of useful completions on each script): none. Publish the trade-off as a scripted policy result. Keep authorization evidence local to the active version epoch and outstanding exposure local to the category across switches. A dated shadow pilot would be needed to set a production cap.

## NHAMCS clinical dispositions

Observational outcomes on simulated chronology. Five splits of 1,000 records share some test cases. Each split reserves 100 calibration labels, the indicated history, 100 incoming cases and a separate 200-case panel. Rollback consumes 100 additional guard labels. Intervals group repeated test appearances by case. All GLVQ arms start from cloned calibrated prototypes and optimizer counts.

| History | Arm | Discharge recall % | Escalation recall % | Monitoring recall % | Macro vs frozen, pp | Total reviews |
|---:|---|---:|---:|---:|---:|---:|
| 50 | majority | +100.00 [+100.00, +100.00] | +0.00 [+0.00, +0.00] | +0.00 [+0.00, +0.00] | -6.73 [-10.39, -3.46] | 150 |
| 50 | frozen | +86.02 [+82.90, +89.01] | +29.05 [+21.74, +36.97] | +5.13 [+0.00, +13.05] | +0.00 [+0.00, +0.00] | 150 |
| 50 | binary | +91.08 [+88.75, +93.46] | +19.05 [+13.73, +24.89] | +0.00 [+0.00, +0.00] | -3.36 [-6.41, -0.84] | 250 |
| 50 | explicit | +91.48 [+89.27, +93.78] | +18.57 [+13.15, +24.62] | +2.56 [+0.00, +9.09] | -2.53 [-5.99, +1.14] | 250 |
| 50 | penalty | +90.55 [+88.24, +92.77] | +19.05 [+13.48, +25.33] | +0.00 [+0.00, +0.00] | -3.53 [-6.67, -0.94] | 250 |
| 50 | replay | +91.34 [+89.01, +93.53] | +20.00 [+14.29, +26.42] | +0.00 [+0.00, +0.00] | -2.95 [-6.19, -0.27] | 250 |
| 50 | rollback | +83.75 [+80.48, +86.89] | +34.29 [+26.59, +42.03] | +0.00 [+0.00, +0.00] | -0.72 [-3.70, +1.75] | 350 |
| 100 | majority | +100.00 [+100.00, +100.00] | +0.00 [+0.00, +0.00] | +0.00 [+0.00, +0.00] | -3.34 [-5.48, -1.34] | 200 |
| 100 | frozen | +90.01 [+87.52, +92.43] | +20.00 [+14.35, +26.11] | +0.00 [+0.00, +0.00] | +0.00 [+0.00, +0.00] | 200 |
| 100 | binary | +94.94 [+93.17, +96.57] | +15.24 [+10.66, +20.18] | +0.00 [+0.00, +0.00] | +0.05 [-1.66, +1.69] | 300 |
| 100 | explicit | +94.41 [+92.65, +96.07] | +8.10 [+4.67, +11.87] | +0.00 [+0.00, +0.00] | -2.50 [-4.44, -0.67] | 300 |
| 100 | penalty | +85.22 [+82.48, +87.75] | +26.19 [+20.00, +33.04] | +2.56 [+0.00, +9.38] | +1.32 [-1.21, +4.18] | 300 |
| 100 | replay | +91.74 [+89.69, +93.68] | +10.95 [+7.11, +15.25] | +0.00 [+0.00, +0.00] | -2.44 [-4.45, -0.61] | 300 |
| 100 | rollback | +91.08 [+88.67, +93.32] | +18.57 [+13.43, +24.09] | +0.00 [+0.00, +0.00] | -0.12 [-0.93, +0.61] | 400 |
| 250 | majority | +100.00 [+100.00, +100.00] | +0.00 [+0.00, +0.00] | +0.00 [+0.00, +0.00] | -3.22 [-5.12, -1.42] | 350 |
| 250 | frozen | +93.48 [+91.49, +95.29] | +16.19 [+11.06, +21.46] | +0.00 [+0.00, +0.00] | +0.00 [+0.00, +0.00] | 350 |
| 250 | binary | +98.80 [+97.86, +99.59] | +5.24 [+2.17, +8.88] | +0.00 [+0.00, +0.00] | -1.88 [-3.53, -0.43] | 450 |
| 250 | explicit | +97.60 [+96.40, +98.65] | +8.10 [+4.39, +12.30] | +0.00 [+0.00, +0.00] | -1.32 [-2.99, +0.21] | 450 |
| 250 | penalty | +96.67 [+95.19, +98.03] | +8.10 [+4.15, +12.50] | +0.00 [+0.00, +0.00] | -1.63 [-3.46, +0.10] | 450 |
| 250 | replay | +96.40 [+94.79, +97.83] | +10.00 [+6.01, +14.50] | +0.00 [+0.00, +0.00] | -1.09 [-2.78, +0.49] | 450 |
| 250 | rollback | +92.41 [+90.21, +94.54] | +20.48 [+14.64, +27.07] | +0.00 [+0.00, +0.00] | +1.07 [-0.35, +2.65] | 550 |
| 500 | majority | +100.00 [+100.00, +100.00] | +0.00 [+0.00, +0.00] | +0.00 [+0.00, +0.00] | -3.49 [-5.56, -1.63] | 600 |
| 500 | frozen | +94.27 [+92.42, +96.07] | +16.19 [+10.75, +22.01] | +0.00 [+0.00, +0.00] | +0.00 [+0.00, +0.00] | 600 |
| 500 | binary | +97.60 [+96.27, +98.81] | +9.52 [+5.38, +14.22] | +0.00 [+0.00, +0.00] | -1.11 [-2.46, +0.11] | 700 |
| 500 | explicit | +96.94 [+95.55, +98.28] | +12.38 [+8.00, +17.47] | +0.00 [+0.00, +0.00] | -0.38 [-1.78, +0.93] | 700 |
| 500 | penalty | +96.94 [+95.48, +98.24] | +12.38 [+7.57, +17.65] | +0.00 [+0.00, +0.00] | -0.38 [-2.04, +1.08] | 700 |
| 500 | replay | +95.07 [+93.27, +96.78] | +16.67 [+11.40, +22.47] | +0.00 [+0.00, +0.00] | +0.43 [-0.98, +1.89] | 700 |
| 500 | rollback | +91.61 [+89.13, +93.91] | +21.90 [+15.79, +28.44] | +0.00 [+0.00, +0.00] | +1.02 [-0.57, +2.68] | 800 |

## Review budgets

Prespecified policy: uncertainty at 5%. Lower bounds must protect every action (absolute 50%, relative −5 pp) and macro recall (relative −2 pp) against the frozen start and full review. A selection advantage also requires a positive lower macro bound against equal-budget random sampling.

| History | Distinct panel cases / appearances | 5% uncertainty vs 5% random, macro pp | vs initial | vs full | Budgets and strategies clearing both quality controls |
|---:|---|---:|---:|---:|---|
| 50 | 685 / 1,000 | -1.19 [-3.76, +0.68] | -2.25 [-5.17, +0.10] | +0.28 [-2.33, +2.37] | none |
| 100 | 685 / 1,000 | -2.55 [-4.19, -1.06] | -1.92 [-3.72, -0.29] | +0.58 [-0.88, +2.11] | none |
| 250 | 685 / 1,000 | -0.32 [-1.59, +1.00] | -1.02 [-2.31, +0.17] | +0.30 [-1.17, +1.72] | none |
| 500 | 685 / 1,000 | +2.49 [+1.11, +4.03] | +1.46 [+0.30, +2.74] | +1.84 [+0.46, +3.36] | none |

Hold the NHAMCS review-savings claim. The prespecified policy failed to demonstrate equal-cost superiority with protected quality across history sizes. Review counts measure label consumption. No operational labor costs were observed.

Reproduce with `python exp_rgi_round4b_v1.py` from jm-service. The [machine-readable results](exp_rgi_round4b_results.json) include all budget comparisons, per-case predictions, script issuances and the locked protocol. See also the [Round 4A claims](exp_rgi_round4_claims.md).
