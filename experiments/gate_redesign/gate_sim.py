"""GATE-R1. Fixed-budget, paired Monte Carlo trial; no hosted state is modified."""
from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
from typing import Iterable

import numpy as np
from scipy.stats import t  # type: ignore[import]

HERE = Path(__file__).resolve().parent
SEGMENTS, HORIZON, WINDOW, SUPPORT = 100, 1000, 100, 20
BASE, BETA, GAMMA, N_WARM = 23.53, 0.3, 0.3, 20
RATIOS = (2, 5, 10, 20)
RATES = (.01, .05, .10)
CANDIDATES = "ABCDEF"
NAMES = dict(flat="Flat", A="Volume floor", B="Log volume", C="Percentile floor",
             D="Parent evidence", E="Adaptive verification", F="Two phases")


def zipf_probabilities(n: int = SEGMENTS) -> np.ndarray:
    weights = np.arange(1, n + 1, dtype=float) ** -1.5
    return weights / weights.sum()


@dataclass
class Trial:
    segments: np.ndarray
    truth: np.ndarray
    outcomes: np.ndarray
    priorities: np.ndarray
    offset: float
    permutation: np.ndarray


def make_trial(seed: int) -> Trial:
    rng = np.random.default_rng(seed)
    # Draw traffic independently of both accuracy and verification priorities.
    segments = rng.choice(SEGMENTS, size=HORIZON, p=zipf_probabilities())
    truth = rng.uniform(.30, .95, SEGMENTS)
    outcomes = rng.random(HORIZON) < truth[segments]
    return Trial(segments, truth, outcomes, rng.random(HORIZON),
                 float(rng.random()), rng.permutation(SEGMENTS))


def adaptive_rates(volumes: np.ndarray, base_rate: float) -> np.ndarray:
    """Normalize and saturate rates in planning, outside the gate-check loop."""
    active = volumes > 0
    weights = np.zeros(len(volumes))
    weights[active] = (volumes.sum() / volumes[active]) ** GAMMA
    rates = np.zeros(len(volumes))
    budget = base_rate * volumes.sum()
    while active.any():
        scale = budget / (weights[active] @ volumes[active])
        rates[active] = scale * weights[active]
        capped = active & (rates >= 1)
        if not capped.any():
            break
        rates[capped] = 1
        budget -= volumes[capped].sum()
        active &= ~capped
    return rates


def verification_mask(segments: np.ndarray, priorities: np.ndarray, rate: float,
                      adaptive: bool, permutation: np.ndarray, offset: float) -> np.ndarray:
    """Exact budget. Allocation has no access to correctness or true accuracy."""
    k = round(rate * len(segments))
    mask = np.zeros(len(segments), dtype=bool)
    if not adaptive:
        mask[np.argsort(priorities)[:k]] = True
        return mask
    volumes = np.bincount(segments, minlength=SEGMENTS)
    expected = adaptive_rates(volumes, k / len(segments)) * volumes
    # Randomized systematic rounding: exact total and E[quota_s] = expected_s.
    cumul = np.cumsum(expected[permutation])
    cumul[-1] = k
    cut = np.floor(cumul + offset).astype(int)
    quotas = np.empty_like(cut)
    quotas[permutation] = np.diff(cut, prepend=0)
    for s, quota in enumerate(quotas):
        ids = np.flatnonzero(segments == s)
        assert 0 <= quota <= len(ids)
        mask[ids[np.argsort(priorities[ids])[:quota]]] = True
    assert mask.sum() == k
    return mask


@dataclass
class Counts:
    issued: int = 0
    verified: int = 0
    correct: int = 0


@dataclass
class Window(Counts):
    receipts: deque[int] = field(default_factory=deque)
    lifetime_verified: int = 0

    def append(self, label: int) -> None:
        if self.issued == WINDOW:
            old = self.receipts.popleft()
            self.correct -= int(old == 1)
            self.verified -= int(old >= 0)
        else:
            self.issued += 1
        self.receipts.append(label)
        self.verified += int(label >= 0)
        self.lifetime_verified += int(label >= 0)
        self.correct += int(label == 1)


