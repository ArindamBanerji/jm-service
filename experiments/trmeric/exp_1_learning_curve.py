"""Compare expanding training prefixes against one frozen policy on matched portfolios."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.trmeric import eval_harness as h

import os
from statistics import mean, stdev
from graph_attention_engine.hosted.errors import JMAPIError, JMError
from requests import RequestException


def hosted_error(exc: Exception) -> str:
    if isinstance(exc, JMAPIError) and isinstance(exc.body, dict):
        return f"HTTP {exc.status}: {exc.body.get('detail', str(exc))}"
    return str(exc)


def run(*, hosted: bool = False) -> h.Row:
    full = h.load_data()
    frozen = h.PortfolioScorer([])
    result: h.Row = dict(
        experiment="EX-1",
        split="enterprise x category, 245/105",
        checkpoints=list(h.CHECKPOINTS),
        seeds=list(h.SEEDS),
        actions_by_category=h.ACTIONS,
        factors_source="TRM-01 normalized fixture coordinates",
        reranked_definition="The top action differs from the frozen recommendation for the same initiative.",
        jm_probe_policy="Evaluation scores issue receipts; only training receipts are verified.",
        runs=[],
        jm_status="disabled",
        jm_error=None,
        method="Four readiness bands with equal-weight fixed centroids. GAE fits enterprise "
        "and category means with shrinkage and a training-only diagonal metric. "
        "JM uses the same fixed prior and its native receipt-based updates.",
    )
    jm = None
    if hosted and os.getenv("JM_API_KEY"):
        try:
            jm = h.HostedReplay(h.SEEDS)
            result["jm_status"] = "available"
        except (JMError, ValueError, RequestException) as exc:
            result.update(jm_status="unavailable", jm_error=hosted_error(exc))
    elif hosted:
        result["jm_status"] = "JM_API_KEY missing"
    try:
        for seed in h.SEEDS:
            train, test, _ = h.split(seed, full)
            fixed = [frozen.predict(r).action for r in test]
            trial: h.Row = dict(
                seed=seed,
                train_ids=[r["id"] for r in train],
                test_ids=[r["id"] for r in test],
                frozen=h.metrics(test, fixed),
                series=[],
            )
            for n in h.CHECKPOINTS:
                model = h.PortfolioScorer(train[:n])
                predictions = [model.predict(r) for r in test]
                actions = [p.action for p in predictions]
                point: h.Row = dict(
                    decisions=n,
                    gae=h.metrics(test, actions),
                    jm=None,
                    predictions=[
                        dict(id=r["id"], **p._asdict())
                        for r, p in zip(test, predictions, strict=True)
                    ],
                )
                if n == 100:
                    point["heldout_reranked"] = sum(
                        a != b for a, b in zip(actions, fixed)
                    )
                    point["portfolio_reranked"] = sum(
                        model.predict(r).action != frozen.predict(r).action
                        for r in full
                    )
                if jm is not None and result["jm_status"] == "available":
                    try:
                        for r in train[n - 20 : n]:
                            jm.train(r, seed)
                        remote = [
                            jm.score(r, seed, f"test-{n}-{r['id']}").action
                            for r in test
                        ]
                        point["jm"] = h.metrics(test, remote)
                        if n == 100:
                            point["jm_heldout_reranked"] = sum(
                                a != b for a, b in zip(remote, fixed)
                            )
                            # Reuse the 105 held-out scores for the 350-item portfolio comparison.
                            heldout_ids = set(trial["test_ids"])
                            point["jm_portfolio_reranked"] = point[
                                "jm_heldout_reranked"
                            ] + sum(
                                jm.score(r, seed, f"portfolio-100-{r['id']}").action
                                != frozen.predict(r).action
                                for r in full
                                if r["id"] not in heldout_ids
                            )
                    except (JMError, RequestException, ValueError) as exc:
                        result.update(jm_status="partial", jm_error=hosted_error(exc))
                trial["series"].append(point)
            result["runs"].append(trial)
    finally:
        if jm is not None:
            jm.client.close()
    summary = []
    for i, n in enumerate(h.CHECKPOINTS):
        points = [t["series"][i] for t in result["runs"]]
        acc = [p["gae"]["overall"]["accuracy"] for p in points]
        remote_acc = [p["jm"]["overall"]["accuracy"] for p in points if p["jm"]]
        summary.append(
            dict(
                decisions=n,
                gae_mean=mean(acc),
                gae_sd=stdev(acc),
                frozen_mean=mean(
                    t["frozen"]["overall"]["accuracy"] for t in result["runs"]
                ),
                jm_mean=mean(remote_acc) if len(remote_acc) == len(points) else None,
            )
        )
    result["summary"] = summary
    result["first_above_80"] = next(
        (p["decisions"] for p in summary if p["gae_mean"] > 0.8), None
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--no-jm", action="store_true")
    args = parser.parse_args()
    r = run(hosted=not args.no_jm)
    print("Decisions   GAE mean    Frozen    JM mean")
    for p in r["summary"]:
        jm = "unavailable" if p["jm_mean"] is None else f"{p['jm_mean']:.1%}"
        print(
            f"{p['decisions']:9d}   {p['gae_mean']:8.1%}   {p['frozen_mean']:.1%}   {jm}"
        )
    print("First checkpoint above 80%:", r["first_above_80"])
    print("JM:", r["jm_status"], r["jm_error"] or "")
    if args.json:
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots()
        for i, t in enumerate(r["runs"]):
            points = [p["gae"]["overall"] for p in t["series"]]
            ax.fill_between(
                h.CHECKPOINTS,
                [p["ci95"][0] for p in points],
                [p["ci95"][1] for p in points],
                color="steelblue",
                alpha=0.05,
                label="Per-seed Wilson 95% intervals" if i == 0 else None,
            )
        for key, label in (
            ("gae_mean", "GAE"),
            ("frozen_mean", "Frozen"),
            ("jm_mean", "JM"),
        ):
            values = [p[key] for p in r["summary"]]
            if any(v is not None for v in values):
                ax.plot(h.CHECKPOINTS, values, marker="o", label=label)
        ax.set(
            xlabel="Training decisions",
            ylabel="Held-out accuracy",
            ylim=(0, 1),
            title="Synthetic portfolio accuracy",
        )
        ax.legend()
        fig.tight_layout()
        h.write_result("ex1_learning_curve", r, fig, __file__)
        plt.close(fig)


if __name__ == "__main__":
    main()
