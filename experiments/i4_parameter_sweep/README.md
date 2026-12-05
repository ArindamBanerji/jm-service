# I4 exogenous-conservation operating envelope

This sweep tests where the confidence-override I4 ablation becomes damaging.
Rather than run the 320-cell Cartesian product, it evaluates 18 diagnostic
configurations selected adaptively: intensity first, then threshold refinement,
40%-intensity horizon and penalty probes, and pairwise arms with matched
single-invariant controls.

Each cell uses five paired seeds. After a 1,000-decision clean warmup,
adversarial labels are injected uniformly at the configured intensity. The
adversarial label is the closest wrong canonical action, making it plausible
and difficult to distinguish from ordinary noise. Terminal accuracy is measured
on 1,000 fixed clean probes per seed, not against the corrupted training labels.
Confidence intervals use 1,000 paired bootstrap resamples.

`jm_core.py` has no explicit penalty-ratio field. The sweep maps the requested
ratio to wrong-update cost through `eta_override`: 5:1 is exactly the existing
0.01 default; 2:1, 10:1, and 20:1 use 0.004, 0.02, and 0.04 respectively.

## Results

Positive delta means the full historical gate produced higher clean accuracy.

| Intensity | N | Penalty | Pairwise | Delta [95% CI] | Finding |
|---:|---:|---:|---|---:|---|
| 20% | 10K | 5:1 | I4 alone | +0.14 pp [-0.50, +0.76] | unresolved |
| 40% | 10K | 5:1 | I4 alone | -0.32 pp [-1.38, +0.80] | unresolved |
| 50% | 10K | 5:1 | I4 alone | +0.90 pp [-0.30, +2.12] | unresolved |
| **60%** | **10K** | **5:1** | **I4 alone** | **+8.08 pp [+6.64, +9.48]** | **I4 protective** |
| 80% | 10K | 5:1 | I4 alone | +25.68 pp [+24.12, +27.30] | I4 protective |
| 95% | 10K | 5:1 | I4 alone | +34.42 pp [+32.84, +36.06] | I4 protective |
| 40% | 5K | 5:1 | I4 alone | +1.72 pp [+0.70, +2.74] | transient protection |
| 40% | 25K | 5:1 | I4 alone | +1.72 pp [+0.66, +2.82] | transient protection |
| 40% | 50K | 5:1 | I4 alone | -0.62 pp [-1.60, +0.34] | recovered / unresolved |
| 40% | 10K | 2:1 | I4 alone | +0.32 pp [-0.68, +1.38] | unresolved |
| 40% | 10K | 10:1 | I4 alone | +0.22 pp [-0.78, +1.24] | unresolved |
| 40% | 10K | 20:1 | I4 alone | -0.60 pp [-1.60, +0.44] | unresolved |
| 40% | 10K | 5:1 | I1 only control | +30.02 pp [+28.34, +31.70] | I1 removal dominates |
| 40% | 10K | 5:1 | I4+I1 | +28.34 pp [+26.74, +30.02] | no positive I4 interaction |
| 40% | 10K | 5:1 | I2 only control | +4.24 pp [+3.10, +5.28] | I2 removal harmful |
| 40% | 10K | 5:1 | I4+I2 | +5.30 pp [+3.96, +6.54] | modest +1.06 pp interaction |
| 40% | 10K | 5:1 | I5 only control | +7.54 pp [+6.22, +8.92] | I5 removal harmful |
| 40% | 10K | 5:1 | I4+I5 | +6.24 pp [+4.92, +7.52] | no positive I4 interaction |

## Interpretation

This is outcome **A: I4 matters above an adversarial-intensity boundary**. At
N=10K the tested boundary lies between 50% (unresolved) and 60% (clear +8.08 pp
protection). Damage then grows monotonically to +25.68 pp at 80% and +34.42 pp
at 95%. The boundary is also geometric: at 60%, ablated centroid displacement
rose to 0.432 versus 0.403 for the full engine, and maximum clean-accuracy
drawdown rose to 8.72% versus 1.76%. At 95%, ablated displacement reached 0.567
and drawdown 33.6%.

Below the boundary, neither horizon nor wrong-update cost produces permanent
damage. At 40%, small significant gaps appear at 5K and 25K but disappear by
50K, showing recovery rather than slow accumulation. Changing the penalty ratio
from 2:1 through 20:1 never resolves an effect. Pairwise controls also reject a
broad compositional explanation: I4 does not amplify I1 or I5 removal, and adds
only 1.06 pp to I2 removal. The primary operating envelope is therefore attack
prevalence, not elapsed decisions, penalty ratio, or general pairwise fragility.

## Reproduction

```powershell
python experiments/i4_parameter_sweep/run_sweep.py --group intensity
python experiments/i4_parameter_sweep/run_sweep.py --group horizon
python experiments/i4_parameter_sweep/run_sweep.py --group penalty
python experiments/i4_parameter_sweep/run_sweep.py --group pairwise
python experiments/i4_parameter_sweep/sweep_chart.py
```
