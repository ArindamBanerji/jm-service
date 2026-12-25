"""CDK rooftop transfer experiments: EX-6 centroid transfer and R03 Entity Memory."""

from __future__ import annotations

import hashlib
import heapq
import json
import math
from dataclasses import dataclass, field
from importlib.metadata import version
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from gae.profile_scorer import ProfileScorer
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from jm_hosted.entity_memory import EntityMemoryStore, EntityStats, relative_offset

from .fixed_ops.contracts import CATEGORIES, FACTORS
from .generate import generate, write_json
from .replay import Arm, Receipt, Row, WINDOW
from .run import ROOT, digest, estimates

SOURCES = ("honda_dallas", "bmw_scottsdale", "rural_chevy", "ford_midsize")
TARGET = "new_toyota"

# Each verified booking supplies one observation to every scalar memory channel.
# E[X], E[miss * X] and P(miss) recover both class centroids, even when one
# rooftop has no local examples of a class. All channels have the same n.
FACTOR_NAMES = FACTORS["attendance"]
RISK_ACTIONS = ("will_show", "at_risk", "likely_no_show")
CHANNELS = (*FACTOR_NAMES, *("miss_" + f for f in FACTOR_NAMES), "miss")
NEUTRAL = dict(zip(CHANNELS, [0.5] * 6 + [0.25] * 6 + [0.5], strict=True))


@dataclass
class RooftopMemory:
    entity_id: str
    memory: EntityMemoryStore = field(default_factory=lambda: EntityMemoryStore(None))
    stats: dict[str, EntityStats] = field(init=False)

    def __post_init__(self) -> None:
        self.stats = {key: EntityStats(self.entity_id, 0, 0, 0, 0, 0, 0) for key in CHANNELS}

    async def verify(self, factors: Sequence[float], missed: bool) -> None:
        if len(factors) != len(FACTOR_NAMES) or not all(0 <= x <= 1 for x in factors):
            raise ValueError("Expected six normalized appointment factors")
        values = [*factors, *(x * missed for x in factors), float(missed)]
        for key, value in zip(CHANNELS, values, strict=True):
            self.stats[key] = await self.memory.update(key, self.entity_id, value)


def create_cold_start_rooftop(entity_store: dict[str, RooftopMemory], rooftop_id: str) -> RooftopMemory:
    if not rooftop_id or rooftop_id in entity_store:
        raise ValueError("Expected a new rooftop ID")
    rooftop = RooftopMemory(rooftop_id)
    entity_store[rooftop_id] = rooftop
    return rooftop


@dataclass(frozen=True)
class FleetMoment:
    count: int
    sum: float
    sum_sq: float

    @property
    def mean(self) -> float:
        return self.sum / self.count

    @property
    def variance(self) -> float:
        return max(0.0, self.sum_sq / self.count - self.mean ** 2)


def compute_fleet_priors(entity_store: dict[str, RooftopMemory],
                         rooftop_ids: Sequence[str]) -> dict[str, FleetMoment]:
    if not rooftop_ids or len(set(rooftop_ids)) != len(rooftop_ids):
        raise ValueError("Expected distinct donor rooftops")
    priors = {}
    for key in CHANNELS:
        rows = [entity_store[eid].stats[key] for eid in rooftop_ids]
        moment = FleetMoment(sum(r.count for r in rows), math.fsum(r.sum for r in rows),
                             math.fsum(r.sum_sq for r in rows))
        if not moment.count:
            raise ValueError("Fleet has no verified bookings")
        priors[key] = moment
    return priors


class AttendanceScorer:
    """Nearest outcome centroid using fleet-shrunk booking moments."""

    def __init__(self) -> None:
        self.global_mean = NEUTRAL.copy()

    def posterior(self, rooftop: RooftopMemory, key: str) -> float:
        prior = self.global_mean[key]
        row = rooftop.stats[key]
        return prior + relative_offset(row.count, row.sum, prior, rooftop.memory.kappa)

    def centroids(self, rooftop: RooftopMemory) -> tuple[np.ndarray, np.ndarray]:
        overall = np.array([self.posterior(rooftop, f) for f in FACTOR_NAMES])
        joint = np.array([self.posterior(rooftop, "miss_" + f) for f in FACTOR_NAMES])
        miss = self.posterior(rooftop, "miss")
        return ((overall - joint) / (1 - miss) if miss < 1 else overall,
                joint / miss if miss > 0 else overall)

    def score(self, rooftop: RooftopMemory, category: str, factors: Sequence[float]) -> str:
        if (category not in CATEGORIES or len(factors) != len(FACTOR_NAMES)
                or not all(0 <= x <= 1 for x in factors)):
            raise ValueError("Invalid appointment")
        show, miss = self.centroids(rooftop)
        # Positive projection lies on the miss side of the equal-distance plane.
        margin = float(np.dot(np.asarray(factors) - (show + miss) / 2, miss - show))
        return RISK_ACTIONS[2 if margin > 0.04 else 1 if margin > 0 else 0]


