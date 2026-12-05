"""Render four reproducible, headless charts from the experiment JSON files."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


RESULTS = Path(__file__).parent / "results"
CHARTS = RESULTS / "charts"


def _style() -> None:
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.titleweight": "bold",
        "axes.grid": True,
        "grid.alpha": 0.2,
        "savefig.facecolor": "white",
    })


def _save(fig: plt.Figure, name: str) -> None:
    CHARTS.mkdir(parents=True, exist_ok=True)
    fig.savefig(CHARTS / name, dpi=150, bbox_inches="tight")
    plt.close(fig)


def _trajectory(runs: list[dict], label_key: str, accuracy_key: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    points = [run[label_key] for run in runs]
    x = np.asarray([point["n_labeled_total" if label_key == "rounds" else "n_labels"] for point in points[0]], dtype=float)
    y = np.asarray([[point[accuracy_key] for point in row] for row in points], dtype=float)
    return x, y.mean(axis=0), y.std(axis=0)


def _plot_line(ax: plt.Axes, runs: list[dict], key: str, color: str, label: str) -> None:
    sequence = "rounds" if "rounds" in runs[0] else "trajectory"
    x, mean, std = _trajectory(runs, sequence, "accuracy")
    ax.plot(x, mean, marker="o", markersize=3.5, linewidth=2, color=color, label=label)
    ax.fill_between(x, mean - std, mean + std, color=color, alpha=0.16, linewidth=0)


def chart_exp_01_trajectory(data: dict) -> None:
    fig, ax = plt.subplots(figsize=(8.5, 5.0))
    colors = {"random": "#888888", "uncertainty": "#2196F3", "centroid_distance": "#FF5722"}
    for strategy, color in colors.items():
        _plot_line(ax, data["runs"][strategy], strategy, color, strategy.replace("_", " ").title())
    ax.axhline(0.85, linestyle="--", color="#333333", linewidth=1, label="85% target")
    ax.set(xlabel="Total labeled items", ylabel="Held-out accuracy", title="EXP-DLJ-01 · Active-learning accuracy")
    ax.set_ylim(0, 1.02)
    ax.legend(frameon=False)
    fig.tight_layout()
    _save(fig, "exp_dlj_01_accuracy_trajectory.png")


def chart_exp_01_target(data: dict) -> None:
    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    names = ["random", "uncertainty", "centroid_distance"]
    colors = ["#888888", "#2196F3", "#FF5722"]
    values = []
    for name in names:
        reached = [run["labels_to_target"] for run in data["runs"][name]]
        values.append(float(np.mean(reached)) if all(value is not None for value in reached) else 0.0)
    bars = ax.bar([name.replace("_", " ").title() for name in names], values, color=colors, width=0.58)
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, value + 8, f"{value:.0f}" if value else "N/R", ha="center", va="bottom")
    ax.axhline(300, color="#C62828", linestyle="--", linewidth=1.5, label="300-label target")
    ax.set(xlabel="Selection strategy", ylabel="Labels to 85% (mean across seeds)", title="EXP-DLJ-01 · Label efficiency")
    ax.set_ylim(0, max(350, max(values, default=0) * 1.15))
    ax.legend(frameon=False)
    fig.tight_layout()
    _save(fig, "exp_dlj_01_rounds_to_target.png")


def chart_exp_02_trajectory(data: dict) -> None:
    fig, ax = plt.subplots(figsize=(8.5, 5.0))
    _plot_line(ax, data["runs"]["cold_start"], "cold_start", "#888888", "Cold start")
    _plot_line(ax, data["runs"]["transfer"], "transfer", "#4CAF50", "Centroid transfer")
    ax.axhline(0.80, linestyle="--", color="#333333", linewidth=1, label="80% target")
    ax.set(xlabel="Target-project labeled items", ylabel="Held-out accuracy", title="EXP-DLJ-02 · Cross-project transfer")
    ax.set_ylim(0, 1.02)
    ax.legend(frameon=False)
    fig.tight_layout()
    _save(fig, "exp_dlj_02_transfer_trajectory.png")


def chart_exp_02_reduction(data: dict) -> None:
    fig, ax = plt.subplots(figsize=(6.8, 4.8))
    values = [data["cold_mean_labels_to_target"], data["transfer_mean_labels_to_target"]]
    displayed = [value if value is not None else 0 for value in values]
    bars = ax.bar(["Cold start", "Centroid transfer"], displayed, color=["#888888", "#4CAF50"], width=0.5)
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 5, f"{value:.0f}" if value is not None else "N/R", ha="center")
    reduction = data["reduction_percent"]
    if reduction is not None:
        ax.text(0.5, 0.92, f"{reduction:.1f}% fewer target labels", transform=ax.transAxes, ha="center", fontsize=12, fontweight="bold")
    ax.set(ylabel="Mean target labels to 80%", title="EXP-DLJ-02 · Cold-start reduction")
    ax.set_ylim(0, max(50, max(displayed) * 1.35))
    fig.tight_layout()
    _save(fig, "exp_dlj_02_reduction_bar.png")


def generate_charts() -> None:
    _style()
    first = json.loads((RESULTS / "exp_dlj_01_results.json").read_text(encoding="utf-8"))
    second = json.loads((RESULTS / "exp_dlj_02_results.json").read_text(encoding="utf-8"))
    chart_exp_01_trajectory(first)
    chart_exp_01_target(first)
    chart_exp_02_trajectory(second)
    chart_exp_02_reduction(second)


if __name__ == "__main__":
    generate_charts()
    print(f"Wrote 4 charts to {CHARTS}")
