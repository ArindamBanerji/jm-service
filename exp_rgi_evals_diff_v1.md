# Proposed evals page edits · Round 4

Editorial proposal for the checked-out [evals page](../rgi-site/src/evals/index.html), source SHA-256 `be708c7955200966dfbb1dc82361b8291ed02bb20cf3ac129dc58f01a4d89731`. Section names below locate the existing copy. Links point to reproducible research artifacts for editorial review. Approve and host those artifacts before publishing links on the public site.

## Lead and first chart

**Old** · “RGI Judgment Evaluation” and “Evaluation Without Learning Is Expensive Logging” introduce accuracy comparisons across methods.

**Proposed heading** · “What does a verified answer add?”

**Proposed copy** · Across 100 simulated streams, the scorer averaged **265 correct decisions per 400** when told the verified answer, **254** when given a right/wrong verdict, and **235** when learning was paused. All three started with the same 100 verified historical cases. The next 100 cases arrived in batches of 20, with each prediction issued before feedback. We then scored 400 separate cases. These counts describe the scorer under one simulated decision rule. [Audit and seed ranges](exp_rgi_round4_audit.json) · [Paired differences and 95% intervals](exp_rgi_round4_claims.md)

**Chart** · Three bars share a zero-to-400 axis. Label them “Verified answer”, “Right/wrong verdict” and “Frozen after history”. Show the paired uncertainty on the differences under the figure. The 100 varied-rule sensitivity runs reuse the original sensor draws. On 100 additional streams under the same simulated rule, the counts were 264.42, 254.75 and 236.62. A standardized batch logistic model with the same verified labels, factors and categories averaged 282.85 correct per 400. Include this comparator alongside the feedback result. [Matched stream predictions](exp_rgi_round4_results.json)

## Comparison table, confusion matrix and learning curve

**Old** · “Eight Methods, One Test Panel”, “The Confusion Matrix” and “The Learning Curve” sit beside a general compounding claim.

**Proposed** · Keep the original eight-method comparison with its original panel and oracle label. Introduce a separate table headed “Simulation · Learning from verified outcomes”. Label true actions on rows and predicted actions on columns. On the original fresh panel the prespecified running-mean learner gained **2.73 pp macro recall** over its own frozen start, with a paired 95% interval of **−1.26 to +6.59 pp**. The historical **+19.3 pp** result measures sequential accuracy on five overlapping 140-decision splits drawn from 200 synthetic cases. Neither study measured customer savings. [Original sequential experiment](exp_frozen_vs_learning_results.json) · [Round 3 paired predictions](exp_rgi_round3_results.json)

## New chart after the learning curve

**Old** · The held-out learning curve shows performance as training data accumulate.

**Proposed companion chart** · “Learning through a change, then returning to familiar conditions.” Use adjacent panels with the same accuracy scale. Show adapting and paused scorers on the same decisions. Shade the input inversion at decision indices 400–999 and the return at 1000–1399. Mark index 440, when the first changed labels can be used. The diagnostic checkpoint is frozen immediately before those labels arrive and knows the change boundary. Labels mature two batches after issue.

| Feature inversion · five simulated streams | Continued feedback | Paused checkpoint | Difference in correct decisions |
|---|---:|---:|---:|
| First 200 changed per stream | 475 / 1,000 | 459 / 1,000 | +16 |
| Last 200 changed per stream | 650 / 1,000 | 466 / 1,000 | +184 |
| Entire changed period | 1,668 / 3,000 | 1,367 / 3,000 | +301 |
| Return | 1,248 / 2,000 | 1,420 / 2,000 | −172 |

During change, continued feedback also reduced designated costly misses from 369 to 307. After return, costly misses rose from 133 to 177. The first and last windows are subsets of the entire changed period. On 30 additional streams, adapting and paused accuracy were 54.31% and 44.55% during inversion, then 65.25% and 72.42% after return. Show both periods together. [Phase counts, seed ranges and costly misses](exp_rgi_round4_audit.json) · [Executable audit](audit_v4.py)

### Separate research panel · Reusing a saved scorer

**Old** · No equivalent three-way version-selection comparison.

**Proposed** · Snapshots every 200 cases competed with the active scorer using the most recent 60 mature outcomes. Across 30 further streams per condition, selection gained 3.90 pp over continued updating after inputs returned and 14.69 pp after the action rule returned. During the changes it lost 0.74 and 0.62 pp respectively. Feedback was complete and snapshot timing aligned with phase boundaries. Test randomized timing, missing feedback, class-specific costs and switching frequency before a product trial. [Selector protocol and outputs](exp_rgi_round4_audit.json)

## Gate, confidence and shadow evaluation

**Old** · “Conservation Gate — Live Production Status”, “Jev Knows When It's Uncertain” and the shadow protocol place different kinds of evidence together.

**Proposed** · Label the origin beside each figure. In simulated shadow panels report selected, authorized and completed decisions separately. Zero ACT completions leave the error rate among authorized decisions undefined. In a separate scripted policy exercise, 12 of 163 authorized decisions were wrong, all during 25 authorized deterioration decisions. Publish the observed delay before revocation. Reserve “deployment” for dated operational observations with real denominators. [Shadow denominators and scripted trial rows](exp_rgi_round3_results.json)

## Warm starts, NHAMCS and limits

**Old** · “Train Locally, Deploy Warm”, “Hybrid Warmup — The Deployment Pattern”, “Six Insights from Real Data” and a universal-sounding clean-feature ceiling.

**Proposed** · Show empirical initialization beside replay of the same history, followed by identical feedback. Present onboarding errors separately from future macro recall, per-action recall and weighted loss. Keep the current explicit scorer as the reference. Under “Observational · NHAMCS”, identify retrospective disposition labels and report the comparator on the same panel. Verdict-only GLVQ averaged 74.0% accuracy versus 75.2% for the majority label. Monitoring recall reached zero. Five-percent uncertainty-based review lost 2.60 pp macro recall to equal-budget random review (95% interval −4.06 to −1.23). Keep the linked-intake study as a distinct comparison. [History sweep and limits](exp_rgi_round4_claims.md) · [Observational comparisons](exp_rgi_round3_results.json)

## Provenance, costs and reproduction

**Old** · “Every number on this page came from live API calls.” The latency and cost section shares a page with offline outcome studies.

**Proposed** · Give each figure an origin label: **simulation**, **observational benchmark**, **scripted policy trial**, or **measured service operation**. Keep API timing and billed request costs beside their measurement windows. Savings require a dated application baseline, realized outcomes and review costs. Under each chart show its population, sample count, comparator, label timing, uncertainty and reproducibility link. To reproduce the new figures locally, run `python audit_v4.py` followed by `python exp_rgi_round4_v1.py` from jm-service. [Protocol and scorer hash](exp_rgi_round4_audit.json) · [Experiment runner](exp_rgi_round4_v1.py)

**Withhold from proposed copy** · The v4 draft's +17–26 pp selection generalization, NHAMCS review savings, zero-ACT safety inference and empirical-start shipping recommendation. On fresh top-30% selections the accuracy differences were +1.25 pp before and −0.83 pp after perturbation, with equal correct counts on common selections. [Claim-by-claim decisions](exp_rgi_round4_claims.md)

