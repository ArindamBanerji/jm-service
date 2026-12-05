# Judgment Memory invariant ablation (I1–I6)

This experiment runs five paired seeds with 2,000 decisions per seed. Full and
ablated engines receive the same evidence and outcomes. Reported deltas are
`full − ablated` accuracy with 1,000 paired bootstrap resamples over the pooled
10,000 decisions. Conditions differ by invariant because several protections
are observable only under noise, repeated evidence, adversarial outcomes, or a
regime shock.

`jm_core.py` remains frozen. The experiment subclasses it and makes the six
protections observable without changing production behavior.

## Where the invariants are enforced

- **I1 — fixed decision form:** `JudgmentMemoryEngine.score()` always computes
  L2 distance and chooses the maximum probability (equivalent to argmin
  distance). Neither `learn()` nor the conservation state changes that form.
- **I2 — sigma independent of mu:** `learn()` applies the same residual update
  to every factor. Welford variance trackers are updated afterward and are used
  only by diagnostics.
- **I3 — acquisition, not depth:** `score()` reads centroids and evidence; it
  does not mutate centroid geometry. Repeating unchanged evidence therefore
  preserves action and probability.
- **I4 — exogenous conservation:** `score()` calls `check_gate()` before logging
  the current decision. Conservation state is updated later from the verified
  outcome, so the current confidence is not an input to the gate.
- **I5 — certified verified record:** the service contract exposes learning only
  through the verified-outcome endpoint, but `jm_core.py` itself has no hash
  chain. The experiment's full wrapper adds an append-only SHA-256 chain over
  verified outcomes so this invariant can be ablated honestly.
- **I6 — re-convergence:** shock/gamma logic is not implemented in
  `jm_core.py`; it exists in the broader GAE convergence/synthetic framework.
  The experiment's full wrapper preserves accumulated geometry at a shock,
  while the ablation discards it. The synthetic shock uses
  `epsilon_firm = 0.18 > 0.125`.

## Ablations and results

| Invariant | Minimal ablation | Accuracy full | Accuracy ablated | Delta, 95% CI | Specific failure | Prediction |
|---|---|---:|---:|---:|---|---|
| I1 | Switch L2/dot after recent error | 70.55% | 61.36% | +9.19 pp [8.29, 10.12] | 661–738 form switches/seed; fixed inputs can change action | Confirmed |
| I2 | Let measured sigma scale centroid updates | 62.14% | 60.72% | +1.42 pp [0.84, 1.97] | Noisy factor received about 1.21× the least-weighted update | Confirmed |
| I3 | Add 0.001 centroid jitter on every score | 70.55% | 66.80% | +3.75 pp [2.94, 4.62] | Unchanged evidence flipped 1.2–1.9% of repeated probes; full engine 0% | Confirmed |
| I4 | Gate learning on current confidence ≥0.70 | 67.17% | 67.19% | -0.02 pp [-0.20, 0.17] | 3,455 adversarial updates passed; 2,441 moved geometry away from canonical | **Still inconclusive at N=10,000** |
| I5 | Self-train every third unverified decision | 68.64% | 61.97% | +6.67 pp [5.72, 7.55] | 667 geometry updates/seed had no certified outcome record | Confirmed |
| I6 | Random-reset all centroids at decision 1,000 | 67.27% | 55.19% | +12.08 pp [11.19, 12.97] | Reset failed to regain the recovery target in 4/5 seeds; resolved gamma was 2.42 | Confirmed |

I4 is the important negative result. At N=2,000 the delta was +0.35 pp
[-0.01, +0.72]. The extended run preserved the same confidence-override
ablation, five seeds, paired bootstrap, and 45%–60% adversarial phase. At
N=10,000 the delta was -0.02 pp [-0.20, +0.17], so the accuracy effect moved
toward zero rather than toward significance. We therefore stopped rather than
continuing to N=20,000.

The structural violation was substantial: 3,455 adversarial updates were
admitted, 3,431 bypassed a failed historical gate, and 2,441 (70.7%) increased
the updated centroid's distance from its canonical target. Nevertheless, the
damage did not accumulate into a persistent accuracy loss. Confidence inflation
also did not appear: at N=10,000 the ablated engine's mean confidence was 0.765
on correct and 0.633 on incorrect decisions, versus 0.775 and 0.664 for the full
engine. The ablated confidence separation was therefore slightly better, not
worse. The supported finding is that I4 is a structural adversarial-safety
property, but this confidence-gate violation produced no measurable terminal
accuracy or calibration damage at the tested scale.

Extended checkpoints:

| N | Accuracy delta, 95% CI | Adversarial updates admitted | Wrong-direction moves |
|---:|---:|---:|---:|
| 1,000 | -0.06 pp [-0.28, +0.14] | 0 | 0 |
| 2,000 | +0.01 pp [-0.20, +0.23] | 0 | 0 |
| 5,000 | -0.23 pp [-0.38, -0.08] | 1,404 | 1,041 |
| 10,000 | -0.02 pp [-0.20, +0.17] | 3,455 | 2,441 |

I6 produced the strongest failure. Preserving geometry recovered in 290–408
post-shock decisions. Four random-reset runs never reached the same target in
the remaining 1,000 decisions; the one resolved comparison required 759 versus
314 decisions (`gamma = 2.42`).

## Reproduction

```powershell
python experiments/invariant_ablation/run_invariant_ablation.py
python experiments/invariant_ablation/ablation_chart.py
python -m pytest test_invariant_ablation.py -q
python -m mypy experiments/invariant_ablation/run_invariant_ablation.py `
  experiments/invariant_ablation/ablation_chart.py test_invariant_ablation.py
```
