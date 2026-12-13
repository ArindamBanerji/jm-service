"""Offline Round 3. Run in jm-service with python exp_rgi_round3_v1.py."""

from __future__ import annotations
import hashlib
import inspect
import json
from collections import Counter
from copy import deepcopy
from pathlib import Path
from time import perf_counter_ns
from typing import Any
from datetime import datetime, timezone, timedelta
from uuid import UUID

import numpy as np
from sklearn.linear_model import LogisticRegression, SGDClassifier  # type: ignore[import]
from sklearn.preprocessing import StandardScaler  # type: ignore[import]
from threadpoolctl import threadpool_limits  # type: ignore[import]
import exp_rgi_round2_v1 as r2
from exp_rgi_fixes_and_exps_v1 import ROOT, Row, metrics, sha, issue
import exp_rgi_fixes_and_exps_v1 as r1
from matplotlib import pyplot as plt

ARCHIVE = "d25e57d87ae8052d9dedc56d5db0117216052ba157aee6a41bfe0e25580763fc"
# Locked before generating the new cohort. These are research decision rules.
PLAN: Row = dict(
    kappa=4,
    pair_strength=10,
    pair_minimum=5,
    residual_cap=0.15,
    costly_error_weight=5,
    absolute_action_floor=0.50,
    macro_margin_pp=2,
    action_margin_pp=5,
    targets=list(r2.TARGETS),
    max_costly_error=0.05,
    fresh_seed=73192,
    delay_batches=2,
    recovery_fraction=0.90,
    sustained_windows=3,
    window=20,
    primary="empirical streaming mean vs same frozen start and standardized online logistic; all action floors",
    counter_state="restore only the native update-count tensor; start with zero local authorization evidence",
)
MODES = ("frozen", "binary", "explicit", "pull_only", "stream_mean")


def pooled(runs: list[Row], arm: str, n: int) -> Row:
    y = np.concatenate([r["labels"] for r in runs])
    p = np.concatenate([r["arms"][arm]["predictions"] for r in runs])
    return metrics(y, p, n)


def corrected(old: Row) -> Row:
    out: Row = dict(
        reference={}, history={}, selection={}, reviews={}, gates={}, recurrence={}
    )
    for init, row in old["reference"].items():
        runs = row["runs"]
        out["reference"][init] = dict(
            percent=[
                float(
                    np.mean(
                        [
                            metrics(r["labels"], r["arms"][a]["predictions"], 4)[
                                "macro"
                            ]
                            for r in runs
                        ]
                    )
                    * 100
                )
                for a in ("frozen", "binary", "explicit")
            ],
            within=row["within_row"],
        )
    for dataset, view, size in [
        ("synthetic", "native", 0),
        ("synthetic", "native", 100),
        ("synthetic", "extracted", 50),
        ("synthetic", "extracted", 100),
        ("synthetic", "noisy", 100),
        ("synthetic", "missing", 100),
        ("invoice", "native", 500),
        ("invoice", "native", 1000),
    ]:
        g = old["exp1"][dataset][view]["sizes"][str(size)]
        runs = g["runs"]
        n = len(old["actions"][dataset])
        out["history"][f"{dataset}/{view}/{size}"] = dict(
            percent={
                a: 100 * pooled(runs, a, n)["macro"]
                for a in ("frozen", "binary", "explicit", "logistic")
            },
            distinct_clusters=len({c for r in runs for c in r["clusters"]}),
            comparisons=g["comparisons"],
        )
    for dataset, ex in old["exp4"].items():
        out["gates"][dataset] = {
            a: dict(
                gate=dict(Counter(s for r in ex["runs"] for s in r["arms"][a]["gate"])),
                permission=dict(
                    Counter(s for r in ex["runs"] for s in r["arms"][a]["permission"])
                ),
            )
            for a in ("frozen", "explicit")
        }
        for domain in ("before", "after"):
            out["selection"][f"{dataset}/{domain}"] = selection(
                ex["runs"], domain, len(old["actions"][dataset])
            )
    for name in ("wine", "nhamcs"):
        ex = old["exp3"][name]
        b = 0.25 if name == "wine" else 0.05
        out["reviews"][name] = dict(
            arms={
                a: pooled(ex["runs"], a, len(old["actions"][name]))
                for a in ("initial", "random_1.0", f"uncertainty_{b}", f"random_{b}")
            },
            summary=ex["summary"][f"uncertainty_{b}"],
        )
    for dose in (1, 5, 10, 25):
        out["recurrence"][str(dose)] = old["exp2"]["summary"][
            f"{dose}/same_supplier/same_problem"
        ]
    return out


def selection(runs: list[Row], domain: str, n: int) -> Row:
    records: Row = {}
    for run in runs:
        y = np.array(run["labels"])
        arms = [run["arms"][k]["domains"][domain] for k in ("frozen", "explicit")]
        fs, ls = [np.asarray(a["exact30"], bool) for a in arms]
        for label, mask in (
            ("common", fs & ls),
            ("entrants", ls & ~fs),
            ("exits", fs & ~ls),
            ("frozen", fs),
            ("explicit", ls),
        ):
            rec = records.setdefault(
                label, dict(count=0, correct=[0, 0], action_mix=[[0] * n, [0] * n])
            )
            rec["count"] += int(mask.sum())
            for i, a in enumerate(arms):
                p = np.array(a["predictions"])
                rec["correct"][i] += int((p[mask] == y[mask]).sum())
                rec["action_mix"][i] = (
                    np.asarray(rec["action_mix"][i]) + np.bincount(p[mask], minlength=n)
                ).tolist()
    return records


def fresh_cases(seed: int, count: int) -> list[Row]:
    """Independent synthetic mechanism: noisy, category-dependent linear utilities and correlated sensors."""
    law = np.random.default_rng(17013)
    weights = law.normal(size=(4, 6, 4))
    rng = np.random.default_rng(seed)
    z = rng.normal(size=(count, 6))
    z[:, 1] += 0.45 * z[:, 0]
    c = rng.integers(0, 4, count)
    logits = np.einsum("ij,ijk->ik", z, weights[c]) + rng.normal(0, 0.8, (count, 4))
    return [
        dict(
            id=f"fresh-{seed}-{i}",
            c=int(c[i]),
            x=1 / (1 + np.exp(-z[i])),
            y=int(np.argmax(logits[i])),
        )
        for i in range(count)
    ]


def stats(rows: list[Row], shape: tuple[int, ...]) -> tuple[np.ndarray, np.ndarray]:
    counts = np.zeros(shape[:2], int)
    sums = np.zeros(shape)
    for r in rows:
        key = (r["c"], r["y"])
        counts[key] += 1
        sums[key] += r["x"]
    return counts, sums


def centers(count: np.ndarray, sums: np.ndarray, kappa: int) -> np.ndarray:
    # Empty empirical cells have the neutral prior; shrunk cells borrow the training action's pooled mean.
    total = count.sum(0)[:, None]
    prior = np.divide(
        sums.sum(0), total, out=np.full(sums.shape[1:], 0.5), where=total > 0
    )
    denom = count[:, :, None] + kappa
    return np.divide(
        sums + kappa * prior, denom, out=np.full_like(sums, 0.5), where=denom > 0
    )


def predictions(model: Any, rows: list[Row]) -> list[int]:
    # Same argmin and stable tie order as the default ProfileScorer L2 kernel.
    x = np.array([r["x"] for r in rows])
    cat = [r["c"] for r in rows]
    return np.argmin(np.square(x[:, None, :] - model.mu[cat]).sum(2), axis=1).tolist()


