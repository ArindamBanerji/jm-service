"""Offline round-two experiments. From jm-service run python exp_rgi_round2_v1.py."""

from __future__ import annotations

import csv
import hashlib
import inspect
import json
import re
import sys
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from importlib.metadata import version
from typing import Any
from uuid import UUID

import numpy as np
from sklearn.linear_model import SGDClassifier  # type: ignore[import]
from threadpoolctl import threadpool_limits  # type: ignore[import]

import exp_rgi_fixes_and_exps_v1 as r1
from exp_rgi_fixes_and_exps_v1 import ROOT, Row, issue, metrics
from matplotlib import pyplot as plt

sys.path.insert(0, str(ROOT / "hosted"))
from jm_hosted.scoring.gate import Issuance, autonomy, category_gate

HISTORIES = (0, 50, 100, 250, 500, 1000, 5000)
TARGETS = (0.8, 0.85, 0.9, 0.95, 0.99)
BUDGETS = (0.05, 0.10, 0.25, 0.50, 1.0)
STRATEGIES = ("random", "uncertainty", "error_cost", "evidence_gaps", "learning_gain")
MIN_SUPPORT = 5
MACRO_LIMIT, ACTION_LIMIT = 2.0, 5.0  # allowable loss in percentage points
INVOICE_FIELDS = (
    "amount_variance",
    "duplicate_score",
    "supplier_risk",
    "po_match_confidence",
    "tax_regulatory_compliance",
    "commodity_volatility",
)


def make_model(rows: list[Row], actions: list[str], name: str) -> Any:
    return r1.scorer(
        1 + max(r["c"] for r in rows), actions, len(rows[0]["x"]), name == "nhamcs"
    )


def evaluate(model: Any, panel: list[Row], n: int) -> Row:
    pred = [issue(model, row)[0] for row in panel]
    return dict(predictions=pred, **metrics([r["y"] for r in panel], pred, n))


def split_record(seed: int, panel: list[Row]) -> Row:
    return dict(
        seed=seed,
        panel=[r["id"] for r in panel],
        labels=[r["y"] for r in panel],
        clusters=[r.get("supplier", r["id"]) for r in panel],
        arms={},
    )


def interval(values: np.ndarray) -> list[Any]:
    """Point estimate and percentile interval; an empty denominator is unestimated."""
    draws = values[1:][np.isfinite(values[1:])]
    if not np.isfinite(values[0]) or not len(draws):
        return [None, None, None]
    return [float(values[0]), *np.percentile(draws, [2.5, 97.5]).tolist()]


@lru_cache(maxsize=4)
def bootstrap_weights(clusters: int) -> np.ndarray:
    return np.random.default_rng(812).multinomial(
        clusters, np.full(clusters, 1 / clusters), size=2000
    )


def cluster_draws(ids: list[str], values: np.ndarray) -> np.ndarray:
    unique, inverse = np.unique(ids, return_inverse=True)
    totals = np.zeros((len(unique), values.shape[1]))
    np.add.at(totals, inverse, values)
    weights = bootstrap_weights(len(unique))
    return np.vstack([totals.sum(0), weights @ totals])


