"""Rank axes by the variance of learned centroids across actions, averaged across categories."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.trmeric import eval_harness as h

import random


def run(seed: int = 42) -> h.Row:
    full = h.load_data()
    rng = random.Random(seed)
    train = []
    for enterprise in h.ENTERPRISES:
        pool = [r for r in full if r["enterprise"] == enterprise]
        rng.shuffle(pool)
        train.extend(pool[:100])
    model = h.PortfolioScorer(train, empirical=True)
    expected = {
        "NovaTech": "technical_risk",
        "GreenScale": "sponsor_engagement",
        "FieldForce": "resource_availability",
    }
    results = {}
    for enterprise in h.ENTERPRISES:
        scores = model.importance(enterprise)
        results[enterprise] = dict(
            ranking=list(scores),
            variance=scores,
            initial_rank="all axes tied under equal weighting",
            matches_trm01=next(iter(scores)) == expected[enterprise],
            support={
                c: model.support[enterprise, c].astype(int).tolist() for c in h.ACTIONS
            },
            train_ids=[r["id"] for r in train if r["enterprise"] == enterprise],
        )
    return dict(
        experiment="EX-2",
        seed=seed,
        trained_per_enterprise=100,
        initial_variance=dict(zip(h.FACTORS, h.prior().var(axis=0).tolist())),
        enterprises=results,
        method="Population variance of observed action centroids per factor, equally averaged "
        "over categories; absent cells excluded. This is descriptive discrimination.",
        actions=h.ACTIONS,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    r = run()
    for name, info in r["enterprises"].items():
        print(name, ", ".join(f"{k} {v:.4f}" for k, v in info["variance"].items()))
    if args.json:
        import matplotlib.pyplot as plt

        fig, axes = plt.subplots(1, 3, figsize=(14, 4), sharex=True)
        for ax, (name, info) in zip(axes, r["enterprises"].items()):
            scores = info["variance"]
            ax.barh(list(scores), list(scores.values()))
            ax.axvline(
                next(iter(r["initial_variance"].values())),
                linestyle=":",
                color="black",
                label="Initial (all axes)",
            )
            ax.legend()
            ax.invert_yaxis()
            ax.set(title=name, xlabel="Between-action variance")
        fig.tight_layout()
        h.write_result("ex2_factor_discovery", r, fig, __file__)
        plt.close(fig)


if __name__ == "__main__":
    main()
