"""Offline, paired experiments. Run from jm-service with python exp_rgi_fixes_and_exps_v1.py."""

from __future__ import annotations

import csv
import hashlib
import inspect
import json
from collections import Counter, defaultdict
from copy import deepcopy
from importlib.metadata import version
from pathlib import Path
from typing import Any

import matplotlib
import numpy as np
from gae import GLVQScorer, ProfileScorer, build_glvq_scorer, build_profile_scorer
from sklearn.datasets import load_wine  # type: ignore[import]
from sklearn.linear_model import SGDClassifier  # type: ignore[import]

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent
ACTIONS = ["discharge", "monitor", "escalate", "refer_specialist"]
TRIAGE = ["vitals_stability", "prior_response", "time_since_onset", "escalation_signal"]
S2P = ROOT.parent / "s2p-copilot/data/synthetic_invoices_5k.csv"
Row = dict[str, Any]
# Fixed before panel access. Quality limits describe the simulated decision task.
MIN_GAP, MIN_QUALITY, MAX_COST_ERROR = 0.10, 0.80, 0.05


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def vector(raw: Any, names: list[str] | None = None) -> np.ndarray:
    if isinstance(raw, dict):
        raw = [raw[k] for k in (names or sorted(raw))]
    values = np.asarray(raw, dtype=float)
    if values.ndim != 1 or not np.isfinite(values).all():
        raise ValueError("Expected a finite factor vector")
    return values


def gap(probabilities: Any) -> float:
    sorted_probs = np.sort(vector(probabilities))
    return (
        float(sorted_probs[-1] - sorted_probs[-2])
        if len(sorted_probs) > 1
        else float(sorted_probs[0])
    )


def load_cases(name: str) -> tuple[list[Row], list[str]]:
    if name == "wine":
        wine = load_wine()
        # Fixed monotone transforms in physical units, independent of the panel.
        scales = np.array([10, 2, 2, 20, 100, 2, 2, 0.4, 2, 5, 1, 3, 800])
        return [
            dict(id=str(i), c=0, x=x / (x + scales), y=int(y))
            for i, (x, y) in enumerate(zip(wine.data, wine.target))
        ], list(wine.target_names)
    filename = (
        "synthetic_clinical_200.json"
        if name == "synthetic"
        else "nhamcs_clinical_1000.json"
    )
    rows = json.loads((ROOT / filename).read_text(encoding="utf8"))
    actions = (
        ACTIONS
        if name == "synthetic"
        else sorted({r["physician_action"] for r in rows})
    )
    cats = sorted({r["category"] for r in rows})
    cases = []
    for r in rows:
        if name == "synthetic":
            x, c = vector(r["gt_factors"]), cats.index(r["category"])
        else:
            raw = r["factors"]
            # Positional NHAMCS follows the parser's six-column return order.
            x = (
                vector(raw, TRIAGE)
                if isinstance(raw, dict)
                else vector(raw)[[0, 3, 4, 5]]
            )
            c = 0  # ICD-derived presentation category is unavailable at triage.
        cases.append(dict(id=r["id"], x=x, c=c, y=actions.index(r["physician_action"])))
    return cases, actions


def split(
    rows: list[Row], seed: int, warm: int, panel: int
) -> tuple[list[Row], list[Row], list[Row]]:
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Repeated entity identifier")
    rng = np.random.RandomState(seed)
    strata: dict[int, list[Row]] = defaultdict(list)
    for r in rows:
        strata[r["c"]].append(r)
    ids: set[str] = set()
    for items in strata.values():
        items = [items[i] for i in rng.permutation(len(items))]
        ids.update(r["id"] for r in items[: round(len(items) * panel / len(rows))])
    train = [r for r in rows if r["id"] not in ids]
    train = [train[i] for i in rng.permutation(len(train))]
    return train[:warm], train[warm:], [r for r in rows if r["id"] in ids]


def scorer(ncats: int, actions: list[str], nf: int, glvq: bool = False) -> Any:
    cats = [str(i) for i in range(ncats)]
    if glvq:
        rng = np.random.RandomState(42)
        centers = {
            c: {
                a: np.clip(0.5 + 0.1 * rng.randn(5, nf), 0, 1).tolist() for a in actions
            }
            for c in cats
        }
        return build_glvq_scorer(
            cats, actions, centers, n_factors=nf, penalty_ratio=3.5
        )
    return build_profile_scorer(
        cats, actions, {c: {a: [0.5] * nf for a in actions} for c in cats}, n_factors=nf
    )


