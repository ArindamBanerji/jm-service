# Round 4 evidence and publication decisions

A percentage-point change in macro recall weights the four actions equally. Correct counts weight each case equally. Intervals for the matched experiments resample paired streams 2,000 times. Archived single-panel intervals condition on the fitted models. A publish decision applies only to the population in its row.

| Claim and metric | Population, comparator and sample size | Estimate and uncertainty | Source | Decision |
|---|---|---|---|---|
| Historical gain in sequential accuracy | 200 synthetic clinical cases, 5 overlapping splits, 700 stream appearances. Learning vs frozen ProfileScorer. | +19.29 pp; 309 vs 174 correct. Split range 14.29–25.71 pp. Independent-case CI unavailable from counts. | [Earlier run](exp_frozen_vs_learning_results.json) | Publish as historical simulation. |
| Original primary learner, macro recall | One fresh synthetic stream, 100 history + 100 verified, 400 future cases. Running means vs own empirical frozen start. | +2.73 [-1.26, +6.59] pp | [Round 3](exp_rgi_round3_results.json) · exp1/fresh/native/100 | Publish inconclusive primary result. |
| Audited cohorts, correct decisions | 100 synthetic streams × 400 future cases. Same replay start, verified alternatives vs frozen. | 264.72 vs 235.35 per 400; paired extra correct +29.37 [+26.95, +31.71]. Macro +7.47 [+6.84, +8.07] pp; 98/100 wins. | [Round 4](exp_rgi_round4_results.json) · history/100/all_streams | Publish scoped simulation. |
| Audited cohorts, correct decisions | 100 synthetic streams × 400 future cases. Same replay start, verified alternatives vs binary. | 264.72 vs 253.93 per 400; paired extra correct +10.79 [+9.13, +12.43]. Macro +2.71 [+2.28, +3.14] pp; 87/100 wins. | [Round 4](exp_rgi_round4_results.json) · history/100/all_streams | Publish scoped simulation. |
| Independent same-law replication, correct decisions | 100 synthetic streams × 400 future cases. Same replay start, verified alternatives vs frozen. | 264.42 vs 236.62 per 400; paired extra correct +27.80 [+24.62, +30.77]. Macro +6.87 [+6.13, +7.57] pp; 97/100 wins. | [Round 4](exp_rgi_round4_results.json) · independent | Publish scoped simulation. |
| Independent same-law replication, correct decisions | 100 synthetic streams × 400 future cases. Same replay start, verified alternatives vs binary. | 264.42 vs 254.75 per 400; paired extra correct +9.67 [+7.73, +11.61]. Macro +2.37 [+1.88, +2.86] pp; 79/100 wins. | [Round 4](exp_rgi_round4_results.json) · independent | Publish scoped simulation. |
| Review savings on NHAMCS | Observational ED records, 5% uncertainty vs equal-budget random. 5 splits, 1500 appearances, 841 distinct clusters. | -2.60 [-4.06, -1.23] pp macro. No labor measure. | [Round 3](exp_rgi_round3_results.json) · review/nhamcs | Retire savings claim; publish regression. |
| Top-30% selection, before perturbation | Fresh synthetic ranking, 240 selected per arm from 800. Explicit vs frozen; 198 shared. | +1.25 pp selected accuracy. Shared correct 190 vs 190. Descriptive single panel. | [Round 3](exp_rgi_round3_results.json) · automation/membership | Retire +17–26 pp generalization. |
| Top-30% selection, after perturbation | Fresh synthetic ranking, 240 selected per arm from 800. Explicit vs frozen; 178 shared. | -0.83 pp selected accuracy. Shared correct 158 vs 158. Descriptive single panel. | [Round 3](exp_rgi_round3_results.json) · automation/membership | Retire +17–26 pp generalization. |
| Zero ACT proves safety | Offline shadow panels, zero authorized completions. Separate scripted trial had 163 ACT decisions. | Authorized risk undefined on shadow panels; 12 errors in scripted ACT decisions. No operational risk interval. | [Round 3](exp_rgi_round3_results.json) · automation/policy_trial | Retire safety inference. |
| Ship an empirical start | Original single 400-case panel. Empirical+explicit vs replay+explicit; identical 100+100 labels. | +0.11 [−4.37, +4.54] pp macro. 73 vs 80 correct out of 104 escalations. Replication and high-history contrasts below. | [Direct paired audit](exp_rgi_round4_audit.json) | Hold deployment; publish comparison. |
| Feature dependence, native | Historical synthetic cases, 194 distinct panel clusters. 100 history, explicit vs frozen. | +1.03 [-3.33, +5.18] pp macro | [Round 3](exp_rgi_round3_results.json) · corrected/history | Publish per feature view. |
| Feature dependence, extracted | Historical synthetic cases, 194 distinct panel clusters. 100 history, explicit vs frozen. | +5.92 [+2.53, +9.31] pp macro | [Round 3](exp_rgi_round3_results.json) · corrected/history | Publish per feature view. |
| Feature dependence, noisy | Historical synthetic cases, 194 distinct panel clusters. 100 history, explicit vs frozen. | +4.13 [+1.13, +7.07] pp macro | [Round 3](exp_rgi_round3_results.json) · corrected/history | Publish per feature view. |
| Feature dependence, missing | Historical synthetic cases, 194 distinct panel clusters. 100 history, explicit vs frozen. | +5.27 [+1.90, +8.60] pp macro | [Round 3](exp_rgi_round3_results.json) · corrected/history | Publish per feature view. |
| Invoice transfer | Synthetic held-out suppliers; category updates vs frozen, 770 invoices, 2,246 appearances, seven supplier clusters. | 87 fixes, 39 new errors. +21.37 [+1.03, +64.63] avoided/1,000; 36 of 48 net fixes came from one supplier. | [Round 3](exp_rgi_round3_results.json) · recurrence | Publish only with supplier concentration. |
| Adapt during input inversion | Boundary-aware paused checkpoint vs continued delayed feedback, five paired streams × 600 changed cases. | 1,668 vs 1,367 correct (active vs paused); 62 fewer costly misses. On 400 return cases/stream: 1,248 vs 1,420. Phase counts descriptive; 30-stream repeat shown in proposal. | [Delayed phase audit](exp_rgi_round4_audit.json) | Publish both phases. |
| Version selection on return | 30 new streams per shift type, 400 return cases and 600 changed cases per stream. Selector vs always adapting. | The selector gained 3.90 and 14.69 pp on return from feature and rule change. During change it lost 0.74 and 0.62 pp. Paired intervals appear below. Both conditions share seeds. | [Delayed phase audit](exp_rgi_round4_audit.json) | Research only; hold rollout. |

