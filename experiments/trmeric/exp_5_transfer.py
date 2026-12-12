"""Paired FieldForce transfer curves with isolated source and target histories."""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from statistics import mean
from typing import Any, Iterator

import numpy as np
from gae import build_profile_scorer
from graph_attention_engine.hosted import JMClient
from graph_attention_engine.hosted.errors import JMAPIError, JMValidationError

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.trmeric import eval_harness as h
from experiments.trmeric.exp_3_conservation_gate import WINDOW, gate

POINTS = (10, 20, 30, 40, 50, 60, 80)
CATEGORIES = tuple(h.ACTIONS)
ARMS = ("cold", "novatech", "blended")


def source_priors(rows: list[h.Row]) -> tuple[dict[str, np.ndarray], np.ndarray]:
    learned = []
    for enterprise in ("NovaTech", "GreenScale"):
        donor = h.PortfolioScorer([r for r in rows if r["enterprise"] == enterprise])
        learned.append(np.stack([donor.centroids[enterprise, c] for c in CATEGORIES]))
    nova, green = learned
    return {
        "cold": np.full_like(nova, 0.5),
        "novatech": nova,
        "blended": np.mean(learned, axis=0),
    }, green


def target_split(seed: int, rows: list[h.Row]) -> tuple[list[h.Row], list[h.Row]]:
    field = [r for r in rows if r["enterprise"] == "FieldForce"]
    train, test, _ = h.split(seed, field)
    # Use the balanced 80-decision prefix; every remaining record is held out.
    return train[:80], test + train[80:]


def fit(prior: np.ndarray, sums: np.ndarray, counts: np.ndarray) -> dict[str, Any]:
    """Shrink sparse action cells toward the same readiness rank in other local categories."""
    other_sums = sums.sum(axis=0) - sums
    other_counts = counts.sum(axis=0) - counts
    pooled = (prior + other_sums) / (1 + other_counts)
    centers = (sums + 2 * pooled) / (counts + 2)
    models = {}
    for i, c in enumerate(CATEGORIES):
        cfg = {c: dict(zip(h.ACTIONS[c], centers[i].tolist(), strict=True))}
        models[c] = build_profile_scorer(
            [c], list(h.ACTIONS[c]), cfg, n_factors=len(h.FACTORS)
        )
    return models


def predict(models: dict[str, Any], row: h.Row) -> str:
    c = row["category"]
    index = models[c].score(h.vector(row), category_index=0).action_index
    return h.ACTIONS[c][index]


def local_arm(prior: np.ndarray, train: list[h.Row], test: list[h.Row]) -> h.Row:
    sums = np.zeros_like(prior)
    counts = np.zeros((*prior.shape[:2], 1))
    evidence: dict[str, deque[bool]] = {c: deque(maxlen=WINDOW) for c in CATEGORIES}
    first_open: dict[str, int | None] = dict.fromkeys(CATEGORIES)
    series = []
    for n in range(len(train) + 1):
        models = fit(prior, sums, counts)
        if n == 0 or n in POINTS:
            metrics = h.metrics(test, [predict(models, r) for r in test])
            series.append(dict(decisions=n, **metrics))
        if n == len(train):
            break
        row = train[n]
        c = row["category"]
        action = predict(models, row)
        verified = row["oracle_action"]
        evidence[c].append(action == verified)
        if first_open[c] is None and gate(evidence[c])["status"] == "OPEN":
            first_open[c] = n + 1
        cell = (CATEGORIES.index(c), h.ACTIONS[c].index(verified))
        sums[cell] += h.vector(row)
        counts[cell] += 1
    return dict(day_one=series[0], series=series[1:], first_gate_open=first_open)


def delete_space(client: JMClient, space_id: str) -> None:
    # SDK 0.9.x has no delete method; its JSON transport cannot decode a 204.
    response = client._http.client.delete(f"/v1/spaces/{space_id}")
    response.raise_for_status()