class Volumes:
    """Histogram of rolling issued volumes. Each observation costs bounded work."""
    def __init__(self, segments: int) -> None:
        self.n = segments
        self.hist = [segments] + [0] * WINDOW
        self.total = 0

    def update(self, old: int, new: int) -> None:
        self.hist[old] -= 1
        self.hist[new] += 1
        self.total += new - old

    def percentile10(self) -> float:
        rank = (self.n - 1) / 10
        low, high = math.floor(rank), math.ceil(rank)
        seen = 0
        lower = 0
        for value, count in enumerate(self.hist):
            if seen <= low < seen + count:
                lower = value
            seen += count
            if high < seen:
                return lower + (rank - low) * (value - lower)
        raise AssertionError("Missing segment volume")


def passes(issued: int, verified: float, correct: float, theta_volume: float,
           ratio: int, *, minimum: int = SUPPORT, divisor: int = 1) -> bool:
    if verified < minimum or theta_volume <= 0 or issued <= 0:
        return False
    alpha = min(1., verified / issued)
    q = correct / verified
    # Cost screen: reward one for correct, lose ratio for an error.
    return (correct >= ratio * (verified - correct)
            and alpha * q * verified >= BASE / (alpha * theta_volume) / divisor)


def gate(method: str, local: Window, parent: Counts, volumes: Volumes,
         ratio: int) -> float:
    """Return permitted update weight. Inputs contain only audited observations."""
    i, v, c = local.issued, local.verified, local.correct
    if not v:
        return 0.
    denom = float(v)
    if method == "A":
        denom = max(i, volumes.total / (volumes.n * 10))
    elif method == "B":
        denom = math.log1p(i)
    elif method == "C":
        denom = max(i, volumes.percentile10())
    elif method == "D":
        if passes(parent.issued, parent.verified, parent.correct, parent.verified, ratio):
            # Subtract the child from the parent to avoid counting its labels twice.
            borrowed = BETA * (parent.verified - v)
            borrowed_correct = BETA * (parent.correct - c)
            effective = v + borrowed
            # Pool the exposure as well as the labels, preserving alpha <= 1.
            exposure = i + BETA * (parent.issued - i)
            alpha = effective / exposure
            ok = (effective >= SUPPORT and c + borrowed_correct >= ratio * (effective - c - borrowed_correct)
                  and alpha * (c + borrowed_correct) >= BASE / (alpha * effective))
            return float(ok)
    elif method == "F" and local.lifetime_verified < N_WARM:
        return .1 if passes(i, v, c, v, ratio, minimum=1, divisor=3) else 0.
    elif method not in ("flat", "D", "E", "F"):
        raise ValueError(method)
    return float(passes(i, v, c, denom, ratio))


