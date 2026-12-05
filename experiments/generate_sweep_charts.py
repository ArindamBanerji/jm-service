"""Render seven operating-envelope charts from sweep result JSON."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import TwoSlopeNorm
import numpy as np


RESULTS = Path(__file__).parent / "results"
CHARTS = RESULTS / "charts"


def _save(fig: plt.Figure, filename: str) -> None:
    CHARTS.mkdir(parents=True, exist_ok=True)
    fig.savefig(CHARTS / filename, dpi=150, bbox_inches="tight")
    plt.close(fig)


def _line(data: dict, axis: str, metric: str, title: str, ylabel: str,
          filename: str, *, percent_x: bool = False) -> None:
    pairs = sorted(((float(value), cell) for value, cell in data["axes"][axis].items()),
                   key=lambda pair: pair[0])
    x = np.asarray([value for value, _ in pairs])
    y = np.asarray([np.nan if cell[metric] is None else cell[metric] for _, cell in pairs], dtype=float)
    fig, ax = plt.subplots(figsize=(7.4, 4.8))
    ax.plot(x, y, marker="o", markersize=7, linewidth=2, color="#1565C0")
    for value, cell in pairs:
        metric_value = cell[metric]
        if metric_value is not None:
            label = (f"{metric_value:+.1f}" if metric == "centroid_advantage_pp" else
                     f"{metric_value:.0f}%{'*' if cell.get('censored') else ''}")
            ax.annotate(label,
                        (value, metric_value), xytext=(0, 8), textcoords="offset points", ha="center", fontsize=8)
        else:
            ax.annotate("N/R", (value, 0), xytext=(0, 8), textcoords="offset points", ha="center", fontsize=8)
    ax.axhline(0, color="#555555", linewidth=1, linestyle="--")
    ax.set(xlabel=axis.replace("_", " ").title(), ylabel=ylabel, title=title)
    ax.set_xticks(x, [f"{value:.0%}" if percent_x else f"{value:g}" for value in x])
    ax.grid(alpha=0.2)
    ax.spines[["top", "right"]].set_visible(False)
    if metric == "reduction_pct":
        fig.text(0.5, 0.01, "* Censored run: threshold estimate uses a 525-label cap", ha="center", fontsize=8)
    fig.tight_layout()
    _save(fig, filename)


def _heatmap(data: dict, grid_key: str, rows: list[float], columns: list[float],
             metric: str, title: str, xlabel: str, ylabel: str, filename: str,
             *, percent_columns: bool = False, percent_rows: bool = False) -> None:
    grid = data[grid_key]
    matrix = np.asarray([[grid[str(row)][str(column)][metric] if grid[str(row)][str(column)][metric] is not None
                          else np.nan for column in columns] for row in rows], dtype=float)
    finite = matrix[np.isfinite(matrix)]
    extent = max(1.0, float(np.max(np.abs(finite))) if finite.size else 1.0)
    cmap = plt.get_cmap("RdYlGn").copy()
    cmap.set_bad("#eeeeee")
    fig, ax = plt.subplots(figsize=(7.6, 5.4))
    image = ax.imshow(matrix, aspect="auto", cmap=cmap, norm=TwoSlopeNorm(vmin=-extent, vcenter=0, vmax=extent))
    ax.set_xticks(range(len(columns)), [f"{value:.0%}" if percent_columns else f"{value:g}" for value in columns])
    ax.set_yticks(range(len(rows)), [f"{value:.0%}" if percent_rows else f"{value:g}" for value in rows])
    ax.set(xlabel=xlabel, ylabel=ylabel, title=title)
    for i in range(len(rows)):
        for j in range(len(columns)):
            value = matrix[i, j]
            cell = grid[str(rows[i])][str(columns[j])]
            suffix = "*" if cell.get("censored") else ""
            ax.text(j, i, f"{value:+.1f}{suffix}" if np.isfinite(value) else "N/R",
                    ha="center", va="center", color="black", fontsize=9)
    fig.colorbar(image, ax=ax, label="Centroid advantage (pp)" if metric == "centroid_advantage_pp" else "Transfer reduction (%)")
    if metric == "reduction_pct":
        fig.text(0.5, 0.01, "* Censored run: threshold estimate uses a 525-label cap", ha="center", fontsize=8)
    fig.tight_layout()
    _save(fig, filename)


def generate_sweep_charts() -> None:
    first = json.loads((RESULTS / "exp_dlj_01_sweep_results.json").read_text(encoding="utf-8"))
    second = json.loads((RESULTS / "exp_dlj_02_sweep_results.json").read_text(encoding="utf-8"))
    _line(first, "noise_level", "centroid_advantage_pp", "EXP-DLJ-01 · Noise sensitivity",
          "Centroid advantage (percentage points)", "exp_dlj_01_sweep_noise.png", percent_x=True)
    _line(first, "n_factors", "centroid_advantage_pp", "EXP-DLJ-01 · Feature dimensionality",
          "Centroid advantage (percentage points)", "exp_dlj_01_sweep_dimensionality.png")
    _line(first, "n_categories", "centroid_advantage_pp", "EXP-DLJ-01 · Category count",
          "Centroid advantage (percentage points)", "exp_dlj_01_sweep_categories.png")
    _heatmap(first, "heatmap_noise_x_factors", [0.0, 0.05, 0.10, 0.20], [4, 6, 8, 10],
             "centroid_advantage_pp", "EXP-DLJ-01 · Active-learning operating envelope",
             "Number of factors", "Training-label noise", "exp_dlj_01_sweep_heatmap.png", percent_rows=True)
    _line(second, "source_size", "reduction_pct", "EXP-DLJ-02 · Source training size",
          "Target-label reduction (%)", "exp_dlj_02_sweep_source_size.png")
    _line(second, "target_similarity", "reduction_pct", "EXP-DLJ-02 · Target rule similarity",
          "Target-label reduction (%)", "exp_dlj_02_sweep_similarity.png", percent_x=True)
    _heatmap(second, "heatmap_source_x_similarity", [500, 1000, 2000, 3000], [0.25, 0.5, 0.75, 1.0],
             "reduction_pct", "EXP-DLJ-02 · Transfer operating envelope",
             "Fraction of category rules retained", "Source training items",
             "exp_dlj_02_sweep_heatmap.png", percent_columns=True)


if __name__ == "__main__":
    generate_sweep_charts()
    print(f"Wrote 7 sweep charts to {CHARTS}")
