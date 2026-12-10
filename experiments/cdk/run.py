"""Run paired CDK experiments and write their series, figures and provenance."""

from __future__ import annotations

import argparse
import hashlib
import json
from importlib.metadata import version
from pathlib import Path
from statistics import mean, stdev
from tempfile import TemporaryDirectory

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from .generate import generate, write_json
from .replay import Row, replay

ROOT = Path(__file__).resolve().parents[2]
T95_DF2 = 4.3026527297


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def estimates(values: list[float]) -> Row:
    # Fixed three-seed panel, paired by seed. Intervals are descriptive.
    center = mean(values)
    margin = T95_DF2 * stdev(values) / len(values) ** 0.5
    return dict(
        mean=center, low=center - margin, high=center + margin, seed_values=values
    )


def aggregate(stores: list[Row], seeds: list[int]) -> list[Row]:
    names = list(stores[0]["arms"])
    length = max(len(s["arms"][names[0]]["windows"]) for s in stores)
    output = []
    for window in range(length):
        rates: dict[str, list[float]] = {name: [] for name in names}
        business: dict[str, list[float]] = {name: [] for name in names}
        counts = []
        for seed in seeds:
            for name in names:
                rows = [
                    s["arms"][name]["windows"][window]
                    for s in stores
                    if s["seed"] == seed and window < len(s["arms"][name]["windows"])
                ]
                n = sum(r["n"] for r in rows)
                rates[name].append(sum(r["correct"] for r in rows) / n)
                business[name].append(sum(r["successes"] for r in rows) / n)
                counts.append(
                    dict(
                        seed=seed,
                        arm=name,
                        n=n,
                        correct=sum(r["correct"] for r in rows),
                        successes=sum(r["successes"] for r in rows),
                    )
                )
        output.append(
            dict(
                window=window + 1,
                counts=counts,
                arms={name: estimates(rates[name]) for name in names},
                business_arms={name: estimates(business[name]) for name in names},
                paired_accuracy_difference=estimates(
                    [x - y for x, y in zip(*rates.values())]
                ),
                paired_business_difference=estimates(
                    [x - y for x, y in zip(*business.values())]
                ),
            )
        )
    return output


def chart(path: Path, exp: int, points: list[Row], runs: list[Row]) -> None:
    with plt.style.context("seaborn-v0_8-whitegrid"):
        fig = plt.figure(figsize=(8, 8 if exp == 8 else 6.5), layout="constrained")
        grid = fig.add_gridspec(3 if exp == 8 else 2, 1)
        ax = fig.add_subplot(grid[0])
        kpi = fig.add_subplot(grid[1], sharex=ax)
        if exp == 8:
            periods = fig.add_subplot(grid[2])
            for index, name in enumerate(("continued", "fresh_prior")):
                for j in (0, 1):
                    rates = []
                    for seed in sorted({r["seed"] for r in runs}):
                        rows = [r["breaks"][j][name] for r in runs if r["seed"] == seed]
                        rates.append(
                            sum(r["correct"] for r in rows)
                            / sum(r["followup"] for r in rows)
                        )
                    ci = estimates(rates)
                    periods.errorbar(
                        j + (index - 0.5) * 0.15,
                        ci["mean"],
                        yerr=ci["high"] - ci["mean"],
                        fmt="o",
                        capsize=4,
                        color=f"C{index}",
                    )
            periods.set(
                xticks=[0, 1],
                xticklabels=["First holiday", "Second holiday"],
                xlim=(-0.5, 1.5),
                ylim=(0, 1),
                ylabel="Post-break accuracy",
            )
        windows = [p["window"] for p in points]
        for name in points[0]["arms"]:
            rows = [p["arms"][name] for p in points]
            (line,) = ax.plot(
                windows, [r["mean"] for r in rows], label=name.replace("_", " ")
            )
            ax.fill_between(
                windows,
                [max(0, r["low"]) for r in rows],
                [min(1, r["high"]) for r in rows],
                color=line.get_color(),
                alpha=0.15,
            )
            business = [p["business_arms"][name] for p in points]
            kpi.plot(windows, [r["mean"] for r in business], color=line.get_color())
            kpi.fill_between(
                windows,
                [max(0, r["low"]) for r in business],
                [min(1, r["high"]) for r in business],
                color=line.get_color(),
                alpha=0.15,
            )
        kpi.set(
            ylabel="30-day sales per lead" if exp == 4 else "Show rate",
            xlabel="Decision window within each rooftop (50 opportunities)",
            ylim=(0, 1),
        )
        ax.set(
            title={
                1: "Appointment scheduling",
                4: "CRM lead follow-up",
                8: "Holiday resilience",
            }[exp],
            ylabel="Action accuracy",
            ylim=(0, 1),
        )
        ax.legend(title="Mean and 95% t interval across three seeds")
        fig.savefig(path, dpi=150)
        plt.close(fig)