## Matched history sweep

Designated confirmation seeds 80050–80099, 50 streams per row. For every history the same 100 incoming and 400 future cases are scored in each stream. Positive extra correct means fewer onboarding mistakes. Positive weighted benefit means fewer loss units per 1,000 future cases. An ordinary error costs one unit and a missed escalation costs five.

| Historical labels | Empirical+explicit minus replay+explicit, extra correct on first 100 | Same contrast, future macro pp | Same contrast, weighted benefit/1,000 | Empirical+explicit minus empirical frozen, future macro pp | Batch logistic minus replay+explicit, future macro pp |
|---:|---:|---:|---:|---:|---:|
| 0 | +0.00 [+0.00, +0.00] | +0.00 [+0.00, +0.00] | +0.00 [+0.00, +0.00] | +33.96 [+33.03, +34.85] | +3.86 [+2.78, +4.90] |
| 50 | -2.12 [-3.66, -0.66] | -6.23 [-7.25, -5.24] | -142.90 [-173.10, -113.05] | +3.79 [+3.38, +4.21] | +4.10 [+3.27, +4.97] |
| 100 | -1.48 [-2.82, -0.18] | -2.30 [-3.00, -1.57] | -51.30 [-73.60, -28.15] | +2.35 [+1.96, +2.72] | +3.62 [+2.86, +4.43] |
| 250 | +0.46 [-0.74, +1.66] | -0.12 [-0.87, +0.68] | -17.20 [-34.80, +0.55] | +1.60 [+1.24, +1.98] | +3.33 [+2.65, +4.06] |
| 500 | +0.48 [-0.28, +1.28] | +0.38 [-0.14, +0.88] | -7.95 [-22.70, +6.95] | +0.51 [+0.19, +0.82] | +3.12 [+2.54, +3.73] |
| 1000 | +0.02 [-0.94, +0.96] | +0.27 [-0.20, +0.72] | -6.15 [-18.35, +5.85] | +0.19 [-0.15, +0.51] | +3.07 [+2.47, +3.66] |