def update(
    model: Any, row: Row, issued: tuple, mode: str, counts: np.ndarray, seen: set[str]
) -> list:
    """Apply delayed evidence to its original issuance. IDs count once even if a guard skips training."""
    start = perf_counter_ns()
    c, y = row["c"], row["y"]
    p, _, confidence = issued
    if row["id"] in seen:
        return [
            row["id"],
            p,
            y,
            int(counts[c, y]),
            int(counts[c, y]),
            [],
            "duplicate",
            0,
        ]
    before = model.mu[c].copy()
    n = int(counts[c, y])
    reason = "frozen"
    if mode != "frozen":
        old_decay, old_negative = model.decay, model.eta_neg
        if mode == "no_decay":
            model.decay = 0
        if mode == "half_push":
            model.eta_neg *= 0.5
        try:
            u = model.update(
                row["x"],
                c,
                p,
                p == y,
                gt_action_index=None if p == y or mode == "binary" else y,
                confidence=confidence,
            )
        finally:
            model.decay, model.eta_neg = old_decay, old_negative
        reason = str(u.outcome)
        if reason == "applied" and mode in ("stream_mean", "pull_only", "adaptive"):
            model.mu[c] = before
            step = 1 / (n + 1) if mode == "stream_mean" else model.eta
            if mode == "adaptive" and np.linalg.norm(row["x"] - before[y]) > 0.75:
                step = min(1.0, step * 2)
            model.mu[c, y] = before[y] + step * (row["x"] - before[y])
    seen.add(row["id"])
    # Track admission to the statistical estimate separately from mature receipt IDs.
    if reason in ("applied", "frozen"):
        counts[c, y] += 1
    disp = np.linalg.norm(model.mu[c] - before, axis=1)
    return [
        row["id"],
        p,
        y,
        n,
        int(counts[c, y]),
        [[int(a), float(disp[a])] for a in np.flatnonzero(disp)],
        reason,
        (perf_counter_ns() - start) // 1000,
    ]


