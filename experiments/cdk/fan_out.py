"""Chronological EX-5 replay with independent scorers and receipt-specific evidence."""

from __future__ import annotations

import hashlib
import heapq
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from importlib.metadata import version
from pathlib import Path
from statistics import mean, stdev
from tempfile import TemporaryDirectory

from .generate import generate, write_json
from .replay import Arm, Receipt, Row, WINDOW

ROOT = Path(__file__).resolve().parents[2]
SPACES = ("upsell", "dispatch", "parts")
MODES = ("fan_out", "sequential", "upsell_only", "frozen")
MATCH = dict(upsell="scope_match", dispatch="assignment_match", parts="material_match")


def orders_from(fixture: Row) -> list[dict[str, Row]]:
    """Join the three decisions before exposing any outcome fields."""
    groups: dict[str, dict[str, Row]] = {}
    seen = set()
    for case in fixture["cases"]:
        group = groups.setdefault(case["repair_order_id"], {})
        space = case["surface"]
        if (
            case["case_id"] in seen
            or space in group
            or case["maturity_time"] < case["occurrence_time"]
        ):
            raise ValueError("Duplicate decision or invalid maturity")
        seen.add(case["case_id"])
        group[space] = case
    for group in groups.values():
        if (
            set(group) != set(SPACES)
            or len({c["occurrence_time"] for c in group.values()}) != 1
        ):
            raise ValueError("Expected three simultaneous decisions per repair order")
        for space, case in group.items():
            if set(case["cross_space_case_ids"]) != {
                group[s]["case_id"] for s in SPACES if s != space
            }:
                raise ValueError("Invalid cross-space reference")
    return sorted(
        groups.values(),
        key=lambda g: (g["upsell"]["occurrence_time"], g["upsell"]["repair_order_id"]),
    )


def summary(rows: list[Row]) -> Row:
    n = sum(r["n"] for r in rows)
    correct = sum(r["correct"] for r in rows)
    matches = sum(r["matches"] for r in rows)
    return dict(
        n=n,
        correct=correct,
        accuracy=correct / n if n else None,
        matches=matches,
        match_rate=matches / n if n else None,
        verified=sum(r["verified"] for r in rows),
        updates=sum(r["updates"] for r in rows),
        unsupported=sum(r["unsupported"] for r in rows),
    )


class Space:
    def __init__(self, name: str, mode: str, schema: Row):
        self.name = name
        self.arm = Arm(mode, schema)
        self.routed = mode != "upsell_only" or name == "upsell"
        self.pending: list[tuple[str, int, Row, Receipt]] = []
        self.decisions: list[Row] = []
        self.windows: list[Row] = []
        self.delivered: set[tuple[str, str, str]] = set()

    def issue(self, case: Row, index: int) -> None:
        receipt = self.arm.score(case)
        self.decisions.append({})
        heapq.heappush(self.pending, (case["maturity_time"], index, case, receipt))

    def resolve(self, case: Row, receipt: Receipt, index: int, train: bool) -> None:
        if receipt.case_id != case["case_id"] or self.name != case["surface"]:
            raise ValueError("Evidence belongs to a different decision")
        key = (case["repair_order_id"], self.name, receipt.case_id)
        if key in self.delivered:
            return
        ev = case["evaluation"]
        match = ev["outcome_by_action"][receipt.action][MATCH[self.name]]
        supported = not (case["evidence"]["missing"] or case["evidence"]["cancelled"])
        before = self.arm.updates
        verified = train and supported and self.routed
        if verified:
            self.arm.verify(receipt, match)
        self.decisions[index] = dict(
            case_id=receipt.case_id,
            action=receipt.action,
            n=1,
            correct=receipt.action == ev["correct_action"],
            matches=match,
            verified=verified,
            updates=self.arm.updates - before,
            unsupported=not supported,
        )
        self.delivered.add(key)

    def mature(self, clock: str | None, train: bool) -> None:
        # Keep the current receipt queued if delivery raises. Previously delivered
        # receipts stay acknowledged when the caller retries this clock tick.
        while self.pending and (clock is None or self.pending[0][0] <= clock):
            _, index, case, receipt = self.pending[0]
            self.resolve(case, receipt, index, train)
            heapq.heappop(self.pending)

    def checkpoint(self, end: int, clock: str) -> None:
        self.windows.append(
            dict(
                end=end,
                clock=clock,
                revision=self.arm.updates,
                gate={c: self.arm.gate(c) for c in self.arm.categories},
            )
        )

    def report(self, split: int) -> Row:
        start = 0
        for window in self.windows:
            end = window["end"]
            window.update(summary(self.decisions[start:end]), start=start + 1)
            start = end
        return dict(
            total=summary(self.decisions),
            held_out=summary(self.decisions[split:]),
            revision=self.arm.updates,
            windows=self.windows,
            changed_coordinates=self.arm.changes(),
            decisions=self.decisions,
        )


