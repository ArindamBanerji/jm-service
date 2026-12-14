"""Package published CDK evidence. Source panels can contain multiple scenario seeds."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from shutil import copyfile
from statistics import mean, stdev
from tempfile import TemporaryDirectory
import warnings
from typing import Any, Iterable

from gae.calibration import check_conservation, compute_theta_min
from experiments.cdk.appointment_contract import ARCHIVE_FIELDS
from experiments.cdk.generate import DEALERS, SURFACES as CONTRACTS

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = Path(__file__).parent / "frontend"
SEEDS = (21, 22, 23)
EXPERIMENTS = tuple(f"EX-{i}" for i in range(1, 9))
NAMES = ("Honda Dallas", "BMW Scottsdale", "Rural Chevy", "Ford Midsize", "New Toyota")
PROFILES = ("High-volume urban", "Premium suburban", "Low-volume rural", "Midsize regional", "Transfer target")
SURFACES = ("upsell", "dispatch", "parts")
# (published metric, display name, unit)
METRICS = {
    "EX-1": [("business_rate", "Show rate", "%")],
    "EX-2": [("fill_rate", "Fill rate", "%"), ("dead_stock_usd", "Dead stock", "$")],
    "EX-3": [("dispersion_usd", "Appraisal dispersion", "$"), ("mean_error_usd", "Mean absolute error", "$")],
    "EX-4": [("business_rate", "30-day sales", "%")],
    "EX-5": [(surface, f"{surface.title()} match", "%") for surface in SURFACES],
    "EX-6": [("final", "Final panel accuracy", "%")],
    "EX-7": [("booking_rate", "Booking rate", "%"), ("completion_rate", "60-day completion", "%")],
    "EX-8": [("business_rate", "Full-period show rate", "%")],
}
Data = dict[str, Any]


def read(path: Path) -> Data:
    return json.loads(path.read_bytes())


def write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n", encoding="utf-8")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summary(values: Iterable[float | None]) -> Data:
    numbers = [v for v in values if v is not None]
    return {"mean": mean(numbers) if numbers else None, "sd": stdev(numbers) if len(numbers) > 1 else None,
            "n": len(numbers)}


def gates(snapshot: Data) -> dict[str, int]:
    """Count final learning gates independently across categories and appraisers."""
    counts: Counter[str] = Counter()
    for value in snapshot.values():
        if isinstance(value, dict):
            if value.get("state") in ("open", "closed"):
                counts[value["state"]] += 1
            else:
                counts.update(gates(value))
    return dict(counts)


def transfer_row(run: Data) -> Data:
    arms = {}
    for key, arm in run["arms"].items():
        points = arm["checkpoints"]
        arms[key] = {"initial": points[0]["accuracy"], "final": points[-1]["accuracy"],
                     "opening": arm["first_gate_open"]}
    return {"seed": run["seed"], "local": len(run["local_ids"]), "panel": len(run["panel_ids"]), "arms": arms}


def factor_separation(learning: Data) -> dict[str, float]:
    """Mean final slot-centroid range across service categories with appointments."""
    axes = CONTRACTS["aiva"]
    deltas = {(x["category"], x["action"], ARCHIVE_FIELDS.get(x["factor"], x["factor"])): x["delta"] for x in learning["changed_coordinates"]}
    observed = [k for k, v in learning["categories"].items() if v["n"]]
    ranges: dict[str, float] = {}
    for factor in axes["factors"]:
        widths = []
        for category in observed:
            slots = [deltas.get((category, action, factor), 0.0) for action in axes["actions"]]
            widths.append(max(slots) - min(slots))
        if widths:
            ranges[factor] = mean(widths)
    return ranges


def records(ex: str, series: Data) -> Iterable[tuple[str, int, Data]]:
    """Normalize one scenario/dealer at a time while keeping the original series available."""
    if ex == "EX-6":
        for run in series["runs"]:
            seed = run["seed"]
            for name, source in run["fleets"]["transferred"]["sources"].items():
                yield name, seed, {"volume": source["n"], "metrics": {}, "gate": {}}
            sample = transfer_row(run)
            arms = run["arms"]
            yield run["dealer"], seed, {
                "volume": sample["local"] + sample["panel"], "transfer": sample,
                "metrics": {"final": [sample["arms"][a]["final"] for a in ("transferred", "cold")]},
                "gate": gates(arms["transferred"]["checkpoints"][-1]["gate"])}
        return
    if ex == "EX-5":
        by_dealer: dict[tuple[str, int], Data] = {}
        for surface, data in series.items():
            for run in data["runs"]:
                for name, arms in run["dealers"].items():
                    row = by_dealer.setdefault((name, run["seed"]), {"volume": 0, "metrics": {}, "gate": {},
                                                                       "matches": {}, "surface_gates": {}})
                    row["volume"] += arms["fan_out"]["total"]["n"]
                    held_out = [arms[a]["held_out"] for a in ("fan_out", "frozen")]
                    row["metrics"][surface] = [a["match_rate"] for a in held_out]
                    row["matches"][surface] = [[a["matches"], a["n"]] for a in held_out]
                    row["surface_gates"][surface] = gates(arms["fan_out"]["windows"][-1]["gate"])
                    row["gate"] = dict(Counter(row["gate"]) + Counter(row["surface_gates"][surface]))
        for (name, seed), row in by_dealer.items():
            yield name, seed, row
        return
    for run in series["dealers"]:
        arms = run["arms"]
        if ex in ("EX-1", "EX-4", "EX-8"):
            left, right = (("continued", "fresh_prior") if ex == "EX-8" else ("learning", "frozen"))
            learning, control = arms[left], arms[right]
            totals = [arm["total"] for arm in (learning, control)]
            row = {"volume": totals[0]["n"], "metrics": {"business_rate": [a["business_rate"] for a in totals]},
                   "counts": [[a["successes"], a["n"]] for a in totals],
                   "gate": gates(learning["windows"][-1]["gate"])}
            if ex == "EX-1":
                row["mix"] = {k: v["n"] for k, v in learning["categories"].items()}
                row["separation"] = factor_separation(learning)
                row["accuracy"] = {k: v["accuracy"] for k, v in learning["categories"].items() if v["n"]}
                row["category_gates"] = learning["windows"][-1]["gate"]
            if ex == "EX-8":
                row["breaks"] = len(run["breaks"])
                row["paired_recoveries"] = sum(b["continued_over_fresh_ratio"] is not None for b in run["breaks"])
        else:
            kpis = [arms[a]["kpis"] for a in ("learning", "control")]
            if ex == "EX-7":
                kpis = [k["all"] for k in kpis]
            row = {"volume": arms["learning"]["issued"], "gate": gates(run["checkpoints"][-1]["gates"]),
                   "metrics": {key: [k.get(key) for k in kpis] for key, _, _ in METRICS[ex]}}
        yield run["dealer"], run["seed"], row


def metric_row(name: str, unit: str, values: list[list[float | None]]) -> Data:
    return {"name": name, "unit": unit, "learning": summary(v[0] for v in values),
            "control": summary(v[1] for v in values)}


def dealer_view(ex: str, rows: list[Data]) -> Data:
    counts: Counter[str] = Counter()
    mix: Counter[str] = Counter()
    surface_gates: dict[str, Counter[str]] = defaultdict(Counter)
    category_gates: dict[str, Counter[str]] = defaultdict(Counter)
    show = [[0, 0], [0, 0]]
    for row in rows:
        counts.update(row["gate"])
        mix.update(row.get("mix", {}))
        for category, snapshot in row.get("category_gates", {}).items():
            category_gates[category][snapshot["state"]] += 1
        for surface, states in row.get("surface_gates", {}).items():
            surface_gates[surface].update(states)
        for i, (success, total) in enumerate(row.get("counts", [])):
            show[i][0] += success
            show[i][1] += total
    separation = {f: mean(r["separation"][f] for r in rows if f in r.get("separation", {}))
                  for f in {f for r in rows for f in r.get("separation", {})}}
    top = max(sorted(separation), key=separation.__getitem__) if separation and max(separation.values()) > 0 else None
    accuracy = {c: summary(r.get("accuracy", {}).get(c) for r in rows) for c in sorted(mix)}
    return {"topFactor": top, "separation": separation.get(top) if top else None, "accuracy": accuracy,
            "volume": summary(r["volume"] for r in rows), "gate": counts, "mix": mix, "counts": show,
            "surfaceGates": surface_gates, "categoryGates": category_gates,
            "metrics": [metric_row(label, unit, [r["metrics"][key] for r in rows if key in r["metrics"]])
                        for key, label, unit in METRICS[ex]]}


def fleet_view(ex: str, seeded: dict[int, list[Data]], groups: dict[int, Data]) -> list[Data]:
    metrics = []
    for key, label, unit in METRICS[ex]:
        pairs = []
        for seed, rows in sorted(seeded.items()):
            if ex in ("EX-2", "EX-3", "EX-7"):
                pairs.append(groups[seed][key])
            elif ex == "EX-6":
                pairs.extend(row["metrics"][key] for row in rows if key in row["metrics"])
            else:
                counts = ([r["matches"][key] for r in rows if key in r["matches"]] if ex == "EX-5"
                          else [r["counts"] for r in rows])
                if counts:
                    pairs.append([sum(pair[i][0] for pair in counts) / sum(pair[i][1] for pair in counts)
                                  if sum(pair[i][1] for pair in counts) else None for i in (0, 1)])
        metrics.append(metric_row(label, unit, pairs))
    return metrics


def publish_manifest(folder: Path, dest: Path, key: str, hashes: Data) -> tuple[Data, str, str] | None:
    path = folder / "manifest.json"
    if not path.is_file():
        path = folder.parent / "manifest.json"
    if not path.is_file():
        warnings.warn(f"Missing manifest for {key}", stacklevel=2)
        return None
    manifest = read(path)
    if path.parent != folder and not any(name.startswith(folder.name + "/") for name in manifest.get("outputs", {})):
        warnings.warn(f"Shared manifest does not cover {key}", stacklevel=2)
        return None
    output_dir = dest if path.parent == folder else dest.parent
    copyfile(path, output_dir / "manifest.json")
    link = f"evidence/{key}/manifest.json" if path.parent == folder else f"evidence/{folder.parent.name}/manifest.json"
    for name, expected in manifest.get("outputs", {}).items():
        source = path.parent / name
        if source.parent != folder:
            continue  # A shared run manifest also describes sibling experiments.
        actual = sha(source) if source.is_file() else None
        hashes[f"{key}/{source.name}"] = {"expected": expected, "actual": actual}
        if actual != expected:
            warnings.warn(f"Output hash mismatch: {key}/{source.name}", stacklevel=2)
    return manifest, sha(path), link


def publish_series(folder: Path, dest: Path) -> Data | None:
    path = folder / "series.json"
    if path.is_file():
        raw = read(path)
        copyfile(path, dest / path.name)
        return raw
    if folder.name == "EX-5":
        surfaces = {}
        for surface in SURFACES:
            part = folder / f"{surface}_series.json"
            if part.is_file():
                surfaces[surface] = read(part)
                copyfile(part, dest / part.name)
            else:
                warnings.warn(f"Missing EX-5 series for {surface}", stacklevel=2)
        if surfaces:
            write(dest / "series.json", surfaces)
            return surfaces
    return None


def pooled_service_gates(seeded: dict[int, list[Data]]) -> list[Data]:
    """Apply the experiment threshold to each seed's pooled final category windows for display."""
    pooled = []
    for seed, rows in sorted(seeded.items()):
        if len(rows) != len(DEALERS):
            continue
        windows = [gate for row in rows for gate in row["category_gates"].values()]
        issued = sum(g["issued"] for g in windows)
        verified = sum(g["verified"] for g in windows)
        confirmed = sum(round(g["q"] * g["verified"]) for g in windows if g["verified"])
        alpha = verified / issued if issued else 0
        quality = confirmed / verified if verified else 0
        opened = verified >= 20 and check_conservation(
            alpha, quality, verified, compute_theta_min(alpha, verified)
        ).passed
        pooled.append(dict(seed=seed, issued=issued, verified=verified, status="OPEN" if opened else "CLOSED"))
    return pooled