def run(experiments: list[int], seed: int) -> Path:
    business = [e for e in experiments if e in (2, 3, 7)]
    if business:
        from .business_export import export as export_business

        output = ROOT / "artifacts/cdk" / f"seed-{seed}"
        others = [e for e in experiments if e not in business]
        if others:
            run(others, seed)
        export_business(business, seed, output, experiments)
        return output
    if 6 in experiments:
        from .fleet_transfer import export

        output = ROOT / "artifacts/cdk" / f"seed-{seed}"
        others = [exp for exp in experiments if exp != 6]
        if others:
            run(others, seed)
        export(seed, output / "EX-6")
        return output
    if 5 in experiments:
        from .fan_out import run_fan_out

        output = ROOT / "artifacts/cdk" / f"seed-{seed}"
        others = [exp for exp in experiments if exp != 5]
        if others:
            run(others, seed)
        run_fan_out(seed, output / "EX-5")
        return output
    seeds = [seed, seed + 1, seed + 2]
    fixture_dir = ROOT / "fixtures/cdk"
    canonical = json.loads((fixture_dir / "manifest.json").read_bytes())
    output = ROOT / "artifacts/cdk" / f"seed-{seed}"
    stores: dict[int, list[Row]] = {exp: [] for exp in experiments}
    manifest: Row = dict(
        seeds=seeds,
        experiments=experiments,
        cli=[
            "python",
            "-m",
            "experiments.cdk.run",
            "--experiments",
            ",".join(map(str, experiments)),
            "--seed",
            str(seed),
        ],
        fixtures={},
        outputs={},
        code={p.name: digest(p) for p in Path(__file__).parent.glob("*.py")},
        versions={
            p: version(p) for p in ("graph-attention-engine", "numpy", "matplotlib")
        },
    )
    with TemporaryDirectory() as temp:
        for s in seeds:
            directory = fixture_dir
            if s != canonical["cli_arguments"]["seed"]:
                directory = Path(temp) / str(s)
                generate(s, directory)
            metadata = json.loads((directory / "manifest.json").read_bytes())
            manifest["fixtures"][s] = dict(
                generator_version=metadata["generator_version"],
                hashes=metadata["file_hashes"],
            )

            def read(relative: str) -> Row:
                path = directory / relative
                data = path.read_bytes()
                if (
                    hashlib.sha256(data).hexdigest()
                    != metadata["file_hashes"][relative]
                ):
                    raise ValueError(f"Fixture digest mismatch: {relative}")
                return json.loads(data)

            schema = read("schema.json")
            for exp in experiments:
                for dealer in sorted(metadata["counts"]):
                    fixture = read(f"{dealer}/EX-{exp}.json")
                    stores[exp].append(
                        replay(fixture, schema["surfaces"][fixture["surface"]], s)
                    )
    for exp, runs in stores.items():
        path = output / f"EX-{exp}"
        points = aggregate(runs, seeds)
        payload = dict(
            experiment=f"EX-{exp}",
            seeds=seeds,
            dealers=runs,
            group_windows=points,
            units="fraction of opportunities",
            business_kpi="30-day conversion" if exp == 4 else "show rate",
            denominator="All unique fixture opportunities after follow-up through last maturity, including unsupported evidence. Business rates use simulated potential outcomes.",
            gate="Per category, last 100 issued. V counts mature observed executed outcomes, alpha=V/issued, q=successes/V. V>=20 and GAE alpha*q*V>=theta_min. Only supported successes update.",
            checkpoints="Gate snapshots at issuance; window metrics computed after maturation.",
            uncertainty="Paired scenario panel, seeds base + [0,1,2]. Pooled counts within seed, 95% t interval across seeds (df=2).",
            recovery_rule="Within 5 percentage points of preceding 50 decisions for three consecutive complete 50-case windows, censored at next break or stream end.",
        )
        write_json(path / "series.json", payload)
        chart(path / "chart.png", exp, points, runs)
        for f in ("series.json", "chart.png"):
            manifest["outputs"][f"EX-{exp}/{f}"] = digest(path / f)
    write_json(output / "manifest.json", manifest)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiments", default="1,4,8")
    parser.add_argument("--seed", type=int, default=21)
    args = parser.parse_args()
    experiments = [int(x) for x in args.experiments.split(",")]
    if not set(experiments) <= set(range(1, 9)) or len(set(experiments)) != len(experiments):
        parser.error("Choose distinct experiments from 1 through 8")
    print(run(experiments, args.seed))


if __name__ == "__main__":
    main()