def seed_global_mean(scorer: AttendanceScorer, fleet_priors: dict[str, FleetMoment]) -> None:
    scorer.global_mean = {key: fleet_priors[key].mean for key in CHANNELS}



def fresh(schema: Row, prior: np.ndarray | None = None) -> Arm:
    arm = Arm("learning", schema)
    if prior is not None:
        if (
            prior.shape != arm.scorer.mu.shape
            or not np.isfinite(prior).all()
            or np.any((prior < 0) | (prior > 1))
        ):
            raise ValueError("Invalid fleet prior")
        arm.scorer = ProfileScorer(
            prior.copy(), arm.actions, categories=arm.categories, factors=arm.factors
        )
    return arm


def aggregate(sources: Sequence[Arm], schema: Row) -> tuple[np.ndarray, np.ndarray]:
    """Equal weight per rooftop; an unsupported rooftop contributes 0.5."""
    axes = (
        schema["categories"],
        schema["actions"],
        [f["name"] for f in schema["factors"]],
    )
    shape = tuple(map(len, axes))
    centered = np.zeros(shape)
    coverage = np.zeros(shape, dtype=int)
    if not sources:
        raise ValueError("Empty fleet")
    for source in sources:
        order = [
            np.array([names.index(k) for k in axis])
            for names, axis in zip(
                (source.categories, source.actions, source.factors), axes, strict=True
            )
        ]
        mu = source.scorer.mu[np.ix_(*order)]
        trained = (source.scorer.counts[np.ix_(order[0], order[1])] > 0)[:, :, None]
        centered += np.where(trained, mu - 0.5, 0.0)
        coverage += trained
    return 0.5 + centered / len(sources), coverage


def chronological(cases: list[Row]) -> list[Row]:
    if len({c["case_id"] for c in cases}) != len(cases):
        raise ValueError("Duplicate decision")
    if any(c["maturity_time"] < c["occurrence_time"] for c in cases):
        raise ValueError("Maturity precedes issuance")
    return sorted(cases, key=lambda c: (c["occurrence_time"], c["case_id"]))


class Stream:
    """Join each arm's executed action to its own mature, supported outcome."""

    def __init__(self, arm: Arm):
        self.arm = arm
        self.issued = 0
        self.pending: list[tuple[str, str, Receipt, Row]] = []
        self.open_at: dict[str, int | None] = {c: None for c in arm.categories}
        self.rows: list[Row] = []
        self.late = 0

    def observe_gate(self, category: str) -> None:
        if (
            self.open_at[category] is None
            and self.arm.gate(category)["state"] == "open"
        ):
            self.open_at[category] = self.issued

    def mature(self, clock: str | None) -> None:
        while self.pending and (clock is None or self.pending[0][0] <= clock):
            _, _, receipt, case = heapq.heappop(self.pending)
            evaluation = case["evaluation"]
            showed = evaluation["outcome_by_action"][receipt.action]["showed"]
            supported = not (
                case["evidence"]["cancelled"] or case["evidence"]["missing"]
            )
            if supported:
                if receipt in self.arm.history[receipt.category]:
                    self.arm.verify(receipt, showed)
                    self.observe_gate(receipt.category)
                else:
                    self.late += 1
            self.rows.append(
                dict(
                    case_id=receipt.case_id,
                    correct=receipt.action == evaluation["correct_action"],
                    showed=showed,
                    supported=supported,
                )
            )

    def issue(self, case: Row) -> None:
        receipt = self.arm.score(case)
        self.issued += 1
        self.observe_gate(receipt.category)
        heapq.heappush(
            self.pending, (case["maturity_time"], case["case_id"], receipt, case)
        )


def train_sources(
    fixtures: dict[str, Row], schema: Row, mismatch: bool
) -> tuple[list[Arm], Row]:
    if set(fixtures) != set(SOURCES):
        raise ValueError("Expected exactly the four source dealers")
    arms = []
    details = {}
    for dealer in SOURCES:
        fixture = fixtures[dealer]
        if fixture["dealer"] != dealer or any(
            c["transfer_role"] not in ("source", "mismatched_source")
            for c in fixture["cases"]
        ):
            raise ValueError("Invalid source dealer or transfer role")
        role = "mismatched_source" if mismatch and dealer == "rural_chevy" else "source"
        cases = chronological(
            [c for c in fixture["cases"] if c["transfer_role"] == role]
        )
        if not cases:
            raise ValueError(f"Empty {role} cohort for {dealer}")
        stream = Stream(fresh(schema))
        for case in cases:
            stream.mature(case["occurrence_time"])
            stream.issue(case)
        stream.mature(None)
        arms.append(stream.arm)
        details[dealer] = dict(
            role=role,
            n=len(cases),
            updates=stream.arm.updates,
            counts=stream.arm.scorer.counts.tolist(),
            centroids=stream.arm.scorer.mu.tolist(),
            unsupported=sum(not r["supported"] for r in stream.rows),
            late=stream.late,
        )
    return arms, details