def ratio(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.divide(a, b, out=np.full(a.shape, np.nan), where=b != 0)


def verdict(bounds: list[Any], margin: float = 0.0) -> str:
    if bounds[1] is None:
        return "inconclusive"
    if bounds[1] > margin:
        return "supported"
    return "contradicted" if bounds[2] < margin else "inconclusive"


def compare(runs: list[Row], a: str, b: str, n: int) -> Row:
    """Paired pooled-panel macro recall; repeated appearances travel with their case."""
    y = np.concatenate([r["labels"] for r in runs])
    delta = (np.concatenate([r["arms"][a]["predictions"] for r in runs]) == y).astype(
        int
    ) - (np.concatenate([r["arms"][b]["predictions"] for r in runs]) == y)
    one_hot = np.eye(n)[y]
    d = cluster_draws(
        [i for r in runs for i in r["clusters"]],
        np.column_stack([one_hot * delta[:, None], one_hot]),
    )
    recalls = ratio(d[:, :n], d[:, n:]) * 100
    macro = interval(np.nanmean(recalls, axis=1))
    return dict(
        macro_pp=macro,
        per_action_pp=[interval(col) for col in recalls.T],
        net_errors_avoided_per_1000=interval(1000 * d[:, :n].sum(1) / d[:, n:].sum(1)),
        claim=verdict(macro),
    )


def reproduce(prior: Row) -> Row:
    rows, actions = r1.load_cases("synthetic")
    out: Row = {}
    for initial, target in (
        ("binary", [46.04, 48.62, 51.85]),
        ("explicit", [51.99, 53.09, 55.31]),
    ):
        runs = []
        for seed in range(10):
            warm, stream, panel = r1.split(rows, seed, 40, 60)
            base = make_model(rows, actions, "synthetic")
            r1.warmup(base, warm, initial == "explicit")
            run = split_record(seed, panel)
            for mode in ("frozen", "binary", "explicit"):
                run["arms"][mode] = r1.arm(
                    deepcopy(base), stream, panel, mode, seed, 4, 2, True
                )
            runs.append(run)
        means = [
            100 * np.mean([r["arms"][m]["checkpoints"][-1]["macro"] for r in runs])
            for m in ("frozen", "binary", "explicit")
        ]
        np.testing.assert_allclose(means, target, atol=0.015, rtol=0)
        if initial == "binary":
            np.testing.assert_allclose(means, prior["reference"]["mean_percent"])
        out[initial] = dict(
            mean_percent=means,
            runs=runs,
            within_row={
                a + "-" + b: r1.comparisons(runs, a, b, 4)
                for a, b in (
                    ("explicit", "frozen"),
                    ("binary", "frozen"),
                    ("explicit", "binary"),
                )
            },
        )
    return out


def extracted(text: str) -> np.ndarray:
    """Prespecified encounter-text rules; no action, difficulty or latent factors as input."""
    bp = re.search(r"BP (\d+)/", text)
    onset = re.search(r"began ([\d.]+) (minutes|hours)", text)
    hours = float(onset[1]) / (60 if onset[2] == "minutes" else 1) if onset else None
    lab = (
        0.9
        if "critically abnormal" in text
        else 0.5
        if "borderline" in text
        else 0.1
        if "within reference" in text
        else 0.5
    )
    chronic = sum(
        k in text
        for k in ("hypertension", "diabetes", "kidney disease", "coronary disease")
    )
    response = (
        0.8 if "partial relief" in text else 0.3 if "little change" in text else 0.5
    )
    concern = 0.9 if "high concern" in text else 0.1 if "low concern" in text else 0.5
    return np.clip(
        [
            (int(bp[1]) - 70) / 65 if bp else 0.5,
            lab,
            chronic / 4,
            response,
            hours / (hours + 12) if hours is not None else 0.5,
            concern,
        ],
        0,
        1,
    )


def feature_view(rows: list[Row], name: str, texts: dict[str, str]) -> list[Row]:
    result = []
    for row in rows:
        x = extracted(texts[row["id"]]) if texts else row["x"].copy()
        rng = np.random.default_rng(
            int.from_bytes(hashlib.sha256(str(row["id"]).encode()).digest()[:8], "big")
        )
        if name == "noisy":
            x = np.clip(x + rng.normal(0, 0.15, len(x)), 0, 1)
        elif name == "missing":
            x[rng.random(len(x)) < 0.30] = 0.5
        result.append(dict(row, x=x))
    return result


def batches(rows: list[Row]) -> list[list[Row]]:
    return [rows[i : i + 20] for i in range(0, len(rows), 20)]


def learn(
    model: Any,
    rows: list[Row],
    mode: str = "explicit",
    issued_actions: list[int] | None = None,
) -> Any:
    counts: Counter = Counter()
    history: list[Row] = []
    for block in batches(rows):
        scores = [issue(model, r) for r in block]
        if issued_actions is not None:
            issued_actions.extend(s[0] for s in scores)
        for row, score in zip(block, scores):
            candidate = deepcopy(model) if mode == "bounded" else model
            r1.feedback(
                candidate,
                row,
                score,
                "binary" if mode == "binary" else "explicit",
                counts,
            )
            if mode == "bounded":
                field = "prototypes" if isinstance(model, r1.GLVQScorer) else "mu"
                if (
                    np.linalg.norm(getattr(candidate, field) - getattr(model, field))
                    <= 0.05
                ):
                    model = candidate
        if mode == "replay" and history:
            # One previously reviewed exemplar per represented action, chronological rotation.
            for action in sorted({r["y"] for r in history}):
                pool = [r for r in history if r["y"] == action]
                old = pool[(len(history) // 20 - 1) % len(pool)]
                r1.feedback(model, old, issue(model, old), "explicit", counts)
        history.extend(block)
    return model


def logistic(
    history: list[Row],
    stream: list[Row],
    panel: list[Row],
    cats: int,
    n: int,
    seed: int,
) -> Row:
    model = SGDClassifier(loss="log_loss", random_state=seed)

    def matrix(rows: list[Row]) -> np.ndarray:
        return np.stack([np.outer(np.eye(cats)[r["c"]], r["x"]).ravel() for r in rows])

    fitted = False
    prequential: list[int] = []
    for segment in (history, stream):
        for block in batches(segment):
            x = matrix(block)
            if fitted:
                prequential.extend(model.predict(x).tolist())
            # At zero history the untrained classifier has a uniform prior (tie -> action 0).
            else:
                prequential.extend([0] * len(block))
            model.partial_fit(x, [r["y"] for r in block], classes=np.arange(n))
            fitted = True
    preds = model.predict(matrix(panel)).tolist()
    return dict(
        predictions=preds,
        prequential_predictions=prequential,
        **metrics([r["y"] for r in panel], preds, n),
    )


def invoice_rows() -> list[Row]:
    with r1.S2P.open(encoding="utf-8-sig", newline="") as f:
        raw = sorted(csv.DictReader(f), key=lambda r: (r["date"], r["id"]))
    return [
        dict(
            id=r["id"],
            supplier=r["supplier_id"],
            date=r["date"],
            problem=r["category"],
            x=np.array([float(r[k]) for k in INVOICE_FIELDS]),
            c=0,
            y=int(bool(json.loads(r["events"]))),
        )
        for r in raw
    ]


def history_split(
    rows: list[Row], name: str, seed: int
) -> tuple[list[Row], list[Row], list[Row]]:
    if name == "invoice":
        suppliers = np.random.RandomState(seed).permutation(
            sorted({r["supplier"] for r in rows})
        )
        history = [
            r
            for r in rows
            if r["date"] < "2026-07" and r["supplier"] not in suppliers[:2]
        ]
        stream = [
            r
            for r in rows
            if "2026-07" <= r["date"] < "2026-10" and r["supplier"] not in suppliers[:2]
        ][:100]
        panel = [
            r for r in rows if r["date"] >= "2026-10" and r["supplier"] in suppliers[:2]
        ]
        return history, stream, panel
    train, _, panel = r1.split(rows, seed, len(rows), 200 if name == "nhamcs" else 60)
    stream_size = 100 if name == "nhamcs" else 40
    return train[:-stream_size], train[-stream_size:], panel


def history_experiment(
    rows: list[Row], actions: list[str], name: str, view: str
) -> Row:
    splits = [
        history_split(rows, name, seed)
        for seed in range(5 if name in ("nhamcs", "invoice") else 10)
    ]
    limit = min(len(h) for h, _, _ in splits)
    out: Row = dict(
        unavailable=[s for s in HISTORIES if s > limit],
        min_history_available=limit,
        sizes={},
    )
    for size in HISTORIES:
        if size > limit:
            continue
        runs = []
        for seed, (pool, stream, panel) in enumerate(splits):
            history = pool[-size:] if size else []
            base = make_model(rows, actions, name)
            base = learn(base, history)
            run = split_record(seed, panel)
            run.update(
                history=[r["id"] for r in history], stream=[r["id"] for r in stream]
            )
            modes = ["frozen", "explicit", "binary"]
            if size == 50 and view == "native":
                modes += ["bounded", "replay"]
            for mode in modes:
                trained = (
                    base if mode == "frozen" else learn(deepcopy(base), stream, mode)
                )
                run["arms"][mode] = evaluate(trained, panel, len(actions))
            run["arms"]["logistic"] = logistic(
                history,
                stream,
                panel,
                max(r["c"] for r in rows) + 1,
                len(actions),
                seed,
            )
            runs.append(run)
        pairs = [
            ("explicit", "frozen"),
            ("explicit", "binary"),
            ("explicit", "logistic"),
        ]
        pairs.extend(
            (m, "explicit") for m in ("bounded", "replay") if m in runs[0]["arms"]
        )
        out["sizes"][str(size)] = dict(
            runs=runs,
            comparisons={
                a + "-" + b: compare(runs, a, b, len(actions)) for a, b in pairs
            },
        )
    return out


def fit_limits(
    pred: np.ndarray,
    gap: np.ndarray,
    y: np.ndarray,
    costly: int,
    n: int,
    target: float,
    per_action: bool,
) -> list[float | None]:
    """Choose widest calibration prefix passing both ceilings, preserving tied margins."""
    supported = np.bincount(pred, minlength=n) >= MIN_SUPPORT
    limits: list[float | None] = []
    for action in range(n):
        mask = pred == action if per_action else supported[pred]
        passing = []
        for cut in np.unique(gap[mask]):
            selected = mask & (gap >= cut)
            if selected.sum() < MIN_SUPPORT:
                continue
            wrong = pred[selected] != y[selected]
            if (
                wrong.mean() <= 1 - target + 1e-12
                and (wrong & (y[selected] == costly)).mean() <= 0.05
            ):
                passing.append(float(cut))
        limits.append(min(passing) if passing and supported[action] else None)
    return limits


def shadow_path(
    cal: list[Row], predicted: np.ndarray, panel: list[Row]
) -> tuple[list[str], list[str]]:
    # Fully reviewed calibration issuances, then unanswered prospective issuances.
    clock = datetime(2026, 1, 1, tzinfo=timezone.utc)
    issued: list[Issuance] = []
    finals: dict[UUID, str] = {}
    states: list[str] = []
    permissions: list[str] = []
    for i, row in enumerate(cal + panel):
        category = str(row["c"])
        receipt = UUID(int=i + 1)
        if i >= len(cal):
            gate = category_gate(category, issued, finals)
            confirmed = round((gate.q or 0) * gate.verified)
            states.append(gate.status)
            permissions.append(autonomy(gate, confirmed, admin_act_enabled=True))
        issued.append(Issuance(receipt, category, clock + timedelta(seconds=i)))
        if i < len(cal):
            finals[receipt] = "CONFIRM" if predicted[i] == row["y"] else "OVERRIDE"
    return states, permissions


def prospective(rows: list[Row], actions: list[str], name: str) -> Row:
    n = len(actions)
    costly = actions.index("escalate") if "escalate" in actions else n - 1
    runs = []
    for seed in range(5 if name == "nhamcs" else 10):
        pool, _, panel = r1.split(
            rows, seed, len(rows), 200 if name == "nhamcs" else 60
        )
        ncal = 200 if name == "nhamcs" else 60
        nwarm = 100 if name == "nhamcs" else 30
        warm, stream, cal = pool[:nwarm], pool[nwarm:-ncal], pool[-ncal:]
        warm_actions: list[int] = []
        base = learn(make_model(rows, actions, name), warm, issued_actions=warm_actions)
        run = split_record(seed, panel)
        run.update(
            calibration_ids=[r["id"] for r in cal],
            warm_ids=[r["id"] for r in warm],
            stream_ids=[r["id"] for r in stream],
        )
        for arm in ("frozen", "explicit"):
            stream_actions: list[int] = []
            if arm == "frozen":
                model = base
                stream_actions = [issue(base, r)[0] for r in stream]
            else:
                model = learn(deepcopy(base), stream, issued_actions=stream_actions)
            scores = [issue(model, r) for r in cal]
            cp, cg = np.array([s[0] for s in scores]), np.array([s[1] for s in scores])
            cy = np.array([r["y"] for r in cal])
            verified_predictions = warm_actions + stream_actions + cp.tolist()
            states, permissions = shadow_path(
                warm + stream + cal, np.array(verified_predictions), panel
            )
            quota_cut = float(np.quantile(cg, 0.70, method="higher"))
            limits = {
                f"{method}_{target}": fit_limits(
                    cp, cg, cy, costly, n, target, method == "per_action"
                )
                for method in ("pooled", "per_action")
                for target in TARGETS
            }
            data: Row = dict(
                limits=limits,
                quota_cut=quota_cut,
                gate=states,
                permission=permissions,
                prior_issued_actions=warm_actions + stream_actions,
                calibration_predictions=cp.tolist(),
                calibration_gaps=cg.tolist(),
                calibration_labels=cy.tolist(),
                domains={},
            )
            for domain in ("before", "after"):
                cases = (
                    panel
                    if domain == "before"
                    else [
                        dict(r, x=np.r_[min(1.0, r["x"][0] + 0.30), r["x"][1:]])
                        for r in panel
                    ]
                )
                scored = [issue(model, r) for r in cases]
                pred, gap = (
                    np.array([s[0] for s in scored]),
                    np.array([s[1] for s in scored]),
                )
                exact = np.zeros(len(cases), dtype=bool)
                exact[np.argsort(-gap, kind="stable")[: round(0.30 * len(cases))]] = (
                    True
                )
                data["domains"][domain] = dict(
                    predictions=pred.tolist(),
                    margins=gap.tolist(),
                    confusion=metrics(run["labels"], pred, n)["confusion"],
                    exact30=exact.tolist(),
                    locked30=(gap >= quota_cut).tolist(),
                )
            run["arms"][arm] = data
        runs.append(run)
    summary: Row = {}
    ids = [k for r in runs for k in r["clusters"]]
    for domain in ("before", "after"):
        for key in ["exact30", "locked30", *runs[0]["arms"]["explicit"]["limits"]]:
            paired: dict[str, np.ndarray] = {}
            for arm in ("frozen", "explicit"):
                records = []
                mix: Counter[str] = Counter()
                violations = []
                for run in runs:
                    data = run["arms"][arm]
                    state = data["domains"][domain]
                    p, y = np.array(state["predictions"]), np.array(run["labels"])
                    if key in ("exact30", "locked30"):
                        eligible = np.array(state[key])
                        supported = np.ones(len(y), bool)
                    else:
                        cuts = data["limits"][key]
                        supported = np.array([cuts[i] is not None for i in p])
                        eligible = np.asarray(state["margins"]) >= [
                            cuts[i] if cuts[i] is not None else np.inf for i in p
                        ]
                    auto = eligible & (np.array(data["permission"]) == "ACT")
                    error = p != y
                    costly_error = error & (y == costly)
                    for level, sel in (("candidate", eligible), ("shadow_act", auto)):
                        if sel.any():
                            bad_cost = costly_error[sel].mean() > 0.05
                            bad_quality = (
                                key not in ("exact30", "locked30")
                                and error[sel].mean()
                                > 1 - float(key.split("_")[-1]) + 1e-12
                            )
                            if bad_cost or bad_quality:
                                violations.append(
                                    [
                                        run["seed"],
                                        level,
                                        bool(bad_quality),
                                        bool(bad_cost),
                                    ]
                                )
                    mix.update(
                        {
                            f"{level}_{actions[i]}": int((sel & (p == i)).sum())
                            for level, sel in (("candidate", eligible), ("act", auto))
                            for i in range(n)
                        }
                    )
                    records.append(
                        np.column_stack(
                            [
                                np.ones(len(y)),
                                eligible,
                                eligible & error,
                                eligible & costly_error,
                                auto,
                                auto & error,
                                auto & costly_error,
                                ~supported,
                                supported & ~auto,
                            ]
                        )
                    )
                d = cluster_draws(ids, np.concatenate(records))
                paired[arm] = d
                summary[f"{domain}/{key}/{arm}"] = dict(
                    # columns are counts of split-case appearances
                    cases=int(d[0, 0]),
                    candidate=int(d[0, 1]),
                    candidate_errors=int(d[0, 2]),
                    candidate_costly_errors=int(d[0, 3]),
                    shadow_auto=int(d[0, 4]),
                    shadow_errors=int(d[0, 5]),
                    shadow_costly_errors=int(d[0, 6]),
                    abstentions=int(d[0, 7]),
                    human_referrals=int(d[0, 8]),
                    action_mix=dict(mix),
                    breaches=violations,
                    coverage=interval(d[:, 1] / d[:, 0]),
                    accuracy=interval(1 - ratio(d[:, 2], d[:, 1])),
                    costly_rate=interval(ratio(d[:, 3], d[:, 1])),
                    act_coverage=interval(d[:, 4] / d[:, 0]),
                    act_accuracy=interval(1 - ratio(d[:, 5], d[:, 4])),
                    act_costly_rate=interval(ratio(d[:, 6], d[:, 4])),
                )
            a, b = paired["explicit"], paired["frozen"]
            summary[f"{domain}/{key}/paired"] = dict(
                candidate_coverage_pp=interval(100 * (a[:, 1] - b[:, 1]) / a[:, 0]),
                accuracy_pp=interval(
                    100 * (ratio(b[:, 2], b[:, 1]) - ratio(a[:, 2], a[:, 1]))
                ),
                act_coverage_pp=interval(100 * (a[:, 4] - b[:, 4]) / a[:, 0]),
            )
    # Isolate per-action calibration from the pooled threshold with identical eligibility guard and scoring state.
    for domain in ("before", "after"):
        for target in TARGETS:
            for arm in ("explicit", "frozen"):
                diffs = []
                for run in runs:
                    data = run["arms"][arm]
                    state = data["domains"][domain]
                    flags = []
                    for method in ("per_action", "pooled"):
                        cuts = data["limits"][f"{method}_{target}"]
                        flags.append(
                            np.array(
                                [
                                    cuts[i] is not None and g >= cuts[i]
                                    for i, g in zip(
                                        state["predictions"], state["margins"]
                                    )
                                ],
                                int,
                            )
                        )
                    diffs.extend((flags[0] - flags[1]).tolist())
                d = cluster_draws(ids, np.column_stack([diffs, np.ones(len(diffs))]))
                summary[f"{domain}/calibration_delta_{target}/{arm}"] = dict(
                    candidate_coverage_pp=interval(100 * d[:, 0] / d[:, 1])
                )
    return dict(runs=runs, summary=summary, costly_action=actions[costly])


def select_reviews(
    block: list[Row],
    scores: list,
    seen: list[tuple[Row, int]],
    strategy: str,
    count: int,
    rng: np.random.Generator,
    costly: int,
) -> list[int]:
    random_tie = rng.random(len(block))
    priority = []
    for i, (row, (action, margin, _)) in enumerate(zip(block, scores)):
        history = [(old, p) for old, p in seen if p == action and old["c"] == row["c"]]
        if strategy == "random":
            value = random_tie[i]
        elif strategy == "uncertainty":
            value = 1 - margin
        elif strategy == "error_cost":
            value = (
                1
                + sum(
                    (1 + 4 * (old["y"] == costly)) * (p != old["y"])
                    for old, p in history
                )
            ) / (2 + len(history))
        elif strategy == "evidence_gaps":
            value = 1 / (1 + len(history))
        else:
            novelty = min(
                (
                    np.linalg.norm(row["x"] - old["x"]) / np.sqrt(len(row["x"]))
                    for old, _ in history
                ),
                default=1.0,
            )
            value = (1 - margin) * novelty
        priority.append((value, random_tie[i], i))
    return sorted(i for _, _, i in sorted(priority, reverse=True)[:count])


def review_experiment(rows: list[Row], actions: list[str], name: str) -> Row:
    runs = []
    n = len(actions)
    costly = actions.index("escalate") if "escalate" in actions else n - 1
    for seed in range(5 if name == "nhamcs" else 10):
        warm, stream, panel = r1.split(
            rows, seed, 100 if name == "nhamcs" else 40, 300 if name == "nhamcs" else 60
        )
        # Limit to five subsequent batches across datasets; retain the same future panel for every budget.
        stream = stream[:100]
        base = make_model(rows, actions, name)
        initial: list[tuple[Row, int]] = []
        for block in batches(warm):
            scores = [issue(base, r) for r in block]
            initial.extend((r, s[0]) for r, s in zip(block, scores))
            for r, s in zip(block, scores):
                r1.feedback(base, r, s, "explicit", Counter())
        run = split_record(seed, panel)
        run.update(
            warm_ids=[r["id"] for r in warm], stream_ids=[r["id"] for r in stream]
        )
        run["arms"]["initial"] = evaluate(base, panel, n)
        for budget in BUDGETS:
            for strategy in STRATEGIES:
                key = f"{strategy}_{budget}"
                if budget == 1 and strategy != "random":
                    run["arms"][key] = run["arms"]["random_1.0"]
                    continue
                model = deepcopy(base)
                seen = initial.copy()
                reviewed: list[str] = []
                rng = np.random.default_rng(seed + 900)
                consumed = 0
                for block in batches(stream):
                    scores = [issue(model, r) for r in block]
                    consumed += len(block)
                    count = round(budget * consumed) - len(reviewed)
                    selected = select_reviews(
                        block, scores, seen, strategy, count, rng, costly
                    )
                    for i in selected:
                        r1.feedback(model, block[i], scores[i], "explicit", Counter())
                        seen.append((block[i], scores[i][0]))
                        reviewed.append(block[i]["id"])
                run["arms"][key] = dict(
                    **evaluate(model, panel, n),
                    reviewed=reviewed,
                    total_reviews=len(warm) + len(reviewed),
                )
        runs.append(run)
    summary = {}
    for budget in BUDGETS:
        for strategy in STRATEGIES:
            key = f"{strategy}_{budget}"
            full = compare(runs, key, "random_1.0", n)
            bounds = [
                (full["macro_pp"], MACRO_LIMIT),
                *((x, ACTION_LIMIT) for x in full["per_action_pp"]),
            ]
            claim = (
                "supported"
                if all(x[1] is not None and x[1] >= -lim for x, lim in bounds)
                else (
                    "contradicted"
                    if any(x[2] is not None and x[2] < -lim for x, lim in bounds)
                    else "inconclusive"
                )
            )
            gain = compare(runs, key, "initial", n)
            avg_reviews = float(
                np.mean([r["arms"][key]["total_reviews"] for r in runs])
            )
            summary[key] = dict(
                vs_full=full,
                vs_random=compare(runs, key, f"random_{budget}", n),
                noninferiority=claim,
                mean_reviews_including_init=avg_reviews,
                gain_per_100_total_reviews=[
                    v * 100 / avg_reviews for v in gain["macro_pp"]
                ],
            )
    return dict(
        runs=runs,
        summary=summary,
        lowest_tested_budget_meeting_limits={
            s: next(
                (
                    b
                    for b in BUDGETS
                    if summary[f"{s}_{b}"]["noninferiority"] == "supported"
                ),
                None,
            )
            for s in STRATEGIES
        },
    )


def recurrence_experiment(rows: list[Row]) -> Row:
    # Incident procurement category, known on intake, defines the problem (never the later event flag).
    problems = sorted({r["problem"] for r in rows})
    cases = [dict(r, c=problems.index(r["problem"])) for r in rows]
    suppliers = sorted({r["supplier"] for r in cases})
    actions = ["routine", "event"]
    anchors: list[Row] = []
    panels: list[Row] = []
    all_arms = ("frozen", "category", "pair_lookup", "entity_proxy", "combined")
    for seed in range(5):
        order = np.random.RandomState(seed).permutation(suppliers)
        warm = [
            r for r in cases if r["supplier"] in order[:2] and r["date"] < "2026-04"
        ]
        train = [
            r
            for r in cases
            if r["supplier"] not in order[:2] and "2026-04" <= r["date"] < "2026-10"
        ]
        panel = [
            r
            for r in cases
            if r["supplier"] not in order[:2] and r["date"] >= "2026-10"
        ]
        model = learn(make_model(cases, actions, "invoice"), warm)
        panel_base = [issue(model, r)[0] for r in panel]
        panels.append(
            dict(
                seed=seed,
                ids=[r["id"] for r in panel],
                labels=[r["y"] for r in panel],
                suppliers=[r["supplier"] for r in panel],
                problems=[r["problem"] for r in panel],
                warm_ids=[r["id"] for r in warm],
                frozen=panel_base,
            )
        )
        for supplier, problem in sorted({(r["supplier"], r["problem"]) for r in train}):
            local = deepcopy(model)
            votes: Counter = Counter()
            reviewed: list[str] = []
            corrections = []
            checkpoints: Row = {}
            for block in batches(
                [
                    r
                    for r in train
                    if (r["supplier"], r["problem"]) == (supplier, problem)
                ]
            ):
                control = [issue(model, r)[0] for r in block]
                issued = [issue(local, r) for r in block]
                for r, original, observed in zip(block, control, issued):
                    reviewed.append(r["id"])
                    if original == r["y"]:
                        continue
                    corrections.append(r["id"])
                    votes[r["y"]] += 1
                    r1.feedback(local, r, observed, "explicit", Counter())
                    if len(corrections) not in (1, 5, 10, 25):
                        continue
                    majority = votes.most_common(1)[0][0]
                    predictions: dict[str, list[int]] = {a: [] for a in all_arms}
                    for item, baseline in zip(panel, panel_base):
                        result = local.score(item["x"], category_index=item["c"])
                        same = item["supplier"] == supplier
                        pair = same and item["problem"] == problem
                        # Two pseudo-observations from category learner. Pair memory is specific;
                        # entity backoff has one vote regardless of how much this other problem was seen.
                        prior = np.array(result.probabilities) * 2
                        if pair:
                            prior += np.array([votes[0], votes[1]])
                        elif same:
                            prior[majority] += 1
                        for arm_name, p in zip(
                            all_arms,
                            (
                                baseline,
                                result.action_index,
                                majority if pair else baseline,
                                majority if same else baseline,
                                int(np.argmax(prior)),
                            ),
                        ):
                            predictions[arm_name].append(int(p))
                    checkpoints[str(len(corrections))] = dict(
                        reviewed=len(reviewed), predictions=predictions
                    )
                    if len(corrections) == 25:
                        break
                if len(corrections) == 25:
                    break
            anchors.append(
                dict(
                    seed=seed,
                    supplier=supplier,
                    problem=problem,
                    reviewed=reviewed,
                    corrections=corrections,
                    checkpoints=checkpoints,
                )
            )
    summary: Row = {}
    for dose in (1, 5, 10, 25):
        for same_supplier in (True, False):
            for same_problem in (True, False):
                ids: list[str] = []
                invoice_ids: set[str] = set()
                diffs = []
                labels = []
                preds = []
                for a in anchors:
                    # Matched dose comparison: one fixed set of anchors and later invoices.
                    if "25" not in a["checkpoints"]:
                        continue
                    panel_data = panels[a["seed"]]
                    idx = [
                        i
                        for i, (s, p) in enumerate(
                            zip(panel_data["suppliers"], panel_data["problems"])
                        )
                        if (s == a["supplier"]) == same_supplier
                        and (p == a["problem"]) == same_problem
                    ]
                    if not idx:
                        continue
                    ps = a["checkpoints"][str(dose)]["predictions"]
                    yp = np.asarray(panel_data["labels"])[idx]
                    guesses = np.asarray([ps[k] for k in all_arms]).T[idx]
                    errors = (guesses != yp[:, None]).astype(int)
                    diffs.append(errors[:, [0]] - errors)
                    ids.extend(panel_data["suppliers"][i] for i in idx)
                    invoice_ids.update(panel_data["ids"][i] for i in idx)
                    labels.extend(yp.tolist())
                    preds.append(guesses)
                key = f"{dose}/{'same' if same_supplier else 'different'}_supplier/{'same' if same_problem else 'different'}_problem"
                summary[key] = dict(
                    unique_invoices=len(invoice_ids),
                    suppliers=len(set(ids)),
                    appearances=len(ids),
                    arms={},
                )
                if not ids:
                    continue
                delta = np.concatenate(diffs)
                guesses = np.concatenate(preds)
                for j, arm in enumerate(all_arms):
                    d = cluster_draws(
                        ids, np.column_stack([delta[:, j], np.ones(len(ids))])
                    )
                    bounds = interval(100 * d[:, 0] / d[:, 1])
                    if len(set(ids)) == 1:
                        bounds = [bounds[0], None, None]
                    summary[key]["arms"][arm] = dict(
                        **metrics(labels, guesses[:, j], 2),
                        fixed=int((delta[:, j] > 0).sum()),
                        new_errors=int((delta[:, j] < 0).sum()),
                        error_reduction_pp=bounds,
                        claim=verdict(bounds),
                    )
    return dict(
        panels=panels,
        anchors=anchors,
        summary=summary,
        eligible_anchors={
            str(d): sum(str(d) in a["checkpoints"] for a in anchors)
            for d in (1, 5, 10, 25)
        },
        evidence="Synthetic event presence only. No independently verified invoice resolutions.",
    )


def charts(report: Row) -> None:
    names = list(report["exp1"])
    if names:
        fig, axes = plt.subplots(
            1, len(names), figsize=(4.5 * len(names), 4), squeeze=False
        )
        for ax, name in zip(axes[0], names):
            sizes = report["exp1"][name]["native"]["sizes"]
            for arm in ("explicit", "frozen", "logistic"):
                ax.plot(
                    [int(k) for k in sizes],
                    [
                        100 * np.mean([r["arms"][arm]["macro"] for r in v["runs"]])
                        for v in sizes.values()
                    ],
                    marker="o",
                    label=arm,
                )
            ax.set(
                xlabel="Historical cases", ylabel="Final macro recall (%)", title=name
            )
            ax.legend()
        fig.tight_layout()
        fig.savefig(ROOT / "exp_rgi_round2_learning_curve.png", dpi=150)
        plt.close(fig)
    names = list(report["exp4"])
    for experiment, filename in (
        ("exp4", "risk_coverage"),
        ("exp3", "review_efficiency"),
    ):
        if not names:
            continue
        fig, axes = plt.subplots(
            1, len(names), figsize=(5 * len(names), 4.5), squeeze=False
        )
        for ax, name in zip(axes[0], names):
            summary = report[experiment][name]["summary"]
            if experiment == "exp4":
                for arm in ("explicit", "frozen"):
                    for domain, style in (("before", "-"), ("after", "--")):
                        pts = [summary[f"{domain}/pooled_{t}/{arm}"] for t in TARGETS]
                        valid = [p for p in pts if p["accuracy"][0] is not None]
                        ax.plot(
                            [100 * p["coverage"][0] for p in valid],
                            [100 * (1 - p["accuracy"][0]) for p in valid],
                            linestyle=style,
                            marker="o",
                            label=f"{arm}, {domain}",
                        )
                ax.set(
                    xlabel="Candidate coverage (%)",
                    ylabel="Selected error rate (%)",
                    title=name,
                )
            else:
                for strategy in STRATEGIES:
                    pts = [summary[f"{strategy}_{b}"] for b in BUDGETS]
                    ax.plot(
                        [p["mean_reviews_including_init"] for p in pts],
                        [p["vs_full"]["macro_pp"][0] for p in pts],
                        marker=".",
                        label=strategy,
                    )
                ax.axhline(-MACRO_LIMIT, linestyle=":", color="gray")
                ax.set(
                    xlabel="Reviews including initialization",
                    ylabel="Macro recall vs full review (pp)",
                    title=name,
                )
            ax.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(ROOT / f"exp_rgi_round2_{filename}.png", dpi=150)
        plt.close(fig)


def main() -> None:
    prior_path = ROOT / "exp_rgi_experiment_results.json"
    prior = json.loads(prior_path.read_text(encoding="utf8"))
    report: Row = dict(
        exp1={}, exp4={}, exp3={}, exp2={}, missing=[], claims={}, hashes={}
    )
    source_files = [
        prior_path,
        ROOT / "exp_rgi_fixes_and_exps_v1.py",
        ROOT / "exp_rgi_round2_v1.py",
        ROOT / "hosted/jm_hosted/scoring/gate.py",
        r1.Path(inspect.getfile(r1.ProfileScorer)),
        r1.Path(inspect.getfile(r1.GLVQScorer)),
    ]
    datasets: dict[str, tuple[list[Row], list[str]]] = {}
    for name, file in (
        ("synthetic", "synthetic_clinical_200.json"),
        ("nhamcs", "nhamcs_clinical_1000.json"),
    ):
        if (ROOT / file).exists():
            datasets[name] = r1.load_cases(name)
            source_files.append(ROOT / file)
        else:
            report["missing"].append(file)
    datasets["wine"] = r1.load_cases("wine")
    wine = r1.load_wine()
    report["hashes"]["wine_arrays"] = hashlib.sha256(
        wine.data.tobytes() + wine.target.tobytes()
    ).hexdigest()
    if r1.S2P.exists():
        datasets["invoice"] = invoice_rows(), ["routine", "event"]
        source_files.append(r1.S2P)
    else:
        report["missing"].append(str(r1.S2P.name))
    report["hashes"].update({p.name: r1.sha(p) for p in source_files})
    report["versions"] = {
        k: version(k) for k in ("graph-attention-engine", "numpy", "scikit-learn")
    }
    if "synthetic" in datasets:
        report["reference"] = reproduce(prior)
        print("Reproduced both initialization rows", flush=True)
    for name, (rows, actions) in datasets.items():
        print("EXP-1", name, flush=True)
        result = {"native": history_experiment(rows, actions, name, "native")}
        if name == "synthetic":
            texts = {
                r["id"]: r["text"]
                for r in json.loads((ROOT / "synthetic_clinical_200.json").read_text())
            }
            for view in ("extracted", "noisy", "missing"):
                result[view] = history_experiment(
                    feature_view(rows, view, texts), actions, name, view
                )
        report["exp1"][name] = result
    for exp, runner in (("exp4", prospective), ("exp3", review_experiment)):
        for name, (rows, actions) in datasets.items():
            if name != "invoice":
                print(exp, name, flush=True)
                report[exp][name] = runner(rows, actions, name)
    if "invoice" in datasets:
        print("EXP-2 supplier/problem proxy", flush=True)
        report["exp2"] = recurrence_experiment(datasets["invoice"][0])
    report["actions"] = {k: v[1] for k, v in datasets.items()}
    report["protocol"] = dict(
        partitions="Fixed pseudo-time within seeded splits for undated clinical and wine data; invoices use calendar cutoffs and supplier-disjoint history sweep. NHAMCS IDs identify visits, patient linkage unavailable.",
        histories="Nested suffixes; same subsequent stream and panel within seed. No duplication to fill larger histories. No recorded application predictions.",
        features="Synthetic native uses latent generator factors. Extracted uses six prespecified encounter-text rules. Noisy adds clipped N(0,.15); missing replaces 30% with neutral .5, both on extracted features with ID-seeded perturbations. NHAMCS retains only Round 1 triage fields.",
        calibration="Five calibration examples per predicted action; tied margins kept together. Pooled and independent action thresholds fit earlier cases only. No qualifying threshold is an abstention. Other cases without ACT are referrals. No deployed workload measurement.",
        shadow="Hosted category_gate and autonomy with ACT enabled in simulation. Verified pre-update warm-up and stream issuances plus calibration issuances precede pending held-out issuances. No prospective labels are fed back. Drift adds .30 clipped to first feature.",
        risk="Costly errors are missed escalate or missed last wine cultivar (proxy). Cap .05 among selected. exact30 is a label-blind fixed-quota ranking diagnostic; locked30 uses a calibration quantile.",
        review="Maximum loss 2 macro pp and 5 pp for every action, marginal paired 95% bounds. Total includes full initialization. Error-cost uses past conditional loss with 5x costly misses; learning gain uses uncertainty times distance to reviewed evidence (proxy).",
        ablation="At history 50, individually reject full updates with tensor L2 displacement >.05 or replay one representative of each previously reviewed action per batch. Unchanged explicit control. Per-action calibration separately compared with pooled cuts.",
        recurrence="Only reference-arm errors on reviewed invoices are correction opportunities. Each supplier/problem anchor is isolated. All four cells and all doses summarized on anchors reaching 25; shorter histories retained. Entity memory is supplier-majority correction backoff; pair lookup uses exact key; combined uses category probabilities plus votes.",
        intervals="2,000 paired case-cluster bootstrap draws across seed appearances; invoice draws cluster target suppliers, conditional on trained arms and source anchors. Tables pool case appearances except benchmark (mean split macro). Intervals are marginal, exploratory; claim directions use zero unless noninferiority margins specified.",
    )
    report["missing"].extend(
        [
            "Recorded application predictions",
            "Independently verified invoice resolutions",
            "5,000 disjoint historical cases plus stream and test panel",
        ]
    )
    for initial, row in report.get("reference", {}).items():
        for comparison, stat in row["within_row"].items():
            report["claims"][f"reference/{initial}/{comparison}"] = verdict(
                stat["macro_pp"]
            )
    for name, views in report["exp1"].items():
        for view, data in views.items():
            for size, group in data["sizes"].items():
                for pair, stat in group["comparisons"].items():
                    report["claims"][f"exp1/{name}/{view}/{size}/{pair}"] = stat[
                        "claim"
                    ]
    for name, data in report["exp4"].items():
        for domain in ("before", "after"):
            report["claims"][f"higher accuracy at 30% selection/{name}/{domain}"] = (
                verdict(data["summary"][f"{domain}/exact30/paired"]["accuracy_pp"])
            )
            for target in TARGETS:
                prefix = f"{domain}/pooled_{target}"
                bounds = data["summary"][prefix + "/paired"]["act_coverage_pp"]
                breached = any(
                    v[1] == "shadow_act"
                    for v in data["summary"][prefix + "/explicit"]["breaches"]
                )
                report["claims"][f"more reliable ACT coverage/{name}/{prefix}"] = (
                    "contradicted" if breached else verdict(bounds)
                )
    report["claims"]["verified invoice resolutions improve recurrence"] = "inconclusive"
    report["claims"]["observed human workload savings"] = "inconclusive"
    charts(report)
    (ROOT / "exp_rgi_round2_results.json").write_text(
        json.dumps(report, separators=(",", ":"), allow_nan=False), encoding="utf8"
    )


if __name__ == "__main__":
    with threadpool_limits(limits=1):
        main()
