"""Held-out growth and sequential adaptation under the fixed Round 4 synthetic law."""

from __future__ import annotations

import hashlib
import json
from collections import deque
from copy import deepcopy
from importlib import import_module, metadata
from pathlib import Path
from typing import Any

import matplotlib
import numpy as np
from scipy.optimize import minimize_scalar  # type: ignore[import]
from threadpoolctl import threadpool_limits  # type: ignore[import]

matplotlib.use("Agg")
import matplotlib.pyplot as plt

audit = import_module(
    "audit_v4"
)  # Archived implementation also verifies installed scorer bytes.
ROOT = Path(__file__).resolve().parent
POINTS = (100, 200, 500, 1000, 2000)
ARMS = ("learning", "frozen", "checkpoint")
PHASES = (
    "Baseline",
    "Feature inversion",
    "First return",
    "Action rotation",
    "Second return",
)
COSTLY = audit.actions.index("escalate")
Row = dict[str, Any]


def dataset(seed: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    # Changing n in the original draw would change its categories and label noise.
    base = audit.cases(seed, n=5900, law=17013)
    extra = audit.cases(seed + 1_000_000, n=3500, law=17013)
    x, c, y = (np.concatenate((a, b)) for a, b in zip(base, extra))
    return x, c, y


def training_ids() -> np.ndarray:
    return np.r_[5000:5100, 5900:7800]


def panel_ids(index: int) -> np.ndarray:
    start = 5500 if index == 0 else 7800 + (index - 1) * 400
    return np.arange(start, start + 400)


def initial(x: np.ndarray, c: np.ndarray, y: np.ndarray) -> Any:
    model = audit.start(x, c, y, [])
    for lo in range(4900, 5000, 20):
        issued = audit.issue(model, x, c, range(lo, lo + 20))
        audit.learn(model, x, c, y, issued, "explicit")
    return model


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def metrics(y: np.ndarray, p: np.ndarray) -> Row:
    cm = np.bincount(4 * y + p, minlength=16).reshape(4, 4)
    recall = 100 * cm.diagonal() / cm.sum(axis=1)
    return dict(
        correct=int(cm.trace()),
        macro_pp=float(recall.mean()),
        recall_pct=recall.tolist(),
        confusion=cm.tolist(),
    )


def sweep(seed: int, points: tuple[int, ...] = POINTS) -> Row:
    if not points or points != POINTS[: len(points)]:
        raise ValueError("Use a nonempty prefix of the locked checkpoints")
    x, c, y = dataset(seed)
    base = initial(x, c, y)
    active = deepcopy(base)
    ids = training_ids()
    panels = []
    for lo in range(0, points[-1], 20):
        issued = audit.issue(active, x, c, ids[lo : lo + 20])
        audit.learn(active, x, c, y, issued, "explicit")
        end = lo + 20
        if end not in points:
            continue
        panel = panel_ids(points.index(end))
        result: Row = dict(
            checkpoint=end, case_ids=panel.tolist(), labels=y[panel].tolist()
        )
        for name, model in (("frozen", base), ("learning", active)):
            geometry = model.mu.copy()
            pred = audit.predict(geometry, x[panel], c[panel])
            result[name] = dict(
                predictions=pred.tolist(),
                metrics=metrics(y[panel], pred),
                geometry_sha256=digest(geometry.tobytes()),
                updates=int(model.decision_count),
            )
        panels.append(result)
    return dict(seed=seed, panels=panels)


def shifted(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    features, labels = x.copy(), y.copy()
    features[400:800, :2] = 1 - features[400:800, :2]
    labels[1200:1600] = (labels[1200:1600] + 1) % 4
    return features, labels


def recovery(correct: np.ndarray, start: int) -> int | None:
    """First complete rolling 100-case window reaching the preceding 100-case rate."""
    target = correct[start - 100 : start].sum()
    for elapsed in range(100, 401, 20):
        if correct[start + elapsed - 100 : start + elapsed].sum() >= target:
            return elapsed
    return None


def drift(seed: int) -> Row:
    full_x, full_c, full_y = dataset(seed)
    active = initial(full_x, full_c, full_y)
    control = active.mu.copy()
    snapshot = control.copy()
    ids = training_ids()
    x, y = shifted(full_x[ids], full_y[ids])
    c = full_c[ids]
    predictions = {name: np.empty(2000, int) for name in ARMS}
    pending: deque[list] = deque()
    batches: list[Row] = []
    totals = {name: 0 for name in ARMS}
    misses = totals.copy()
    version = -1
    for lo in range(0, 2000, 20):
        if len(pending) == 2:
            audit.learn(active, x, c, y, pending.popleft(), "explicit")
        block = slice(lo, lo + 20)
        issued = audit.issue(active, x, c, range(lo, lo + 20))
        pending.append(issued)
        predictions["learning"][block] = [s.action_index for _, s in issued]
        predictions["frozen"][block] = audit.predict(control, x[block], c[block])
        predictions["checkpoint"][block] = audit.predict(snapshot, x[block], c[block])
        row: Row = dict(
            end=lo + 20,
            checkpoint_source_end=version,
            verified_stream_cases_at_issue=max(0, lo - 20),
        )
        for name, p in predictions.items():
            ok = p[block] == y[block]
            totals[name] += int(ok.sum())
            misses[name] += int(np.sum(~ok & (y[block] == COSTLY)))
            row[name] = dict(
                accuracy_pct=float(100 * ok.mean()),
                cumulative_correct=totals[name],
                cumulative_costly_misses=misses[name],
            )
        batches.append(row)
        if lo + 20 in (400, 1200):
            snapshot = active.mu.copy()
            version = lo + 20
    return dict(
        seed=seed,
        labels=y.tolist(),
        predictions={k: v.tolist() for k, v in predictions.items()},
        batches=batches,
        recovery=[
            recovery(predictions["learning"] == y, t) for t in (400, 800, 1200, 1600)
        ],
    )


def weights(n: int) -> np.ndarray:
    return np.random.default_rng(7401).multinomial(n, np.full(n, 1 / n), size=2000) / n


def interval(values: np.ndarray, w: np.ndarray) -> list:
    samples = w @ values
    return np.stack(
        (values.mean(axis=0), *np.percentile(samples, [2.5, 97.5], axis=0)), axis=-1
    ).tolist()


def power_fit(x: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    # Profile the scale analytically; normalize time by 100 for numerical conditioning.
    def residual(exponent: float) -> float:
        basis = (x / 100) ** exponent
        return float(np.sum((y - (y @ basis) / (basis @ basis) * basis) ** 2))

    fit = minimize_scalar(residual, bounds=(-5, 5), method="bounded")
    if not fit.success:
        raise ValueError("Power curve fit failed")
    exponent = float(fit.x)
    basis = x**exponent
    return float((y @ basis) / (basis @ basis)), exponent


def curve_values(name: str, params: list[float], x: np.ndarray) -> np.ndarray:
    a, b = params
    if name == "power":
        return a * x**b
    return a + b * (np.log(x) if name == "log" else x)


def fits(gaps: np.ndarray, w: np.ndarray) -> Row:
    x = np.asarray(POINTS, float)
    y = gaps.mean(axis=0)
    candidates = {}
    for name in ("linear", "log", "power"):
        if name == "power":
            params = list(power_fit(x, y))
        else:
            coordinate = np.log(x) if name == "log" else x
            params = np.linalg.lstsq(
                np.column_stack([np.ones(len(x)), coordinate]), y, rcond=None
            )[0].tolist()
        rss = float(np.sum((curve_values(name, params, x) - y) ** 2))
        # Same five mean accuracy gaps, Gaussian residual scale and parameter count for all fits.
        candidates[name] = dict(
            parameters=params, rss=rss, aic=5 * np.log(rss / 5) + 2 * 3
        )
    draws = [power_fit(x, sample)[1] for sample in w @ gaps]
    return dict(
        models=candidates,
        best=min(candidates, key=lambda k: candidates[k]["aic"]),
        exponent_ci=np.percentile(draws, [2.5, 97.5]).tolist(),
    )


def summarize_sweep(runs: list[Row]) -> Row:
    w = weights(len(runs))
    result: Row = {}
    for arm in ("learning", "frozen"):
        result[arm] = {}
        for metric in ("correct", "recall_pct", "macro_pp"):
            matrix = np.array(
                [[p[arm]["metrics"][metric] for p in r["panels"]] for r in runs]
            )
            result[arm][metric] = interval(matrix.reshape(len(runs), -1), w)
            if metric == "recall_pct":
                result[arm][metric] = (
                    np.array(result[arm][metric]).reshape(len(POINTS), 4, 3).tolist()
                )
    gap = np.array(
        [
            [
                p["learning"]["metrics"]["correct"] - p["frozen"]["metrics"]["correct"]
                for p in r["panels"]
            ]
            for r in runs
        ]
    )
    pp = gap / 4
    result.update(
        extra_correct=interval(gap, w),
        gap_pp=interval(pp, w),
        successive_growth_pp=interval(np.diff(pp, axis=1), w),
        net_growth_pp=interval(pp[:, -1] - pp[:, 0], w),
        fit=fits(pp, w),
    )
    return result


def summarize_drift(runs: list[Row]) -> Row:
    w = weights(len(runs))
    result: Row = dict(arms={})
    for name in ARMS:
        arm = {}
        for field in ("cumulative_correct", "cumulative_costly_misses", "accuracy_pct"):
            values = np.array([[b[name][field] for b in r["batches"]] for r in runs])
            arm[field] = interval(values, w)
        result["arms"][name] = arm
    gaps = np.array(
        [
            [
                b["learning"]["cumulative_correct"] - b["frozen"]["cumulative_correct"]
                for b in r["batches"]
            ]
            for r in runs
        ]
    )
    slopes = np.diff(gaps, axis=1, prepend=0) * 5  # 100 * delta correct / 20 decisions
    phase = slopes.reshape(len(runs), 5, 20)
    means = phase.mean(axis=2)
    changes = interval(np.diff(means, axis=1), w)
    result.update(
        gap=interval(gaps, w),
        overall_gap_pp=interval(gaps[:, -1] / 20, w),
        slope_pp=interval(slopes, w),
        phase_slope_pp=interval(means, w),
        slope_change_pp=changes,
        consistent_acceleration=all(row[1] > 0 for row in changes),
        within_phase_last100_minus_first100_pp=interval(
            phase[:, :, -5:].mean(2) - phase[:, :, :5].mean(2), w
        ),
    )
    result["recovery"] = []
    for j in range(4):
        elapsed = [r["recovery"][j] for r in runs if r["recovery"][j] is not None]
        result["recovery"].append(
            dict(
                recovered=len(elapsed),
                censored=len(runs) - len(elapsed),
                median_if_recovered=float(np.median(elapsed)) if elapsed else None,
            )
        )
    return result


def assert_parity(panel: Row, archived: Row, original: bool = False) -> None:
    labels = archived["labels" if original else "panel_labels"]
    prefix = "history/" if original else "replay/"
    if panel["labels"] != labels:
        raise ValueError("Round 4 labels differ")
    for key, arm in (("frozen", "frozen"), ("learning", "explicit")):
        if panel[key]["predictions"] != archived["arms"][prefix + arm]["predictions"]:
            raise ValueError(f"Archived {arm} predictions differ")


def line(ci: list) -> str:
    return f"{ci[0]:+.2f} [{ci[1]:+.2f}, {ci[2]:+.2f}]"


def superlinear(s: Row) -> bool:
    return s["fit"]["best"] == "power" and s["fit"]["exponent_ci"][0] > 1


def threshold(s: Row) -> int | None:
    return next((t for t, p in zip(POINTS, s["gap_pp"]) if p[0] >= 19), None)


def plots(result: Row, folder: Path) -> None:
    folder.mkdir(exist_ok=True)
    teal, purple = "#006d77", "#6941a5"
    fig, ax = plt.subplots(figsize=(9, 5.4), layout="constrained")
    for name, color, marker in (
        ("development", teal, "o"),
        ("confirmation", purple, "s"),
    ):
        s = result["sweep"][name]["summary"]
        mean, low, high = np.array(s["gap_pp"]).T
        ax.errorbar(
            POINTS,
            mean,
            yerr=[mean - low, high - mean],
            fmt=marker,
            color=color,
            capsize=4,
            label=f"{name.capitalize()} · 50 streams",
        )
        x = np.linspace(100, 2000, 300)
        best = s["fit"]["best"]
        ax.plot(
            x,
            curve_values(best, s["fit"]["models"][best]["parameters"], x),
            color=color,
            ls="-" if name == "development" else "--",
            label=f"{name.capitalize()} · {best} fit",
        )
    ax.axhline(19, color="#6b7074", lw=1, ls=":", label="19 pp reference")
    ax.set(
        xlabel="Verified learning decisions after 100 history cases",
        ylabel="Held-out accuracy gap (pp)",
        xticks=POINTS,
        title="How much does continued learning add on fresh cases?",
    )
    if all(
        superlinear(result["sweep"][k]["summary"])
        for k in ("development", "confirmation")
    ):
        ax.set_title("Super-linear compounding confirmed on held-out data")
    ax.grid(axis="y", alpha=0.2)
    ax.legend(frameon=False, fontsize=9, ncol=2)
    fig.savefig(folder / "held_out_gap.png", dpi=160)
    plt.close(fig)

    d = result["drift"]["summary"]
    x = np.arange(20, 2001, 20, dtype=float)
    for slope in (False, True):
        fig, ax = plt.subplots(figsize=(10, 5.7), layout="constrained")
        colors = ("white", "#ffe6b3", "#e6f2ee", "#eeddf3", "#e6f2ee")
        for j, name in enumerate(PHASES):
            ax.axvspan(400 * j, 400 * (j + 1), color=colors[j], zorder=0)
            ax.text(
                400 * j + 200,
                1.01,
                name,
                transform=ax.get_xaxis_transform(),
                ha="center",
                fontsize=9,
            )
        if slope:
            m, lo, hi = np.array(d["slope_pp"]).T
            ax.fill_between(
                x, lo, hi, color=teal, alpha=0.15, label="95% paired stream interval"
            )
            ax.plot(
                x,
                m,
                color=teal,
                lw=1.4,
                label="Extra correct per 100, each 20-case batch",
            )
            for j, effect in enumerate(d["phase_slope_pp"]):
                ax.hlines(
                    effect[0],
                    j * 400,
                    (j + 1) * 400,
                    color=purple,
                    lw=3,
                    label="Phase average" if j == 0 else None,
                )
            ax.axhline(0, color="black", lw=0.7)
            title, ylabel, filename = (
                "Does the learning advantage accelerate at each change?",
                "Change in cumulative gap (correct per 100)",
                "gap_acceleration.png",
            )
        else:
            curves = []
            for name, color in (("learning", teal), ("frozen", purple)):
                m = np.r_[0, np.asarray(d["arms"][name]["cumulative_correct"])[:, 0]]
                ax.plot(np.r_[0, x], m, color=color, lw=2.3, label=name.capitalize())
                curves.append(m)
            ax.fill_between(np.r_[0, x], *curves, color=teal, alpha=0.12)
            title, ylabel, filename = (
                "Correct decisions accumulated through two disruptions and returns",
                "Cumulative correct per stream",
                "cumulative_correct.png",
            )
        ax.set(
            xlim=(0, 2000), xlabel="Issued decisions · 50 paired streams", ylabel=ylabel
        )
        ax.set_title(title, pad=27)
        ax.legend(
            frameon=False, loc="upper left" if not slope else "lower right", fontsize=9
        )
        ax.grid(axis="y", alpha=0.18)
        fig.savefig(folder / filename, dpi=160)
        plt.close(fig)


def verdict(r: Row) -> str:
    names = ("development", "confirmation")
    dev, confirm = (r["sweep"][n]["summary"] for n in names)
    d = r["drift"]["summary"]
    end = confirm["gap_pp"][-1][0]
    shape_ok = superlinear(dev) and superlinear(confirm)
    first = threshold(confirm)
    cutoff = (
        f"{first:,} decisions"
        if first
        else "no tested checkpoint through 2,000 decisions"
    )
    out = [
        "# Does the held-out learning advantage compound?",
        "",
        f"The confirmation gap reached **{end:.2f} percentage points** at 2,000 learning decisions. "
        f"The confirmation mean widened by {confirm['net_growth_pp'][0]:.2f} points from 100 to 2,000. "
        + (
            f"The first measured mean above or equal to 19 pp was at {cutoff}. "
            if first
            else "It remained below 19 pp at every measured checkpoint. "
        )
        + (
            "Both cohorts supported super-linear growth."
            if shape_ok
            else "The two cohorts did not validate super-linear growth."
        ),
        "",
        "## Held-out accuracy",
        "",
        "Each row uses a fresh 400-case panel per stream. Both arms score identical cases. Brackets give paired 95% intervals from 2,000 whole-stream resamples. A gain of four correct decisions per 400 equals one accuracy point.",
        "",
        "| Verified decisions | Development extra correct / 400 | Development gap (pp) | Confirmation extra correct / 400 | Confirmation gap (pp) |",
        "|---:|---:|---:|---:|---:|",
    ]
    for j, t in enumerate(POINTS):
        out.append(
            f"| {t:,} | {line(dev['extra_correct'][j])} | {line(dev['gap_pp'][j])} | {line(confirm['extra_correct'][j])} | {line(confirm['gap_pp'][j])} |"
        )
    out.extend(
        [
            "",
            "### Action recalls",
            "",
            "Each cell gives learning / frozen in percent, averaged across streams. The archive includes paired-stream intervals for each arm and checkpoint.",
            "",
            "| Cohort | Decisions | Macro | "
            + " | ".join(str(a).capitalize() for a in audit.actions)
            + " |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for name, summary in zip(names, (dev, confirm)):
        for j, end_point in enumerate(POINTS):
            learn, frozen = summary["learning"], summary["frozen"]
            macro = f"{learn['macro_pp'][j][0]:.2f} / {frozen['macro_pp'][j][0]:.2f}"
            recalls = " | ".join(
                f"{a[0]:.2f} / {b[0]:.2f}"
                for a, b in zip(learn["recall_pct"][j], frozen["recall_pct"][j])
            )
            out.append(f"| {name.capitalize()} | {end_point:,} | {macro} | {recalls} |")
    out.extend(
        [
            "",
            "### Shape of the curve",
            "",
            "| Cohort | Linear AIC | Power AIC | Log AIC | Lowest AIC | Power exponent [95% CI] | 2,000 minus 100 (pp) |",
            "|---|---:|---:|---:|---|---:|---:|",
        ]
    )
    for name, s in zip(names, (dev, confirm)):
        f = s["fit"]
        aics = " | ".join(
            f"{f['models'][k]['aic']:.2f}" for k in ("linear", "power", "log")
        )
        out.append(
            f"| {name.capitalize()} | {aics} | {f['best']} | {f['models']['power']['parameters'][1]:.3f} [{f['exponent_ci'][0]:.3f}, {f['exponent_ci'][1]:.3f}] | {line(s['net_growth_pp'])} |"
        )
    out.extend(
        [
            "",
            "Models fit the five checkpoint means on the accuracy-gap scale. The log model is linear in log decisions. AIC ranks these three descriptive fits; the exponent interval resamples full trajectories. "
            + (
                "The historical exponent 1.387 falls outside both fitted intervals."
                if all(
                    not s["fit"]["exponent_ci"][0]
                    <= 1.387
                    <= s["fit"]["exponent_ci"][1]
                    for s in (dev, confirm)
                )
                else "Compare the historical exponent 1.387 with the intervals above."
            ),
            "",
            "## Decisions through regime changes",
            "",
            "| Arm | Correct / 2,000 [95% CI] | Costly misses / 2,000 [95% CI] |",
            "|---|---:|---:|",
        ]
    )
    for name in ARMS:
        a = d["arms"][name]
        out.append(
            f"| {name.capitalize()} | {line(a['cumulative_correct'][-1])} | {line(a['cumulative_costly_misses'][-1])} |"
        )
    out.extend(
        [
            "",
            "Learning accumulated "
            + ", ".join(
                f"**{line(d['gap'][t//20-1])}** at {t:,}"
                for t in (500, 1000, 1500, 2000)
            )
            + f" extra correct decisions per stream. The overall accuracy difference was **{line(d['overall_gap_pp'])} pp**.",
            "",
            "| Phase | Extra correct per 100 issued | Change in rate from prior phase | Last 100 minus first 100, rate difference | Recovery decisions, median among recovered | Recovered / 50 |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for j, phase in enumerate(PHASES):
        recovery_row = d["recovery"][j - 1] if j else {}
        elapsed = recovery_row.get("median_if_recovered")
        out.append(
            f"| {phase} | {line(d['phase_slope_pp'][j])} | {line(d['slope_change_pp'][j-1]) if j else '—'} | {line(d['within_phase_last100_minus_first100_pp'][j])} | {elapsed if elapsed is not None else '—'} | {str(recovery_row['recovered'])+' / 50' if j else '—'} |"
        )
    magnitude = ">15 pp" if end > 15 else "10–15 pp" if end >= 10 else "<10 pp"
    out.extend(
        [
            "",
            "The diagnostic checkpoint uses knowledge of stable-period ends. It freezes the adapting geometry as issued through decisions 399 and 1,199, with the two most recently issued batches still awaiting feedback. Recovery is the first complete trailing 100 decisions matching the preceding phase’s final 100, checked every 20 decisions. Unrecovered streams are censored at 400.",
            "",
            "## Decision table",
            "",
            "| Question | Observed decision |",
            "|---|---|",
            f"| Which requested magnitude band applies at 2,000? | **{magnitude}** on confirmation ({end:.2f} pp). The protocol calls the >15 pp band “19.6pp-scale.” The measured historical +19.29 pp came from sequential accuracy on 700 overlapping case appearances. |",
            f"| Does the held-out gap grow super-linearly? | {'Supported' if shape_ok else 'Unsupported'} by the fitted trajectory and paired exponent intervals. |",
            f"| When does the observed held-out mean reach 19 pp? | {cutoff.capitalize()}. Inference is limited to the five measured checkpoints. |",
            f"| Does the cumulative gap accelerate at every regime change? | {'Supported in simulation' if d['consistent_acceleration'] else 'Unsupported'} by the four consecutive phase-rate contrasts. The cumulative correct-count difference is the vertical separation at the endpoint. |",
            "",
            "## Reproduction and scope",
            "",
            "Run `python exp_rgi_compounding_v1.py` from jm-service. The original seed 73192 is an audit anchor outside both 50-stream groups. The first checkpoint reproduces all 80,000 archived arm predictions on seeds 80000–80099. The two groups use independent sample streams under one fixed synthetic rule. Both seed ranges appeared in Round 4. Later panels are disjoint from all past and future learning. Regime results use 50 separate seeds 90000–90049. A simulated accuracy gain alone supplies no estimate of customer savings or operational effectiveness.",
            "",
            "[Full results, case predictions and action recalls](exp_rgi_compounding_results.json) · [Held-out curve](exp_rgi_compounding_charts/held_out_gap.png) · [Cumulative correct](exp_rgi_compounding_charts/cumulative_correct.png) · [Gap acceleration](exp_rgi_compounding_charts/gap_acceleration.png)",
        ]
    )
    return "\n".join(out) + "\n"


def main() -> None:
    anchor = sweep(73192, (100,))
    assert_parity(
        anchor["panels"][0],
        audit.report["exp1"]["fresh/native"]["100"]["runs"][0],
        True,
    )
    prior = json.loads((ROOT / "exp_rgi_round4_results.json").read_bytes())["history"][
        "100"
    ]["runs"]
    archived = {r["seed"]: r for r in prior}
    result: Row = dict(
        protocol=dict(
            law=17013,
            actions=audit.actions,
            checkpoints=POINTS,
            training_id_ranges=[[5000, 5100], [5900, 7800]],
            history=[4900, 5000],
            case_key="(stream seed, array index); all ranges half-open",
            continuation="rows 5900:9400 from audit.cases(seed+1000000,n=3500,law=17013)",
            first_panel=[5500, 5900],
            later_panels=[7800, 9400],
            bootstrap_draws=2000,
            bootstrap_seed=7401,
            fits="OLS on five mean gap percentages; same Gaussian AIC up to additive constant, power exponent bootstrapped by stream",
            shift_bounds=[0, 400, 800, 1200, 1600, 2000],
            phases=PHASES,
            batch=20,
            feedback_delay_batches=2,
            stationary_feedback_delay_batches=0,
            costly_action="escalate",
            acceleration="All four successive phase-rate contrasts have positive lower paired bounds",
            shape="Lowest AIC power and lower 95% exponent bound >1 in both cohorts",
            recovery="Trailing 100 matches previous phase's final 100, checked every 20, censored at phase end",
        ),
        versions=dict(
            gae=metadata.version("graph-attention-engine"), numpy=np.__version__
        ),
        hashes={
            p.name: digest(p.read_bytes())
            for p in (
                Path(__file__),
                ROOT / "audit_v4.py",
                ROOT / "exp_rgi_round4_results.json",
                audit.scorer_file,
            )
        },
        reference_73192=anchor,
        sweep={},
    )
    for name, first in (("development", 80000), ("confirmation", 80050)):
        runs = [sweep(seed) for seed in range(first, first + 50)]
        for r in runs:
            assert_parity(r["panels"][0], archived[r["seed"]])
        result["sweep"][name] = dict(runs=runs, summary=summarize_sweep(runs))
        print(name, result["sweep"][name]["summary"]["gap_pp"], flush=True)
    trials = [drift(seed) for seed in range(90000, 90050)]
    result["drift"] = dict(runs=trials, summary=summarize_drift(trials))
    (ROOT / "exp_rgi_compounding_results.json").write_text(
        json.dumps(result, separators=(",", ":"), allow_nan=False) + "\n",
        encoding="utf8",
    )
    plots(result, ROOT / "exp_rgi_compounding_charts")
    (ROOT / "exp_rgi_compounding_verdict.md").write_text(
        verdict(result), encoding="utf8"
    )


if __name__ == "__main__":
    with threadpool_limits(limits=1):
        main()