def panel_checkpoint(stream: Stream, panel: list[Row]) -> Row:
    # An immutable model snapshot scores the panel without issuing local receipts.
    arm = stream.arm
    scorer = ProfileScorer(
        arm.scorer.mu.copy(),
        arm.actions,
        categories=arm.categories,
        factors=arm.factors,
    )
    scorer.freeze()
    choices = []
    for case in panel:
        result = scorer.score(
            np.asarray(case["factors"]), arm.categories.index(case["category"])
        )
        eligible = [
            i for i, a in enumerate(arm.actions) if a in case["allowed_actions"]
        ]
        choices.append(
            arm.actions[max(eligible, key=lambda i: result.probabilities[i])]
        )
    hits = sum(
        action == case["evaluation"]["correct_action"]
        for action, case in zip(choices, panel, strict=True)
    )
    return dict(
        local_decisions=stream.issued,
        n=len(panel),
        correct=hits,
        accuracy=hits / len(panel),
        updates=arm.updates,
        gate={c: arm.gate(c) for c in arm.categories},
    )


def target_replay(
    schema: Row, priors: dict[str, np.ndarray | None], fixture: Row
) -> Row:
    if fixture["dealer"] != TARGET or any(
        c["transfer_role"] != "target" for c in fixture["cases"]
    ):
        raise ValueError("Invalid target stream")
    cases = chronological(fixture["cases"])
    split = len(cases) * 4 // 5
    local, panel = cases[:split], cases[split:]
    if not local or not panel:
        raise ValueError("Target needs separate local and panel decisions")
    streams = {name: Stream(fresh(schema, prior)) for name, prior in priors.items()}
    checkpoints = {
        name: [panel_checkpoint(stream, panel)] for name, stream in streams.items()
    }
    for i, case in enumerate(local, 1):
        for stream in streams.values():
            stream.mature(case["occurrence_time"])
        for stream in streams.values():
            stream.issue(case)
        if i % WINDOW == 0 or i == len(local):
            for name, stream in streams.items():
                checkpoints[name].append(panel_checkpoint(stream, panel))
    arms: dict[str, Row] = {}
    for name, stream in streams.items():
        stream.mature(None)
        by_id = {r["case_id"]: r for r in stream.rows}
        windows = []
        for start in range(0, len(local), WINDOW):
            rows = [by_id[c["case_id"]] for c in local[start : start + WINDOW]]
            correct = sum(r["correct"] for r in rows)
            windows.append(
                dict(
                    start=start + 1,
                    end=start + len(rows),
                    correct=correct,
                    n=len(rows),
                    accuracy=correct / len(rows),
                    showed=sum(r["showed"] for r in rows),
                    unsupported=sum(not r["supported"] for r in rows),
                )
            )
        opened = [n for n in stream.open_at.values() if n is not None]
        arms[name] = dict(
            checkpoints=checkpoints[name],
            windows=windows,
            first_gate_open=min(opened, default=None),
            by_category=stream.open_at,
            updates_at_end_of_followup=stream.arm.updates,
            late=stream.late,
        )
    base = arms["cold"]
    comparisons = {}
    for name in priors:
        if name == "cold":
            continue
        model = arms[name]
        initial = (
            model["checkpoints"][0]["accuracy"] - base["checkpoints"][0]["accuracy"]
        )
        final = (
            model["checkpoints"][-1]["accuracy"] - base["checkpoints"][-1]["accuracy"]
        )
        times = (model["first_gate_open"], base["first_gate_open"])
        comparisons[name] = dict(
            initial_accuracy_delta=initial,
            final_accuracy_delta=final,
            absolute_gap_narrowed=abs(final) < abs(initial),
            gate_decisions_saved=times[1] - times[0] if None not in times else None,
        )
    return dict(
        dealer=TARGET,
        comparisons=comparisons,
        local_ids=[c["case_id"] for c in local],
        panel_ids=[c["case_id"] for c in panel],
        arms=arms,
    )