def collect(artifact_root: Path, data_dir: Path, public: Path) -> None:
    manifests: Data = {}
    results: Data = {}
    hashes: Data = {}
    manifest_hashes: dict[str, str] = {}
    revisions: set[str] = set()
    sources: Data = defaultdict(list)
    charts: dict[str, str] = {}
    # Prefer a scenario published in its own directory over an overlapping panel.
    selected: dict[tuple[str, str, int], Data] = {}
    groups: dict[str, dict[int, Data]] = defaultdict(dict)

    for base in SEEDS:
        panel = f"seed-{base}"
        root = artifact_root / panel
        if not root.is_dir():
            continue
        manifests[panel], results[panel] = {}, {}
        for ex in EXPERIMENTS:
            folder = root / ex
            if not folder.is_dir():
                continue
            dest = public / "evidence" / panel / ex
            dest.mkdir(parents=True, exist_ok=True)
            key = f"{panel}/{ex}"
            try:
                published = publish_manifest(folder, dest, key, hashes)
            except (ValueError, UnicodeError):
                warnings.warn(f"Unreadable manifest for {key}", stacklevel=2)
                published = None
            if published:
                manifest, manifest_hashes[key], _ = published
                manifests[panel][ex] = manifest
                if manifest.get("code_revision"):
                    revisions.add(manifest["code_revision"])
            chart = folder / ("aggregate_chart.png" if ex == "EX-5" else "chart.png")
            if chart.is_file():
                copyfile(chart, dest / chart.name)
            if chart.is_file() and ex not in charts:
                target = public / "charts" / ex / "chart.png"
                target.parent.mkdir(parents=True, exist_ok=True)
                copyfile(chart, target)
                charts[ex] = f"charts/{ex}/chart.png"
            try:
                raw = publish_series(folder, dest)
            except (ValueError, UnicodeError):
                warnings.warn(f"Unreadable series for {key}", stacklevel=2)
                raw = None
            if raw is None:
                continue
            results[panel][ex] = raw
            sources[ex].append({"panel": panel, "series": f"evidence/{panel}/{ex}/series.json",
                                "manifest": published[2] if published else None})
            for dealer, seed, row in records(ex, raw):
                identity = (ex, dealer, seed)
                if seed in SEEDS and (identity not in selected or seed == base):
                    selected[identity] = row
            for i, seed in enumerate(raw.get("seeds", [])):
                if "group" in raw and seed in SEEDS and (seed not in groups[ex] or base == seed):
                    groups[ex][seed] = {key: [metric[a]["seed_values"][i] for a in ("learning", "control")]
                                        for key, metric in raw["group"].items()}
    dealers = []
    for name, display, profile in zip(DEALERS, NAMES, PROFILES):
        experiments = {}
        for ex in EXPERIMENTS:
            rows = [selected[ex, name, s] for s in SEEDS if (ex, name, s) in selected]
            experiments[ex] = dealer_view(ex, rows)
        dealers.append({"id": name, "name": display, "profile": profile,
                        "target": name == "new_toyota", "experiments": experiments})

    evidence = {}
    for ex in EXPERIMENTS:
        seeded: dict[int, list[Data]] = defaultdict(list)
        for (exp, _, seed), row in selected.items():
            if exp == ex:
                seeded[seed].append(row)
        rows = [r for sample in seeded.values() for r in sample]
        transfers = sorted((r["transfer"] for r in rows if "transfer" in r), key=lambda r: r["seed"])
        evidence[ex] = {"seeds": sorted(seeded), "volume": sum(r["volume"] for r in rows),
                        "metrics": fleet_view(ex, seeded, groups[ex]), "transfer": transfers,
                        "chart": charts.get(ex), "downloads": sources[ex],
                        "breaks": sum(r.get("breaks", 0) for r in rows),
                        "pairedRecoveries": sum(r.get("paired_recoveries", 0) for r in rows)}
        if ex == "EX-1":
            evidence[ex]["pooledGates"] = pooled_service_gates(seeded)
        if not rows or not charts.get(ex):
            warnings.warn(f"Incomplete evidence for {ex}", stacklevel=2)
    seeds = sorted({seed for _, _, seed in selected})
    for filename, value in (("manifests", manifests), ("results", results), ("dealers", dealers), ("evidence", evidence)):
        write(data_dir / f"{filename}.json", value)
    write(data_dir / "build_meta.json", {"version": read(Path(__file__).parent / "frontend/package.json")["version"], "timestamp": datetime.now(timezone.utc).isoformat(),
          "code_revision": ", ".join(sorted(revisions)) or None, "seeds": seeds, "panels": list(results),
          "hashes": hashes, "manifest_hashes": manifest_hashes})