@contextmanager
def fresh_space(
    client: JMClient, category: str, seed: int, prior: np.ndarray, audit: h.Row
) -> Iterator[str]:
    name = f"trmeric-transfer-{seed}-{category}"
    space_id = None
    try:
        try:
            space = client.create_space(
                name,
                [category],
                list(h.ACTIONS[category]),
                list(h.FACTORS),
                oracle_policy="reported",
                prior=prior.ravel(order="C").tolist(),
            )
        except JMAPIError as exc:
            raise RuntimeError(
                f"Could not create {name}: HTTP {exc.status} {exc.body.get('detail')}"
            ) from exc
        space_id = str(space.id)
        audit["created"].append(space_id)
        yield space_id
    finally:
        # Recover a committed creation even if the response was lost or failed validation.
        ids = (
            [space_id]
            if space_id
            else [
                str(s.id) for s in client.list_spaces().items if s.config.name == name
            ]
        )
        for owned_id in ids:
            delete_space(client, owned_id)
            audit["deleted"].append(owned_id)


def verify(client: JMClient, space_id: str, receipt: Any, row: h.Row) -> Any:
    evidence = f"verify-{row['id']}"
    action = row["oracle_action"]
    try:
        return client.verify(
            space_id, receipt, evidence, datetime.now(timezone.utc), action
        )
    except JMValidationError as exc:
        if exc.body != {"detail": "Observation time is invalid"}:
            raise
    # HTTP Date is quantized to seconds. Wait before sampling the origin clock.
    time.sleep(1.1)
    clock = client._http.client.get("/health", params={"clock": time.time_ns()})
    clock.raise_for_status()
    return client.verify(
        space_id,
        receipt,
        evidence,
        parsedate_to_datetime(clock.headers["Date"]),
        action,
    )


def hosted_arm(rows: list[h.Row], prior: np.ndarray, clear_existing: bool) -> h.Row:
    audit: h.Row = dict(
        status="running",
        created=[],
        deleted=[],
        cleared_existing=[],
        remaining_ids=None,
        runs=[],
        summary=[],
        verified=0,
        learned=0,
    )
    client = JMClient(base_url=h.BASE_URL)
    try:
        existing = client.list_spaces().items
        if existing and not clear_existing:
            raise RuntimeError(
                "Existing spaces found; use --clear-existing to replace them."
            )
        for space in existing:
            delete_space(client, str(space.id))
            audit["cleared_existing"].append(str(space.id))
        for seed in h.SEEDS:
            train, test = target_split(seed, rows)
            predictions: dict[int, dict[str, str]] = {n: {} for n in POINTS}
            for ci, c in enumerate(CATEGORIES):
                heldout = [r for r in test if r["category"] == c]
                with fresh_space(client, c, seed, prior[ci], audit) as sid:
                    for n, row in enumerate(train, 1):
                        if row["category"] == c:
                            scored = client.score(
                                sid,
                                c,
                                row["factors"],
                                {"reference_id": f"train-{row['id']}"},
                            )
                            checked = verify(client, sid, scored.receipt_id, row)
                            audit["verified"] += 1
                            audit["learned"] += int(checked.learned)
                        if n in POINTS:
                            # These readouts issue receipts. Only the training receipts enter verification.
                            def probe(r: h.Row) -> str:
                                return client.score(
                                    sid,
                                    c,
                                    r["factors"],
                                    {"reference_id": f"test-{n}-{r['id']}"},
                                ).action

                            with ThreadPoolExecutor(max_workers=4) as pool:
                                predictions[n].update(
                                    zip(
                                        (r["id"] for r in heldout),
                                        pool.map(probe, heldout),
                                        strict=True,
                                    )
                                )
            series = [
                dict(
                    decisions=n,
                    **h.metrics(test, [predictions[n][r["id"]] for r in test]),
                )
                for n in POINTS
            ]
            audit["runs"].append(dict(seed=seed, series=series))
            print(f"JM completed blended transfer seed {seed}", flush=True)
        audit["summary"] = [
            dict(
                decisions=n,
                accuracy=mean(
                    t["series"][i]["overall"]["accuracy"] for t in audit["runs"]
                ),
            )
            for i, n in enumerate(POINTS)
        ]
        audit["status"] = "completed"
    finally:
        try:
            audit["remaining_ids"] = [str(s.id) for s in client.list_spaces().items]
            if set(audit["created"]) & set(audit["remaining_ids"]):
                raise RuntimeError("EX-5 space cleanup incomplete")
        finally:
            client.close()
    return audit