def issue(model: Any, row: Row) -> tuple[int, float, float]:
    result = model.score(row["x"], category_index=row["c"])
    return result.action_index, gap(result.probabilities), float(result.confidence)


def feedback(
    model: Any,
    row: Row,
    issued: tuple[int, float, float],
    mode: str,
    counts: Counter,
    costly: int = -1,
) -> None:
    action, _, confidence = issued
    correct = action == row["y"]
    explicit = mode != "binary" and mode != "repel"
    truth = row["y"] if explicit and not correct else None
    counts["review_requests"] += 1
    counts["verified_verdicts"] += 1
    counts["verified_action_labels"] += int(correct or explicit)
    geometry = model.prototypes if isinstance(model, GLVQScorer) else model.mu
    before = geometry.copy()
    # Run the native guarded path. Repulsion ablation removes only the inferred pull.
    original_eta = model.eta
    if mode == "repel" and not correct:
        model.eta = 0.0  # Disable positive step before native drift accounting.
    old_penalty = getattr(model, "penalty_ratio", None)
    if mode == "class_cost" and row["y"] != costly:
        model.penalty_ratio = 1.0
    try:
        update = model.update(
            row["x"],
            row["c"],
            action,
            correct,
            gt_action_index=truth,
            confidence=confidence,
        )
    finally:
        model.eta = original_eta
        if old_penalty is not None:
            model.penalty_ratio = old_penalty
    # Native bookkeeping can report applied even when the tensor is unchanged.
    changed = not np.array_equal(geometry, before)
    counts["changed"] += int(changed)
    counts["skipped_or_unchanged"] += int(not changed)
    counts[str(update.outcome)] += 1


def warmup(model: Any, cases: list[Row], corrected: bool = False) -> Counter:
    counts: Counter = Counter()
    for row in cases:
        feedback(
            model, row, issue(model, row), "explicit" if corrected else "binary", counts
        )
    return counts


def metrics(y: Any, pred: Any, n: int) -> Row:
    cm = np.bincount(np.asarray(y) * n + np.asarray(pred), minlength=n * n).reshape(
        n, n
    )
    valid = cm.sum(1) > 0
    recalls = np.divide(cm.diagonal(), cm.sum(1), out=np.zeros(n), where=valid)
    return dict(
        confusion=cm.tolist(),
        macro=float(recalls[valid].mean()),
        per_action=[float(r) if v else None for r, v in zip(recalls, valid)],
        accuracy=float(cm.trace() / cm.sum()),
    )


def arm(
    model: Any,
    stream: list[Row],
    panel: list[Row],
    name: str,
    seed: int,
    n: int,
    costly: int,
    reference_only: bool = False,
) -> Row:
    rng = np.random.RandomState(seed + 1000)
    counts: Counter = Counter()
    checkpoints = []
    for start in range(0, len(stream), 20):
        block = stream[start : start + 20]
        scores = [issue(model, r) for r in block]
        selected: Any = range(len(block))
        if name == "frozen":
            selected = []
        elif name == "targeted":
            selected = sorted(range(len(block)), key=lambda i: scores[i][1])[:5]
        elif name == "random":
            selected = rng.choice(len(block), min(5, len(block)), replace=False)
        for i in sorted(selected):
            feedback(model, block[i], scores[i], name, counts, costly)
        pred = [issue(model, r)[0] for r in panel]
        checkpoints.append(metrics([r["y"] for r in panel], pred, n))
    result = dict(checkpoints=checkpoints, counts=dict(counts), predictions=pred)
    if not reference_only:
        result["coverage"] = coverage(model, panel, costly)
    return result