def deliver_due(spaces: list[Space], clock: str | None, train: bool) -> None:
    retry = []
    for space in spaces:
        try:
            space.mature(clock, train)
        except TimeoutError:
            retry.append(space)
    for space in retry:
        space.mature(clock, train)


def replay_arm(orders: list[dict[str, Row]], schemas: Row, mode: str) -> dict[str, Row]:
    spaces = {s: Space(s, mode, schemas[s]) for s in SPACES}
    batches: list[tuple[str, ...]] = (
        [(s,) for s in SPACES] if mode == "sequential" else [SPACES]
    )
    split = 4 * len(orders) // 5
    # Sequential passes rewind each independent clock. Fan-out joins all three
    # scores before any newly issued receipt can be delivered.
    with ExitStack() as stack:
        pool = (
            stack.enter_context(ThreadPoolExecutor(max_workers=len(SPACES)))
            if mode == "fan_out"
            else None
        )
        for batch in batches:
            for i, order in enumerate(orders):
                clock = order["upsell"]["occurrence_time"]
                deliver_due([spaces[s] for s in batch], clock, train=i <= split)
                if pool is None:
                    for s in batch:
                        spaces[s].issue(order[s], i)
                else:
                    futures = [pool.submit(spaces[s].issue, order[s], i) for s in batch]
                    for future in futures:
                        future.result()
                if (i + 1) % WINDOW == 0 or i + 1 in (split, len(orders)):
                    for s in batch:
                        spaces[s].checkpoint(i + 1, clock)
            deliver_due([spaces[s] for s in batch], None, train=False)
    return {s: spaces[s].report(split) for s in SPACES}


def compare(fixture: Row, schemas: Row) -> Row:
    orders = orders_from(fixture)
    for s in SPACES:
        axes = schemas[s]
        if (
            fixture["factors"][s] != [f["name"] for f in axes["factors"]]
            or fixture["actions"][s] != axes["actions"]
            or fixture["categories"][s] != axes["categories"]
        ):
            raise ValueError(f"Schema mismatch for {s}")
    return {mode: replay_arm(orders, schemas, mode) for mode in MODES}


def chart(path: Path, series: dict[str, Row]) -> None:
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    fig = Figure(figsize=(9, 6), layout="constrained")
    FigureCanvasAgg(fig)
    accuracy = fig.add_subplot(211)
    kpi = fig.add_subplot(212)
    for ax, metric, field, modes in (
        (accuracy, "accuracy", "summary", ("fan_out", "sequential")),
        (kpi, "match_rate", "held_out", ("fan_out", "upsell_only", "frozen")),
    ):
        for i, mode in enumerate(modes):
            offset = (i - (len(modes) - 1) / 2) * 0.24
            ax.bar(
                [j + offset for j in range(3)],
                [series[s][field][mode][metric] for s in SPACES],
                width=0.23,
                label=mode.replace("_", " "),
            )
        ax.set(xticks=range(3), xticklabels=list(SPACES), ylim=(0, 1))
        ax.legend(ncols=len(modes), loc="upper right")
    accuracy.set(
        title="Scheduling comparison across five fictional rooftops",
        ylabel="Action accuracy",
    )
    kpi.set(title="Final 20% of repair orders", ylabel="Executed-action match rate")
    fig.savefig(path, dpi=150)