def simulate(directory: Path, manifest: Row, seed: int) -> Row:
    def read(key: str) -> Row:
        path = directory / key
        if digest(path) != manifest["file_hashes"][key]:
            raise ValueError(f"Fixture hash mismatch: {key}")
        return json.loads(path.read_bytes())

    schema = read("schema.json")["surfaces"]["aiva"]

    def fixture(dealer: str) -> Row:
        data = read(f"{dealer}/EX-6.json")
        if (
            data["experiment"] != "EX-6"
            or data["surface"] != "aiva"
            or data["dealer"] != dealer
        ):
            raise ValueError("Unexpected fixture identity")
        names = [f["name"] for f in schema["factors"]]
        for axis, expected in (
            ("categories", schema["categories"]),
            ("actions", schema["actions"]),
            ("factors", names),
        ):
            if sorted(data[axis]) != sorted(expected):
                raise ValueError(f"EX-6 fixture differs on {axis}")
        if data["factors"] != names:
            indices = [data["factors"].index(name) for name in names]
            for case in data["cases"]:
                case["factors"] = [case["factors"][i] for i in indices]
            data["factors"] = names
        return data

    sources = {dealer: fixture(dealer) for dealer in SOURCES}
    fleets = {}
    priors: dict[str, np.ndarray | None] = {"cold": None}
    for name in ("transferred", "mismatched"):
        arms, details = train_sources(sources, schema, name == "mismatched")
        prior, coverage = aggregate(arms, schema)
        priors[name] = prior
        fleets[name] = dict(
            sources=details, prior=prior.tolist(), supporting_dealers=coverage.tolist()
        )
    return dict(
        seed=seed,
        schema=schema,
        fleets=fleets,
        **target_replay(schema, priors, fixture(TARGET)),
    )


def export(seed: int, output: Path) -> None:
    canonical = ROOT / "fixtures/cdk"
    metadata = json.loads((canonical / "manifest.json").read_bytes())
    runs = []
    hashes = {}
    for s in range(seed, seed + 3):
        with TemporaryDirectory() as temp:
            directory = (
                canonical if s == metadata["cli_arguments"]["seed"] else Path(temp)
            )
            manifest = metadata if directory == canonical else generate(s, directory)
            hashes[s] = {
                k: v
                for k, v in manifest["file_hashes"].items()
                if k.endswith("/EX-6.json") or k == "schema.json"
            }
            runs.append(simulate(directory, manifest, s))
    fig = Figure(figsize=(8, 5), layout="constrained")
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    points = []
    for i, base in enumerate(runs[0]["arms"]["cold"]["checkpoints"]):
        rates = {
            a: [r["arms"][a]["checkpoints"][i]["accuracy"] for r in runs]
            for a in runs[0]["arms"]
        }
        points.append(
            dict(
                local_decisions=base["local_decisions"],
                arms={a: estimates(v) for a, v in rates.items()},
                paired_delta={
                    a: estimates(
                        [x - y for x, y in zip(rates[a], rates["cold"], strict=True)]
                    )
                    for a in ("transferred", "mismatched")
                },
            )
        )
    for name in ("transferred", "cold", "mismatched"):
        x = [p["local_decisions"] for p in points]
        rows = [p["arms"][name] for p in points]
        (line,) = ax.plot(x, [r["mean"] for r in rows], marker="o", label=name)
        ax.fill_between(
            x,
            [max(0, r["low"]) for r in rows],
            [min(1, r["high"]) for r in rows],
            color=line.get_color(),
            alpha=0.12,
        )
    ax.set(
        title="New Toyota scheduling accuracy on a fixed panel",
        xlabel="Local decisions issued",
        ylabel="Correct action fraction",
        ylim=(0, 1),
    )
    ax.legend(title="Three-seed mean and 95% t interval")
    data = dict(
        experiment="EX-6",
        surface="aiva",
        units="fraction of eligible opportunities",
        denominator="Fixed final 20% of target cases for panel accuracy; local window n for stream accuracy.",
        protocol="Source stores complete follow-up before simulated target onboarding. Only centroids transfer. Equal dealer weights, with 0.5 for unsupported coordinates. Mismatch replaces only Rural Chevy's source cohort.",
        gate="C22 local category gate, measured after issuance and each mature verification. First opening is the number issued when any category first opens; null means censored.",
        checkpoints="Zero is the prior at decision 1 before scoring any local opportunity. Subsequent panel snapshots follow scoring every 50 local decisions, before final evidence drainage.",
        runs=runs,
        points=points,
    )
    write_json(output / "series.json", data)
    fig.savefig(output / "chart.png", dpi=150)
    write_json(
        output / "manifest.json",
        dict(
            seeds=[r["seed"] for r in runs],
            inputs=hashes,
            cli=f"python -m experiments.cdk.run --experiments 6 --seed {seed}",
            generator_version=metadata["generator_version"],
            versions={
                p: version(p) for p in ("graph-attention-engine", "numpy", "matplotlib")
            },
            code={p.name: digest(p) for p in Path(__file__).parent.glob("*.py")},
            outputs={f: digest(output / f) for f in ("series.json", "chart.png")},
        ),
    )