def earlier_classifiers(
    history: list[Row], stream: list[Row], panel: list[Row], nc: int, n: int, seed: int
) -> Row:
    rows = history + stream

    def matrix(items: list[Row]) -> np.ndarray:
        return np.stack([np.outer(np.eye(nc)[r["c"]], r["x"]).ravel() for r in items])

    X = matrix(rows)
    y = np.asarray([r["y"] for r in rows])
    test = matrix(panel)
    out = {
        "incremental": r2.logistic(history, stream, panel, nc, n, seed)["predictions"]
    }
    # A contiguous inner training/validation split, fixed learning-rate grid, stable tie break.
    cut = max(1, len(history) * 2 // 3)

    def online(stop: int, rate: float) -> tuple[Any, Any]:
        scaler = StandardScaler()
        model = SGDClassifier(
            loss="log_loss",
            learning_rate="constant",
            eta0=rate,
            random_state=seed,
            shuffle=False,
        )
        for i in range(0, stop, 20):
            chunk = X[i : min(i + 20, stop)]
            if i:
                model.predict(scaler.transform(chunk))
            scaler.partial_fit(chunk)
            xx = scaler.transform(chunk)
            model.partial_fit(xx, y[i : min(i + 20, stop)], classes=np.arange(n))
        return scaler, model

    rates = (0.01, 0.05, 0.2)
    ranks = []
    for rate in rates:
        scaler, model = online(cut, rate)
        ranks.append(
            metrics(
                y[cut : len(history)],
                model.predict(scaler.transform(X[cut : len(history)])),
                n,
            )["macro"]
            if len(history) > cut
            else 0.0
        )
    best = rates[int(np.argmax(ranks))]
    scaler, model = online(len(y), best)
    out["online_standardized"] = model.predict(scaler.transform(test)).tolist()
    for key, xx, xt in (
        ("batch", X, test),
        ("batch_standardized", scaler.transform(X), scaler.transform(test)),
    ):
        out[key] = (
            LogisticRegression(max_iter=1000).fit(xx, y).predict(xt).tolist()
            if len(set(y)) > 1
            else [int(y[0])] * len(panel)
        )
    out["selected_eta"] = best
    return out


def measure(y: list[int], p: list[int], n: int, costly: int) -> Row:
    wrong = np.asarray(p) != y
    return dict(
        predictions=p,
        **metrics(y, p, n),
        weighted_errors=int(wrong.sum() + 4 * (wrong & (np.array(y) == costly)).sum()),
    )


def crossed(
    history: list[Row],
    stream: list[Row],
    panel: list[Row],
    nc: int,
    actions: list[str],
    seed: int,
) -> Row:
    n = len(actions)
    costly = actions.index("escalate") if "escalate" in actions else n - 1
    initial = r1.scorer(nc, actions, len(panel[0]["x"]))
    replay = deepcopy(initial)
    count, sums = stats(history, initial.mu.shape)
    trace: list[list] = []
    seen: set[str] = set()
    observations = np.zeros_like(count)
    for block in r2.batches(history):
        issued = [issue(replay, r) for r in block]
        trace.extend(
            update(replay, r, s, "explicit", observations, seen)
            for r, s in zip(block, issued)
        )
    starts = {"neutral": initial, "history": replay}
    for name, k in (("means", 0), ("shrunk", PLAN["kappa"])):
        model = deepcopy(initial)
        model.mu[:] = centers(count, sums, k)
        starts[name] = model
    restored = deepcopy(starts["means"])
    restored.counts[:] = replay.counts
    starts["restored_counts"] = restored
    out = r2.split_record(seed, panel)
    out.update(
        history=[r["id"] for r in history],
        stream=[r["id"] for r in stream],
        history_trace=trace,
        cell_counts=count.tolist(),
    )
    for init, base in starts.items():
        modes = MODES if init != "restored_counts" else ("frozen", "explicit")
        if init == "means":
            modes += ("half_push", "no_decay", "adaptive")
        for mode in modes:
            model = deepcopy(base)
            # Running means use verified cell support for empirical starts. A neutral start has zero mass;
            # history-replayed centers are a prior of weight n, and shrunken centers have n+kappa mass.
            counts = count.copy() if init != "neutral" else np.zeros_like(count)
            if init == "shrunk":
                counts += PLAN["kappa"]
            seen = set(out["history"])
            audit: list[list] = []
            checkpoints = [predictions(model, panel)]
            for block in r2.batches(stream):
                issued = [issue(model, r) for r in block]
                audit.extend(
                    update(model, r, s, mode, counts, seen)
                    for r, s in zip(block, issued)
                )
                checkpoints.append(predictions(model, panel))
            out["arms"][init + "/" + mode] = dict(
                **measure(out["labels"], checkpoints[-1], n, costly),
                checkpoints=checkpoints,
                audit=audit,
            )
    clf = earlier_classifiers(history, stream, panel, nc, n, seed)
    out["selected_eta"] = clf.pop("selected_eta")
    for key, p in clf.items():
        out["arms"][key] = measure(out["labels"], p, n, costly)
    return out


def sweep(name: str, rows: list[Row], actions: list[str], seeds: range) -> Row:
    result: Row = {}
    nc = max(r["c"] for r in rows) + 1
    splits = [
        (rows[:5000], rows[5000:5100], rows[5500:])
        if name == "fresh"
        else r2.history_split(rows, name, seed)
        for seed in seeds
    ]
    for h in r2.HISTORIES:
        if any(len(pool) < h for pool, _, _ in splits):
            continue
        runs = [
            crossed(pool[-h:] if h else [], stream, panel, nc, actions, seed)
            for seed, (pool, stream, panel) in zip(seeds, splits)
        ]
        pairs = [
            (a, a.split("/")[0] + "/frozen")
            for a in runs[0]["arms"]
            if "/" in a and not a.endswith("/frozen")
        ]
        pairs += [
            ("means/frozen", "history/frozen"),
            ("restored_counts/explicit", "means/explicit"),
            ("means/stream_mean", "online_standardized"),
            ("means/stream_mean", "batch_standardized"),
            ("means/stream_mean", "means/explicit"),
        ]
        result[str(h)] = dict(
            runs=runs,
            comparisons={
                a + " vs " + b: r2.compare(runs, a, b, len(actions)) for a, b in pairs
            },
        )
    return result


def exp1() -> Row:
    output = {}
    for name in ("synthetic", "wine", "nhamcs", "invoice", "fresh"):
        if name == "fresh":
            cases, actions = fresh_cases(PLAN["fresh_seed"], 5900), list(r1.ACTIONS)
        elif name == "invoice":
            cases, actions = r2.invoice_rows(), ["routine", "event"]
        else:
            cases, actions = r1.load_cases(name)
        views = {"native": cases}
        if name == "synthetic":
            texts = {
                r["id"]: r["text"]
                for r in json.loads((ROOT / "synthetic_clinical_200.json").read_bytes())
            }
            for view in (
                "extracted",
                "missing",
                "noisy",
                "ablated",
                "paraphrase",
                "missing_block",
            ):
                tx = texts
                if view in ("ablated", "paraphrase"):
                    tx = {
                        k: v.replace(
                            "critically abnormal",
                            ""
                            if view == "ablated"
                            else "markedly outside normal limits",
                        ).replace(
                            "within reference",
                            "" if view == "ablated" else "inside expected limits",
                        )
                        for k, v in texts.items()
                    }
                data = r2.feature_view(cases, view, tx)
                if view == "missing_block":
                    for row in data:
                        row["x"][[0, 1, 5]] = 0.5
                views[view] = data
        for view, items in views.items():
            print("EXP-1", name, view, flush=True)
            output[f"{name}/{view}"] = sweep(
                name,
                items,
                actions,
                range(
                    1 if name == "fresh" else 5 if name in ("invoice", "nhamcs") else 10
                ),
            )
    return output


def transfer_groups(
    source: str, problem: str, panel: list[Row], held: set[str]
) -> dict[str, list[int]]:
    groups: dict[str, list[int]] = {
        k: []
        for k in (
            "same/same",
            "same/different",
            "different/same",
            "different/different",
            "unseen",
        )
    }
    for i, r in enumerate(panel):
        key = (
            ("same" if source == r["supplier"] else "different")
            + "/"
            + ("same" if problem == r["problem"] else "different")
        )
        groups[key].append(i)
        if r["supplier"] in held:
            groups["unseen"].append(i)
    return groups


def recurrence() -> Row:
    rows = r2.invoice_rows()
    cats = sorted({r["problem"] for r in rows})
    for r in rows:
        r["c"] = cats.index(r["problem"])
    suppliers = sorted({r["supplier"] for r in rows})
    panels = []
    anchors = []
    for seed in range(5):
        held = set(np.random.default_rng(311 + seed).permutation(suppliers)[:2])
        warm = [r for r in rows if r["date"] < "2026-04" and r["supplier"] not in held]
        train = [
            r
            for r in rows
            if "2026-04" <= r["date"] < "2026-10" and r["supplier"] not in held
        ]
        panel = [r for r in rows if r["date"] >= "2026-10"]
        base = r2.learn(r1.scorer(len(cats), ["routine", "event"], 6), warm)
        frozen = np.asarray(predictions(base, panel))
        yp = np.array([r["y"] for r in panel])
        panels.append(
            dict(
                seed=seed,
                warm=[r["id"] for r in warm],
                held=sorted(held),
                panel=[r["id"] for r in panel],
                labels=yp.tolist(),
                suppliers=[r["supplier"] for r in panel],
                problems=[r["problem"] for r in panel],
                frozen=frozen.tolist(),
            )
        )
        for supplier, problem in sorted({(r["supplier"], r["problem"]) for r in train}):
            category = cats.index(problem)
            earlier = [r["y"] for r in warm if r["c"] == category]
            rate = (sum(earlier) + 1) / (len(earlier) + 2)
            local = deepcopy(base)
            source = [
                r for r in train if (r["supplier"], r["problem"]) == (supplier, problem)
            ]
            pairs = np.array(
                [r["supplier"] == supplier and r["problem"] == problem for r in panel]
            )
            same_supplier = np.array([r["supplier"] == supplier for r in panel])
            groups = transfer_groups(supplier, problem, panel, held)
            votes: Counter = Counter()
            errors: Counter = Counter()
            log = []
            checks = {}
            for block in r2.batches(source):
                control = [issue(base, r)[0] for r in block]
                scores = [issue(local, r) for r in block]
                for i, (r, p, s) in enumerate(zip(block, control, scores)):
                    y = r["y"]
                    votes[y] += 1
                    log.append([r["id"], p, s[0], y])
                    r1.feedback(local, r, s, "explicit", Counter())
                    if p == y:
                        continue
                    errors[y] += 1
                    dose = sum(errors.values())
                    if dose not in (1, 5, 10, 25):
                        continue
                    prob = np.array(
                        [
                            local.score(x["x"], category_index=x["c"]).probabilities[1]
                            for x in panel
                        ]
                    )
                    baseprob = np.array(
                        [
                            base.score(x["x"], category_index=x["c"]).probabilities[1]
                            for x in panel
                        ]
                    )
                    estimate = (votes[1] + PLAN["pair_strength"] * rate) / (
                        len(log) + PLAN["pair_strength"]
                    )
                    residual = (
                        np.clip(
                            estimate - rate, -PLAN["residual_cap"], PLAN["residual_cap"]
                        )
                        if len(log) >= PLAN["pair_minimum"]
                        else 0.0
                    )
                    guess = dict(
                        frozen=frozen,
                        category=(prob > 0.5),
                        correction_lookup=np.where(
                            pairs, errors[1] > errors[0], frozen
                        ),
                        pair_estimate=np.where(
                            pairs,
                            estimate > 0.5
                            if len(log) >= PLAN["pair_minimum"]
                            else rate > 0.5,
                            frozen,
                        ),
                        entity_memory=(baseprob + same_supplier * residual > 0.5),
                        combined=(prob + pairs * residual > 0.5),
                    )
                    checks[str(dose)] = dict(
                        reviewed=len(log),
                        pending=len(block) - i - 1,
                        issued=len(log) + len(block) - i - 1,
                        confirmations=len(log) - dose,
                        verified_actions=dict(votes),
                        category_prior=rate,
                        pair_estimate=estimate,
                        predictions={
                            a: pred.astype(int).tolist() for a, pred in guess.items()
                        },
                    )
            anchors.append(
                dict(
                    seed=seed,
                    supplier=supplier,
                    problem=problem,
                    groups=groups,
                    trace=log,
                    checkpoints=checks,
                )
            )
    summary: Row = {}
    for pop in ("all", "matched"):
        for dose in (1, 5, 10, 25):
            eligible = [
                a
                for a in anchors
                if str(dose) in a["checkpoints"]
                and (pop == "all" or "25" in a["checkpoints"])
            ]
            for group in (
                "same/same",
                "same/different",
                "different/same",
                "different/different",
                "unseen",
            ):
                ids: list[str] = []
                sup: list[str] = []
                labels: list[int] = []
                guesses: dict[str, list[int]] = {}
                nr = 0
                pending = 0
                for a in eligible:
                    pp = panels[a["seed"]]
                    idx = a["groups"][group]
                    point = a["checkpoints"][str(dose)]
                    if not idx:
                        continue
                    nr += point["reviewed"]
                    pending += point["pending"]
                    ids.extend(pp["panel"][i] for i in idx)
                    sup.extend(pp["suppliers"][i] for i in idx)
                    labels.extend(pp["labels"][i] for i in idx)
                    for arm, pr in point["predictions"].items():
                        guesses.setdefault(arm, []).extend(pr[i] for i in idx)
                yv = np.array(labels)
                summaries = {}
                for arm, pr in guesses.items():
                    wrong = np.asarray(pr) != yv
                    before = np.asarray(guesses["frozen"]) != yv
                    d = r2.cluster_draws(
                        sup,
                        np.column_stack(
                            [before.astype(int) - wrong, np.ones(len(sup))]
                        ),
                    )
                    ci = (
                        r2.interval(1000 * d[:, 0] / d[:, 1])
                        if len(set(sup)) > 1
                        else [1000 * d[0, 0] / d[0, 1], None, None]
                    )
                    summaries[arm] = dict(
                        net_per_1000=ci,
                        fixed=int((before & ~wrong).sum()),
                        new_errors=int((wrong & ~before).sum()),
                        missed_event=int((wrong & (yv == 1)).sum()),
                        **metrics(labels, pr, 2),
                    )
                summary[f"{pop}/{dose}/{group}"] = dict(
                    eligible_anchors=len(eligible),
                    reviews_across_contributing_anchors=nr,
                    pending=pending,
                    unique_invoices=len(set(ids)),
                    appearances=len(ids),
                    suppliers=len(set(sup)),
                    arms=summaries,
                )
    return dict(
        anchors=anchors,
        panels=panels,
        summary=summary,
        trace_columns=["invoice", "frozen", "issued_category", "verified_proxy_action"],
    )


def gate_trial() -> Row:
    issued: list[r2.Issuance] = []
    finals = {}
    rows: list[Row] = []
    clock = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for t in range(380):
        # Delayed outcomes remain absent from finals until maturity. Same category throughout.
        for row in rows[max(0, t - 21) :]:
            if row["due"] == t:
                finals[UUID(int=row["t"] + 1)] = (
                    "CONFIRM" if row["correct"] else "OVERRIDE"
                )
        g = r2.category_gate("one", issued, finals)
        admin = not (110 <= t < 120)
        permission = r2.autonomy(
            g, round((g.q or 0) * g.verified), admin_act_enabled=admin
        )
        correct = t < 140 or t >= 200 or t % 2 == 0
        rows.append(
            dict(
                t=t,
                admin=admin,
                gate=g.status,
                permission=permission,
                verified=g.verified,
                quality=g.q,
                correct=correct,
                due=t + (20 if 120 <= t < 200 else 1),
                simulated_completion=permission == "ACT",
            )
        )
        issued.append(r2.Issuance(UUID(int=t + 1), "one", clock + timedelta(seconds=t)))
    return dict(
        rows=rows,
        grant=next(r["t"] for r in rows if r["permission"] == "ACT"),
        admin_revoke=rows[110]["permission"],
        deterioration_revoke=next(
            r["t"] for r in rows[140:] if r["permission"] != "ACT"
        ),
        recovery=next(r["t"] for r in rows[200:] if r["permission"] == "ACT"),
        simulated_errors_while_authorized=sum(
            r["simulated_completion"] and not r["correct"] for r in rows
        ),
    )


def automation(old: Row) -> Row:
    # Independent generator and previously unused IDs. Partition pseudo-time before observing labels.
    cases = fresh_cases(20261214, 3200)
    model = r1.scorer(4, r1.ACTIONS, 6)
    history, stream, cal, panel = (
        cases[:600],
        cases[600:1000],
        cases[1000:2400],
        cases[2400:],
    )
    base = r2.learn(model, history)
    records: Row = {}
    summary: Row = {}
    costly = 2
    for name in ("frozen", "explicit"):
        model = deepcopy(base) if name == "frozen" else r2.learn(deepcopy(base), stream)
        cs = [issue(model, r) for r in cal]
        cp = np.array([s[0] for s in cs])
        cg = np.array([s[1] for s in cs])
        cy = np.array([r["y"] for r in cal])
        states, perm = r2.shadow_path(cal, cp, panel)
        limits = {
            f"{mode}/{target}": r2.fit_limits(
                cp, cg, cy, costly, 4, target, mode == "per_action"
            )
            for mode in ("pooled", "per_action")
            for target in r2.TARGETS
        }
        data: Row = dict(
            gate=states,
            permission=perm,
            limits=limits,
            cal_predictions=cp.tolist(),
            cal_gap=cg.tolist(),
            domains={},
        )
        for domain in ("before", "after"):
            scores = [
                issue(
                    model,
                    r
                    if domain == "before"
                    else dict(r, x=np.r_[min(1.0, r["x"][0] + 0.3), r["x"][1:]]),
                )
                for r in panel
            ]
            p = np.array([s[0] for s in scores])
            g = np.array([s[1] for s in scores])
            y = np.array([r["y"] for r in panel])
            exact = np.zeros(len(p), bool)
            exact[np.argsort(-g, kind="stable")[: round(0.3 * len(p))]] = True
            data["domains"][domain] = dict(
                predictions=p.tolist(), gaps=g.tolist(), exact30=exact.tolist()
            )
            for key, cuts in limits.items():
                target = float(key.split("/")[1])
                supported = np.array([cuts[i] is not None for i in p])
                sel = g >= [cuts[i] if cuts[i] is not None else np.inf for i in p]
                auto = sel & (np.array(perm) == "ACT")
                wrong = y != p
                d = r2.cluster_draws(
                    [r["id"] for r in panel],
                    np.column_stack(
                        [sel, sel & wrong, sel & wrong & (y == costly), np.ones(len(p))]
                    ),
                )
                summary[f"{name}/{domain}/{key}"] = dict(
                    coverage=r2.interval(d[:, 0] / d[:, 3]),
                    accuracy=r2.interval(1 - r2.ratio(d[:, 1], d[:, 0])),
                    costly_rate=r2.interval(r2.ratio(d[:, 2], d[:, 0])),
                    breach=bool(
                        sel.any()
                        and (
                            (sel & wrong).sum() > sel.sum() * (1 - target) + 1e-9
                            or (sel & wrong & (y == costly)).sum() > 0.05 * sel.sum()
                        )
                    ),
                    support=np.bincount(cp, minlength=4).tolist(),
                    selected=int(sel.sum()),
                    eligible=int(auto.sum()),
                    simulated_completed=int(auto.sum()),
                    simulated_errors=int((auto & wrong).sum()),
                    referred=int((supported & ~auto).sum()),
                    abstained=int((~supported).sum()),
                    action_mix=np.bincount(p[sel], minlength=4).tolist(),
                )
        records[name] = data
    return dict(
        history=[r["id"] for r in history],
        stream=[r["id"] for r in stream],
        calibration=[r["id"] for r in cal],
        panel=[r["id"] for r in panel],
        labels=[r["y"] for r in panel],
        arms=records,
        summary=summary,
        membership={
            domain: selection(
                [dict(labels=[r["y"] for r in panel], arms=records)], domain, 4
            )
            for domain in ("before", "after")
        },
        archived_risk=old["exp4"]["synthetic"]["summary"],
        policy_trial=gate_trial(),
    )


def replay_geometry(model: Any, row: Row) -> None:
    """Replay can change optimizer geometry but cannot append to the evidence window."""
    trial = deepcopy(model)
    r1.feedback(trial, row, issue(model, row), "explicit", Counter())
    model.prototypes[:] = trial.prototypes
    model.counts[:] = trial.counts


def protections() -> Row:
    cases, actions = r1.load_cases("nhamcs")
    esc = actions.index("escalate")
    out = {}
    for h in (50, 100, 250, 500):
        runs = []
        for seed in range(5):
            pool, stream, panel = r2.history_split(cases, "nhamcs", seed)
            hist = pool[-h:]
            guard = pool[:100]
            base = r2.learn(r2.make_model(cases, actions, "nhamcs"), hist)
            run = r2.split_record(seed, panel)
            run.update(
                history=[r["id"] for r in hist],
                stream=[r["id"] for r in stream],
                guard=[r["id"] for r in guard],
            )
            for mode in (
                "explicit",
                "replay",
                "bounded",
                "class_protection",
                "rollback",
            ):
                model = deepcopy(base)
                rejected = 0
                if mode in ("class_protection", "rollback"):
                    for block in r2.batches(stream):
                        trial = r2.learn(deepcopy(model), block)
                        a, b = [
                            r2.evaluate(m, guard, len(actions)) for m in (model, trial)
                        ]
                        ok = (
                            b["macro"] >= a["macro"]
                            if mode == "rollback"
                            else (
                                a["per_action"][esc] is not None
                                and b["per_action"][esc] >= a["per_action"][esc] - 0.05
                            )
                        )
                        if ok:
                            model = trial
                        else:
                            rejected += 1
                elif mode == "replay":
                    previous: list[Row] = []
                    for block in r2.batches(stream):
                        model = r2.learn(model, block)
                        for action in sorted({r["y"] for r in previous}):
                            pool_action = [r for r in previous if r["y"] == action]
                            replay_geometry(
                                model,
                                pool_action[
                                    (len(previous) // 20 - 1) % len(pool_action)
                                ],
                            )
                        previous.extend(block)
                    assert model.decision_count == len(hist) + len(stream)
                else:
                    model = r2.learn(model, stream, mode)
                replayed = (
                    sum(
                        len({r["y"] for r in stream[:i]})
                        for i in range(20, len(stream), 20)
                    )
                    if mode == "replay"
                    else 0
                )
                run["arms"][mode] = dict(
                    **r2.evaluate(model, panel, len(actions)),
                    rejected_batches=rejected,
                    fresh_verified=len(hist) + len(stream),
                    guard_labels=len(guard),
                    replayed=replayed,
                )
            runs.append(run)
        out[str(h)] = dict(
            runs=runs,
            comparisons={
                a: r2.compare(runs, a, "explicit", len(actions))
                for a in runs[0]["arms"]
                if a != "explicit"
            },
        )
    return out


def review(old: Row) -> Row:
    result = {}
    for name in ("synthetic", "nhamcs", "wine", "fresh"):
        if name == "fresh":
            cases = fresh_cases(98712, 500)
            actions = list(r1.ACTIONS)
            # Reuse the five prespecified Round 2 policies; fresh generator IDs never occur in development.
            obj = r2.review_experiment(cases, actions, "fresh")
        else:
            obj = old["exp3"][name]
            actions = old["actions"][name]
        runs = obj["runs"]
        table = {}
        for b in r2.BUDGETS:
            for strategy in r2.STRATEGIES:
                k = f"{strategy}_{b}"
                base = obj["summary"][k]
                a = r2.compare(runs, k, "initial", len(actions))
                f = base["vs_full"]
                y = np.concatenate([r["labels"] for r in runs])
                p = np.concatenate([r["arms"][k]["predictions"] for r in runs])
                one = np.eye(len(actions))[y]
                d = r2.cluster_draws(
                    [i for r in runs for i in r["clusters"]],
                    np.column_stack([one * (y == p)[:, None], one]),
                )
                recalls = [
                    r2.interval(v)
                    for v in r2.ratio(d[:, : len(actions)], d[:, len(actions) :]).T
                ]
                checks = [
                    (bounds, -margin)
                    for cmp in (a, f)
                    for bounds, margin in [
                        (cmp["macro_pp"], 2),
                        *((z, 5) for z in cmp["per_action_pp"]),
                    ]
                ]
                checks.extend((z, PLAN["absolute_action_floor"]) for z in recalls)
                status = (
                    "supported"
                    if all(z[1] is not None and z[1] >= floor for z, floor in checks)
                    else (
                        "contradicted"
                        if any(z[2] is not None and z[2] < floor for z, floor in checks)
                        else "inconclusive"
                    )
                )
                table[k] = dict(
                    vs_initial=a,
                    vs_full=f,
                    vs_random=base["vs_random"],
                    recalls=recalls,
                    status=status,
                    total_reviews=base["mean_reviews_including_init"],
                )
        result[name] = dict(table=table, runs=runs)
    return result


def drift() -> Row:
    out: Row = {}
    for kind in ("feature", "rule"):
        runs = []
        for seed in range(5):
            rows = fresh_cases(63200 + seed, 1800)
            warm, retention, stream = rows[:200], rows[200:400], rows[400:]
            model = r1.scorer(4, r1.ACTIONS, 6)
            count, sums = stats(warm, model.mu.shape)
            model.mu[:] = centers(count, sums, 0)
            arms = {}
            labels: list[int] = []
            for mode in ("frozen", "explicit", "stream_mean"):
                learner = deepcopy(model)
                counts = count.copy()
                seen = {r["id"] for r in warm}
                windows = []
                pred = []
                labels = []
                pending: list[list] = []
                for i, block in enumerate(r2.batches(stream)):
                    if 20 <= i < 50:
                        if kind == "feature":
                            block = [
                                dict(
                                    r, x=np.r_[1 - r["x"][0], 1 - r["x"][1], r["x"][2:]]
                                )
                                for r in block
                            ]
                        else:
                            block = [dict(r, y=(r["y"] + 1) % 4) for r in block]
                    if len(pending) >= PLAN["delay_batches"]:
                        for r, issued in pending.pop(0):
                            update(learner, r, issued, mode, counts, seen)
                    scores = [issue(learner, r) for r in block]
                    p = [s[0] for s in scores]
                    y = [r["y"] for r in block]
                    pending.append(list(zip(block, scores)))
                    pred.extend(p)
                    labels.extend(y)
                    windows.append(
                        dict(
                            accuracy=float(np.mean(np.asarray(p) == y)),
                            costly_misses=int(
                                ((np.asarray(p) != y) & (np.array(y) == 2)).sum()
                            ),
                            fresh_mature=len(seen) - len(warm),
                            retention=float(
                                np.mean(
                                    np.array(predictions(learner, retention))
                                    == [r["y"] for r in retention]
                                )
                            ),
                        )
                    )
                floor = (
                    np.mean([w["accuracy"] for w in windows[:20]])
                    * PLAN["recovery_fraction"]
                )
                recovery = {}
                for segment, lo, hi in (("shift", 20, 50), ("return", 50, 70)):
                    end = next(
                        (
                            j
                            for j in range(lo + 2, hi)
                            if all(
                                v["accuracy"] >= floor for v in windows[j - 2 : j + 1]
                            )
                        ),
                        None,
                    )
                    recovery[segment] = dict(
                        elapsed_cases=None if end is None else (end + 1 - lo) * 20,
                        matured_labels=None
                        if end is None
                        else windows[end]["fresh_mature"]
                        - windows[lo - 1]["fresh_mature"],
                    )
                arms[mode] = dict(
                    **measure(labels, pred, 4, 2),
                    windows=windows,
                    recovery=recovery,
                    floor=floor,
                )
            runs.append(
                dict(
                    seed=seed,
                    history=[r["id"] for r in warm],
                    retention_ids=[r["id"] for r in retention],
                    panel=[r["id"] for r in stream],
                    clusters=[r["id"] for r in stream],
                    labels=labels,
                    arms=arms,
                )
            )
        out[kind] = dict(
            runs=runs,
            comparisons={
                m: r2.compare(runs, m, "frozen", 4) for m in ("explicit", "stream_mean")
            },
        )
    return out


def enrich(report: Row) -> None:
    claims: list[Row] = []

    def claim(
        label: str, bounds: list, scope: str, disposition: str = "publish"
    ) -> None:
        claims.append(
            dict(
                claim=label,
                interval=bounds,
                scope=scope,
                verdict=r2.verdict(bounds),
                decision=disposition,
            )
        )

    for dataset, sizes in report["exp1"].items():
        for size, g in sizes.items():
            runs = g["runs"]
            n = len(runs[0]["arms"]["means/frozen"]["confusion"])
            for a, b in (
                ("means/adaptive", "means/pull_only"),
                ("means/half_push", "means/explicit"),
                ("means/no_decay", "means/explicit"),
            ):
                g["comparisons"][a + " vs " + b] = r2.compare(runs, a, b, n)
            for r in runs:
                assert not (
                    set(r["history"]) & set(r["panel"])
                    or set(r["stream"]) & set(r["panel"])
                )
            for arm in runs[0]["arms"]:
                if "/" not in arm:
                    continue
                for comparator in ("online_standardized", "batch_standardized"):
                    key = arm + " vs " + comparator
                    if key not in g["comparisons"]:
                        g["comparisons"][key] = r2.compare(runs, arm, comparator, n)
            if dataset == "synthetic/extracted" and size == "100":
                for key in (
                    "means/frozen vs history/frozen",
                    "means/explicit vs means/frozen",
                    "means/stream_mean vs means/frozen",
                ):
                    claim(
                        key,
                        g["comparisons"][key]["macro_pp"],
                        "Synthetic text, inspected splits, 100 history; macro pp",
                    )
    fresh = report["exp1"]["fresh/native"]["100"]
    runs = fresh["runs"]
    truth = np.concatenate([r["labels"] for r in runs])
    predicted = np.concatenate(
        [r["arms"]["means/stream_mean"]["predictions"] for r in runs]
    )
    one_hot = np.eye(4)[truth]
    draws = r2.cluster_draws(
        [i for r in runs for i in r["clusters"]],
        np.column_stack([one_hot * (predicted == truth)[:, None], one_hot]),
    )
    absolute = [r2.interval(v) for v in r2.ratio(draws[:, :4], draws[:, 4:]).T]
    matched = fresh["comparisons"]["means/stream_mean vs batch_standardized"]
    report["promotion_check"] = dict(
        absolute_recalls=absolute,
        matched=matched,
        clears_absolute_floors=all(
            x[1] is not None and x[1] >= PLAN["absolute_action_floor"] for x in absolute
        ),
        clears_relative_floors=all(
            x[1] is not None and x[1] >= -PLAN["action_margin_pp"]
            for x in matched["per_action_pp"]
        ),
        beats_matched_batch=matched["macro_pp"][1] > 0,
    )
    for key in (
        "means/frozen vs history/frozen",
        "means/explicit vs means/frozen",
        "means/explicit vs batch_standardized",
        "means/stream_mean vs means/frozen",
        "means/stream_mean vs online_standardized",
        "means/stream_mean vs batch_standardized",
    ):
        claim(
            key,
            fresh["comparisons"][key]["macro_pp"],
            "Fresh generator, 100 history; macro pp",
        )
    p = report["protections"]["500"]["comparisons"]["replay"]["per_action_pp"][1]
    claim(
        "Replay improves escalation recall over unchanged explicit GLVQ",
        p,
        "NHAMCS, 500 history; pp",
    )
    claim(
        "5% uncertainty reviews improve macro recall over equal-cost random",
        report["corrected"]["reviews"]["nhamcs"]["summary"]["vs_random"]["macro_pp"],
        "NHAMCS; pp",
        "hold",
    )
    for arm, comparator in (("combined", "frozen"), ("category", "frozen")):
        g = report["recurrence"]["summary"]["matched/25/unseen"]
        if arm in g["arms"]:
            claim(
                f"{arm} reduces errors vs {comparator} on held-out suppliers",
                g["arms"][arm]["net_per_1000"],
                "Simulated invoice flags; errors avoided/1,000",
            )
    for k in ("category", "pair_estimate", "combined"):
        row = report["recurrence"]["summary"]["matched/25/same/same"]["arms"][k]
        claim(
            f"{k} reduces errors on the same supplier/problem vs frozen",
            row["net_per_1000"],
            "Simulated invoice flags; errors avoided/1,000",
        )
    for kind, group in report["drift"].items():
        claim(
            "Explicit feedback improves macro recall over frozen",
            group["comparisons"]["explicit"]["macro_pp"],
            f"Independent synthetic {kind} drift, all three phases; macro pp",
        )
    for label in (
        "Customer impact or actual labor savings",
        "Real autonomous safety",
        "Verified invoice resolutions",
        "Recorded application comparator",
        "5,000 historical cases on supplied observational datasets",
    ):
        claims.append(
            dict(
                claim=label,
                scope="Operational deployment",
                interval=None,
                verdict="untested",
                decision="hold",
            )
        )
    report["claims"] = claims
    auto = report["automation"]
    for domain in ("before", "after"):
        for target in r2.TARGETS:
            for arm in ("explicit", "frozen"):
                data = auto["arms"][arm]
                state = data["domains"][domain]
                p = np.asarray(state["predictions"])
                y = np.array(auto["labels"])
                masks = []
                for method in ("per_action", "pooled"):
                    cuts = data["limits"][f"{method}/{target}"]
                    masks.append(
                        np.array(
                            [
                                cuts[a] is not None and gap >= cuts[a]
                                for a, gap in zip(p, state["gaps"])
                            ],
                            int,
                        )
                    )
                selected_action, selected_pool = masks
                d = r2.cluster_draws(
                    auto["panel"],
                    np.column_stack(
                        [
                            selected_action,
                            selected_pool,
                            selected_action * (p == y),
                            selected_pool * (p == y),
                            np.ones(len(y)),
                        ]
                    ),
                )
                auto["summary"][f"{arm}/{domain}/calibration_delta/{target}"] = dict(
                    coverage_pp=r2.interval(100 * (d[:, 0] - d[:, 1]) / d[:, 4]),
                    accuracy_pp=r2.interval(
                        100 * (r2.ratio(d[:, 2], d[:, 0]) - r2.ratio(d[:, 3], d[:, 1]))
                    ),
                )
    report["recommendation"] = (
        "Hold production changes. Keep category/action means and streaming verified means as simple experimental comparators. Require fresh operational evidence, positive gain over matched alternatives, and action-level protections before promotion."
    )


def figures(j: Row) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.4))
    for ax, key, title in zip(
        axes,
        ("synthetic/extracted", "fresh/native"),
        ("Template text (exploratory)", "Independent synthetic generator"),
    ):
        runs = j["exp1"][key]["100"]["runs"]
        for arm in (
            "history/explicit",
            "means/frozen",
            "means/explicit",
            "means/stream_mean",
        ):
            checkpoints = len(runs[0]["arms"][arm]["checkpoints"])
            y = np.concatenate([r["labels"] for r in runs])
            ys = [
                100
                * metrics(
                    y,
                    np.concatenate([r["arms"][arm]["checkpoints"][i] for r in runs]),
                    4,
                )["macro"]
                for i in range(checkpoints)
            ]
            ax.plot(np.arange(checkpoints) * 20, ys, "o-", label=arm)
        ax.set(
            title=title,
            xlabel="Verified cases after 100-case history",
            ylabel="Macro recall (%)",
        )
        ax.legend(fontsize=8)
    save(fig, "learning_by_batch")
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.5))
    for ax, domain in zip(axes, ("before", "after")):
        for arm in ("frozen", "explicit"):
            for method in ("pooled", "per_action"):
                rows = [
                    j["automation"]["summary"][f"{arm}/{domain}/{method}/{t}"]
                    for t in r2.TARGETS
                ]
                pts = [
                    (100 * r["coverage"][0], 100 * (1 - r["accuracy"][0]))
                    for r in rows
                    if r["accuracy"][0] is not None
                ]
                if pts:
                    ax.plot(*zip(*pts), marker="o", label=f"{arm}, {method}")
        ax.set(
            title=f"Fresh generator · {domain} shift",
            xlabel="Candidate coverage (%)",
            ylabel="Error among selected (%)",
        )
        ax.legend(fontsize=8)
    save(fig, "risk_coverage")
    fig, axes = plt.subplots(1, 3, figsize=(14, 4))
    for ax, name in zip(axes, ("nhamcs", "wine", "fresh")):
        for strategy in r2.STRATEGIES:
            budget_points = [
                j["review"][name]["table"][f"{strategy}_{b}"] for b in r2.BUDGETS
            ]
            ax.plot(
                [p["total_reviews"] for p in budget_points],
                [p["vs_initial"]["macro_pp"][0] for p in budget_points],
                marker=".",
                label=strategy,
            )
        ax.set(
            title=name,
            xlabel="Total reviews including initialization",
            ylabel="Macro recall vs initial (pp)",
        )
        ax.legend(fontsize=7)
    save(fig, "review_budget")
    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    for ax, kind in zip(axes, ("feature", "rule")):
        ax.axvspan(400, 1000, color="#e6e6e6", label="Shifted regime")
        for m in ("frozen", "explicit", "stream_mean"):
            curves = [
                [w["accuracy"] for w in r["arms"][m]["windows"]]
                for r in j["drift"][kind]["runs"]
            ]
            ax.plot(
                np.arange(1, len(curves[0]) + 1) * 20,
                100 * np.mean(curves, axis=0),
                label=m,
            )
        ax.set(
            title=f"{kind.capitalize()} shift and return",
            xlabel="Issued cases",
            ylabel="20-case accuracy (%)",
        )
        ax.legend(fontsize=8)
    save(fig, "drift_recovery")