def ratio_or_none(numerator: float, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def simulate(trial: Trial, mask: np.ndarray, method: str, ratio: int) -> dict:
    windows = [Window() for _ in range(SEGMENTS)]
    parents = [Counts() for _ in range(10)]
    volumes = Volumes(SEGMENTS)
    was_open = [False] * SEGMENTS
    first: dict[int, int] = {}
    transitions = []
    credits_spent = 0.
    for step, segment in enumerate(trial.segments, start=1):
        s = int(segment)
        local, parent = windows[s], parents[s % len(parents)]
        old = Counts(local.issued, local.verified, local.correct)
        audited = bool(mask[step - 1])
        local.append(int(trial.outcomes[step - 1]) if audited else -1)
        volumes.update(old.issued, local.issued)
        parent.issued += local.issued - old.issued
        parent.verified += local.verified - old.verified
        parent.correct += local.correct - old.correct
        weight = gate(method, local, parent, volumes, ratio)
        if weight and not was_open[s]:
            transitions.append(s)
            first.setdefault(s, step)
        was_open[s] = bool(weight)
        if audited:
            credits_spent += weight
    # Evaluation is the only consumer of latent accuracy after label generation.
    cutoff = ratio / (1 + ratio)
    false = sum(int(trial.truth[s] < cutoff) for s in transitions)
    true_sum = sum((float(trial.truth[s]) for s in first), 0.0)
    return dict(starvation_rate=1 - len(first) / SEGMENTS,
                false_unlock_rate=ratio_or_none(false, len(transitions)),
                mean_time_to_open=ratio_or_none(sum(first.values()), len(first)),
                accuracy_at_unlock=ratio_or_none(true_sum, len(first)),
                opened=len(first), unlocks=len(transitions), false_unlocks=false,
                first_step_sum=sum(first.values()), first_accuracy_sum=true_sum,
                verified=int(mask.sum()), positive_update_weight=credits_spent)


def mean_ci(values: Iterable[float]) -> tuple[float, float, float]:
    a = np.array(list(values))
    m = float(a.mean())
    margin = float(t.ppf(.975, len(a) - 1) * a.std(ddof=1) / math.sqrt(len(a)))
    return m, m - margin, m + margin


def pooled(rows: list[dict], num: str, den: str) -> list:
    """Point estimate plus paired-seed cluster bootstrap percentile interval."""
    n = np.array([r[num] for r in rows])
    d = np.array([r[den] for r in rows])
    if not d.sum():
        return [None, None, None]
    ids = np.random.default_rng(1937).integers(len(rows), size=(5000, len(rows)))
    totals = d[ids].sum(axis=1)
    valid = totals > 0
    draws = n[ids].sum(axis=1)[valid] / totals[valid]
    return [float(n.sum() / d.sum()), *np.quantile(draws, [.025, .975]).tolist()]


def summarize(rows: list[dict], flat: list[dict]) -> dict:
    mid, low, high = mean_ci(r["starvation_rate"] for r in rows)
    return dict(starvation_rate=(mid, max(0., low), min(1., high)),
                starvation_delta=mean_ci(r["starvation_rate"] - b["starvation_rate"]
                                         for r, b in zip(rows, flat, strict=True)),
                false_unlock_rate=pooled(rows, "false_unlocks", "unlocks"),
                mean_time_to_open=pooled(rows, "first_step_sum", "opened"),
                accuracy_at_unlock=pooled(rows, "first_accuracy_sum", "opened"),
                unlocks=sum(r["unlocks"] for r in rows))


def qualifies(row: dict) -> bool:
    f = row["false_unlock_rate"][0]
    return row["starvation_rate"][0] < .2 and f is not None and f <= .01


def sweep() -> dict:
    trials = [make_trial(seed) for seed in range(30)]
    runs, summary = [], []
    for rate in RATES:
        masks = [[verification_mask(x.segments, x.priorities, rate, adapt, x.permutation, x.offset)
                  for x in trials] for adapt in (False, True)]
        for ratio in RATIOS:
            flat = []
            for method in ("flat", *CANDIDATES):
                rows = [dict(seed=seed, method=method, penalty_ratio=ratio, verification_rate=rate,
                             **simulate(x, masks[int(method == "E")][seed], method, ratio))
                        for seed, x in enumerate(trials)]
                if method == "flat":
                    flat = rows
                runs.extend(rows)
                summary.append(dict(method=method, penalty_ratio=ratio, verification_rate=rate,
                                    **summarize(rows, flat)))
    return dict(segments=SEGMENTS, horizon=HORIZON, zipf_exponent=1.5, accuracy_range=[.3,.95],
                seed_count=len(trials), window=WINDOW, minimum_support=SUPPORT, base=BASE,
                beta=BETA, gamma=GAMMA, n_warm=N_WARM, runs=runs, summary=summary)


def interval(values: Iterable[float | None], percent: bool = False) -> str:
    mid, lo, hi = values
    if mid is None or lo is None or hi is None:
        return "—"
    scale = 100 if percent else 1
    return f"{mid * scale:.2f} [{lo * scale:.2f}, {hi * scale:.2f}]"


def report(result: dict) -> str:
    summary = result["summary"]
    scored = {m: sum(qualifies(r) for r in summary if r["method"] == m) for m in CANDIDATES}
    lines = [
        "# GATE-R1 — conservation gate redesign",
        "",
        "**GATE-1 recommendation: retain the current production gate.** "
        "No candidate can satisfy the two acceptance criteria across the requested grid. "
        "Changing the threshold alone cannot resolve the evidence budget at this horizon.",
        "",
        "At 1% verification all six candidates starved every segment at 20:1. Even at 10% "
        "verification, only the two-phase gate opened at 20:1; both openings were unsafe. "
        "The detailed rows below distinguish abstention from measured safety.",
        "",
        "## Feasibility before fitting",
        "",
        "A 1% budget gives ten distinct labels across 100 segments. Even granting an opening on "
        "the first local label, at most ten segments can open. Starvation is at least 90% in "
        "every seed. With 5% verification the bound is 50%. With the hosted floor of 20 local "
        "finals, the 1% baseline cannot open even one segment. Strictly below 20% starvation "
        "requires opening at least 81 segments. Even a one-label rule needs at least 81 labels "
        "on different segments; that is a necessary condition, not a safety certificate.",
        "",
        f"Traffic imposes a second bound even if every decision is verified. For rank "
        f"probabilities p_s, the expected fraction of segments receiving no decisions is "
        f"mean((1 − p_s)^1000) = {np.mean((1 - zipf_probabilities()) ** HORIZON):.2%}. "
        "Any rule that requires a local decision inherits at least this much starvation "
        "in expectation at the requested horizon.",
        "",
        "The research brief does not give a numerical safety cutoff. For this sweep a correct "
        "decision earns one unit and an error loses R, so break-even accuracy is R/(R+1). "
        "The gate screens observed accuracy against that cutoff. Offline evaluation uses true "
        "accuracy. At 20:1 the cutoff is 20/21 (95.24%), above the simulator’s maximum of 95%. "
        "Every opening at this ratio is therefore false. Even under a fixed 60% cutoff, "
        "the ten-label bound at 1% is unchanged. Zero observed errors in a finite trial "
        "cannot establish a guarantee that no unsafe segment will ever open.",
        "",
        "## Reconciliation with GATE-2",
        "",
        "Architecture v19 finding 7 and its section 18 cross-reference, and RL second-order "
        "v13’s GATE-2 results, report 95.0% flat starvation, 92.3% hierarchical starvation "
        "and 0.4% false unlocks. V13 describes a support scale of roughly 30 times the penalty. "
        "The hosted category gate instead uses the latest 100 issuances, requires 20 finals, "
        "sets α = verified/issued, q = confirmed/verified and tests αqV ≥ 23.53/(αV), "
        "where V is verified count. Hosted code has no penalty-ratio input. The common "
        "break-even screen above is an experimental assumption. At 1% and 20:1 the measured "
        "flat starvation is 100%, including without that screen. The 95% historical value "
        "is not reproducible under this budget and support floor. We did not tune the "
        "constant, use extra decisions per segment or count an abstention as an unlock.",
        "",
        "## Protocol",
        "",
        "- Each seed (0–29, NumPy PCG64) draws 1,000 independent category arrivals with rank "
        "probability proportional to rank⁻¹·⁵. Each of the 100 categories is a segment. "
        "Truth is uniform on [0.30, 0.95], independent across categories and independent "
        "of rank. Outcome draws, traffic and random verification priorities are paired across "
        "methods and ratios. The latent accuracy stays fixed; this measures gate behavior, "
        "not a trained model’s accuracy lift.",
        "- For flat and A–D/F, each receipt has the same probability of audit. Larger segments "
        "naturally produce more audits. E deliberately favors lower-volume segments. Its "
        "sampling plan uses the batch’s unlabeled stratum sizes, normalizes capped rates, "
        "randomly rounds expected stratum quotas, then samples uniformly within strata. "
        "Every method spends exactly 10, 50 or 100 labels. Live E would need volume forecasts. "
        "No candidate can see the future schedule, any unaudited outcome or latent accuracy.",
        "- Flat and E use native verified V in θ. For the volume proposals A/B/C, V_s denotes "
        "issued traffic in the current category window; the numerator of the gate signal "
        "still uses verified support. A floors V_s at the sum of current traffic windows "
        "divided by 1,000. B uses ln(1+V_s). C applies linear-interpolated p10 across all "
        "100 category windows, including empty ones. All three retain the native 20-final floor.",
        "- D uses ten fixed parents (rank index modulo ten). If the pooled parent passes, "
        "the child borrows 30% of sibling exposures, finals and confirmations, excluding its "
        "own data from the borrowed part. It needs a local final plus 20 effective finals. "
        "Otherwise it uses the flat rule. F allows a cold opening on local support at θ/3 "
        "with weight 0.1, then permanently switches to the native gate and weight 1 after "
        "20 lifetime local finals. Native gate support is still checked in the current window. "
        "A cold opening counts fully as an opening and, when unsafe, as a false unlock.",
        "- Gate checks occur after each arrival for its category. Learning credit can only be "
        "spent once, on that decision’s independently verified label, at weight ≤1. Parent "
        "labels never pay for a child update. Rolling counts and parent sums update incrementally. "
        "C reads a fixed 101-bin histogram. All gate checks cost O(1) per arrival; E’s "
        "allocation and reporting are outside the decision path.",
        "",
        "## Results",
        "",
        "Starvation counts all 100 categories, including those with no arrivals or labels. "
        "Δ is the paired difference in starvation from flat, in percentage points. False "
        "unlock rate counts unsafe closed-to-open transitions among all such transitions, "
        "including reopenings. Time is the global decision index at first opening. "
        "Accuracy is latent accuracy at first opening. Time and accuracy weight first-opened "
        "segments equally. A dash denotes an undefined denominator.",
        "",
        "Brackets are 95% intervals across independent seeds: Student t (29 df) for mean "
        "starvation (intersected with [0, 1]) and paired Δ; a cluster bootstrap (5,000 seeded resamples of the 30 "
        "runs) for pooled event ratios and conditional means. Undefined bootstrap samples "
        "are omitted. A zero-width interval with sparse events is descriptive only.",
        "",
        "| Audit | Penalty | Gate | Starved % [CI] | Δ pp [CI] | Unlocks | False % [CI] | First step [CI] | Accuracy % [CI] |",
        "|---:|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in summary:
        lines.append(f"| {r['verification_rate']:.0%} | {r['penalty_ratio']}:1 | {NAMES[r['method']]} | "
                     f"{interval(r['starvation_rate'], True)} | {interval(r['starvation_delta'], True)} | "
                     f"{r['unlocks']} | {interval(r['false_unlock_rate'], True)} | "
                     f"{interval(r['mean_time_to_open'])} | {interval(r['accuracy_at_unlock'], True)} |")
    lines += ["", "## Candidate ranking", "",
              "Configurations meeting both point-estimate thresholds, out of 12 per candidate:", ""]
    for method in sorted(CANDIDATES, key=lambda m: -scored[m]):
        lines.append(f"- {method} ({NAMES[method]}): {scored[method]}/12.")
    lines += ["", "An undefined false-unlock rate does not qualify. There is no simplicity "
              "tie-break between qualifying formulas because none qualifies across the grid. "
              "For a follow-up experiment, measure eligible-but-unopened segments separately "
              "from unsafe segments, and specify the economic loss, safety cutoff, evidence "
              "budget and time horizon independently. Report both conditional and all-segment "
              "starvation to preserve the original denominator.", "",
              "Reproduce with `python experiments/gate_redesign/gate_sim.py --verify`. "
              "The JSON contains 2,160 candidate runs, 360 paired flat controls, raw numerators "
              "and denominators, and all 84 configuration summaries."]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="rerun and compare both checked-in artifacts")
    args = parser.parse_args()
    result = sweep()
    artifacts = {"results.json": json.dumps(result, allow_nan=False, indent=1) + "\n",
                 "analysis.md": report(result)}
    for name, data in artifacts.items():
        path = HERE / name
        if args.verify:
            if not path.exists() or path.read_text(encoding="utf8") != data:
                raise SystemExit(f"Reproduction mismatch: {name}")
        else:
            path.write_text(data, encoding="utf8", newline="\n")
    print(f"{len(result['runs'])} seed runs, {len(result['summary'])} summaries; "
          + ("artifacts reproduced" if args.verify else "artifacts written"))


if __name__ == "__main__":
    main()