def coverage(model: Any, panel: list[Row], costly: int) -> Row:
    report = {}
    for domain in ("unseen", "drift"):
        auto = errors = high = 0
        decisions = []
        for row in panel:
            # Simulated measurement shift on a fixed sensor, outcomes held constant.
            x = row["x"].copy()
            if domain == "drift":
                x[0] = min(1.0, x[0] + 0.30)
            pred, margin, _ = issue(model, dict(row, x=x))
            accept = margin >= MIN_GAP
            error = accept and pred != row["y"]
            auto += int(accept)
            errors += int(error)
            high += int(error and row["y"] == costly)
            decisions.append(
                [int(accept), int(error), int(error and row["y"] == costly)]
            )
        qualifies = bool(
            auto and 1 - errors / auto >= MIN_QUALITY and high / auto <= MAX_COST_ERROR
        )
        report[domain] = dict(
            automated=auto,
            errors=errors,
            high_cost_errors=high,
            reviews=len(panel) - auto,
            qualifies=qualifies,
            reviews_at_qualified_coverage=len(panel) - (auto if qualifies else 0),
            qualifying_coverage=auto / len(panel) if qualifies else 0.0,
            per_case=decisions,
        )
    return report


def reference() -> Row:
    rows, actions = load_cases("synthetic")
    runs = []
    for seed in range(10):
        w, s, p = split(rows, seed, 40, 60)
        base = scorer(len({r["c"] for r in rows}), actions, 6)
        warmup(base, w)
        runs.append(
            [
                arm(deepcopy(base), s, p, a, seed, 4, 2, True)["checkpoints"][-1][
                    "macro"
                ]
                for a in ("frozen", "binary", "explicit")
            ]
        )
    values = np.asarray(runs) * 100
    means = values.mean(0)
    print("reference", means, flush=True)
    if not np.allclose(means, [46.04, 48.62, 51.85], atol=0.015, rtol=0):
        raise ValueError("Reference macro recalls diverged")
    positive = int(sum(values[:, 2] > values[:, 1]))
    if positive != 8:
        raise ValueError("Reference split-level signs diverged")
    return dict(seeds=runs, mean_percent=means.tolist(), positive=positive)


def comparisons(runs: list[Row], a: str, b: str, n: int) -> Row:
    """Cluster the same case across seed appearances, preserving its paired predictions."""
    ids = sorted({key for run in runs for key in run["panel"]})
    lookup = {key: i for i, key in enumerate(ids)}
    weights = np.random.default_rng(502).multinomial(
        len(ids), np.full(len(ids), 1 / len(ids)), size=2000
    )
    weights = np.vstack([np.ones(len(ids)), weights])
    all_macro, all_errors = [], []
    for run in runs:
        w = weights[:, [lookup[k] for k in run["panel"]]]
        y = np.asarray(run["labels"])
        delta = (np.asarray(run["arms"][a]["predictions"]) == y).astype(int) - (
            np.asarray(run["arms"][b]["predictions"]) == y
        )
        recalls = []
        for label in range(n):
            mask = y == label
            if mask.any():
                support = w[:, mask].sum(1)
                recalls.append(
                    np.divide(
                        (w[:, mask] * delta[mask]).sum(1),
                        support,
                        out=np.full(len(w), np.nan),
                        where=support > 0,
                    )
                )
        all_macro.append(np.nanmean(recalls, axis=0) * 100)
        all_errors.append((w * delta).sum(1) / w.sum(1) * 1000)

    def interval(xs: list) -> list[float]:
        v = np.mean(xs, axis=0)
        return [float(v[0]), *np.percentile(v[1:], [2.5, 97.5]).tolist()]

    return dict(
        macro_pp=interval(all_macro), errors_avoided_per_1000=interval(all_errors)
    )


def coverage_summary(runs: list[Row]) -> Row:
    """Reapply the fixed quality limits inside each paired case bootstrap."""
    ids = sorted({key for run in runs for key in run["panel"]})
    index = {key: i for i, key in enumerate(ids)}
    draws = np.random.default_rng(411).multinomial(
        len(ids), np.full(len(ids), 1 / len(ids)), size=2000
    )
    draws = np.vstack([np.ones(len(ids)), draws])
    summary: Row = {}
    for domain in ("unseen", "drift"):
        samples = {}
        totals = {}
        for mode in ("frozen", "explicit"):
            coverage_draws = []
            automated = errors = high_cost = reviews = 0
            for run in runs:
                w = draws[:, [index[k] for k in run["panel"]]]
                result = run["arms"][mode]["coverage"][domain]
                cases = np.array(result["per_case"])
                auto, wrong, high = (w @ cases).T
                qualified = (
                    (auto > 0)
                    & (wrong <= (1 - MIN_QUALITY + 1e-12) * auto)
                    & (high <= MAX_COST_ERROR * auto)
                )
                coverage_draws.append(np.where(qualified, auto / w.sum(1), 0.0))
                automated += result["automated"]
                errors += result["errors"]
                high_cost += result["high_cost_errors"]
                reviews += result["reviews"]
            samples[mode] = np.mean(coverage_draws, axis=0)
            totals[mode] = dict(
                qualifying_coverage=float(samples[mode][0]),
                candidate_automated=automated,
                candidate_errors=errors,
                high_cost_errors=high_cost,
                candidate_reviews=reviews,
            )
        diff = 100 * (samples["explicit"] - samples["frozen"])
        summary[domain] = dict(
            arms=totals,
            delta_pp=float(diff[0]),
            ci=np.percentile(diff[1:], [2.5, 97.5]).tolist(),
        )
    return summary