def save(fig: Any, key: str) -> None:
    fig.tight_layout()
    fig.savefig(ROOT / f"exp_rgi_round3_{key}.png", dpi=150)
    plt.close(fig)


def fmt(values: list) -> str:
    return " / ".join("unavailable" if v is None else f"{v:.2f}" for v in values)


def summary(j: Row) -> str:
    c = j["corrected"]
    lines = [
        "# RGI Round 3 — corrected v3 analysis",
        "",
        "The archived clinical and wine partitions use simulated chronology. The invoice outcomes are simulated event flags. Fresh tests use an independent synthetic generator. Intervals are paired 95% percentile bootstraps clustered by case or target supplier, conditional on the fitted arms. Repeated seed appearances stay together. Small supplier counts limit generalization.",
        "",
        "## Corrected Round 2 comparisons",
        "",
        "Mean split macro recall on 40 initialization cases, five 20-case batches and 60 held out. Comparisons within a row isolate continued learning.",
        "",
        "| Initialization | Frozen / verdict / explicit (%) | Explicit minus frozen (pp, estimate / lower / upper) | Explicit minus verdict |",
        "|---|---|---|---|",
    ]
    for name, row in c["reference"].items():
        lines.append(
            f"| {name} | {fmt(row['percent'])} | {fmt(row['within']['explicit-frozen']['macro_pp'])} | {fmt(row['within']['explicit-binary']['macro_pp'])} |"
        )
    lines += [
        "",
        "The separate history sweep uses pooled macro recall. The zero-history frozen scorer always chose the first action. Positive errors avoided means fewer errors with explicit feedback.",
        "",
        "| Dataset / view / history | Frozen / verdict / explicit / incremental logistic (%) | Explicit minus frozen (pp, 95% CI) | Errors avoided per 1,000 (95% CI) | Explicit minus verdict (pp, 95% CI) |",
        "|---|---|---|---|---|",
    ]
    for k, r in c["history"].items():
        lines.append(
            f"| {k} | {fmt([r['percent'][a] for a in ('frozen','binary','explicit','logistic')])} | {fmt(r['comparisons']['explicit-frozen']['macro_pp'])} | {fmt(r['comparisons']['explicit-frozen']['net_errors_avoided_per_1000'])} | {fmt(r['comparisons']['explicit-binary']['macro_pp'])} |"
        )
    lines += [
        "",
        "The invoice history-1,000 comparison has seven target supplier clusters. The results establish neither a universal history threshold nor a general ceiling on feature extraction.",
        "",
        "## Initialization and continuation",
        "",
        "Macro recall after 100 history cases. The first and second columns freeze the scorer immediately. The remaining learner columns use the identical subsequent stream.",
        "",
        "| Dataset / features | History replay, frozen | Means, frozen | Means + verdict | Means + explicit | Running mean | Standardized online | Batch / standardized batch |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for key, g in j["exp1"].items():
        if "100" not in g:
            continue
        runs = g["100"]["runs"]
        n = len(runs[0]["arms"]["means/frozen"]["confusion"])
        vals = [
            100 * pooled(runs, m, n)["macro"]
            for m in (
                "history/frozen",
                "means/frozen",
                "means/binary",
                "means/explicit",
                "means/stream_mean",
                "online_standardized",
                "batch",
                "batch_standardized",
            )
        ]
        lines.append(
            "| "
            + key
            + " | "
            + " | ".join(f"{v:.2f}" for v in vals[:6])
            + " | "
            + fmt(vals[6:])
            + " |"
        )
    lines += [
        "",
        "Neutral, replayed, empirical and shrunken starts were cloned. Kappa is four action-pooled training pseudo-observations. Empty unsubshrunk cells use 0.5. The counter ablation copies only native step counters into a fresh empirical scorer. The crossed experiment uses one ProfileScorer prototype per cell for comparability. The NHAMCS protection experiment retains the historical GLVQ scorer. All sweeps share future panels across feasible budgets. The independent generator alone supplies 5,000 historical rows.",
        "",
        "Ablation removes the two literal lab cues. The synonym replacement is deliberately unrecognized by the fixed extractor. Both therefore neutralize the same feature on those rows. The missing-block view removes vital signs, lab and concern together. These remain template sensitivity tests.",
        "",
        "## Selection, permission and completion",
        "",
        "Archived top-30% membership. The after-shift panel perturbs the first factor and supplies no new labels.",
        "",
        "| Domain | Frozen correct / selected | Explicit correct / selected | Shared | Net correct on shared | Net correct from entries/exits | Explicit action mix in archived order |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    for dom in ("before", "after"):
        s = c["selection"]["synthetic/" + dom]
        f, e = s["frozen"], s["explicit"]
        lines.append(
            f"| {dom} | {f['correct'][0]}/{f['count']} | {e['correct'][1]}/{e['count']} | {s['common']['count']} | {s['common']['correct'][1]-s['common']['correct'][0]} | {s['entrants']['correct'][1]-s['exits']['correct'][0]} | {e['action_mix'][1]} |"
        )
    lines += [
        "",
        "Archived action order is discharge, monitor, escalate, refer_specialist. Each synthetic arm had 600 OPEN and 600 SHADOW decisions. Synthetic calibration and training together provided 35 earlier decisions per category. Learned wine had 600 OPEN and 600 PROPOSE. No archived arm reached ACT. NHAMCS has one pooled category.",
        "",
        "| Explicit, after shift, 80% target | Method | Coverage (%) | Selected accuracy (%) | Splits breaching / total |",
        "|---|---|---:|---:|---|",
    ]
    for method in ("pooled", "per_action"):
        a = j["automation"]["archived_risk"][f"after/{method}_0.8/explicit"]
        b = j["automation"]["summary"][f"explicit/after/{method}/0.8"]
        for name, r, breach in (
            (
                "Archived",
                a,
                str(sum(x[1] == "candidate" for x in a["breaches"])) + "/10",
            ),
            ("Fresh", b, str(int(b["breach"])) + "/1"),
        ):
            lines.append(
                f"| {name} | {method} | {100*r['coverage'][0]:.2f} | {fmt([100*r['accuracy'][0] if r['accuracy'][0] is not None else None])} | {breach} |"
            )
    trial = j["automation"]["policy_trial"]
    lines += [
        "",
        f"In the controlled authorization trial (zero-based issuance indices), ACT began at {trial['grant']}. Disabling admin authorization gave {trial['admin_revoke']}. Deterioration revoked ACT at {trial['deterioration_revoke']} and recovery restored it at {trial['recovery']}. There were {trial['simulated_errors_while_authorized']} simulated errors while authorized. No real case was completed.",
        "",
        "## Recurrence",
        "",
        "The archived correction-only lookup fixed 293 and introduced 1,064 errors at each dose on 1,360 appearances of 364 invoices, three suppliers and one problem type. Round 3 uses every reviewed action and reserves two entire suppliers per split. The unseen cohort overlaps the different-supplier cells. All-eligible and dose-matched denominators, confirmations and pending decisions are in the JSON.",
        "",
        "| Matched at 25, unseen suppliers | Fixed | Introduced | Net benefit per 1,000 (95% CI) | Costly misses |",
        "|---|---:|---:|---|---:|",
    ]
    rec = j["recurrence"]["summary"]["matched/25/unseen"]
    for arm, v in rec["arms"].items():
        lines.append(
            f"| {arm} | {v['fixed']} | {v['new_errors']} | {fmt(v['net_per_1000'])} | {v['missed_event']} |"
        )
    lines += [
        "",
        f"Unseen cohort: {rec['unique_invoices']} unique invoices, {rec['suppliers']} suppliers, {rec['appearances']} appearances. A combined-minus-frozen benefit on unseen suppliers can come entirely from category learning. Scoped pair memory has no opportunity to act on an unknown supplier.",
        "",
        "## Review budgets, escalation and drift",
        "",
        "| Archive | Initial / full / uncertainty / equal-cost random macro (%) | Uncertainty minus random (pp, 95% CI) | Reviews including initialization |",
        "|---|---|---|---|",
    ]
    for name, b in (("wine", 0.25), ("nhamcs", 0.05)):
        r = c["reviews"][name]
        vals = [
            r["arms"][k]["macro"] * 100
            for k in ("initial", "random_1.0", f"uncertainty_{b}", f"random_{b}")
        ]
        tb = j["review"][name]["table"]
        lines.append(
            f"| {name} | {fmt(vals)} | {fmt(r['summary']['vs_random']['macro_pp'])} | {tb[f'uncertainty_{b}']['total_reviews']:.0f} vs {tb['random_1.0']['total_reviews']:.0f} |"
        )
    lines += [
        "",
        "Withdraw NHAMCS review savings. Wine's reduced review count met the earlier full-review bounds. Equal-cost superiority is a separate contrast. Round 3 also tests initialization and a 50% absolute recall floor for every action.",
        "",
        "| NHAMCS history | Replay minus unchanged explicit GLVQ, discharge / escalate / monitor (pp) | Escalation interval |",
        "|---|---|---|",
    ]
    for h, g in j["protections"].items():
        z = g["comparisons"]["replay"]["per_action_pp"]
        lines.append(f"| {h} | {fmt([s[0] for s in z])} | {fmt(z[1])} |")
    lines += [
        "",
        "Replay uses older verified cases and adds zero fresh labels. Clipping, class protection and checkpoint rollback each have a separate unchanged control.",
        "",
        "| Delayed-feedback regime | Arm | Shift recovery elapsed cases (five seeds) | Return recovery elapsed cases | Mean old-regime retention at end (%) |",
        "|---|---|---|---|---:|",
    ]
    for kind, g in j["drift"].items():
        for arm in ("frozen", "explicit", "stream_mean"):
            records = [r["arms"][arm] for r in g["runs"]]
            cols = [
                " / ".join(
                    str(r["recovery"][k]["elapsed_cases"] or "unrecovered")
                    for r in records
                )
                for k in ("shift", "return")
            ]
            lines.append(
                f"| {kind} | {arm} | {cols[0]} | {cols[1]} | {100*np.mean([r['windows'][-1]['retention'] for r in records]):.2f} |"
            )
    lines += [
        "",
        "Recovery is three consecutive 20-case windows at ≥90% of the arm's average pre-shift accuracy. Elapsed cases measure time to satisfy the criterion, including when an arm never materially deteriorates. Delayed labels arrive two windows later.",
        "",
        "## Claim decisions",
        "",
        "Intervals below give estimate / lower / upper. Publish refers only to the stated experimental scope.",
        "",
        "| Claim | Scope and units | Estimate and 95% interval | Verdict | Decision |",
        "|---|---|---|---|---|",
    ]
    for claim in j["claims"]:
        lines.append(
            f"| {claim['claim']} | {claim['scope']} | {fmt(claim['interval']) if claim['interval'] else 'Unavailable'} | {claim['verdict']} | {claim['decision']} |"
        )
    lines += [
        "",
        j["recommendation"],
        "",
        "### Additional checks on the decision",
        "",
        f"In the archived NHAMCS review comparison, escalation recall was {100*c['reviews']['nhamcs']['arms']['initial']['per_action'][1]:.2f}% at initialization, {100*c['reviews']['nhamcs']['arms']['random_1.0']['per_action'][1]:.2f}% with full review and {100*c['reviews']['nhamcs']['arms']['uncertainty_0.05']['per_action'][1]:.2f}% with 5% uncertainty review. Monitor recall remained zero. Round 2 GLVQ explicit minus frozen escalation recall at history 500 was {fmt(j['archived_escalation_pp'])} pp.",
        "",
        f"At extracted history 100, escalation recall was {100*pooled(j['exp1']['synthetic/extracted']['100']['runs'],'history/explicit',4)['per_action'][2]:.2f}% with replay-initialized explicit learning, {100*pooled(j['exp1']['synthetic/extracted']['100']['runs'],'means/explicit',4)['per_action'][2]:.2f}% with mean-initialized explicit learning and {100*pooled(j['exp1']['synthetic/extracted']['100']['runs'],'means/stream_mean',4)['per_action'][2]:.2f}% with running means. Aggregate initialization gains can conceal this trade-off.",
        "",
        f"On the fresh post-shift cohort, switching from pooled to per-action calibration at the 80% target changed candidate accuracy by {fmt(j['automation']['summary']['explicit/after/calibration_delta/0.8']['accuracy_pp'])} pp. Both methods breached the target. The policy trial reports simulated exposure only.",
        "",
        "## Reproduction",
        "",
        "From jm-service, in the matching Python environment:",
        "",
        "\x60\x60\x60powershell",
        "python -m pytest -q tests/test_rgi_round2.py test_rgi_round3.py",
        "python rgi_round2_initialization_check.py --root .",
        "python exp_rgi_round3_v1.py",
        "python -m mypy exp_rgi_round3_v1.py rgi_round2_initialization_check.py test_rgi_round3.py --config-file pyproject.toml",
        "\x60\x60\x60",
        "",
    ]
    return "\n".join(lines).replace("unsubshrunk", "unshrunk")


def finish(old: Row, experiments: Row) -> None:
    report: Row = dict(
        protocol=PLAN,
        versions=old["versions"],
        actions=old["actions"],
        hashes=dict(old["hashes"]),
        archive_sha256=ARCHIVE,
        parity=dict(
            views=4,
            histories=[50, 100],
            seeds=list(range(10)),
            arms=["frozen", "explicit"],
            panel_size=60,
            matched=9600,
        ),
        timing_unit="Microseconds per verification; timing is machine-dependent. Checkpoint predictions and metrics are deterministic.",
        audit_columns=[
            "id",
            "issued_action",
            "verified_action",
            "prior_cell_mass",
            "post_cell_mass",
            "changed_action_and_L2_displacement",
            "outcome",
            "microseconds",
        ],
        split_protocol="Checked-in populations use Round 2 split IDs; synthetic and wine 0-9, NHAMCS and invoices 0-4. Only invoice dates are operational fixture dates. Newly generated IDs have independent RNG seeds. No validation panel is used for parameter updates.",
        blocked=[
            "Recorded application predictions",
            "Independent expert invoice resolutions",
            "5,000 historical cases plus disjoint later cases on the four supplied datasets",
            "Actual completions and observed workload",
        ],
        corrected=corrected(old),
        archived_escalation_pp=old["exp1"]["nhamcs"]["native"]["sizes"]["500"][
            "comparisons"
        ]["explicit-frozen"]["per_action_pp"][1],
        **experiments,
    )
    for fn in (
        "exp_rgi_round3_v1.py",
        "rgi_round2_initialization_check.py",
        "test_rgi_round3.py",
        "exp_rgi_round2_results.json",
    ):
        report["hashes"][fn] = sha(ROOT / fn)
    enrich(report)
    dest = ROOT / "exp_rgi_round3_results.json"
    with dest.open("w", encoding="utf8") as f:
        json.dump(report, f, separators=(",", ":"), allow_nan=False)
    # Render the report and plots from the actual persisted bundle.
    saved = json.loads(dest.read_bytes())
    figures(saved)
    (ROOT / "exp_rgi_round3_corrected_v3.md").write_text(
        summary(saved), encoding="utf8"
    )


def main() -> None:
    import subprocess
    import sys

    archive = ROOT / "exp_rgi_round2_results.json"
    if sha(archive) != ARCHIVE:
        raise ValueError("Archived Round 2 result hash differs")
    old = json.loads(archive.read_bytes())
    for path in (
        ROOT / "synthetic_clinical_200.json",
        ROOT / "nhamcs_clinical_1000.json",
        r1.S2P,
        ROOT / "exp_rgi_round2_v1.py",
        ROOT / "exp_rgi_fixes_and_exps_v1.py",
        ROOT / "hosted/jm_hosted/scoring/gate.py",
        Path(inspect.getfile(r1.ProfileScorer)),
        Path(inspect.getfile(r1.GLVQScorer)),
    ):
        if sha(path) != old["hashes"][path.name]:
            raise ValueError(f"Source mismatch for {path.name}")
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "rgi_round2_initialization_check.py"),
            "--root",
            str(ROOT),
        ],
        check=True,
    )
    corrected(old)
    experiments: Row = {"exp1": exp1()}
    for key, fn in (
        ("recurrence", recurrence),
        ("automation", lambda: automation(old)),
        ("drift", drift),
        ("review", lambda: review(old)),
        ("protections", protections),
    ):
        print(key, flush=True)
        experiments[key] = fn()
    finish(old, experiments)


if __name__ == "__main__":
    with threadpool_limits(limits=1):
        main()