Standardized batch logistic used the same category interactions and label schedule. Development seeds 80000–80049 selected C=10 before the designated confirmation comparison. Those two seed ranges also appear in the earlier stress audit. Seeds 100000–100099 provide an additional fresh-sample check at history 100 under the same decision rule. No clinical or customer application was tested.

The prior −0.86, −1.37 and −1.84 pp were within the empirical start at 500, 1,000 and 5,000 history on one original panel. All three intervals crossed zero. The new sweep covers 500 and 1,000. The earlier losses did not reproduce: continued updates from the empirical start helped at 500 and were inconclusive at 1,000. The comparison with replay+explicit was inconclusive at both sizes.

## Independent candidate checks

100 additional streams, history 100. Comparator is replay+explicit. Intervals are paired by stream. The offline screen requires a positive lower weighted-benefit bound, a macro decline no greater than two pp, a per-action decline no greater than five pp, and every action recall lower bound at least 50%.

| Candidate | Future macro pp | Extra correct / 400 | Weighted benefit / 1,000 | Offline screen |
|---|---:|---:|---:|---|
| empirical/explicit | -2.87 [-3.54, -2.20] | -11.55 [-14.32, -8.80] | -69.58 [-88.35, -51.40] | Fail |
| empirical/running | +1.18 [+0.71, +1.69] | +4.29 [+2.31, +6.35] | +16.32 [+3.77, +29.38] | Pass |
| empirical/pull | -1.24 [-1.86, -0.58] | -5.10 [-7.59, -2.45] | -37.35 [-54.00, -20.95] | Fail |
| empirical/half_push | -2.95 [-3.64, -2.26] | -11.86 [-14.68, -9.05] | -70.55 [-89.60, -52.10] | Fail |
| batch_logistic | +4.12 [+3.50, +4.71] | +18.43 [+15.99, +20.75] | +65.38 [+48.87, +81.25] | Pass |

Historical controls also matter. NHAMCS verdict-only GLVQ averaged 74.0% accuracy versus 75.2% for the same-panel majority comparator; monitoring recall reached zero. In the earlier invoice sweep at 1,000 history cases, explicit, incremental logistic and frozen scored 75.40%, 56.28% and 76.68% macro recall respectively. Wine met the specified limits with 60 versus 118 labels including setup; superiority over equal-cost random review remains inconclusive. [Round 3 corrections](exp_rgi_round3_results.json)

Batch logistic passed the offline criteria in both the designated confirmation and additional replication at history 100. Running means passed only in the additional replication. Both merit comparison on a dated operational replay before considering a change to the deployed scorer.


## Delayed feedback by phase

Paired stream bootstrap, 2,000 draws. The original result has only five independent streams. The two shift types share seeds. The paused comparator knows the change boundary.

| Shift / first seed / phase | Streams × cases per stream | Adapting minus paused accuracy pp [95% CI] | Selector minus adapting accuracy pp [95% CI] |
|---|---:|---:|---:|
| feature/63200/changed | 5 × 600 | +10.03 [+8.00, +12.07] | -0.70 [-0.97, -0.43] |
| feature/63200/return | 5 × 400 | -8.60 [-10.10, -7.45] | +5.90 [+4.50, +7.20] |
| feature/94000/changed | 30 × 600 | +9.76 [+8.98, +10.59] | -0.74 [-0.96, -0.52] |
| feature/94000/return | 30 × 400 | -7.17 [-8.10, -6.24] | +3.90 [+2.96, +4.79] |
| rule/63200/changed | 5 × 600 | +17.23 [+15.30, +19.17] | -0.27 [-0.53, +0.03] |
| rule/63200/return | 5 × 400 | -24.55 [-26.40, -22.80] | +18.75 [+16.85, +20.10] |
| rule/94000/changed | 30 × 600 | +15.48 [+14.88, +16.07] | -0.62 [-0.77, -0.44] |
| rule/94000/return | 30 × 400 | -21.83 [-22.89, -20.88] | +14.69 [+13.89, +15.58] |