def simulate(directory: Path, manifest: Row) -> Row:
    def read(relative: str) -> Row:
        data = (directory / relative).read_bytes()
        if hashlib.sha256(data).hexdigest() != manifest["file_hashes"][relative]:
            raise ValueError(f"Fixture hash mismatch: {relative}")
        return json.loads(data)

    schemas = read("schema.json")["surfaces"]
    return {
        dealer: compare(read(f"{dealer}/EX-5.json"), schemas)
        for dealer in sorted(manifest["counts"])
    }


def run_fan_out(seed: int, output: Path) -> None:
    fixture_dir = ROOT / "fixtures/cdk"
    canonical = json.loads((fixture_dir / "manifest.json").read_bytes())
    panel = {}
    inputs = {}
    for s in (seed, seed + 1, seed + 2):
        with TemporaryDirectory() as temp:
            directory = (
                fixture_dir if s == canonical["cli_arguments"]["seed"] else Path(temp)
            )
            metadata = canonical if directory == fixture_dir else generate(s, directory)
            panel[s] = simulate(directory, metadata)
            inputs[s] = {
                k: v
                for k, v in metadata["file_hashes"].items()
                if k == "schema.json" or k.endswith("/EX-5.json")
            }
    series = {}
    hashes = {}
    for space in SPACES:
        runs = []
        for s, dealers in panel.items():
            totals = {
                m: summary([d[m][space]["total"] for d in dealers.values()])
                for m in MODES
            }
            held = {
                m: summary([d[m][space]["held_out"] for d in dealers.values()])
                for m in MODES
            }
            mismatches = sum(
                a["action"] != b["action"]
                for d in dealers.values()
                for a, b in zip(
                    d["fan_out"][space]["decisions"],
                    d["sequential"][space]["decisions"],
                    strict=True,
                )
            )
            runs.append(
                dict(
                    seed=s,
                    summary=totals,
                    held_out=held,
                    action_disagreements=mismatches,
                    accuracy_delta=totals["fan_out"]["accuracy"]
                    - totals["sequential"]["accuracy"],
                    held_out_match_delta=held["fan_out"]["match_rate"]
                    - held["upsell_only"]["match_rate"],
                    aggregate={
                        m: summary(
                            [
                                d[m][sp]["total"]
                                for d in dealers.values()
                                for sp in SPACES
                            ]
                        )
                        for m in MODES
                    },
                    dealers={
                        k: {m: d[m][space] for m in MODES} for k, d in dealers.items()
                    },
                )
            )
        deltas = [r["accuracy_delta"] for r in runs]
        margin = 4.30265273 * stdev(deltas) / len(deltas) ** 0.5
        result = dict(
            experiment="EX-5",
            surface=space,
            seed=seed,
            kpi=MATCH[space],
            runs=runs,
            accuracy_delta_95pct_t_interval=[
                mean(deltas) - margin,
                mean(deltas) + margin,
            ],
            units="fraction of decisions",
            denominator="All scored decisions after simulated follow-up",
            split="First 80% by repair-order occurrence for training. Freeze before scoring held-out cases.",
            gate="C22 category conservation at issuance. Only routed, mature, supported successes update.",
            summary=runs[0]["summary"],
            held_out=runs[0]["held_out"],
        )
        series[space] = result
        name = f"{space}_series.json"
        hashes[name] = write_json(output / name, result)
    name = "aggregate_chart.png"
    chart(output / name, series)
    hashes[name] = hashlib.sha256((output / name).read_bytes()).hexdigest()
    write_json(
        output / "manifest.json",
        dict(
            seeds=list(panel),
            inputs=inputs,
            outputs=hashes,
            cli=f"python -m experiments.cdk.run --experiments 5 --seed {seed}",
            generator_version=canonical["generator_version"],
            code={
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in Path(__file__).parent.glob("*.py")
            },
            versions={
                p: version(p) for p in ("graph-attention-engine", "numpy", "matplotlib")
            },
        ),
    )
