# RGI Factor Completion Architecture (v8)

**Date:** December 18, 2026
**Status:** Shipping design reviewed. Release and evidence prerequisites are recorded in [the implementation review](jepa_impl_review_v1.md).
**Depends on:** GAE 0.10.0 (ProfileScorer, GLVQScorer)
**Lineage:** FactorCompleter v1-v6.2 → Architecture v1-v8 (~170 experiments + Fable review + R6 boundary sweep: k-NN wins every cell of the boundary map).
**Evidence:** ~170 experiments, 23+ scripts, ~13,910 lines + Fable scratch verification (see `rgi_jepa_experiment_master_v9.md`).

**v8 summary:** Seven-phase JEPA investigation + Fable review, complete boundary map. GAE scorer = MarginalMahalanobisScorer (92 experiments). JM brain = k-NN on verified records (R²=0.790, AUROC=0.800 — beats every learned model). Accumulation = more records → better k-NN (no training loop). JEPA = permanently research (k-NN wins in every cell: lookup/continuous × stationary/shifting × prediction/trajectory). R6 boundary sweep across 5 outcome generators, 4 distributional-shift protocols, 3 gate dynamics confirmed: no regime exists where JEPAWorldModel outperforms k-NN at GAE's operational scale.

---

## 1. What This Architecture Does

Scores decisions under missing data by computing class-conditional distances on **observed dimensions only**, using the within-class covariance structure to weight dimensions appropriately. An explicit prior weight λ controls the accuracy-vs-minority-recall tradeoff.

**No imputation is needed to score.** Marginalising a Gaussian over missing dimensions means dropping them from the distance computation — the same operation as skip-missing, but weighted by covariance rather than uniform.

| Method (Gaussian data, 3/10 missing, 20 seeds) | Acc | Macro | Mon | Esc |
|---|---|---|---|---|
| Skip (uniform Euclidean on observed dims) | 91.8% | 88.3% | 79% | 94% |
| **Marginal Mahalanobis λ=0 (default)** | **93.5%** | **90.1%** | **81%** | **96%** |
| Marginal Mahalanobis λ=0.25 | 95.4% | 89.8% | 77% | 96% |
| CWD per-action (v4, superseded) | 94.7% | 87.2% | 69% | 97% |

The λ=0 default **beats skip on every metric** including monitor recall. It also beats the v4 CWD per-action approach on macro recall (+2.9pp) and monitor (+12pp) while trailing only 1.2pp on accuracy.

---

## 2. Why Not Per-Action Completion (v3-v4)

Fable's Round 2 verification showed that per-action CWD is **skip with an implicit class prior set by the confidence denominator**. A surrogate that ignores all imputed values and keeps only the confidence sum reproduces 99.2-99.5% of CWD's decisions.

The "+2-3pp accuracy" came from two sources:
1. **β-from-0.5 artifact** (~1.5pp): penalizes the class whose centroid is nearest 0.5
2. **Implicit prior** (~1pp): CWD's denominator `Σ conf` acts as a per-class discount that favors the majority class

The marginal Mahalanobis achieves the same (or better) effect through principled mechanisms: covariance weighting replaces β artifacts, and λ·log π replaces the implicit prior with an explicit, controllable dial.

---

## 3. Scoring Rule — Marginal Mahalanobis

### 3.1 Core Formula

For a case x with observed dimensions o and missing dimensions m:

```
s_a(x, o) = (x_o − μ_{a,o})ᵀ  W_{oo}⁻¹  (x_o − μ_{a,o})  −  2λ · log π_a

predicted_action = argmin_a  s_a(x, o)
```

