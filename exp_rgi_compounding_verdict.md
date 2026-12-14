# Does the held-out learning advantage compound?

The confirmation gap reached **16.19 percentage points** at 2,000 learning decisions. The confirmation mean widened by 8.99 points from 100 to 2,000. It remained below 19 pp at every measured checkpoint. The two cohorts did not validate super-linear growth.

## Held-out accuracy

Each row uses a fresh 400-case panel per stream. Both arms score identical cases. Brackets give paired 95% intervals from 2,000 whole-stream resamples. A gain of four correct decisions per 400 equals one accuracy point.

| Verified decisions | Development extra correct / 400 | Development gap (pp) | Confirmation extra correct / 400 | Confirmation gap (pp) |
|---:|---:|---:|---:|---:|
| 100 | +29.94 [+27.06, +32.86] | +7.49 [+6.76, +8.21] | +28.80 [+24.74, +32.80] | +7.20 [+6.19, +8.20] |
| 200 | +43.20 [+39.32, +47.16] | +10.80 [+9.83, +11.79] | +40.16 [+36.70, +44.00] | +10.04 [+9.17, +11.00] |
| 500 | +55.42 [+50.98, +59.56] | +13.86 [+12.74, +14.89] | +52.84 [+48.62, +57.14] | +13.21 [+12.15, +14.29] |
| 1,000 | +62.88 [+58.62, +67.02] | +15.72 [+14.65, +16.75] | +59.60 [+54.94, +63.92] | +14.90 [+13.73, +15.98] |
| 2,000 | +65.60 [+61.72, +69.40] | +16.40 [+15.43, +17.35] | +64.76 [+60.74, +68.52] | +16.19 [+15.18, +17.13] |

### Action recalls

Each cell gives learning / frozen in percent, averaged across streams. The archive includes paired-stream intervals for each arm and checkpoint.

| Cohort | Decisions | Macro | Discharge | Monitor | Escalate | Refer_specialist |
|---|---:|---:|---:|---:|---:|---:|
| Development | 100 | 65.46 / 57.94 | 66.21 / 60.83 | 59.45 / 52.53 | 67.58 / 56.37 | 68.59 / 62.03 |
| Development | 200 | 69.68 / 58.71 | 72.30 / 62.03 | 63.48 / 51.83 | 70.78 / 57.64 | 72.14 / 63.31 |
| Development | 500 | 72.20 / 58.14 | 73.74 / 61.76 | 67.92 / 51.21 | 73.66 / 57.16 | 73.50 / 62.41 |
| Development | 1,000 | 73.84 / 57.85 | 75.40 / 59.56 | 69.65 / 52.68 | 75.50 / 57.13 | 74.80 / 62.04 |
| Development | 2,000 | 74.50 / 57.64 | 74.53 / 60.42 | 72.33 / 50.80 | 75.37 / 57.21 | 75.76 / 62.15 |
| Confirmation | 100 | 66.41 / 58.98 | 70.64 / 62.18 | 58.27 / 51.01 | 69.40 / 59.83 | 67.33 / 62.90 |
| Confirmation | 200 | 69.38 / 59.02 | 71.85 / 61.60 | 63.83 / 50.89 | 71.13 / 60.22 | 70.68 / 63.39 |
| Confirmation | 500 | 72.55 / 58.93 | 74.15 / 61.94 | 68.69 / 51.46 | 74.25 / 58.57 | 73.12 / 63.73 |
| Confirmation | 1,000 | 74.11 / 58.88 | 75.47 / 62.68 | 71.41 / 51.39 | 75.38 / 58.69 | 74.19 / 62.75 |
| Confirmation | 2,000 | 74.93 / 58.51 | 75.79 / 60.73 | 71.00 / 51.58 | 76.24 / 59.14 | 76.70 / 62.59 |

### Shape of the curve

| Cohort | Linear AIC | Power AIC | Log AIC | Lowest AIC | Power exponent [95% CI] | 2,000 minus 100 (pp) |
|---|---:|---:|---:|---|---:|---:|
| Development | 12.20 | 6.04 | 2.37 | log | 0.224 [0.201, 0.249] | +8.91 [+7.89, +9.92] |
| Confirmation | 11.03 | 3.75 | -1.56 | log | 0.238 [0.207, 0.268] | +8.99 [+7.85, +10.12] |

