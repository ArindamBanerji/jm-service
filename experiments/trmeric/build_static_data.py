"""Export a credential-free replay from the same fixtures and GAE model as the adapter."""

import json
from pathlib import Path

from gae.profile_scorer import MAX_ETA_DELTA

from experiments.trmeric import eval_harness as h
from experiments.trmeric.demo_data import Row
from experiments.trmeric.live_adapter import Demo


def snapshot() -> Row:
    # JM connections are opened only by Demo.start(), never during export.
    demo = Demo()
    data = demo.data
    spaces: dict[str, dict[str, Row]] = {}
    for (enterprise, category), scorer in data.model.spaces.items():
        spaces.setdefault(enterprise, {})[category] = {
            "mu": scorer.mu[0].tolist(),
            "weights": scorer.scoring_kernel.weights.tolist(),
            "temperature": scorer.tau,
            "pull": scorer.eta,
            "push": scorer.eta_neg,
            "override": scorer.eta_override,
        }
    return {
        "enterprises": demo.enterprises(),
        "factors": h.FACTORS,
        "actions": h.ACTIONS,
        "items": [
            {key: row[key] for key in ("id", "label", "enterprise", "category", "text", "factors")}
            | demo.replay(row) for row in data.rows.values()
        ],
        "spaces": spaces,
        "maxStep": MAX_ETA_DELTA,
        "summary": data.summary,
        "stall": data.stall,
    }


if __name__ == "__main__":
    target = Path(__file__).parent / "frontend/src/data/replay.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(snapshot(), separators=(",", ":"), allow_nan=False) + "\n",
                      encoding="utf-8", newline="\n")