Where:
- `μ_a` = per-action centroid (mean of action a's training data)
- `W` = pooled within-class covariance = `(1/N) Σ_a (X_a − μ_a)ᵀ(X_a − μ_a)`
- `W_{oo}` = W restricted to observed dimensions
- `π_a` = class prior = `n_a / N`
- `λ ∈ [0, 1]` = prior weight (default 0)

### 3.2 Properties

- **At λ=0:** Maximum-likelihood classification (no prior). Beats skip on all metrics.
- **At λ=1:** Bayes-optimal under shared-covariance Gaussian class-conditionals.
- **Skip is the special case** W = σ²I (uniform variance, no covariance).
- **Margin/2** is the winner-to-runner-up log-likelihood ratio at λ=0 and the log posterior odds at λ=1 — a principled gate signal.
- **Affine invariant:** With transformed schema scales, `Score(Ax+b, m; Aμ+b) = Score(x, m; μ)` for diagonal positive A.
- **Information monotone:** `s_a` is non-decreasing in the observed set for a fixed class and a fixed positive-definite covariance.
- **Ignorable mask for classification.** The observed Gaussian marginal yields the class likelihood when the mask contributes no additional class evidence given the observations. MAR alone does not guarantee unbiased complete-case estimates.

### 3.3 Implementation

```python
from dataclasses import dataclass  # in scoring_result.py
import numpy as np

class MarginalMahalanobisScorer:
    """Score decisions under missing data via marginal Mahalanobis distance.

    Closed-form. No neural network. No imputation.
    λ=0 beats skip on all metrics; λ>0 trades minority recall for accuracy.
    """

    def __init__(self, n_factors: int, n_actions: int,
                 action_names: list[str] | None = None,
                 prior_weight: float = 0.0,
                 regularization: float = 1e-6):
        self.n_factors = n_factors
        self.n_actions = n_actions
        self.action_names = action_names or [f"action_{i}" for i in range(n_actions)]
        self.prior_weight = prior_weight  # λ
        self.reg = regularization

        # All methods below are reference pseudocode. Validate dimensions,
        # names, finite λ in [0,1], and positive finite regularization.
        self.min_observed = 2  # policy sets its deployment minimum (default 3)
        self.metric = "gaussian"
        self._is_ready = False

    def fit(self, factor_vectors: np.ndarray, actions: np.ndarray) -> None:
        """Reset and seed the sufficient statistics from verified complete rows."""
        # Validate finite nonempty (N,d) floats and aligned integer labels
        # in range. Require every configured action represented and >=2 actions.
        # Build fresh statistics locally, using the same accumulator as update().
        # Publish centroids, priors and one SPD W together after validation.
        self._replace_from_complete_rows(factor_vectors, actions)

    def score(self, f: np.ndarray, mask: np.ndarray | None = None
              ) -> 'ScoringResult':
        """Score a case with potentially missing factors.

        Args:
            f: (d,) factor vector. Missing dims may be NaN.
            mask: (d,) bool, True = observed. If None, inferred from NaN.

        Returns:
            ScoringResult with action_index, margin, distances.
        """
        f = np.asarray(f, dtype=np.float64)
        # Validate fitted state, (d,) shape, bool mask, and finite observed
        # values. Infer the mask from NaN only when it is omitted.
        obs = self._observed_indices(f, mask, minimum=self.min_observed)
        W_oo = self.within_cov[np.ix_(obs, obs)]
        L = np.linalg.cholesky(W_oo)

        # Compute distance to each action's centroid
        distances = {}
        for a in range(self.n_actions):
            residual = f[obs] - self.centroids[a][obs]
            whitened = np.linalg.solve(L, residual)
            mahal_dist = float(whitened @ whitened)
            prior_term = -2.0 * self.prior_weight * np.log(self.priors[a])
            distances[a] = mahal_dist + prior_term

        # Best action = minimum distance
        best_action = min(distances, key=lambda a: (distances[a], a))
        sorted_dists = sorted(distances.values())
        margin = sorted_dists[1] - sorted_dists[0] if len(sorted_dists) > 1 else 0.0

        return ScoringResult(
            action_index=best_action,
            action_name=self.action_names[best_action],
            distances=distances,
            margin=margin,
            n_observed=len(obs),
            n_missing=self.n_factors - len(obs),
            prior_weight=self.prior_weight,
        )

    def update(self, f: np.ndarray, mask: np.ndarray,
               verified_action: int) -> None:
        """Incrementally update centroids and covariance from a verified case.

        Only uses OBSERVED dimensions — never writes imputed values into state.

        Args:
            f: factor vector (may have NaN on missing dims)
            mask: bool mask, True = observed
            verified_action: the ground-truth action from verification
        """
        obs = self._observed_indices(f, mask, minimum=1)
        # Require a fitted model and an integer action in range before mutation.
        # Count the verified action once for priors. For each observed i update
        # its class mean using its own observation count. For every co-observed
        # pair (i,j), retain class-local n, two pair means u,v and cross-scatter C:
        # n' = n+1, u' = u+(x_i-u)/n', v' = v+(x_j-v)/n'
        # C' = C+(x_i-u)*(x_j-v'). Accumulate diagonal pairs by the same rule.
        # W_ij = sum_a C_aij / sum_a n_aij. Publish from raw statistics,
        # repairing and regularizing once as specified below.
        self._update_observed_statistics(f, obs, verified_action)

    def impute(self, f: np.ndarray, mask: np.ndarray,
               action_hypothesis: int) -> tuple[np.ndarray, np.ndarray]:
        """Impute missing dims for DISPLAY ONLY (not for scoring).

        Uses the class-conditional Gaussian mean:
        E[x_miss | x_obs, action=a] = μ_{a,m} + Σ_{mo} Σ_{oo}⁻¹ (x_obs - μ_{a,obs})

        Returns: (completed_vector, variance_per_dim)
        """
        f = np.asarray(f, dtype=np.float64)
        obs = self._observed_indices(f, mask, minimum=0)
        mis = np.where(~mask)[0]
        a = action_hypothesis
        mu = self.centroids[a]

        completed = f.copy()
        variance = np.zeros(self.n_factors)

        if len(mis) == 0:
            return completed, variance
        if len(obs) == 0:
            return mu.copy(), np.diag(self.within_cov).copy()

        W = self.within_cov
        W_oo = W[np.ix_(obs, obs)]
        W_mo = W[np.ix_(mis, obs)]
        W_mm = W[np.ix_(mis, mis)]

        completed[mis] = mu[mis] + W_mo @ np.linalg.solve(W_oo, f[obs] - mu[obs])
        cond_var = W_mm - W_mo @ np.linalg.solve(W_oo, W_mo.T)
        diagonal = np.diag(cond_var)
        if np.any(diagonal < -self._roundoff_tolerance(W_mm)):
            raise ValueError("Invalid conditional covariance")
        variance[mis] = np.maximum(diagonal, 0)
        variance[obs] = 0  # observed dims have no uncertainty

        return completed, variance


@dataclass
class ScoringResult:
    action_index: int
    action_name: str
    distances: dict[int, float]
    margin: float
    n_observed: int
    n_missing: int
    prior_weight: float
```

---

**Numerical contract.** Use one frozen covariance for scoring, display and evidence weights. Express factors in schema units (unit scale by default). Form the symmetric pooled matrix in those units, floor its eigenvalues at the positive regularization parameter, and transform back. Under changes of units, transform the schema scales with the data. Complete-case seeding supplies support for all pairs. Rebuild from unregularized statistics after an update. A failed finite/SPD check leaves the previous state intact and reports a numerical error. The skip metric always uses identity in the original scoring coordinates. Display preserves observed values and rejects unknown actions. Presentation code may bound a displayed value separately.

## 4. MissingDataPolicy — User-Facing Configuration

```python
from enum import Enum
from dataclasses import dataclass, field

class Backend(Enum):
    SKIP = "skip"              # Euclidean on observed dims (baseline)
    GAUSSIAN = "gaussian"      # Marginal Mahalanobis (default)
    LEARNED = "learned"        # LatentPredictor (experimental, requires shadow pass)


@dataclass
class MissingDataPolicy:
    """User-facing configuration for scoring under missing data.

    Usage:
        policy = MissingDataPolicy(
            backend=Backend.GAUSSIAN,
            prior_weight=0.0,          # λ: 0=no prior, 1=full Bayes
            protected_actions={"escalate": 0.90},  # recall floors
            min_observed=3,
        )
    """
    backend: Backend = Backend.GAUSSIAN
    prior_weight: float = 0.0
    protected_actions: dict[str, float] = field(default_factory=dict)  # action_name → min recall
    min_observed: int = 3

    def __post_init__(self):
        # Validate finite weights/floors in [0,1] and min_observed >= 2.
        validate_policy(self)

    def build_scorer(self, n_factors: int, n_actions: int,
                     action_names: list[str] | None = None
                     ) -> 'MarginalMahalanobisScorer':
        """Build the scorer from this policy."""
        # Validate unique action names, known protected actions and d >= minimum.
        if self.backend == Backend.LEARNED:
            raise ValueError("Research backend unavailable")
        scorer = MarginalMahalanobisScorer(
            n_factors, n_actions, action_names,
            prior_weight=0.0 if self.backend == Backend.SKIP else self.prior_weight)
        scorer.metric = self.backend.value  # every fit/update honors skip identity
        scorer.min_observed = self.min_observed
        return scorer
```

---

## 5. ShadowEvaluator — Enablement Gate

```python
@dataclass
class ShadowReport:
    candidate_name: str
    skip_metrics: dict           # {acc, macro, per_class: {action: recall}}
    candidate_metrics: dict      # same structure
    recommendation: str          # "promote" or "keep_skip"
    reason: str
    selected_lambda: float | None


class ShadowEvaluator:
    """Run a candidate scoring policy beside skip on verified outcomes.
    Required before promoting a Gaussian candidate.

    Promotes ONLY if per-class recall floors hold.
    Select λ on the tuning block and confirm once on later data.
    """

    def __init__(self, n_factors: int, n_actions: int,
                 action_names: list[str],
                 protected_actions: dict[str, float],
                 lambda_candidates: list[float] | None = None):
        self.n_factors = n_factors
        self.n_actions = n_actions
        self.action_names = action_names
        self.protected = protected_actions  # {"escalate": 0.90}
        self.lambdas = lambda_candidates or [0.0, 0.1, 0.25, 0.5]

    def evaluate(self, factor_vectors: np.ndarray,
                 masks: np.ndarray,
                 true_actions: np.ndarray) -> ShadowReport:
        """Evaluate on a verified stream.

        Args:
            factor_vectors: (N, d) — cases with NaN for missing
            masks: (N, d) bool — observed dims
            true_actions: (N,) int — verified ground truth

        Returns:
            ShadowReport with recommendation and selected λ.
        """
        # Split chronologically into disjoint fit/tune/confirmation blocks
        # (first half, next quarter, remaining quarter). Fit on complete verified
        # training rows only. Use identical eligible evaluation rows for all
        # policies. Report abstentions and coverage, retain all verified labels
        # in recall denominators (abstained positives count as misses).
        # Baseline = actual skip identity metric, λ=0. Fit Gaussian once and
        # try the configured λ grid. Require each class supported on tune and
        # confirmation (>=30 true positives-or-misses per class). On tune,
        # maximize accuracy among candidates meeting all default/runtime floors
        # and strictly improving on skip accuracy. Break ties by smaller λ.
        # Re-evaluate that single choice against skip on untouched confirmation.
        # Missing support, no accuracy gain or any breached floor -> keep_skip.
        return evaluate_chronological_blocks(self, factor_vectors, masks, true_actions)

    def _compute_metrics(self, true, pred):
        N = len(true)
        acc = sum(t == p for t, p in zip(true, pred)) / N
        per_class = {}
        for a in range(self.n_actions):
            tp = sum(1 for t, p in zip(true, pred) if t == a and p == a)
            total = sum(1 for t in true if t == a)
            per_class[a] = tp / max(total, 1)
        macro = np.mean(list(per_class.values()))
        return {"acc": acc, "macro": macro, "per_class": per_class}
```

---

## 6. SafetyContract — Runtime Guard

```python
import numpy as np

class SafetyContract:
    """Runtime guard: auto-reverts to skip if recall floors are breached.

    Defaults:
        - Escalate floor: max(0.90, skip_recall - 0.02)
        - Other classes: skip_recall - 0.05
        - Macro: skip_macro - 0.01

    Checks on a rolling window with ≥30 verified positives per action
    (Wilson lower bound for statistical validity).
    """

    def __init__(self, protected_actions: dict[int, float],
                 macro_floor: float = 0.0,
                 window_size: int = 200,
                 min_positives_per_action: int = 30):
        # Supply a floor for every configured action (zero allowed).
        if (not protected_actions or min_positives_per_action < 1 or
                min_positives_per_action * len(protected_actions) > window_size):
            raise ValueError("Invalid floor map or support window")
        self.protected = protected_actions  # complete {action_idx: min_recall} map
        self.macro_floor = macro_floor
        self.window_size = window_size
        self.min_positives = min_positives_per_action
        self.window: list[tuple[int, int]] = []  # (true, pred)
        self.reverted = False
        self.revert_reason = ""

    def check(self, true_action: int, predicted_action: int
              ) -> tuple[str, str]:
        """Record a verified outcome and check floors.

        Returns: ("continue", "") or ("revert_to_skip", reason)
        """
        # Validate action IDs. An abstention counts as a miss for its true class.
        if self.reverted:
            return "revert_to_skip", self.revert_reason
        self.window.append((true_action, predicted_action))
        if len(self.window) > self.window_size:
            self.window = self.window[-self.window_size:]

        # Check each protected action
        for action, floor in self.protected.items():
            tp = sum(1 for t, p in self.window if t == action and p == action)
            total = sum(1 for t, _ in self.window if t == action)

            if total < self.min_positives:
                continue  # Not enough data to judge

            recall = tp / total
            # Wilson lower bound (95% CI)
            z = 1.96
            p_hat = recall
            lower = (p_hat + z*z/(2*total) - z*np.sqrt(
                (p_hat*(1-p_hat) + z*z/(4*total))/total)) / (1 + z*z/total)

            if lower < floor:
                self.reverted = True
                self.revert_reason = (
                    f"Action {action} recall {recall:.0%} "
                    f"(Wilson lower {lower:.0%}) < floor {floor:.0%}")
                return "revert_to_skip", self.revert_reason

        if all(sum(t == a for t, _ in self.window) >= self.min_positives
               for a in self.protected):  # default floors cover every action
            recalls = [sum(t == p == a for t, p in self.window) /
                       sum(t == a for t, _ in self.window) for a in self.protected]
            if np.mean(recalls) < self.macro_floor:
                self.reverted, self.revert_reason = True, "Macro recall below floor"
                return "revert_to_skip", self.revert_reason
        return "continue", ""

    @staticmethod
    def default_floors(skip_per_class: dict[int, float],
                       skip_macro: float,
                       escalate_action: int | None = None
                       ) -> 'SafetyContract':
        """Build default floors from skip baseline metrics."""
        protected = {}
        for a, recall in skip_per_class.items():
            if a == escalate_action:
                protected[a] = max(0.90, recall - 0.02)
            else:
                protected[a] = max(0.0, recall - 0.05)
        return SafetyContract(
            protected_actions=protected,
            macro_floor=max(0.0, skip_macro - 0.01))
```

---

## 7. Gate Signal — Centroid Margin

The gate signal is the runner-up score minus the winning score. Half the margin is log posterior odds at λ=1. Intermediate λ uses a tempered prior.

```python
def gate_signal(result: ScoringResult) -> float:
    """Gate signal for the conservation law.

    High margin = confident decision (far from boundary).
    Low margin = ambiguous (near boundary) → flag for review.
    """
    return result.margin

# Risk-coverage (#24): at 80% coverage, margin gates achieve 99.3% accuracy.
# Imputation confidence achieves 97.5% at the same coverage.
```

**Imputation confidence** (from LatentPredictor) is NOT used for gating. It's a diagnostic for:
- Input validation (EnergyValidator) — high reconstruction error flags malformed inputs
- Monitoring — track trends for drift detection
- Display — show users which dims are imputed and how certain

---

## 8. Conservation Law — Updated

### 8.1 Original Form (unchanged)

```
α · q · V ≥ θ_min
```

### 8.2 V_eff for Missing Data

```
V_eff = Σ_t w_t

w_t = min_{a≠b} δ²_obs(a,b) / δ²_full(a,b)

δ²_S(a,b) = (μ_a − μ_b)_S ᵀ  W_{SS}⁻¹  (μ_a − μ_b)_S
```

Use the same regularized SPD matrix and centroids in numerator and denominator, frozen at decision time. For a proper subset, the Schur complement expresses full separation as observed separation plus a nonnegative residual. Take the minimum of the pairwise ratios with strictly positive full separation. Empty masks, insufficient observed dimensions or no distinguishable pair carry zero evidence. Eligible complete records with distinguishable classes carry weight one. For roundoff, clip tiny excursions to [0,1] and fail closed on larger violations. Sum once per verified receipt in the same gate window as q. Imputation and replay add no evidence. The missing-data test is α · q · V_eff ≥ θ_min. If a required class lacks verified support, hold the gate. With no protected classes use macro recall.

### 8.3 q Becomes Balanced Recall

Scalar q (overall accuracy) rose while monitor recall fell 10-15pp in v4 experiments. The law as written **passes the degradation it's meant to stop**. With protected actions declared:

```
q = min(macro_recall, min_a∈protected(recall_a))  # empty protected set: macro_recall
```

This ensures the conservation law gates on the weakest protected class, not on majority-dominated overall accuracy.

### 8.4 Required Invariants

| Invariant | Description | Test |
|-----------|------------|------|
| **Affine invariance** | `Score(Ax+b, m; Aμ+b) = Score(x, m; μ)` for diagonal positive A | #21 geometry rotation |
| **Observed-preservation** | Scoring uses only observed values, never imputed | By construction (§3) |
| **Complete-data identity** | On fully observed data, reduces to full Mahalanobis | mask.all() branch |
| **Information monotonicity** | Adding an observation never decreases fixed-pair squared distance | `δ²_obs` non-decreasing |
| **Prior transparency** | Class shift appears only through λ | No hidden priors in scoring |
| **Non-contamination** | Imputed values never enter Learn (`update()`) | §3.3 update() uses obs only |

---

## 9. Training Lifecycle

### 9.1 Category-Level States

The scorer operates at a **category level** (not per-action). No mixing of different scoring rules within one argmin.

| State | Condition | Scorer | Transition |
|-------|-----------|--------|------------|
| **cold** | < 5d total samples OR any action < 5 samples | Skip (Euclidean on observed dims) | → warm when N ≥ 5d and all n_a ≥ 5 |
| **warm** | Gaussian prerequisites met | Gaussian λ=0 | → ready after shadow pass |
| **ready** | Shadow evaluation passed | Gaussian at selected λ | Revert → skip on safety contract breach until explicit requalification |

### 9.2 Learned Backend (Experimental)

The LatentPredictor / per-action completer architecture is retained as an experimental backend. Activation requirements:

1. `n_a ≥ 200` for ALL actions (not 200 total — 200 per action)
2. Shadow evaluation pass against Gaussian baseline
3. Per-class recall within -2pp of Gaussian on all protected actions

**Current evidence does not justify learned > Gaussian** on the NHAMCS-calibrated data. The learned backend exists for non-Gaussian deployments where covariance structure is insufficient.

### 9.3 Operational Parameters (Resolved)

| Parameter | Value | Evidence | Tuning needed? |
|-----------|-------|----------|---------------|
| λ (prior weight) | 0.0 default; set via ShadowEvaluator | #19 baseline ladder | Per-deployment |
| Regularization | 1e-6 | Standard | No |
| min_observed | 3 | Diminishing returns below 3 | No |
| Retraining frequency | Lazy (every ~200 decisions) | PA-5 | No |
| Bottleneck (learned only) | 8 | PA-3: <1pp variation 4-12 | No |

---

## 10. What This Does NOT Solve

- **Absent information** — can't recover what's not in any factor
- **Structural missing** — same dims always absent with orthogonal info → use Jev for richer inputs
- **Wrong factor selection** — W1: 3% gap recovery; factor selection is a data problem
- **Concept drift** — W6: scoring metrics don't detect same-inputs-different-rules
- **Informative masks** — see §3.2 for the ignorability assumption
- **Attribution on imputed dims** — #29: ρ=-0.03; imputation doesn't preserve per-factor meaning
- **Self-training on imputed values** — update() uses observed dims only; self-training is explicitly excluded

---

## 11. What This DOES Solve That Skip Doesn't

| Capability | Skip | Marginal Mahalanobis |
|-----------|------|---------------------|
| Covariance-weighted distance | ✗ (uniform) | ✓ (within-class W) |
| Explicit prior dial | ✗ | ✓ (λ) |
| Affine invariant | ✗ | ✓ |
| Principled gate signal (LLR) | ✗ | ✓ (margin/2) |
| Factor imputation for display | ✗ | ✓ (conditional mean + variance) |
| Better macro recall than skip | ✗ | ✓ (+1.8pp at λ=0) |

---

## 12. Naming

The architecture is a **marginal Mahalanobis classifier** with an explicit prior dial and a principled missing-data treatment. The LatentPredictor / "JEPA" name applies only to the experimental learned backend. The shipping path uses no neural network.

Recommended names:
- **System level:** "RGI Factor Completion" or "Marginal Scoring"
- **Core class:** `MarginalMahalanobisScorer`
- **Policy:** `MissingDataPolicy`
- **Learned backend (experimental):** `FactorPredictor` (not "JEPA" — it's a masked autoencoder, not a joint-embedding architecture)

---

## 13. File Layout — GAE 0.11.0

```
gae/
  marginal_scorer.py          # §3: MarginalMahalanobisScorer     ~200 lines
  missing_data_policy.py      # §4: MissingDataPolicy             ~60 lines
  shadow_evaluator.py         # §5: ShadowEvaluator               ~150 lines
  safety_contract.py          # §6: SafetyContract                ~100 lines
  scoring_result.py           # §3: ScoringResult dataclass       ~30 lines

  # Experimental (not on shipping path)
  latent_predictor.py         # LatentPredictor (v6.2)            ~350 lines
  factor_completer.py         # FactorCompleter                   ~200 lines
```

**Shipping (0.11.0):** ~540 lines implementation + ~400 lines tests (planning estimates).

**Test plan (12 proof groups):**
1. Skip parity — Gaussian scorer with W=I matches skip exactly
2. λ=0 beats skip on acc, macro, dis, mon, esc (20 seeds, Gaussian data)
3. λ=0 beats skip on acc, esc (20 seeds, RD-1 data)
4. Affine invariance — Score(Ax+b) = Score(x) for diagonal A
5. Geometry invariance — no protected-class recall drops below skip under centroid rotation (#21)
6. Information monotonicity — nested masks give nondecreasing fixed-pair squared separation
7. Complete-data identity — full observation reduces to standard Mahalanobis
8. Non-contamination — update() never reads imputed values
9. Safety contract revert — breached floor triggers revert to skip
10. Shadow evaluator — selects λ, rejects if floors not met
11. Conservation law V_eff — w_t ∈ [0,1], identity on eligible distinguishable complete data
12. Gate selectivity — margin achieves ≥99% accuracy at 80% coverage

Groups 2, 3, 5 and 12 are benchmark acceptance tests on frozen fixtures. Group 3 needs the original unrounded paired results. The v9 RD-1 table rounds both escalation recalls to 89%, and its 90% result uses a different covariance model and prior. Keep the strict group 3 target open until reproduced.

---

## 14. Experiment Log

Full evidence base in `rgi_jepa_experiment_master_v9.md`. Key architecture decisions:

| Decision | Evidence |
|----------|---------|
| Mahalanobis > CWD | #19: +2.9pp macro, +12pp monitor at same esc |
| λ=0 default | #19: beats skip on ALL metrics |
| Gate on margin not imp_conf | #24: 99.3% vs 97.5% at 80% coverage |
| CWD = implicit prior | Fable R2: 99.2% agreement with surrogate ignoring imputed values |
| β-from-0.5 is broken | #21: esc recall drops 85→80% when escalate at 0.5 |
| Additive not synergistic | #20: interaction +0.64pp (p=0.009), 50 seeds |
| Completers saturate at ~200 total | #20: @200 matches learned |
| Monitor recall cost with CWD | #18, #19, #20: -10 to -15pp consistently |
| Gaussian marginal default | Fable R2: closed-form matches learned on Gaussian |
| **JEPA extraction ≤ Mahalanobis** | EX-1: at all noise levels, raw Mahalanobis ≥ JEPA encode |
| **JEPA non-linear ≤ centroid** | NL-1: -10.5pp on interaction rules |
| **Skip > imputation at all miss rates** | MD-1: d=20, skip dominates at 30-80% missing |
| **JEPA drift detection ≤ Mahalanobis** | CD-1: 48% vs 83% at drift=0.20 |
| **Only positive: ensemble stacking** | AC-4b: +4pp on non-linear data (non-standalone) |

---

## 15. JEPA Layer Analysis (v6 — Broadened Sweep)

v5 established Mahalanobis as optimal for Gaussian scorer augmentation. The v6 broadened sweep tested JEPA at every other layer where it might add value. 20 experiments, 10 seeds each, two scripts.

### Why the broadened sweep was needed

The first 61 experiments tested JEPA as a **scorer augmentation** on **Gaussian synthetic data** — the one setting where the closed-form Gaussian classifier is optimal by construction. The question was whether JEPA matters at other layers: extraction, non-linear boundaries, graph structure, transfer, temporal, or as an ensemble component.

### Definitive result

JEPA (LatentPredictor + DeepLatentPredictor, masking-based self-supervised training) does not outperform closed-form methods at **any** tested layer. The single exception is ensemble stacking on non-linear data (+4pp), where it's the stacking classifier learning non-linearity, not JEPA.

### Root cause

The masking-based objective optimizes for **feature reconstruction**, not **class discrimination**. These are misaligned: a good reconstructor preserves ALL variance (signal + noise), while a good discriminator preserves ONLY discriminative variance. No amount of architecture depth (3-layer DeepLatentPredictor tested) fixes this objective mismatch.

### Shipping recommendation

**MarginalMahalanobisScorer is the architecture.** The LatentPredictor family is a research artifact. The shipping code (~540 lines) needs no JEPA component. The safety contract, shadow evaluator, and conservation law all operate on Mahalanobis scores.

### Three "should-win" regimes tested (§12 of experiment master)

The broadened sweep identified three regimes where JEPA should have a structural advantage. All three were tested with purpose-built architectures:

1. **Multimodal fusion** (MultimodalEncoder: modality-specific input layers + shared bottleneck): Tested continuous + categorical + sparse text, modality dropout, action-varying importance. **Result:** Concatenation + Mahalanobis dominates (99.4% vs JEPA 89.8%). The covariance matrix naturally handles cross-modality correlations and modality dropout via marginalization.

2. **LeCun-style latent-space prediction** (LatentJEPA: EMA target encoder + latent predictor): Tested on Gaussian and noisy 30d data. **Result:** True JEPA is WORSE than MAE, which is itself worse than raw Mahalanobis. Partial representation collapse confirmed: lower silhouette (0.272 vs MAE 0.469), higher condition number (42 vs 27.5). Without VICReg-style decorrelation and much larger networks, latent-space prediction collapses.

3. **Graph-level reasoning** (action similarity, split detection, graph evolution): **Result:** Raw features match or beat JEPA at action similarity (all achieve ARI=1.0), raw gap is a cleaner split detector (1.117 vs JEPA 0.848, 6× less variance), and MAE embeddings improve with scale while JEPA stays flat.

### Why JEPA can't help at GAE's operational scale

The 92-experiment investigation reveals a structural truth: **GAE's data regime (200-5000 decisions, 10-100 factors, known action structure) is precisely where closed-form methods are optimal.** JEPA requires:
- 300M+ parameter encoders (ViT-Large/Huge) — GAE needs O(1) inference
- Millions of training samples — GAE has hundreds to low thousands
- VICReg/Barlow Twins decorrelation — adds complexity with no benefit at this scale
- Sophisticated augmentation strategies — meaningless with 10d structured factors

The Mahalanobis scorer uses every sample efficiently, has no hyperparameters beyond λ, and is Bayes-optimal for the data distributions GAE encounters. No learned representation can beat it — it can only add noise.

**JEPA remains architecturally interesting for future GAE capabilities** that operate at different scales: processing raw clinical text (100K+ tokens), medical imaging (millions of pixels), or graph structures with 10K+ nodes. These are beyond GAE 0.11.0.

---

## 16. JEPA as World Model for RGI Decision Loops (Phase 3)

### 16.1 The Reframing

Phases 1-2 (92 experiments) tested JEPA as a classifier augmentation for GAE's scoring pipeline. But RGI is much larger than GAE scoring — it has 6+ decision loops that are NOT classification problems:

| RGI Component | Task Type | What It Actually Does |
|-------------|-----------|---------------------|
| GAE scoring | Classification | Which action for this case? |
| **JM** | **Prediction** | **What outcome if we choose this action?** |
| **SA** | **Representation** | **Fuse heterogeneous signals into situation understanding** |
| **CL** | **Temporal dynamics** | **How is the system's performance evolving?** |
| **ACCP** | **Planning** | **Which intent produces the best predicted outcome?** |
| **AE** | **Config navigation** | **Which config change will improve performance?** |
| **RL-CTRL** | **Reward shaping** | **What's the second-order reward signal?** |

JEPA in LeCun's formulation is NOT a classifier — it's a **world model** that predicts how situations evolve in abstract space. The right question isn't "can JEPA classify better?" but "can JEPA predict what happens next?"

### 16.2 What JEPA Is Actually Good For (from the literature)

1. **World model** — predict outcomes in latent space: (situation, decision) → outcome embedding. Discards irrelevant variation, keeps causal structure.
2. **Representation learning** — fuse heterogeneous inputs into a unified embedding that captures what's PREDICTIVE, not what's PRESENT.
3. **Temporal prediction** — model how systems change over time without assuming a functional form (linear, exponential, sigmoid).
4. **Energy-based planning** — score proposed actions by predicted outcome quality in latent space.

### 16.3 Mapping JEPA Capabilities to RGI Components

**JM (Judgment Memory) → World model (strongest fit)**
JM stores decision→outcome pairs. With JEPA: given (situation embedding, proposed decision), predict the OUTCOME in latent space BEFORE the decision is made. This is prediction, not classification — the target is a continuous outcome vector, not a class label.

**SA (Situation Analysis) → Representation**
SA aggregates heterogeneous signals (vitals, flags, text features) into a "situation understanding." JEPA's masking objective learns what's PREDICTIVE in a situation — which features predict other features. The embedding feeds downstream loops, it doesn't classify directly.

**CL (Compounding Loop) → Temporal dynamics**
CL is recursive improvement. JEPA can learn trajectory SHAPES: distinguish sigmoid from plateau from linear by encoding the trajectory pattern. Shape-agnostic prediction that extrapolation and curve-fitting can't do.

**ACCP (Cognitive Control Plane) → Energy-based planning**
ACCP decides WHAT to do. JEPA scores each possible intent by predicted outcome quality in latent space — the action that produces the lowest-energy (best) predicted outcome wins.

**AE (AgentEvolver) → Config navigation**
Given a proposed configuration change, predict performance BEFORE deploying. JEPA as a shadow evaluator for the evolver.

### 16.4 Experimental Results (9 experiments, 10 seeds each)

**JEPAWorldModel architecture:** Separate situation encoder + decision encoder → combined latent → outcome predictor, with EMA target encoder on the situation branch.

| Experiment | JEPA result | Best baseline | Verdict |
|-----------|-------------|---------------|---------|
| **JM-WM-1: Outcome prediction** | **R²=0.402, ρ=0.745** | **linear R²=0.041** | **JEPA WINS (10×)** |
| **JM-WM-2: Escalation warning** | **AUROC=0.780** | **linear 0.570** | **JEPA WINS** |
| JM-WM-3: Transition dynamics | R²=0.304 | per-action shift 0.974 | JEPA loses (linear dynamics) |
| SA-E-1: Downstream scoring | 97.4% | Mahalanobis 99.6% | JEPA loses (classification) |
| SA-E-2: Situation similarity | 0.9101 | raw 0.9097 | Neutral |
| **CL-D-1: Trajectory prediction** | **R²=0.221** | **all baselines < 0** | **JEPA WINS (only positive R²)** |
| CL-D-2: Plateau detection | AUROC=0.886 | slope 0.965 | JEPA loses (simple statistics) |
| ACCP-1: Intent scoring | 88.8% | k-NN 98.6% | JEPA competitive |
| AE-1: Config→performance | R²=0.077 | RF 0.560 | JEPA loses |

### 16.5 The Pattern

**JEPA wins when the task is PREDICTION with NON-LINEAR INTERACTIONS in ABSTRACT SPACE.**

It wins at:
- Outcome prediction (JM-WM-1): situation × decision → outcome has non-linear interaction
- Escalation warning (JM-WM-2): uses predicted outcome quality as a risk score
- Trajectory prediction (CL-D-1): multiple trajectory shapes coexist; JEPA is shape-agnostic

It loses at:
- Classification (SA-E-1): Mahalanobis is Bayes-optimal
- Linear dynamics (JM-WM-3): per-action shift captures everything
- Simple statistics (CL-D-2): slope/variance are perfect features
- Well-sampled supervised tasks (AE-1, ACCP-1): RF/k-NN with direct labels are better

### 16.6 Architectural Implications (Revised After R5 + Fable Review)

**Fable's scratch verification killed the remaining JEPA shipping case.** The JM-WM-1/WM-2 experiments compared JEPAWorldModel against mean, per-action mean, and linear baselines — but never against k-NN on the same task. Fable ran k-NN:

| Task | JEPAWorldModel | k-NN (k=10) | Linear |
|------|---------------|-------------|--------|
| Outcome prediction R² | 0.402 | **0.790** | 0.041 |
| Escalation warning AUROC | 0.780 | **0.800** | 0.570 |
| Sparse regime R² (n=50) | -0.10 | **0.40** | -0.12 |

k-NN is 2× better than the world model on its own tasks. The "10× better than linear" claim is true but irrelevant — the right comparator was always k-NN, and we missed it in Phases 3-5.

**Fable also showed the accumulation effect is mostly optimizer convergence:**

| Protocol | Batch 1 R² | Batch 10 R² |
|----------|-----------|------------|
| R5-5 (new data each batch) | -0.133 | 0.203 |
| Same epochs, NO new data | -0.133 | 0.160 |

87% of the R² improvement comes from more training on the initial 100 records. The data-attributable portion is ~+0.04 R² — real but small, and not "compounding."

**Counterfactual prediction fails:** On a held-out (archetype, action) cell, the world model predicts 0.37 for a true-quality-0.98 action and 0.80 for a true-quality-0.46 action — wrong direction.

**"JEPA" is mislabeled:** Zeroing the EMA target encoder changes no prediction. The architecture is a supervised two-tower MLP, not JEPA in LeCun's sense.

**Revised primitive status:**

| Primitive | Pre-Fable status | Fable finding | Revised status |
|-----------|-----------------|---------------|----------------|
| JEPAWorldModel | Ship | k-NN beats it on its own tasks; counterfactual wrong direction | **Research** |
| AccumulationTrainer | Ship | 87% of effect is optimizer convergence | **Research** |
| PredictionRouter | Drop | Confirmed drop | Drop |
| All others | Drop/Defer/Research | — | Unchanged |

**What ships for JM 0.12.0:**

k-NN retrieval on the existing record store. It wins at outcome prediction (R²=0.790), escalation warning (AUROC=0.800), and doesn't need a new primitive. The `/predict` and `/warn` endpoints back onto k-NN, not a world model.

**What moves to research:**

JEPAWorldModel moves to research until it beats k-NN on a task with continuous (non-lookup) interactions and passes a held-out-cell test. The 5×3 lookup generator structurally favors k-NN; real data with continuous interactions could favor a parametric model, but nothing in 119 experiments tests that.

**JM endpoints (Fable-corrected):**

| Endpoint | Function | Mechanism |
|----------|----------|-----------|
| `POST /predict` | "What would happen if action X?" | k-NN retrieval (R²=0.790) |
| `POST /warn` | "Is this decision risky?" | k-NN quality threshold (AUROC=0.800) |
| `GET /brain` | Judgment capital metrics | Record count + accuracy trajectory |
| `POST /recall` | "What happened in similar situations?" | k-NN retrieval (same mechanism as /predict) |

The world model sidecar is a research primitive for future deployment on real (non-synthetic) data where continuous interactions may favor a parametric predictor over k-NN.

### 16.7 Implementation Design (Post-R5 + Fable Correction)

**Shipping design for JM 0.12.0: k-NN retrieval only. No new JEPA primitive.**

The following arithmetic assumes a validated, scope-local snapshot of verified records. Hosted verification currently supplies a successful action and a verdict. It needs a trusted numeric quality measurement to populate outcome coordinate zero. CONFIRM and OVERRIDE both denote successful execution. Missing measurements contribute no neighbors. See the review for the ingestion and authorization contracts.

```python
import numpy as np

class JMBrain:
    """JM enterprise brain — k-NN retrieval on verified decision records.

    Shipping implementation. No world model sidecar (moved to research).

    Evidence:
    - k-NN R²=0.790 on outcome prediction (vs world model 0.402)
    - k-NN AUROC=0.800 on escalation warning (vs world model 0.780)
    - k-NN dominates at all sample sizes tested (n=50 to n=2000)
    - k-NN dominates at all distance thresholds (R5-4, FU-2)
    """

    def __init__(self, k=10):
        if type(k) is not int or k < 1:
            raise ValueError("k must be a positive integer")
        self.records = []  # (situation, decision, outcome) triples
        self.k = k
        self._index = None  # rebuilt on query or after batch

    def on_decision_verified(self, situation, decision, outcome):
        """Snapshot illustration. Hosted ingestion atomically persists a receipt-keyed record."""
        self.records.append((situation, decision, outcome))
        self._index = None  # invalidate

    def _ensure_index(self):
        if self._index is None and len(self.records) >= self.k:
            X = np.array([np.concatenate([s, d]) for s, d, o in self.records])
            self._index = X  # rows in stable receipt order

    def _neighbors(self, situation, proposed_decision):
        self._ensure_index()
        if self._index is None:
            return None
        x = np.concatenate([situation, proposed_decision])
        idx = np.argsort(np.sum((self._index - x)**2, axis=1), kind="stable")[:self.k]
        return np.asarray([self.records[i][2] for i in idx], dtype=float)

    def predict_outcome(self, situation, proposed_decision):
        """Predict outcome for a proposed (situation, decision).
        Returns average outcome of k nearest verified records."""
        outcomes = self._neighbors(situation, proposed_decision)
        return None if outcomes is None else outcomes.mean(axis=0)

    def flag_risky(self, situation, proposed_decision, threshold=0.5):
        """Escalation early warning. Returns (is_risky, predicted_quality, confidence).
        'unknown' when insufficient records."""
        outcomes = self._neighbors(situation, proposed_decision)
        if outcomes is None:
            return None, None, None
        quality = float(outcomes[:, 0].mean())
        # Agreement index in inverse squared quality units, not a probability.
        confidence = 1.0 / (np.var(outcomes[:, 0]) + 0.01)
        return quality < threshold, quality, confidence

    def get_metrics(self):
        """Judgment capital."""
        return {
            "total_decisions": len(self.records),
            "is_ready": len(self.records) >= self.k,
        }
```

The hosted adapter validates finite ordered factors, action membership, fixed-size outcome vectors and quality in [0,1]. Use one-hot executed actions in records and the same encoding for proposed actions. For the initial scalar quality schema, store a length-one outcome. Scope records by tenant, space, authorized partition, category, epoch and schema version. Read committed records in stable receipt order. A process-local list illustrates the arithmetic only. Preserve cold-start nulls through the API.

**What is NOT in this design (and why):**

- **No JEPAWorldModel** — Fable showed k-NN beats it on outcome prediction (0.790 vs 0.402), escalation warning (0.800 vs 0.780), and even on sparse data (n=50: 0.40 vs -0.10). Counterfactual prediction on held-out cells is wrong in direction. Moved to research.
- **No AccumulationTrainer** — Fable showed 87% of the R² improvement is optimizer convergence, not new data. k-NN "accumulates" naturally as records grow (R²=0.51→0.78 in 300 decisions, then flat). No training loop needed.
- **No PredictionRouter** — R5-4 confirmed k-NN dominates at all thresholds. Routing is unnecessary.
- **No `score_all_actions`** — ACCP-1 showed k-NN beats JEPA advisor (98.6% vs 88.8%). If needed, run k-NN for each proposed action.

**The enterprise brain narrative (Fable-corrected, 4 layers):**

```
Layer 1: Centroid geometry  → Classification (MarginalMahalanobisScorer). Planned.
Layer 2: Expert feedback    → Directional learning (ProfileScorer K-weights). Shipped.
Layer 3: Record store + k-NN → Remember + predict + warn (R²=0.790, AUROC=0.800). Ship.
Layer 4: World model         → Research: beats k-NN only on non-lookup continuous
                               interactions (untested on real data). Not shipping.
```

Accumulation is a cross-cutting property of Layer 3: k-NN prediction quality improves as records grow (R²=0.51 at 100 → 0.78 at 300, then plateau). No separate accumulation primitive needed — the records ARE the brain.

**Corrections from Fable review (incorporated):**

| Fable finding | Action taken |
|--------------|-------------|
| k-NN beats world model on its own tasks | Moved JEPAWorldModel to research |
| 87% of accumulation is optimizer convergence | Dropped AccumulationTrainer; k-NN accumulates naturally |
| Counterfactual prediction wrong direction | Removed "counterfactual" from shipping claims |
| "JEPA" mislabeled (EMA target encoder is dead code) | Noted as supervised two-tower MLP in research section |
| `score_all_actions` kept despite ACCP-1 loss | Removed from design |
| `flag_risky` fails open (returns False when not ready) | Returns None (unknown) |
| Conservation gate = "untested" not "dropped" | Corrected in §17.5 |
| TrajectoryPredictor status inconsistent | Unified as "defer" |
| Narrative ordering wrong (k-NN last but strongest) | Reordered: k-NN is Layer 3 |
| "+10pp warm start" vs cold start mislabeled | Corrected: vs direct-apply, not cold start |

This ships as part of the JM 0.12.0 design milestone. The scorer stays MarginalMahalanobisScorer (0.11.0).

---

## 17. Deep Loop Results — TPF, AE, and JM Enterprise Brain (Phase 4)

### 17.1 TPF (Tech-Process Fusion)

Tested CrossDomainJEPA — dual encoders for process + tech views with cross-prediction in latent space. 3 experiments: shared latent discovery, root cause identification, co-evolution prediction.

**Result: 0/3.** The architecture fails because the simulated process-tech coupling is linear. Linear regression captures it (R²=0.575); JEPA doesn't (R²=0.028). CrossDomainJEPA's predictive objective doesn't learn alignment — it needs CLIP-style contrastive learning where paired process+tech observations are pulled together in latent space.

**What TPF needs (not yet built):**
- Contrastive cross-modal alignment (CLIP, not JEPA) on REAL Celonis/DCEL + system telemetry data
- The coupling in real process-tech data is structural (process mining event logs + API traces), not random matrices
- Research item, not shipping feature

### 17.2 AE (AgentEvolver)

Tested configuration landscape discovery (which dims interact?) and degradation detection (predict when current config stops working). 2 experiments.

**Result: 0/2.** Mutual information beats JEPA for feature importance (65% vs 50%). Simple slope/threshold statistics detect degradation 5-7× earlier than the world model. AE's current needs are met by simple statistics; JEPA doesn't add value here.

**What AE might need JEPA for (not yet tested):**
- Configuration GENERATION (propose new configs), not just evaluation — this requires a generative model, not a discriminative one
- Multi-objective optimization across performance, safety, and resource cost — a world model that predicts all three simultaneously
- These are future AE capabilities beyond the current detect→propose→shadow→promote pipeline

### 17.3 JM as Enterprise Brain — The Full Picture

Three experiments probing JM's deeper role as the fourth cognitive-architecture memory type:

**JM-EB-1 (Cross-copilot transfer):** Domain A→B transfer helps action selection (+9pp over direct apply) but doesn't help outcome prediction (diverges). Transfer value is in STRUCTURE (which archetype→which action), not MAGNITUDE (what the outcome values are). This maps to the cross-copilot transfer vision: "this pattern in SOC looks like that pattern in S2P" — the structural insight transfers, the domain-specific numerics don't.

**JM-EB-2 (Expertise compression):** k-NN on raw records (R²=0.785) vastly outperforms world-model compression (R²=0.243). The enterprise brain's value is in the RECORDS, not the compressed model. JM's store-and-retrieve design is CORRECT.

**But:** k-NN and the world model answer DIFFERENT questions:
- k-NN: "what happened in similar past situations?" → dominates when neighbors exist (most queries)
- World model: "what WOULD happen with this novel action?" → dominates where no neighbor exists (JM-WM-1: R²=0.402 vs linear 0.041)

**JM-EB-3 (Accumulation dynamics):** The world model genuinely improves with experience. R² increases from negative (100 decisions) to 0.03-0.33 (1000 decisions), monotonically or near-monotonically across all seeds. This is the "enterprise brain gets smarter" property — the compounding loop for JM itself.

### 17.4 The Final JM Architecture (Fable-corrected)

```
JM v3.x = Enterprise Brain

┌─────────────────────────────────────────────────────────────┐
│ Record Store + k-NN (THE WHOLE BRAIN FOR 0.12.0)            │
│                                                             │
│   - Raw (situation, decision, outcome) triples              │
│   - k-NN retrieval handles ALL queries:                     │
│     "What happened?" → k-NN (R²=0.790)                     │
│     "What would happen if X?" → k-NN (R²=0.790)            │
│     "Is this risky?" → k-NN quality threshold (AUC=0.800)  │
│                                                             │
│   - Accumulation = records grow → k-NN gets better:         │
│     R²=0.51 at 100 → 0.78 at 300 → plateau                │
│     No training loop needed — the records ARE the brain     │
│                                                             │
│   - Ships in JM today. 0.12.0 adds /predict and /warn      │
│     endpoints backed by k-NN, not a world model.            │
└─────────────────────────────────────────────────────────────┘

Research (not shipping):
  ○ JEPAWorldModel — a supervised two-tower MLP (EMA encoder is dead code).
    Beats linear 10× but k-NN beats it 2×. Counterfactual prediction
    wrong direction on held-out cells. Ships only when it beats k-NN
    on a continuous-interaction task (not 5×3 lookup).
  ○ Accumulation-as-learning — 87% of the R² gain was optimizer convergence.
    Real accumulation is "more records → better k-NN." No neural training needed.
  ○ Cross-copilot transfer — +10pp warm start vs direct-apply (not vs cold start).
    Encoder-limited. 10 domain labels > 500 transferred examples.
  ○ CL trajectory prediction — only positive R² among all methods (CL-D-1),
    but gate forecasting degenerate (R5-1). Needs real CL data.

Dropped:
  × PredictionRouter — k-NN dominates at all thresholds (R5-4, FU-2)
  × /forecast endpoint — R5-1 degenerate, not "linear solves TTL" (Fable: untested)
  × score_all_actions — ACCP-1: k-NN 98.6% vs JEPA 88.8%
  × Entity relatedness — PMI wins (R5-3)
```

### 17.5 Research Roadmap (Fable-corrected)

| Component | Status | Evidence | Ship? |
|-----------|--------|----------|-------|
| GAE scoring | MarginalMahalanobisScorer | 92 experiments | **Ship (0.11.0 milestone)** |
| **JM brain (k-NN)** | **Record store + k-NN** | **R²=0.790, AUROC=0.800, dominates everything** | **Ship (0.12.0)** |
| JM world model | Supervised two-tower MLP | k-NN beats it 2× (Fable); counterfactual fails | **Research** |
| JM accumulation | Records → better k-NN | 87% of neural gain is optimizer convergence | **Ship as k-NN (no training loop)** |
| JM cross-copilot | +10pp vs direct-apply | Encoder-limited; 10 labels > 500 transferred | **Defer** |
| CL trajectory | Only positive R² | CL-D-1 real but R5-1 degenerate | **Defer** |
| Conservation gate | Untested (R5-1 degenerate) | Not "linear solves TTL" — data was single-class | **Untested** |
| TPF alignment | Linear methods win | 0/3 | **Research** (CLIP on real DCEL) |
| AE discovery | Simple statistics win | 0/4 (Phases 3-6) | **Research** |
| Entity relatedness | PMI wins | R5-3 | **Drop** |
| Rule evolution | Linear/RF win | R5-2 | **Drop** |

---

v8 — December 18, 2026.