Models fit the five checkpoint means on the accuracy-gap scale. The log model is linear in log decisions. AIC ranks these three descriptive fits; the exponent interval resamples full trajectories. The historical exponent 1.387 falls outside both fitted intervals.

## Decisions through regime changes

| Arm | Correct / 2,000 [95% CI] | Costly misses / 2,000 [95% CI] |
|---|---:|---:|
| Learning | +1077.10 [+1070.40, +1083.54] | +205.92 [+201.94, +210.04] |
| Frozen | +937.40 [+926.90, +948.58] | +248.78 [+240.96, +256.62] |
| Checkpoint | +1033.76 [+1027.58, +1039.58] | +217.00 [+213.52, +220.52] |

Learning accumulated **+35.82 [+31.44, +40.04]** at 500, **+98.24 [+91.32, +104.94]** at 1,000, **+138.92 [+130.34, +147.70]** at 1,500, **+139.70 [+127.54, +151.62]** at 2,000 extra correct decisions per stream. The overall accuracy difference was **+6.98 [+6.38, +7.58] pp**.

| Phase | Extra correct per 100 issued | Change in rate from prior phase | Last 100 minus first 100, rate difference | Recovery decisions, median among recovered | Recovered / 50 |
|---|---:|---:|---:|---:|---:|
| Baseline | +7.63 [+6.71, +8.53] | — | +8.98 [+7.38, +10.58] | — | — |
| Feature inversion | +18.07 [+17.12, +19.03] | +10.44 [+9.27, +11.56] | +22.02 [+19.70, +24.34] | 320.0 | 34 / 50 |
| First return | +3.60 [+2.46, +4.69] | -14.47 [-15.77, -13.17] | +16.22 [+13.96, +18.54] | 240.0 | 45 / 50 |
| Action rotation | +12.66 [+11.70, +13.63] | +9.06 [+7.51, +10.66] | +31.80 [+29.68, +33.88] | — | 0 / 50 |
| Second return | -7.04 [-8.34, -5.76] | -19.70 [-21.48, -17.95] | +29.14 [+26.42, +32.12] | 160.0 | 50 / 50 |

The diagnostic checkpoint uses knowledge of stable-period ends. It freezes the adapting geometry as issued through decisions 399 and 1,199, with the two most recently issued batches still awaiting feedback. Recovery is the first complete trailing 100 decisions matching the preceding phase’s final 100, checked every 20 decisions. Unrecovered streams are censored at 400.

## Decision table

| Question | Observed decision |
|---|---|
| Which requested magnitude band applies at 2,000? | **>15 pp** on confirmation (16.19 pp). The protocol calls the >15 pp band “19.6pp-scale.” The measured historical +19.29 pp came from sequential accuracy on 700 overlapping case appearances. |
| Does the held-out gap grow super-linearly? | Unsupported by the fitted trajectory and paired exponent intervals. |
| When does the observed held-out mean reach 19 pp? | No tested checkpoint through 2,000 decisions. Inference is limited to the five measured checkpoints. |
| Does the cumulative gap accelerate at every regime change? | Unsupported by the four consecutive phase-rate contrasts. The cumulative correct-count difference is the vertical separation at the endpoint. |

## Reproduction and scope

Run `python exp_rgi_compounding_v1.py` from jm-service. The original seed 73192 is an audit anchor outside both 50-stream groups. The first checkpoint reproduces all 80,000 archived arm predictions on seeds 80000–80099. The two groups use independent sample streams under one fixed synthetic rule. Both seed ranges appeared in Round 4. Later panels are disjoint from all past and future learning. Regime results use 50 separate seeds 90000–90049. A simulated accuracy gain alone supplies no estimate of customer savings or operational effectiveness.

[Full results, case predictions and action recalls](exp_rgi_compounding_results.json) · [Held-out curve](exp_rgi_compounding_charts/held_out_gap.png) · [Cumulative correct](exp_rgi_compounding_charts/cumulative_correct.png) · [Gap acceleration](exp_rgi_compounding_charts/gap_acceleration.png)