def run(*, hosted: bool = False, clear_existing: bool = False) -> h.Row:
    rows = h.load_data()
    priors, green = source_priors(rows)
    runs: list[h.Row] = []
    for seed in h.SEEDS:
        train, test = target_split(seed, rows)
        runs.append(
            dict(
                seed=seed,
                train_ids=[r["id"] for r in train],
                test_ids=[r["id"] for r in test],
                arms={arm: local_arm(priors[arm], train, test) for arm in ARMS},
            )
        )
    summary = []
    for i, n in enumerate(POINTS):
        means = {
            a: mean(t["arms"][a]["series"][i]["overall"]["accuracy"] for t in runs)
            for a in ARMS
        }
        deltas = {
            a: {
                c: mean(
                    t["arms"][a]["series"][i]["per_category"][c]["accuracy"]
                    - t["arms"]["cold"]["series"][i]["per_category"][c]["accuracy"]
                    for t in runs
                )
                for c in CATEGORIES
            }
            for a in ARMS[1:]
        }
        summary.append(
            dict(
                decisions=n,
                means=means,
                category_delta_vs_cold=deltas,
                spread=max(means.values()) - min(means.values()),
            )
        )
    jm: h.Row = dict(status="offline" if not hosted else "JM_API_KEY missing")
    if hosted and os.getenv("JM_API_KEY"):
        jm = hosted_arm(rows, priors["blended"], clear_existing)
    return dict(
        experiment="EX-5",
        target="FieldForce",
        source_counts={
            e: sum(r["enterprise"] == e for r in rows)
            for e in ("NovaTech", "GreenScale")
        },
        categories=CATEGORIES,
        actions=h.ACTIONS,
        factors=h.FACTORS,
        checkpoints=POINTS,
        seeds=h.SEEDS,
        priors={a: p.tolist() for a, p in priors.items()},
        greenscale_centroids=green.tolist(),
        runs=runs,
        summary=summary,
        jm=jm,
        gate_note="First experimental category gate opening in verified target training; null means censored at 80.",
        negative_transfer_note="Negative category deltas are paired declines in accuracy on the same held-out cases.",
        local_method="One observation of prior per rank across other categories; two pooled observations per local cell.",
        hosted_method="Native JM blended prior and verification updates; one disposable space per seed and native action surface.",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--no-jm", action="store_true")
    parser.add_argument(
        "--clear-existing",
        action="store_true",
        help="Delete existing JM spaces before this hosted run.",
    )
    args = parser.parse_args()
    result = run(hosted=not args.no_jm, clear_existing=args.clear_existing)
    jm = result["jm"]
    print("Decisions      Cold    NovaTech    Blended   JM blended")
    for i, point in enumerate(result["summary"]):
        values = [f"{point['means'][arm]:9.1%}" for arm in ARMS]
        remote = (
            f"{jm['summary'][i]['accuracy']:.1%}"
            if jm["status"] == "completed"
            else jm["status"]
        )
        print(f"{point['decisions']:9d}", *values, remote)
    if args.json:
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots()
        for arm in ARMS:
            ax.plot(
                POINTS,
                [p["means"][arm] for p in result["summary"]],
                marker="o",
                label=arm,
            )
        if jm["status"] == "completed":
            ax.plot(
                POINTS,
                [p["accuracy"] for p in jm["summary"]],
                marker="s",
                label="JM blended",
            )
        ax.set(
            xlabel="Verified FieldForce decisions",
            ylabel="Mean held-out accuracy",
            ylim=(0, 1),
            title="Cross-enterprise transfer to FieldForce",
        )
        ax.legend()
        fig.tight_layout()
        h.write_result("ex5_transfer", result, fig, __file__)
        plt.close(fig)


if __name__ == "__main__":
    main()
