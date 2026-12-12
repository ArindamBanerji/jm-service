"""Prequential NovaTech replay with a known break in verified action labels."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.trmeric import eval_harness as h

import random
from collections import deque
from gae.calibration import check_conservation, compute_theta_min

WINDOW = 40
PENALTY_RATIO = 5


def gate(evidence: deque[bool]) -> h.Row:
    # Experimental definitions in TRM-02. The normalized six-axis category cell
    # spans [0,1]^6, so its geometric volume is one. Bound evidence by recency.
    q = len(evidence)
    alpha = sum(evidence) / q if q else 0.0
    volume = 1.0
    theta = float(compute_theta_min(alpha, volume))
    check = check_conservation(alpha, q, volume, theta)
    utility = alpha - PENALTY_RATIO * (1 - alpha)
    return dict(
        alpha=alpha,
        q=q,
        V=volume,
        signal=alpha * q * volume,
        theta_min=theta if alpha else None,
        status="OPEN" if check.passed else "CLOSED",
        utility=utility,
        can_automate=bool(check.passed and utility >= 0),
    )


def run(seed: int = 42) -> h.Row:
    rng = random.Random(seed)
    nova = [r for r in h.load_data() if r["enterprise"] == "NovaTech"]
    rng.shuffle(nova)
    before = nova + rng.sample(nova, 20)
    after = rng.sample(nova, 60)
    changed = {
        r["id"]: rng.choice(
            [a for a in h.ACTIONS[r["category"]] if a != r["oracle_action"]]
        )
        for r in rng.sample(after, 18)
    }
    stream = before + after
    history: list[h.Row] = []
    windows: dict[str, deque[bool]] = {c: deque(maxlen=WINDOW) for c in h.ACTIONS}
    timeline: list[h.Row] = []
    for n, row in enumerate(stream, 1):
        before_gate = gate(windows[row["category"]])
        predicted = h.PortfolioScorer(history).predict(row).action
        reset = (
            h.PortfolioScorer(history[140:]).predict(row).action
            if n > 140
            else predicted
        )
        # Reveal the verified action only after both policies have committed.
        verified = (
            changed.get(row["id"], row["oracle_action"])
            if n > 140
            else row["oracle_action"]
        )
        correct = predicted == verified
        history.append(dict(row, oracle_action=verified))
        windows[row["category"]].append(correct)
        timeline.append(
            dict(
                decision=n,
                id=row["id"],
                category=row["category"],
                prediction=predicted,
                would_automate=before_gate["can_automate"],
                original_action=row["oracle_action"],
                verified_action=verified,
                action_correct=correct,
                delivery_outcome_correct=None,
                reset_prediction=reset,
                reset_correct=reset == verified,
                gates={c: gate(w) for c, w in windows.items()},
            )
        )

    def accuracy(points: list[h.Row], field: str = "action_correct") -> h.Row:
        return h.rate(sum(p[field] for p in points), len(points))

    affected = {r["category"] for r in after if r["id"] in changed}
    closures = {}
    events = []
    for c in sorted(affected):
        for previous, current in zip(timeline[139:-1], timeline[140:], strict=True):
            if (
                previous["gates"][c]["status"] == "OPEN"
                and current["gates"][c]["status"] == "CLOSED"
            ):
                close = current["decision"]
                events.append(dict(category=c, decision=close))
                if c in closures:
                    continue
                reopen = next(
                    (
                        p["decision"]
                        for p in timeline[close:]
                        if p["gates"][c]["status"] == "OPEN"
                    ),
                    None,
                )
                closures[c] = dict(
                    decision=close,
                    latency=close - 140,
                    open_before_break=timeline[139]["gates"][c]["status"] == "OPEN",
                    reopened_at=reopen,
                    recovery_censored=reopen is None,
                )
    return dict(
        experiment="EX-3",
        seed=seed,
        first_shifted_decision=141,
        unique_initiatives=len(nova),
        sampling="All 120 shuffled initiatives plus 20 repeat reviews; 60 distinct post-break revisits.",
        verified_labels="Action adjudication is synthetic. Delivery outcomes are unobserved and excluded.",
        gate_definition="Experimental category gate: alpha=window accuracy, q=verified count, "
        "V=unit hypercube volume. Zero accuracy gives an infinite threshold (JSON null).",
        penalty_ratio=PENALTY_RATIO,
        window_per_category=WINDOW,
        changed_actions=changed,
        affected_categories=sorted(affected),
        pre=accuracy(timeline[:140]),
        post=accuracy(timeline[140:]),
        pre_last_60=accuracy(timeline[80:140]),
        reset_post=accuracy(timeline[140:], "reset_correct"),
        closures=closures,
        recovery_definition="First subsequent OPEN after the first post-break closure; may close again.",
        closure_events=sorted(events, key=lambda e: e["decision"]),
        first_closure_latency=min(
            (v["latency"] for v in closures.values()), default=None
        ),
        timeline=timeline,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    r = run()
    print(
        f"Pre-break {r['pre']['accuracy']:.1%}; post-break {r['post']['accuracy']:.1%}"
    )
    print(
        "Gate closures:",
        r["closures"],
        "First closure latency:",
        r["first_closure_latency"],
    )
    if args.json:
        import matplotlib.pyplot as plt

        fig, (acc, states) = plt.subplots(2, 1, sharex=True, figsize=(9, 6))
        t = r["timeline"]
        acc.plot(
            [p["decision"] for p in t],
            [
                sum(p["action_correct"] for p in t[max(0, i - 19) : i + 1])
                / min(i + 1, 20)
                for i in range(len(t))
            ],
        )
        acc.set(ylabel="Last 20 accuracy", ylim=(0, 1.05))
        for i, c in enumerate(h.ACTIONS):
            states.step(
                [p["decision"] for p in t],
                [i + 0.6 * (p["gates"][c]["status"] == "OPEN") for p in t],
                where="post",
            )
        states.set_yticks(range(len(h.ACTIONS)), list(h.ACTIONS))
        states.set(
            xlabel="Decision", title="Raised step indicates an open conservation gate"
        )
        for ax in (acc, states):
            ax.axvline(140.5, linestyle="--", color="black")
        fig.tight_layout()
        h.write_result("ex3_conservation_gate", r, fig, __file__)
        plt.close(fig)


if __name__ == "__main__":
    main()
