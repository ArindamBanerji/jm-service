# Two-store intervention experiment

December attendance pooled across 3 replay seeds. Parentheses give the change in percentage points against the same store’s December workflow.

| Intervention | Bayshore | Ridgeline |
|---|---:|---:|
| Existing CDK workflow | 85.52% (+0.00 pp) | 86.19% (+0.00 pp) |
| Additional confirmation | 85.71% (+0.19 pp) | 97.90% (+11.71 pp) |
| Earlier appointment offer | 98.48% (+12.95 pp) | 86.57% (+0.38 pp) |
| RGI-selected intervention | 97.33% (+11.81 pp) | 95.52% (+9.33 pp) |

### Modeled incremental monthly revenue

Each cell scales the paired attendance lift and its 95% Wilson interval to a 350-booking month at $275 per additional appearance.

| Intervention | Bayshore | Ridgeline |
|---|---:|---:|
| Existing CDK workflow | $0 ($0–$0) | $0 ($0–$0) |
| Additional confirmation | $183 ($50–$666) | $11,275 ($9,536–$13,283) |
| Earlier appointment offer | $12,467 ($10,641–$14,552) | $367 ($143–$939) |
| RGI-selected intervention | $11,367 ($9,621–$13,381) | $8,983 ($7,430–$10,822) |

Both November fixtures had 49 no-shows in 350 bookings. Each December seed draws 350 new visits per store using the D01 store-specific effects. The simulator draws each month’s workflow miss count at the November 14% rate, then assigns misses with the D01 risk pattern. December attendance is free to vary.

Each policy sees the same visits and latent outcomes. RGI uses November’s store-specific D01 scorer to select among the three available workflow actions for each booking. Its deployed policy stays fixed during December. Each arm separately learns from mature, synthetically adjudicated feedback for the action it executed. A separate 100-booking January panel measures changes to the next recommendation on identical inputs before and after December.

Factor importance is the absolute difference in mean booking factor between misses and shows. The result file gives each November-to-December shift. A missing value means one group was empty. These associations also reflect changes in the booking mix.

The result file gives simulated completed-RO totals and a separate modeled incremental revenue illustration at $275 per additional appearance. Because the simulator allows rescues and no losses, the paired lift interval uses a 95% Wilson interval on rescued bookings. Multiplying its limits by bookings and $275 gives conditional revenue bounds. These exclude uncertainty in the intervention mechanism, prices and costs. For comparison with R01, each result also records the wider envelope obtained by subtracting the two arms’ opposite Wilson endpoints, which does not use the visit pairing.