def classifier(
    w: list[Row], s: list[Row], p: list[Row], n: int, cats: int, seed: int
) -> Row:
    model = SGDClassifier(loss="log_loss", random_state=seed)

    def features(batch: list[Row]) -> np.ndarray:
        return np.stack([np.outer(np.eye(cats)[r["c"]], r["x"]).ravel() for r in batch])

    model.partial_fit(features(w), [r["y"] for r in w], classes=np.arange(n))
    checkpoints = []
    for i in range(0, len(s), 20):
        block = s[i : i + 20]
        model.predict(features(block))
        model.partial_fit(features(block), [r["y"] for r in block])
        preds = model.predict(features(p)).tolist()
        checkpoints.append(metrics([r["y"] for r in p], preds, n))
    return dict(checkpoints=checkpoints, predictions=preds)


def experiment(name: str) -> Row:
    rows, actions = load_cases(name)
    glvq = name == "nhamcs"
    cats = len({r["c"] for r in rows})
    n = len(actions)
    costly = actions.index("escalate") if "escalate" in actions else n - 1
    runs: list[Row] = []
    for seed in range(5 if glvq else 10):
        w, s, p = split(rows, seed, 100 if glvq else 40, 300 if glvq else 60)
        init = scorer(cats, actions, len(w[0]["x"]), glvq)
        base = deepcopy(init)
        warm_counts = warmup(base, w)
        arms = {}
        for mode in ("frozen", "binary", "explicit", "targeted", "random"):
            arms[mode] = arm(deepcopy(base), s, p, mode, seed, n, costly)
        if glvq:
            for mode in ("repel", "class_cost"):
                arms[mode] = arm(deepcopy(base), s, p, mode, seed, n, costly)
            # Equal exposure per represented class using calibration labels only.
            groups = [[r for r in w if r["y"] == i] for i in range(n)]
            groups = [g for g in groups if g]
            balanced = [
                groups[i % len(groups)][i // len(groups) % len(groups[i % len(groups)])]
                for i in range(len(w))
            ]
            balanced_base = deepcopy(init)
            warmup(balanced_base, balanced)
            arms["balanced"] = arm(balanced_base, s, p, "explicit", seed, n, costly)
        if name == "synthetic":
            corrected = deepcopy(init)
            warmup(corrected, w, True)
            for mode in ("explicit", "binary"):
                arms["corrected_warm_" + mode] = arm(
                    deepcopy(corrected), s, p, mode, seed, n, costly
                )
        arms["classifier"] = classifier(w, s, p, n, cats, seed)
        # No recorded application predictions in these files. Category-majority proxy.
        majority = {
            c: Counter(r["y"] for r in w if r["c"] == c).most_common(1)
            for c in range(cats)
        }
        pooled = Counter(r["y"] for r in w).most_common(1)
        preds = [(majority[r["c"]] or pooled)[0][0] for r in p]
        arms["application_proxy"] = dict(
            predictions=preds,
            checkpoints=[metrics([r["y"] for r in p], preds, n)]
            * len(arms["frozen"]["checkpoints"]),
        )
        runs.append(
            dict(
                seed=seed,
                panel=[r["id"] for r in p],
                labels=[r["y"] for r in p],
                warm_ids=[r["id"] for r in w],
                stream_ids=[r["id"] for r in s],
                warm_counts=dict(warm_counts),
                arms=arms,
            )
        )
    pairs = [(a, "frozen") for a in runs[0]["arms"] if a != "frozen"]
    pairs += [("explicit", "binary"), ("targeted", "random"), ("targeted", "explicit")]
    if glvq:
        pairs += [
            ("repel", "binary"),
            ("class_cost", "explicit"),
            ("balanced", "explicit"),
        ]
    if name == "synthetic":
        pairs += [("corrected_warm_explicit", "corrected_warm_binary")]
    return dict(
        actions=actions,
        runs=runs,
        comparisons={a + "-" + b: comparisons(runs, a, b, n) for a, b in pairs},
    )


def recurrence(seed: int) -> list[Row]:
    # Predeclare invoice category as the pattern and supplier as the independent entity.
    with S2P.open(encoding="utf-8-sig", newline="") as f:
        raw = sorted(csv.DictReader(f), key=lambda r: (r["date"], r["id"]))
    fields = (
        "amount_variance",
        "duplicate_score",
        "supplier_risk",
        "po_match_confidence",
        "tax_regulatory_compliance",
        "commodity_volatility",
    )
    rows: list[Row] = [
        dict(
            id=r["id"],
            supplier=r["supplier_id"],
            date=r["date"],
            pattern=r["category"],
            c=0,
            x=np.array([float(r[k]) for k in fields]),
            y=int(bool(json.loads(r["events"]))),
        )
        for r in raw
    ]
    suppliers = sorted({r["supplier"] for r in rows})
    order = np.random.RandomState(seed).permutation(suppliers)
    warm = [r for r in rows if r["supplier"] in order[:2] and r["date"] < "2026-04-01"]
    base = scorer(1, ["routine", "event"], len(fields))
    warmup(base, warm)
    records = []
    for pattern in sorted({r["pattern"] for r in rows}):
        model = deepcopy(base)
        train = [
            r
            for r in rows
            if r["pattern"] == pattern
            and r["supplier"] in order[2:-2]
            and "2026-04-01" <= r["date"] < "2026-10-01"
        ]
        later = [
            r
            for r in rows
            if r["pattern"] == pattern
            and r["supplier"] not in order[:2]
            and r["date"] >= "2026-10-01"
        ]
        count = 0
        counters: Counter = Counter()
        for r in train:
            issued = issue(model, r)
            if issued[0] == r["y"]:
                # Every screened invoice needs an outcome to identify a correction.
                counters["review_requests"] += 1
                counters["verified_verdicts"] += 1
                counters["verified_action_labels"] += 1
                counters["confirmation_no_training_by_design"] += 1
                continue
            feedback(model, r, issued, "explicit", counters)
            count += 1
            if count in (1, 5, 10):
                for cohort in ("seen", "unseen"):
                    p = [
                        item
                        for item in later
                        if (item["supplier"] in order[-2:]) == (cohort == "unseen")
                    ]
                    pairs: list[list[Any]] = [
                        [
                            item["supplier"],
                            item["id"],
                            int(issue(base, item)[0] != item["y"]),
                            int(issue(model, item)[0] != item["y"]),
                        ]
                        for item in p
                    ]
                    records.append(
                        dict(
                            seed=seed,
                            pattern=pattern,
                            corrections=count,
                            cohort=cohort,
                            counters=dict(counters),
                            pairs=pairs,
                            fixed=sum(a > b for _, _, a, b in pairs),
                            introduced=sum(a < b for _, _, a, b in pairs),
                        )
                    )
            if count == 10:
                break
    return records


def summarize_recurrence(records: list[Row]) -> list[Row]:
    summaries = []
    # Compare correction doses on identical panels. Keep shorter runs in the raw output.
    complete = {(r["seed"], r["pattern"]) for r in records if r["corrections"] == 10}
    for cohort in ("seen", "unseen"):
        for count in (1, 5, 10):
            groups: dict[str, list] = defaultdict(list)
            for record in records:
                if (record["seed"], record["pattern"]) in complete and (
                    record["corrections"],
                    record["cohort"],
                ) == (count, cohort):
                    for supplier, _, before, after in record["pairs"]:
                        groups[supplier].append([before, after])
            if not groups:
                continue
            totals = np.array([[len(v), *np.sum(v, axis=0)] for v in groups.values()])
            sampled = totals[
                np.random.default_rng(211).integers(
                    len(totals), size=(2000, len(totals))
                )
            ].sum(1)
            n, a, b = totals.sum(0)
            summaries.append(
                dict(
                    cohort=cohort,
                    corrections=count,
                    n=int(n),
                    frozen_error=a / n,
                    learning_error=b / n,
                    difference_pp=(b - a) * 100 / n,
                    ci=np.percentile(
                        (sampled[:, 2] - sampled[:, 1]) * 100 / sampled[:, 0],
                        [2.5, 97.5],
                    ).tolist(),
                )
            )
    return summaries


def charts(experiments: Row, recurring: list[Row]) -> None:
    fig, axes = plt.subplots(
        1, len(experiments), figsize=(5 * len(experiments), 4), squeeze=False
    )
    for ax, (name, exp) in zip(axes[0], experiments.items()):
        for mode in ("frozen", "binary", "explicit", "classifier"):
            curve = np.mean(
                [
                    [v["macro"] for v in r["arms"][mode]["checkpoints"]]
                    for r in exp["runs"]
                ],
                axis=0,
            )
            ax.plot(np.arange(len(curve)) + 1, 100 * curve, label=mode)
        ax.set(title=name, xlabel="Feedback batch", ylabel="Held-out macro recall (%)")
        ax.legend()
    fig.tight_layout()
    fig.savefig(ROOT / "exp_rgi_learning_curve.png")
    plt.close(fig)
    fig, ax = plt.subplots()
    for cohort in ("seen", "unseen"):
        vals = [r for r in recurring if r["cohort"] == cohort]
        ax.plot(
            [r["corrections"] for r in vals],
            [r["difference_pp"] for r in vals],
            marker="o",
            label=cohort,
        )
        ax.fill_between(
            [r["corrections"] for r in vals],
            [r["ci"][0] for r in vals],
            [r["ci"][1] for r in vals],
            alpha=0.15,
        )
    ax.axhline(0, color="gray")
    ax.set(
        xlabel="Verified corrections",
        ylabel="Repeat-error change vs frozen (pp)",
        xticks=[1, 5, 10],
    )
    ax.legend()
    fig.tight_layout()
    fig.savefig(ROOT / "exp_rgi_recurrence_correction.png")
    plt.close(fig)


def main() -> None:
    ref = reference()
    sources = [
        ROOT / "synthetic_clinical_200.json",
        S2P,
        Path(inspect.getfile(ProfileScorer)),
        Path(inspect.getfile(GLVQScorer)),
        Path(__file__),
    ]
    names = ["synthetic", "wine"]
    nhamcs = ROOT / "nhamcs_clinical_1000.json"
    if nhamcs.exists():
        names.insert(1, "nhamcs")
        sources.append(nhamcs)
    experiments = {name: experiment(name) for name in names}
    records = [r for seed in range(10) for r in recurrence(seed)]
    recurring = summarize_recurrence(records)
    charts(experiments, recurring)
    report = dict(
        reference=ref,
        exp1=experiments,
        exp2=dict(records=records, summary=recurring),
        exp4=dict(
            location="exp1.<dataset>.runs[].arms.<arm>.coverage",
            by_dataset={
                key: coverage_summary(exp["runs"]) for key, exp in experiments.items()
            },
            gap=MIN_GAP,
            minimum_accuracy=MIN_QUALITY,
            maximum_high_cost_error=MAX_COST_ERROR,
            costly="missed escalate in clinical data; missed last cultivar in wine (proxy)",
            drift="First factor +0.30 clipped at 1; fixed labels",
        ),
        hashes={p.name: sha(p) for p in sources},
        gae=version("graph-attention-engine"),
        wine_hash=hashlib.sha256(
            load_wine().data.tobytes() + load_wine().target.tobytes()
        ).hexdigest(),
        notes=[
            "Application predictions unavailable; calibration-majority proxy by category.",
            "NHAMCS IDs identify visits. Longitudinal patient linkage unavailable.",
            "S2P outcome is simulated event presence; external expert decisions unavailable.",
            "Synthetic gt_factors are generator inputs; results conditional on feature quality.",
            "Intervals in exp1 are paired by case across splits; recurrence clustered by supplier.",
            "Coverage limits apply to point estimates on each locked split.",
        ],
    )
    (ROOT / "exp_rgi_experiment_results.json").write_text(
        json.dumps(report, allow_nan=False, separators=(",", ":")), encoding="utf8"
    )


if __name__ == "__main__":
    main()
