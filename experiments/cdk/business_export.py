"""Export C25 dealer-level measurements, paired seed estimates and figures."""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from .business import ARMS, ratio, simulate
from .generate import generate, write_json
from .replay import Row
from .run import ROOT, digest, estimates

METRICS = {
    2: {
        "dead_stock_usd": ("Dead stock", "USD"),
        "stockout_days": ("Stockout days", "dealer-days"),
        "fill_rate": ("Fill rate", "fulfilled / demanded"),
    },
    3: {
        "dispersion_usd": ("Matched appraisal dispersion", "USD"),
        "mean_error_usd": ("Absolute valuation error", "USD"),
        "mean_days": ("Time to sale", "days"),
    },
    7: {
        "booking_rate": ("Booking rate", "bookings / contacted"),
        "completion_rate": ("60-day completion", "remedies / contacted"),
    },
}
PROTOCOL = {
    2: "C21 categories are the only item identifiers. Start each category with 12 units at a synthetic $1/unit on Jan 15. Advance the calendar daily, receiving earlier orders before issuing demand. Use C21 demand = round(3 + 15 * trailing_demand * (0.6 + seasonal_index)); lead = 1 + round(6 * supplier_lead_time) days in both arms. Learning orders up to 6/12/18 units of inventory position; fixed policy replenishes to 12 below par. Normalize actual on-hand by 18, clipped at one, subject to both C21 and live eligibility. Train on supported first same-item demand filled after the order lead time, once the 90-day receipt matures. Days 0–274 warm up; report days 275–364. Dead stock is on-hand cost in categories with no demand during the final 90 days. Stockout days count a dealer-day once. C21 action truth uses its original immediate-order scenario.",
    3: "Three independent appraiser learners per dealer use the C21 vehicle matches and occurrence times. All controls always choose the middle band. Aging and unsold censoring at 90 days. Value at C21 USD band midpoint; absolute error uses observed net proceeds on sold appraisals only. All appraisals count toward mean time to sale. Dispersion is the mean population SD across complete three-appraiser vehicle matches only. The shared middle midpoint gives exactly $0 control dispersion, so strict reduction is impossible. A supported sale within 10% of realized net proceeds is positive training evidence, available no earlier than both C21 maturity and sale. Unsold cases supply no net-sale label.",
    7: "Follow all 1,200 eligible C21 vehicles per seed; required notices are held constant and only the supplemental channel varies. The control cycles phone, text, email in schema order, skipping ineligible channels. Report simulated bookings and completed 60-day remedies separately per contacted vehicle, including missing/cancelled learning receipts. A supported booking with a completed remedy is positive evidence at 60 days. Empty channel denominators yield null.",
}


def pooled(exp: int, runs: list[Row], arm: str, channel: str = "all") -> Row:
    kpis = [r["arms"][arm]["kpis"] for r in runs]

    def total(key: str) -> float:
        return sum(k[key] for k in kpis)

    if exp == 2:
        return dict(
            dead_stock_usd=total("dead_stock_usd"),
            stockout_days=total("stockout_days"),
            fill_rate=ratio(total("filled"), int(total("demand"))),
        )
    if exp == 3:
        return dict(
            dispersion_usd=ratio(
                total("dispersion_sum_usd"), int(total("matched_vehicles"))
            ),
            mean_error_usd=ratio(total("absolute_error_sum_usd"), int(total("sold"))),
            mean_days=ratio(total("days_sum"), int(total("appraisals"))),
        )
    contacted = sum(k[channel]["contacted"] for k in kpis)
    return dict(
        booking_rate=ratio(sum(k[channel]["booked"] for k in kpis), contacted),
        completion_rate=ratio(sum(k[channel]["completed"] for k in kpis), contacted),
    )


def interval(values: list[float | None]) -> Row:
    if any(v is None for v in values):
        return dict(mean=None, low=None, high=None, seed_values=values)
    return estimates([v for v in values if v is not None])


def panel(exp: int, runs: list[Row], seeds: list[int], channel: str = "all") -> Row:
    panels = [[r for r in runs if r["seed"] == s] for s in seeds]
    by_arm = {
        arm: [pooled(exp, group, arm, channel) for group in panels] for arm in ARMS
    }
    out: Row = {}
    for metric in METRICS[exp]:
        values = {a: [v[metric] for v in by_arm[a]] for a in ARMS}
        deltas = [
            x - y if x is not None and y is not None else None
            for x, y in zip(*values.values(), strict=True)
        ]
        out[metric] = {
            **{a: interval(v) for a, v in values.items()},
            "paired_difference": interval(deltas),
        }
    return out


def draw(path: Path, exp: int, payload: Row) -> None:
    metrics = METRICS[exp]
    figure = Figure(figsize=(8, 2.6 * len(metrics)), layout="constrained")
    FigureCanvasAgg(figure)
    axes = [figure.add_subplot(len(metrics), 1, i + 1) for i in range(len(metrics))]
    for ax, (metric, (title, unit)) in zip(axes, metrics.items(), strict=True):
        groups = payload["channels"] if exp == 7 else {"All dealers": payload["group"]}
        for i, arm in enumerate(ARMS):
            for j, group in enumerate(groups.values()):
                summary = group[metric][arm]
                x = j + (i - 0.5) * 0.25
                label = arm if j == 0 else None
                vals = [v for v in summary["seed_values"] if v is not None]
                ax.scatter([x] * len(vals), vals, color=f"C{i}", alpha=0.35, marker="o")
                if summary["mean"] is not None:
                    ax.errorbar(
                        x,
                        summary["mean"],
                        yerr=summary["high"] - summary["mean"],
                        fmt="D",
                        capsize=4,
                        color=f"C{i}",
                        label=label,
                    )
        ax.set(
            xticks=list(range(len(groups))),
            xticklabels=[g.replace("_followup", "") for g in groups],
            ylabel=unit,
            title=title,
            xlim=(-0.6, len(groups) - 0.4),
        )
        ax.grid(axis="y", alpha=0.25)
    axes[0].legend()
    figure.suptitle(f"EX-{exp} · Five dealers · Three paired seeds")
    figure.savefig(path, dpi=150)