def package(artifact_root: Path = ROOT / "artifacts/cdk", frontend: Path = FRONTEND) -> None:
    # Stage the complete panel before publishing. If a source disappears between
    # builds, also retire its previous downloadable copy from the static site.
    data_dir, public = frontend / "src/data", frontend / "public"
    with TemporaryDirectory() as staging:
        stage = Path(staging)
        collect(artifact_root, stage / "data", stage / "public")
        assets = {p.relative_to(stage / "public").as_posix() for p in (stage / "public").rglob("*") if p.is_file()}
        meta_file = stage / "data/build_meta.json"
        meta = read(meta_file)
        previous = data_dir / "build_meta.json"
        old_assets = read(previous).get("assets", []) if previous.is_file() else []
        for name in set(old_assets) - assets:
            target = (public / name).resolve()
            if any(target.is_relative_to(public.resolve() / area) for area in ("charts", "evidence")):
                target.unlink(missing_ok=True)
        for name in sorted(assets):
            (public / name).parent.mkdir(parents=True, exist_ok=True)
            copyfile(stage / "public" / name, public / name)
        meta["assets"] = sorted(assets)
        write(meta_file, meta)
        data_dir.mkdir(parents=True, exist_ok=True)
        for path in (stage / "data").glob("*.json"):
            copyfile(path, data_dir / path.name)


if __name__ == "__main__":
    package()
