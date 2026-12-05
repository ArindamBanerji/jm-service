"""Render the four-axis I4 diagnostic sweep summary."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib  # type: ignore[import]

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # type: ignore[import]
import numpy as np  # type: ignore[import]

HERE = Path(__file__).resolve().parent
SUMMARY_PATH = HERE / "results" / "sweep_summary.json"
OUTPUT_PNG = HERE / "results" / "i4_parameter_sweep.png"
OUTPUT_PDF = HERE / "results" / "i4_parameter_sweep.pdf"


def load_results() -> dict[str, dict[str, Any]]:
    data = json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))
    return {row["config"]["name"]: row for row in data["results"]}


def error_values(rows: list[dict[str, Any]]) -> tuple[np.ndarray, np.ndarray]:
    values = np.asarray([row["delta"] * 100.0 for row in rows])
    errors = np.asarray([
        [
            (row["delta"] - row["delta_ci_95"][0]) * 100.0,
            (row["delta_ci_95"][1] - row["delta"]) * 100.0,
        ]
        for row in rows
    ]).T
    return values, errors


def style_axis(axis: Any, title: str, xlabel: str) -> None:
    axis.axhline(0.0, color="#4B5563", linewidth=1.0)
    axis.set_title(title, fontsize=11, fontweight="bold")
    axis.set_xlabel(xlabel)
    axis.set_ylabel("Clean accuracy: full − ablated (pp)")
    axis.grid(axis="y", alpha=0.2)
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)


def make_chart() -> None:
    results = load_results()
    figure, axes = plt.subplots(2, 2, figsize=(13, 9), facecolor="white")

    intensity_names = [
        "intensity_20", "intensity_40", "intensity_50",
        "intensity_60", "intensity_80", "intensity_95",
    ]
    intensity_rows = [results[name] for name in intensity_names]
    values, errors = error_values(intensity_rows)
    axes[0, 0].errorbar(
        [20, 40, 50, 60, 80, 95], values, yerr=errors,
        marker="o", color="#2563EB", capsize=4, linewidth=2,
    )
    axes[0, 0].axvspan(50, 60, color="#F59E0B", alpha=0.13)
    style_axis(axes[0, 0], "Adversarial-intensity boundary (N=10K)", "Injected labels (%)")

    horizon_names = ["horizon_05k", "intensity_40", "horizon_25k", "horizon_50k"]
    horizon_rows = [results[name] for name in horizon_names]
    values, errors = error_values(horizon_rows)
    axes[0, 1].errorbar(
        [5, 10, 25, 50], values, yerr=errors,
        marker="o", color="#7C3AED", capsize=4, linewidth=2,
    )
    style_axis(axes[0, 1], "Horizon at 40% intensity", "Decisions (thousands)")

    penalty_names = ["penalty_02", "intensity_40", "penalty_10", "penalty_20"]
    penalty_rows = [results[name] for name in penalty_names]
    values, errors = error_values(penalty_rows)
    axes[1, 0].bar(
        np.arange(4), values, yerr=errors, color="#059669", alpha=0.85, capsize=4,
    )
    axes[1, 0].set_xticks(np.arange(4), ["2:1", "5:1", "10:1", "20:1"])
    style_axis(axes[1, 0], "Wrong-update cost at 40% intensity", "Penalty ratio")

    control_rows = [results[f"control_{name}"] for name in ("i1", "i2", "i5")]
    pair_rows = [results[f"pair_i4_{name}"] for name in ("i1", "i2", "i5")]
    control_values, control_errors = error_values(control_rows)
    pair_values, pair_errors = error_values(pair_rows)
    positions = np.arange(3)
    width = 0.36
    axes[1, 1].bar(
        positions - width / 2, control_values, width, yerr=control_errors,
        color="#64748B", alpha=0.85, capsize=3, label="Other invariant only",
    )
    axes[1, 1].bar(
        positions + width / 2, pair_values, width, yerr=pair_errors,
        color="#DC2626", alpha=0.85, capsize=3, label="I4 + other",
    )
    axes[1, 1].set_xticks(positions, ["I1", "I2", "I5"])
    axes[1, 1].legend(frameon=False, fontsize=9)
    style_axis(axes[1, 1], "Pairwise controls at 40% intensity", "Second invariant removed")

    figure.suptitle(
        "I4 Exogenous Conservation: Operating Envelope",
        fontsize=16,
        fontweight="bold",
    )
    figure.tight_layout(rect=(0.0, 0.0, 1.0, 0.96))
    figure.savefig(OUTPUT_PNG, dpi=300, bbox_inches="tight")
    figure.savefig(OUTPUT_PDF, bbox_inches="tight")
    plt.close(figure)


if __name__ == "__main__":
    make_chart()
    print(f"Saved {OUTPUT_PNG}")
    print(f"Saved {OUTPUT_PDF}")