def export(experiments: list[int], seed: int, output: Path, cli: list[int]) -> None:
    from copilot_sdk.scoring import scorer as sdk_module  # type: ignore[import]

    canonical = ROOT / "fixtures/cdk"
    metadata = json.loads((canonical / "manifest.json").read_bytes())
    seeds = list(range(seed, seed + 3))
    runs: dict[int, list[Row]] = {e: [] for e in experiments}
    inputs: dict[int, dict[int, dict[str, str]]] = {e: {} for e in experiments}
    with TemporaryDirectory() as tmp:
        for s in seeds:
            directory = (
                canonical
                if s == metadata["cli_arguments"]["seed"]
                else Path(tmp) / str(s)
            )
            manifest = metadata if directory == canonical else generate(s, directory)

            def read(relative: str) -> Row:
                raw = (directory / relative).read_bytes()
                if hashlib.sha256(raw).hexdigest() != manifest["file_hashes"][relative]:
                    raise ValueError(f"Fixture digest mismatch: {relative}")
                return json.loads(raw)

            schema = read("schema.json")
            for exp in experiments:
                files = ["schema.json"]
                for dealer in sorted(manifest["counts"]):
                    relative = f"{dealer}/EX-{exp}.json"
                    fixture = read(relative)
                    if (
                        fixture["dealer"] != dealer
                        or fixture["experiment"] != f"EX-{exp}"
                    ):
                        raise ValueError("Unexpected fixture identity")
                    runs[exp].append(
                        simulate(fixture, schema["surfaces"][fixture["surface"]], s)
                    )
                    files.append(relative)
                inputs[exp][s] = {k: manifest["file_hashes"][k] for k in files}
    for exp, dealers in runs.items():
        path = output / f"EX-{exp}"
        group = panel(exp, dealers, seeds)
        payload: Row = dict(
            experiment=f"EX-{exp}",
            seeds=seeds,
            dealers=dealers,
            group=group,
            protocol=PROTOCOL[exp],
            units={m: u for m, (_, u) in METRICS[exp].items()},
            uncertainty="Pool raw counts within seed. Report all three seeds, mean and descriptive paired 95% t interval (df=2).",
            gate="C22 gate per category over last 100 issued, SDK conservation gate on learn. Frozen control has no learner.",
            checkpoints="Gates at issuance. Recall checkpoint KPIs describe eventual 60-day outcomes of that issuance cohort.",
            accuracy="Correct executed action vs C21 evaluation.correct_action per scored opportunity, separately from business KPIs.",
        )
        payload["action_accuracy"] = {
            a: interval(
                [
                    ratio(
                        sum(r["arms"][a]["correct"] for r in dealers if r["seed"] == s),
                        sum(r["arms"][a]["scored"] for r in dealers if r["seed"] == s),
                    )
                    for s in seeds
                ]
            )
            for a in ARMS
        }
        if exp == 2:
            payload["dead_stock_reduced_without_worse_fill"] = (
                group["dead_stock_usd"]["paired_difference"]["mean"] < 0
                and group["fill_rate"]["paired_difference"]["mean"] >= 0
            )
        if exp == 3:
            payload["dispersion_strictly_reduced"] = (
                group["dispersion_usd"]["paired_difference"]["mean"] < 0
            )
            payload["error_below_twice_control"] = (
                group["mean_error_usd"]["learning"]["mean"]
                < 2 * group["mean_error_usd"]["control"]["mean"]
            )
        if exp == 7:
            channels = list(dealers[0]["arms"]["control"]["kpis"])
            payload["channels"] = {c: panel(exp, dealers, seeds, c) for c in channels}
            payload["dealer_channels"] = {
                name: {
                    c: panel(exp, [r for r in dealers if r["dealer"] == name], seeds, c)
                    for c in channels
                }
                for name in sorted({r["dealer"] for r in dealers})
            }
        write_json(path / "series.json", payload)
        draw(path / "chart.png", exp, payload)
        write_json(
            path / "manifest.json",
            dict(
                seeds=seeds,
                inputs=inputs[exp],
                generator_version=metadata["generator_version"],
                code_revision=subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
                ).strip(),
                code={p.name: digest(p) for p in Path(__file__).parent.glob("*.py")},
                sdk_scorer_sha256=digest(Path(sdk_module.__file__)),
                versions={
                    **{
                        p: version(p)
                        for p in (
                            "copilot-sdk",
                            "graph-attention-engine",
                            "numpy",
                            "matplotlib",
                        )
                    },
                    "python": platform.python_version(),
                },
                cli=f"python -m experiments.cdk.run --experiments {','.join(map(str, cli))} --seed {seed}",
                outputs={f: digest(path / f) for f in ("series.json", "chart.png")},
            ),
        )
