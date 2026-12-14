"""Matched offline RGI experiments. Run audit_v4.py before invoking this module."""

from __future__ import annotations

from collections.abc import Iterable
from copy import deepcopy
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path

from typing import Any
import numpy as np
from sklearn.linear_model import LogisticRegression  # type: ignore[import]
from sklearn.preprocessing import StandardScaler  # type: ignore[import]
from threadpoolctl import threadpool_limits  # type: ignore[import]

import audit_v4 as audit

ROOT = Path(__file__).resolve().parent
Row = dict[str, Any]
HISTORY = (0, 50, 100, 250, 500, 1000)
COSTLY = audit.actions.index("escalate")
GRID = (0.1, 1.0, 10.0)
PRIMARY = "replay/explicit"
ARMS = (
    "replay/frozen",
    "replay/binary",
    PRIMARY,
    "empirical/frozen",
    "empirical/binary",
    "empirical/explicit",
    "empirical/running",
    "empirical/pull",
    "empirical/half_push",
)
PLAN = dict(
    history_sizes=HISTORY,
    train_end=5000,
    stream=[5000, 5100],
    development_validation=[5100, 5300],
    evaluation=[5500, 5900],
    batch=20,
    rule=17013,
    development=[80000, 80049],
    confirmation=[80050, 80099],
    independent=[100000, 100099],
    independent_history=100,
    half_push="Halve eta_neg. Installed GAE also uses that rate as the fallback override rate when eta_override is unset.",
    sensitivity="Audit pairs the same sensors with seeds 90000–90099 for decision-rule weights.",
    c_grid=GRID,
    tune="Select C once using mean dev-stream validation macro at history 100. Ties favor the smaller C.",
    costs="Ordinary error 1, missed escalation 5, correct 0.",
    costly_index=COSTLY,
    bootstrap="Paired percentile bootstrap of 2,000 whole streams (seed 7401); mean of per-stream metrics. Same weights across all paired arms.",
    macro_margin_pp=-2,
    action_margin_pp=-5,
    absolute_recall_floor_pct=50,
    primary="Verified alternatives vs verdict-only and frozen replay at history 100. Compare onboarding mistakes and later weighted loss for empirical vs replay given identical verified labels.",
    release="Positive lower 95% bound on weighted benefit per 1,000 versus replay/explicit, macro/action margins and absolute floors met, plus independent replication.",
    isolation="Development tunes logistic only. Both designated partitions were inspected in the earlier stress audit; fresh replication has separate sample seeds under the same synthetic law. No actual application predictions or operational costs.",
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def scores(y: np.ndarray, p: np.ndarray) -> Row:
    if len(y) != len(p) or y.ndim != 1 or p.ndim != 1 or not len(y):
        raise ValueError("Unequal or empty prediction panel")
    cm = np.bincount(y * 4 + p, minlength=16).reshape(4, 4)
    recalls = [
        float(100 * cm[i, i] / n) if n else None for i, n in enumerate(cm.sum(1))
    ]
    misses = int(np.sum((p != y) & (y == COSTLY)))
    errors = int(np.sum(p != y))
    return dict(
        n=len(y),
        confusion=cm.tolist(),
        recall_pct=recalls,
        accuracy_pct=100 * (1 - errors / len(y)),
        macro_pct=float(np.mean([r for r in recalls if r is not None])),
        correct=len(y) - errors,
        errors=errors,
        costly_misses=misses,
        weighted_loss=errors + 4 * misses,
    )


@dataclass(frozen=True)
class Receipt:
    id: int
    category: int
    factors: tuple[float, ...]
    prediction: int
    confidence: float
    version: int


class Arm:
    """One offline scoring trajectory. A feedback transaction commits only after every receipt validates."""

    def __init__(self, model: Any, mode: str, support: np.ndarray):
        self.model = model
        self.mode = mode
        self.support = support.copy()
        self.pending: dict[int, Receipt] = {}
        self.final: set[int] = set()
        self.version = 0

    def issue(self, ids: Iterable[int], x: np.ndarray, c: np.ndarray) -> list[Receipt]:
        keys = list(ids)
        if len(keys) != len(set(keys)) or any(
            i in self.pending or i in self.final for i in keys
        ):
            raise ValueError("Receipt already issued")
        rows = []
        for i in keys:
            out = self.model.score(x[i], category_index=int(c[i]))
            rows.append(
                Receipt(
                    i,
                    int(c[i]),
                    tuple(x[i]),
                    int(out.action_index),
                    float(out.confidence),
                    self.version,
                )
            )
        self.pending.update({r.id: r for r in rows})
        return rows

    def resolve(
        self, feedback: list[tuple[int, bool, int | None]], *, commit: bool = True
    ) -> list[list]:
        """Match delayed verdicts to original predictions. Replayed finals are idempotent."""
        tx = deepcopy(self.model)
        counts = self.support.copy()
        accepted: set[int] = set()
        log = []
        for i, correct, truth in feedback:
            if i in self.final or i in accepted:
                continue
            if i not in self.pending:
                raise ValueError("Unknown receipt")
            rec = self.pending[i]
            c, p = rec.category, rec.prediction
            if self.mode == "binary" and truth is not None:
                raise ValueError("Binary arm received an action label")
            if truth is not None and (truth not in range(4) or (p == truth) != correct):
                raise ValueError("Inconsistent verified action")
            if not correct and truth is None and self.mode != "binary":
                raise ValueError("Explicit correction needs an action")
            y = p if correct else truth
            x = np.asarray(rec.factors)
            if (
                tx._paused_by_conservation
                or rec.confidence < tx.min_confidence
                or tx._frozen
            ):
                raise ValueError("Learning guard rejected transaction")
            before = tx.mu[c].copy()
            if self.mode in ("running", "pull"):
                assert y is not None
                step = 1 / (counts[c, y] + 1) if self.mode == "running" else tx.eta
                tx.mu[c, y] += step * (x - tx.mu[c, y])
                counts[c, y] += 1
                tx.counts[c, y] += 1
                tx.decision_count += 1
                tx._applied_count += 1
                tx._record_verification(
                    c, correct, float(np.linalg.norm(tx.mu[c, y] - before[y]))
                )
            elif self.mode != "frozen":
                result = tx.update(
                    x,
                    c,
                    p,
                    correct,
                    gt_action_index=None if correct else truth,
                    confidence=rec.confidence,
                )
                if result.outcome != "applied":
                    raise ValueError(f"Rejected update: {result.outcome}")
                if y is not None:
                    counts[c, y] += 1
            affected = np.linalg.norm(tx.mu[c] - before, axis=1)
            log.append(
                [
                    i,
                    rec.version,
                    p,
                    correct,
                    truth,
                    [
                        [int(k), round(float(affected[k]), 8)]
                        for k in np.flatnonzero(affected)
                    ],
                ]
            )
            accepted.add(i)
        if commit and accepted:
            self.model, self.support = tx, counts
            self.final.update(accepted)
            for i in accepted:
                del self.pending[i]
            self.version += int(self.mode != "frozen")
        return log

    def state(self) -> Row:
        """JSON snapshot for this experiment's default L2 model. Grants no permissions."""
        m = self.model
        return dict(
            schema=1,
            mode=self.mode,
            mu=m.mu.tolist(),
            counts=m.counts.tolist(),
            support=self.support.tolist(),
            rates=[m.eta, m.eta_neg, m.decay, m.min_confidence],
            paused=m._paused_by_conservation,
            frozen=m._frozen,
            progress=[m.decision_count, m._applied_count, m._gated_count],
            observed=[m._verified_count, m._correct_count, m._centroid_drift],
            version=self.version,
            pending=[asdict(r) for r in self.pending.values()],
            final=sorted(self.final),
        )

    @classmethod
    def restore(cls, data: Row) -> Arm:
        if data["schema"] != 1:
            raise ValueError("Unknown experiment snapshot")
        m = audit.start([], [], [], [])
        m.mu[:] = data["mu"]
        m.counts[:] = data["counts"]
        m.eta, m.eta_neg, m.decay, m.min_confidence = data["rates"]
        m._paused_by_conservation, m._frozen = data["paused"], data["frozen"]
        m.decision_count, m._applied_count, m._gated_count = data["progress"]
        m._verified_count, m._correct_count, m._centroid_drift = (
            {int(i): v for i, v in d.items()} for d in data["observed"]
        )
        arm = cls(m, data["mode"], np.array(data["support"], int))
        arm.version = data["version"]
        arm.final = set(data["final"])
        arm.pending = {
            r["id"]: Receipt(**{**r, "factors": tuple(r["factors"])})
            for r in data["pending"]
        }
        return arm


def journey(
    arm: Arm, x: np.ndarray, c: np.ndarray, y: np.ndarray, ids: range, test: range
) -> Row:
    stream_pred = []
    batches = []
    events = []
    test_ix = list(test)

    def panel() -> np.ndarray:
        return audit.predict(arm.model.mu, x[test_ix], c[test_ix])

    checkpoints = [scores(y[test_ix], panel())]
    for lo in range(0, len(ids), 20):
        block = ids[lo : lo + 20]
        issued = arm.issue(block, x, c)
        pred = np.array([r.prediction for r in issued], int)
        # First label read for the issued block is below. Panel labels are evaluation-only.
        labels = y[list(block)]
        batches.append(scores(labels, pred))
        stream_pred.extend(pred.tolist())
        feedback = [
            (r.id, bool(p == v), None if arm.mode == "binary" or p == v else int(v))
            for r, p, v in zip(issued, pred, labels)
        ]
        events.extend(arm.resolve(feedback))
        checkpoints.append(scores(y[test_ix], panel()))
    p = panel()
    return dict(
        predictions=p.tolist(),
        stream_predictions=stream_pred,
        panel=scores(y[test_ix], p),
        stream=scores(y[list(ids)], np.array(stream_pred)),
        batches=batches,
        checkpoints=checkpoints,
        events=events,
    )


def design(x: np.ndarray, c: np.ndarray) -> np.ndarray:
    # Each action can have a separate intercept and six feature coefficients per category.
    return (
        np.eye(4)[c, :, None] * np.column_stack([np.ones(len(c)), x])[:, None, :]
    ).reshape(len(c), -1)


def batch_logistic(
    x: np.ndarray, y: np.ndarray, idx: np.ndarray, query: np.ndarray, C: float
) -> np.ndarray:
    classes = np.unique(y[idx])
    if not len(idx):
        return np.zeros(len(query), int)
    if len(classes) == 1:
        return np.full(len(query), classes[0], int)
    scaler = StandardScaler().fit(x[idx])
    model = LogisticRegression(C=C, max_iter=500).fit(scaler.transform(x[idx]), y[idx])
    return model.predict(scaler.transform(x[query]))


def tune() -> tuple[float, Row]:
    perf: dict[str, list[float]] = {str(v): [] for v in GRID}
    for seed in range(80000, 80050):
        x, c, y = audit.cases(seed)
        D = design(x, c)
        validation = np.arange(5100, 5300)
        for C in GRID:
            p = batch_logistic(D, y, np.arange(4900, 5100), validation, C)
            perf[str(C)].append(scores(y[validation], p)["macro_pct"])
    return max(GRID, key=lambda v: np.mean(perf[str(v)])), perf


def run_stream(seed: int, size: int, C: float) -> Row:
    x, c, y = audit.cases(seed)
    hist = range(5000 - size, 5000)
    stream = range(5000, 5100)
    panel = range(5500, 5900)
    replay = audit.start(x, c, y, [])
    for lo in range(hist.start, hist.stop, 20):
        history_block = range(lo, min(lo + 20, hist.stop))
        audit.learn(replay, x, c, y, audit.issue(replay, x, c, history_block))
    empirical = audit.start(x, c, y, hist)
    support = np.bincount(c[list(hist)] * 4 + y[list(hist)], minlength=16).reshape(4, 4)
    arms = {}
    for name in ARMS:
        init, mode = name.split("/")
        model = deepcopy(replay if init == "replay" else empirical)
        if mode == "half_push":
            model.eta_neg *= 0.5
        arms[name] = journey(Arm(model, mode, support), x, c, y, stream, panel)
    D = design(x, c)
    stream_predictions = []
    batch_metrics = []
    checkpoints = []
    for lo in range(5000, 5101, 20):
        block = np.arange(lo, lo + 20) if lo < 5100 else np.array([], int)
        p = batch_logistic(
            D, y, np.arange(hist.start, lo), np.r_[list(panel), block], C
        )
        checkpoints.append(scores(y[list(panel)], p[: len(panel)]))
        if len(block):
            stream_predictions.extend(p[len(panel) :].tolist())
            batch_metrics.append(scores(y[block], p[len(panel) :]))
    arms["batch_logistic"] = dict(
        predictions=p[: len(panel)].tolist(),
        stream_predictions=stream_predictions,
        stream=scores(y[list(stream)], np.array(stream_predictions)),
        panel=checkpoints[-1],
        checkpoints=checkpoints,
        batches=batch_metrics,
    )
    return dict(
        seed=seed,
        history=[hist.start, hist.stop],
        stream=[stream.start, stream.stop],
        panel=[panel.start, panel.stop],
        panel_labels=y[list(panel)].tolist(),
        stream_labels=y[list(stream)].tolist(),
        arms=arms,
    )


def interval(v: np.ndarray, w: np.ndarray) -> list[float]:
    means = w @ v / len(v)
    return [float(v.mean()), *np.percentile(means, [2.5, 97.5]).tolist()]


def summarize(runs: list[Row]) -> Row:
    n = len(runs)
    w = np.random.default_rng(7401).multinomial(n, np.full(n, 1 / n), size=2000)
    contrasts = {}
    pairs = [
        (PRIMARY, "replay/frozen"),
        (PRIMARY, "replay/binary"),
        ("empirical/frozen", "replay/frozen"),
        ("empirical/explicit", "empirical/frozen"),
        ("empirical/explicit", "empirical/binary"),
        ("empirical/running", "empirical/frozen"),
        ("empirical/running", "batch_logistic"),
    ]
    pairs.extend(
        (a, PRIMARY)
        for a in (
            "empirical/explicit",
            "empirical/running",
            "empirical/pull",
            "empirical/half_push",
            "batch_logistic",
        )
    )
    for a, b in pairs:
        stats: Row = {}
        for window, denom in (("panel", 400), ("stream", 100)):
            # IDs and labels are shared at run level, never joined by method-specific order.
            A = [r["arms"][a][window] for r in runs]
            B = [r["arms"][b][window] for r in runs]
            if any(u["n"] != denom or v["n"] != denom for u, v in zip(A, B)):
                raise ValueError("Panel mismatch")

            def delta(metric: str) -> np.ndarray:
                return np.array([u[metric] - v[metric] for u, v in zip(A, B)])

            rec = np.array([u["recall_pct"] for u in A], float)
            diff = rec - np.array([v["recall_pct"] for v in B], float)
            stats[window] = dict(
                macro_pp=interval(delta("macro_pct"), w),
                extra_correct=interval(delta("correct"), w),
                weighted_benefit_per_1000=interval(
                    -1000 * delta("weighted_loss") / denom, w
                ),
                costly_misses_delta=interval(delta("costly_misses"), w),
                macro_wins=int(sum(delta("macro_pct") > 0)),
                absolute_recalls=[
                    interval(v, w) if np.isfinite(v).all() else None for v in rec.T
                ],
                recall_delta_pp=[
                    interval(v, w) if np.isfinite(v).all() else None for v in diff.T
                ],
            )
        stat = stats["panel"]
        stats["passes_replacement"] = bool(
            stat["weighted_benefit_per_1000"][1] > 0
            and stat["macro_pp"][1] >= -2
            and all(v is not None and v[1] >= -5 for v in stat["recall_delta_pp"])
            and all(v is not None and v[1] >= 50 for v in stat["absolute_recalls"])
        )
        contrasts[a + " vs " + b] = stats
    return dict(
        n_streams=n,
        summary={
            a: {
                k: float(np.mean([r["arms"][a]["panel"][k] for r in runs]))
                for k in ("correct", "macro_pct", "weighted_loss", "costly_misses")
            }
            for a in runs[0]["arms"]
        },
        comparisons=contrasts,
    )


def phase_contrasts() -> Row:
    """Cluster the diagnostic comparisons by whole stream, including the shared change/return trajectory."""
    output: Row = {}
    for kind in ("feature", "rule"):
        for first, n in ((63200, 5), (94000, 30)):
            streams = np.array(
                [
                    audit.delayed(kind, seed, first == 63200)
                    for seed in range(first, first + n)
                ]
            )
            weights = np.random.default_rng(7401).multinomial(
                n, np.full(n, 1 / n), size=2000
            )
            for phase, lo, hi in (("changed", 400, 1000), ("return", 1000, 1400)):
                correct = (streams[:, 1:, lo:hi] == streams[:, :1, lo:hi]).mean(axis=2)
                output[f"{kind}/{first}/{phase}"] = {
                    "n": n * (hi - lo),
                    "streams": n,
                    "correct_counts": np.rint(correct.sum(0) * (hi - lo))
                    .astype(int)
                    .tolist(),
                    "active_minus_paused_pp": interval(
                        100 * (correct[:, 0] - correct[:, 1]), weights
                    ),
                    "selector_minus_active_pp": interval(
                        100 * (correct[:, 2] - correct[:, 0]), weights
                    ),
                }
    return output


def fmt(ci: list[float]) -> str:
    return f"{ci[0]:+.2f} [{ci[1]:+.2f}, {ci[2]:+.2f}]"


def write_claims(result: Row) -> None:
    """Render paired comparisons from saved estimates, retaining historical denominators."""
    archive = audit.report
    r3 = "[Round 3](exp_rgi_round3_results.json)"
    r4 = "[Round 4](exp_rgi_round4_results.json)"
    old = json.loads((ROOT / "exp_frozen_vs_learning_results.json").read_bytes())
    rows = old["synthetic"]["results"]
    gains = [
        100 * (v["learning_correct"] - v["frozen_correct"]) / v["total"] for v in rows
    ]
    n_old = sum(v["total"] for v in rows)
    pairs = archive["exp1"]["fresh/native"]["100"]["comparisons"]
    c = result["history"]["100"]["all_streams"]
    held = result["independent"]["analysis"]
    text = [
        "# Round 4 evidence and publication decisions",
        "",
        "A percentage-point change in macro recall weights the four actions equally. Correct counts weight each case equally. Intervals for the matched experiments resample paired streams 2,000 times. Archived single-panel intervals condition on the fitted models. A publish decision applies only to the population in its row.",
        "",
        "| Claim and metric | Population, comparator and sample size | Estimate and uncertainty | Source | Decision |",
        "|---|---|---|---|---|",
    ]

    def add(
        claim: str, population: str, estimate: str, source: str, decision: str
    ) -> None:
        text.append(f"| {claim} | {population} | {estimate} | {source} | {decision} |")

    old_compare = f'{sum(v["learning_correct"] for v in rows)} vs {sum(v["frozen_correct"] for v in rows)} correct'
    add(
        "Historical gain in sequential accuracy",
        f'{old["synthetic"]["cases"]} synthetic clinical cases, {len(rows)} overlapping splits, {n_old} stream appearances. Learning vs frozen ProfileScorer.',
        f"{np.mean(gains):+.2f} pp; {old_compare}. Split range {min(gains):.2f}–{max(gains):.2f} pp. Independent-case CI unavailable from counts.",
        "[Earlier run](exp_frozen_vs_learning_results.json)",
        "Publish as historical simulation.",
    )
    add(
        "Original primary learner, macro recall",
        "One fresh synthetic stream, 100 history + 100 verified, 400 future cases. Running means vs own empirical frozen start.",
        fmt(pairs["means/stream_mean vs means/frozen"]["macro_pp"]) + " pp",
        r3 + " · exp1/fresh/native/100",
        "Publish inconclusive primary result.",
    )
    for split, summary, count in [
        ("Audited cohorts", c, 100),
        ("Independent same-law replication", held, 100),
    ]:
        for method in ("frozen", "binary"):
            s = summary["comparisons"][PRIMARY + " vs replay/" + method]["panel"]
            totals = summary["summary"]
            add(
                split + ", correct decisions",
                f"{count} synthetic streams × 400 future cases. Same replay start, verified alternatives vs {method}.",
                f'{totals[PRIMARY]["correct"]:.2f} vs {totals["replay/"+method]["correct"]:.2f} per 400; paired extra correct {fmt(s["extra_correct"])}. Macro {fmt(s["macro_pp"])} pp; {s["macro_wins"]}/100 wins.',
                r4
                + (
                    " · independent"
                    if summary is held
                    else " · history/100/all_streams"
                ),
                "Publish scoped simulation.",
            )
    nh = archive["review"]["nhamcs"]["runs"]
    reviews = next(
        v
        for v in archive["claims"]
        if v["scope"] == "NHAMCS; pp" and "5%" in v["claim"]
    )
    add(
        "Review savings on NHAMCS",
        f'Observational ED records, 5% uncertainty vs equal-budget random. {len(nh)} splits, {sum(len(v["panel"]) for v in nh)} appearances, {len(set.union(*(set(v["clusters"]) for v in nh)))} distinct clusters.',
        fmt(reviews["interval"]) + " pp macro. No labor measure.",
        r3 + " · review/nhamcs",
        "Retire savings claim; publish regression.",
    )
    membership = archive["automation"]["membership"]
    for phase in ("before", "after"):
        panel = membership[phase]
        a, b = panel["explicit"], panel["frozen"]
        diff = 100 * (a["correct"][1] / a["count"] - b["correct"][0] / b["count"])
        common = panel["common"]
        add(
            "Top-30% selection, " + phase + " perturbation",
            f'Fresh synthetic ranking, {a["count"]} selected per arm from 800. Explicit vs frozen; {common["count"]} shared.',
            f'{diff:+.2f} pp selected accuracy. Shared correct {common["correct"][1]} vs {common["correct"][0]}. Descriptive single panel.',
            r3 + " · automation/membership",
            "Retire +17–26 pp generalization.",
        )
    policy = archive["automation"]["policy_trial"]["rows"]
    acts = [v for v in policy if v["permission"] == "ACT"]
    add(
        "Zero ACT proves safety",
        f"Offline shadow panels, zero authorized completions. Separate scripted trial had {len(acts)} ACT decisions.",
        f'Authorized risk undefined on shadow panels; {sum(not v["correct"] for v in acts)} errors in scripted ACT decisions. No operational risk interval.',
        r3 + " · automation/policy_trial",
        "Retire safety inference.",
    )
    add(
        "Ship an empirical start",
        "Original single 400-case panel. Empirical+explicit vs replay+explicit; identical 100+100 labels.",
        "+0.11 [−4.37, +4.54] pp macro. 73 vs 80 correct out of 104 escalations. Replication and high-history contrasts below.",
        "[Direct paired audit](exp_rgi_round4_audit.json)",
        "Hold deployment; publish comparison.",
    )
    for name in ("native", "extracted", "noisy", "missing"):
        h = archive["corrected"]["history"][f"synthetic/{name}/100"]
        add(
            "Feature dependence, " + name,
            f'Historical synthetic cases, {h["distinct_clusters"]} distinct panel clusters. 100 history, explicit vs frozen.',
            fmt(h["comparisons"]["explicit-frozen"]["macro_pp"]) + " pp macro",
            r3 + " · corrected/history",
            "Publish per feature view.",
        )
    add(
        "Invoice transfer",
        "Synthetic held-out suppliers; category updates vs frozen, 770 invoices, 2,246 appearances, seven supplier clusters.",
        "87 fixes, 39 new errors. "
        + fmt(
            next(
                v["interval"]
                for v in archive["claims"]
                if v["claim"].startswith(
                    "category reduces errors vs frozen on held-out"
                )
            )
        )
        + " avoided/1,000; 36 of 48 net fixes came from one supplier.",
        r3 + " · recurrence",
        "Publish only with supplier concentration.",
    )
    add(
        "Adapt during input inversion",
        "Boundary-aware paused checkpoint vs continued delayed feedback, five paired streams × 600 changed cases.",
        "1,668 vs 1,367 correct (active vs paused); 62 fewer costly misses. On 400 return cases/stream: 1,248 vs 1,420. Phase counts descriptive; 30-stream repeat shown in proposal.",
        "[Delayed phase audit](exp_rgi_round4_audit.json)",
        "Publish both phases.",
    )
    add(
        "Version selection on return",
        "30 new streams per shift type, 400 return cases and 600 changed cases per stream. Selector vs always adapting.",
        "The selector gained 3.90 and 14.69 pp on return from feature and rule change. During change it lost 0.74 and 0.62 pp. Paired intervals appear below. Both conditions share seeds.",
        "[Delayed phase audit](exp_rgi_round4_audit.json)",
        "Research only; hold rollout.",
    )
    text += [
        "",
        "## Matched history sweep",
        "",
        "Designated confirmation seeds 80050–80099, 50 streams per row. For every history the same 100 incoming and 400 future cases are scored in each stream. Positive extra correct means fewer onboarding mistakes. Positive weighted benefit means fewer loss units per 1,000 future cases. An ordinary error costs one unit and a missed escalation costs five.",
        "",
        "| Historical labels | Empirical+explicit minus replay+explicit, extra correct on first 100 | Same contrast, future macro pp | Same contrast, weighted benefit/1,000 | Empirical+explicit minus empirical frozen, future macro pp | Batch logistic minus replay+explicit, future macro pp |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for h in HISTORY:
        cc = result["history"][str(h)]["confirmation"]["comparisons"]
        emp = cc["empirical/explicit vs " + PRIMARY]
        vals = [
            emp["stream"]["extra_correct"],
            emp["panel"]["macro_pp"],
            emp["panel"]["weighted_benefit_per_1000"],
            cc["empirical/explicit vs empirical/frozen"]["panel"]["macro_pp"],
            cc["batch_logistic vs " + PRIMARY]["panel"]["macro_pp"],
        ]
        text.append("| " + str(h) + " | " + " | ".join(fmt(v) for v in vals) + " |")
    text += [
        "",
        f'Standardized batch logistic used the same category interactions and label schedule. Development seeds 80000–80049 selected C={result["regularization"]:g} before the designated confirmation comparison. Those two seed ranges also appear in the earlier stress audit. Seeds 100000–100099 provide an additional fresh-sample check at history 100 under the same decision rule. No clinical or customer application was tested.',
        "",
        "The prior −0.86, −1.37 and −1.84 pp were within the empirical start at 500, 1,000 and 5,000 history on one original panel. All three intervals crossed zero. The new sweep covers 500 and 1,000. The earlier losses did not reproduce: continued updates from the empirical start helped at 500 and were inconclusive at 1,000. The comparison with replay+explicit was inconclusive at both sizes.",
        "",
        "## Independent candidate checks",
        "",
        "100 additional streams, history 100. Comparator is replay+explicit. Intervals are paired by stream. The offline screen requires a positive lower weighted-benefit bound, a macro decline no greater than two pp, a per-action decline no greater than five pp, and every action recall lower bound at least 50%.",
        "",
        "| Candidate | Future macro pp | Extra correct / 400 | Weighted benefit / 1,000 | Offline screen |",
        "|---|---:|---:|---:|---|",
    ]
    for a in (
        "empirical/explicit",
        "empirical/running",
        "empirical/pull",
        "empirical/half_push",
        "batch_logistic",
    ):
        s = held["comparisons"][a + " vs " + PRIMARY]
        text.append(
            "| "
            + a
            + " | "
            + " | ".join(
                fmt(s["panel"][k])
                for k in ("macro_pp", "extra_correct", "weighted_benefit_per_1000")
            )
            + " | "
            + ("Pass" if s["passes_replacement"] else "Fail")
            + " |"
        )
    text += [
        "",
        "Historical controls also matter. NHAMCS verdict-only GLVQ averaged 74.0% accuracy versus 75.2% for the same-panel majority comparator; monitoring recall reached zero. In the earlier invoice sweep at 1,000 history cases, explicit, incremental logistic and frozen scored 75.40%, 56.28% and 76.68% macro recall respectively. Wine met the specified limits with 60 versus 118 labels including setup; superiority over equal-cost random review remains inconclusive. [Round 3 corrections](exp_rgi_round3_results.json)",
        "",
        "Batch logistic passed the offline criteria in both the designated confirmation and additional replication at history 100. Running means passed only in the additional replication. Both merit comparison on a dated operational replay before considering a change to the deployed scorer.",
        "",
    ]

    text += [
        "",
        "## Delayed feedback by phase",
        "",
        "Paired stream bootstrap, 2,000 draws. The original result has only five independent streams. The two shift types share seeds. The paused comparator knows the change boundary.",
        "",
        "| Shift / first seed / phase | Streams × cases per stream | Adapting minus paused accuracy pp [95% CI] | Selector minus adapting accuracy pp [95% CI] |",
        "|---|---:|---:|---:|",
    ]
    for label, phase_stats in result["phase_contrasts"].items():
        text.append(
            f"| {label} | {phase_stats['streams']} × {phase_stats['n']//phase_stats['streams']} | {fmt(phase_stats['active_minus_paused_pp'])} | {fmt(phase_stats['selector_minus_active_pp'])} |"
        )

    (ROOT / "exp_rgi_round4_claims.md").write_text("\n".join(text), encoding="utf8")


def main() -> None:
    audit_record = json.loads((ROOT / "exp_rgi_round4_audit.json").read_bytes())
    if (
        audit_record["archive_sha256"] != sha(ROOT / "exp_rgi_round3_results.json")
        or audit_record["audit_sha256"] != sha(ROOT / "audit_v4.py")
        or audit_record["matched_fresh"] != 3200
        or audit_record["matched_delayed"] != 14000
        or audit_record["fixed_rule_wins"] != {"frozen": 98, "binary": 87}
        or audit_record["exit_code"]
    ):
        raise RuntimeError("Round 4 audit is absent or stale")
    C, validation = tune()
    result: Row = dict(
        protocol=PLAN,
        phase_contrasts=phase_contrasts(),
        regularization=C,
        dev_validation=validation,
        event_columns=[
            "id",
            "issue_version",
            "issued_action",
            "correct",
            "verified_alternative_if_supplied",
            "affected_action_displacements",
        ],
        provenance=dict(
            audit=sha(ROOT / "exp_rgi_round4_audit.json"),
            runner=sha(Path(__file__)),
            versions=audit_record["versions"],
            action_order=audit.actions,
            case_id="seed:index",
            maturity="All scores in block precede its outcomes. Maturity index is the exclusive end of that 20-case block.",
            authorization="offline only; zero permissions",
        ),
    )
    sizes: Row = {}
    for size in HISTORY:
        print("History", size, flush=True)
        runs = [run_stream(seed, size, C) for seed in range(80000, 80100)]
        sizes[str(size)] = dict(
            runs=runs,
            development=summarize(runs[:50]),
            confirmation=summarize(runs[50:]),
            all_streams=summarize(runs),
        )
    independent = [run_stream(seed, 100, C) for seed in range(100000, 100100)]
    result.update(
        history=sizes,
        independent=dict(runs=independent, analysis=summarize(independent)),
    )
    r = sizes["100"]["all_streams"]
    assert [
        r["comparisons"][PRIMARY + " vs replay/" + m]["panel"]["macro_wins"]
        for m in ("frozen", "binary")
    ] == [98, 87]
    with (ROOT / "exp_rgi_round4_results.json").open("w", encoding="utf8") as f:
        json.dump(result, f, allow_nan=False, separators=(",", ":"))
    write_claims(result)


if __name__ == "__main__":
    with threadpool_limits(limits=1):
        main()
