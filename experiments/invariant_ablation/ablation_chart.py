"""Render the six-invariant accuracy-delta chart from ablation_table.json."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib  # type: ignore[import]

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # type: ignore[import]
import numpy as np  # type: ignore[import]

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results" / "ablation_table.json"
OUTPUT_PNG = HERE / "results" / "invariant_ablation_accuracy_delta.png"
OUTPUT_PDF = HERE / "results" / "invariant_ablation_accuracy_delta.pdf"


def load_rows(path: Path = RESULTS) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return list(data["rows"])


def make_chart(path: Path = RESULTS) -> None:
    rows = load_rows(path)
    labels = [row["invariant"] for row in rows]
    deltas = np.asarray([row["delta"] * 100.0 for row in rows])
    lows = np.asarray([row["delta_ci_95"][0] * 100.0 for row in rows])
    highs = np.asarray([row["delta_ci_95"][1] * 100.0 for row in rows])
    errors = np.vstack((deltas - lows, highs - deltas))
    colors = [
        "#2563EB" if row["prediction"] == "confirmed" else "#F59E0B"
        for row in rows
    ]

    figure, axis = plt.subplots(figsize=(10.5, 5.8), facecolor="white")
    positions = np.arange(len(rows))
    bars = axis.bar(
        positions,
        deltas,
        yerr=errors,
        color=colors,
        alpha=0.88,
        capsize=5,
        width=0.68,
        error_kw={"linewidth": 1.4, "ecolor": "#111827"},
    )
    axis.axhline(0.0, color="#4B5563", linewidth=1.0)
    for bar, delta in zip(bars, deltas):
        axis.text(
            bar.get_x() + bar.get_width() / 2,
            delta + 0.55,
            f"{delta:+.2f} pp",
            ha="center",
            va="bottom",
            fontsize=10,
        )
    axis.set_xticks(positions, labels)
    axis.set_ylabel("Accuracy delta: full − ablated (percentage points)")
    axis.set_xlabel("Invariant removed")
    axis.set_title("Judgment Memory I1–I6 Ablation (95% Paired Bootstrap CI)")
    axis.set_ylim(min(-0.8, float(lows.min()) - 0.8), float(highs.max()) + 2.0)
    axis.grid(axis="y", alpha=0.2, linewidth=0.8)
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)
    figure.text(
        0.5,
        0.015,
        "Blue: predicted failure confirmed   Amber: inconclusive",
        ha="center",
        va="bottom",
        fontsize=9,
        color="#4B5563",
    )
    figure.tight_layout(rect=(0.0, 0.05, 1.0, 1.0))
    figure.savefig(OUTPUT_PNG, dpi=300, bbox_inches="tight")
    figure.savefig(OUTPUT_PDF, bbox_inches="tight")
    plt.close(figure)


if __name__ == "__main__":
    make_chart()
    print(f"Saved {OUTPUT_PNG}")
    print(f"Saved {OUTPUT_PDF}")
