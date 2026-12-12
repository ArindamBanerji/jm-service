"""Shared evaluation contracts for the fictional Trmeric portfolio."""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any, NamedTuple, Sequence

import numpy as np
import requests
from gae import build_profile_scorer
from gae.kernels import DiagonalKernel

ROOT = Path(__file__).resolve().parent
FIXTURE = ROOT / "data" / "synthetic_initiatives_350.json"
RESULTS = ROOT / "results"
FACTORS = (
    "strategic_alignment",
    "projected_roi",
    "resource_availability",
    "technical_risk",
    "dependency_complexity",
    "sponsor_engagement",
)
ENTERPRISES = ("NovaTech", "GreenScale", "FieldForce")
# A declared static comparator orders each surface from ready to proceed to least
# ready. It has equal factor weights and contains no enterprise-specific hierarchy.
ACTIONS = {
    "compliance": ("prioritize", "escalate", "restructure", "defer"),
    "tech_modernization": ("approve", "defer", "redirect", "kill"),
    "field_ops": ("dispatch", "escalate", "reassign", "defer"),
    "vendor_eval": ("select", "shortlist", "renegotiate", "reject"),
}
SEEDS = (42, 43, 44, 45, 46)
CHECKPOINTS = (20, 40, 60, 80, 100, 120, 140)
Row = dict[str, Any]
BASE_URL = "https://dlj.dakshineshwari.net/jm"


def load_data() -> list[Row]:
    rows: list[Row] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    if len(rows) != 350 or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Expected 350 distinct initiatives")
    cells = defaultdict(set)
    for r in rows:
        if set(r["factors"]) != set(FACTORS) or not all(
            0 <= v <= 1 for v in r["factors"].values()
        ):
            raise ValueError(f"Invalid factor vector: {r['id']}")
        cells[r["enterprise"], r["category"]].add(r["oracle_action"])
    expected = {
        (e, c): set(actions) for e in ENTERPRISES for c, actions in ACTIONS.items()
    }
    if cells != expected:
        raise ValueError("Enterprise/category/action contract mismatch")
    return rows


def split(
    seed: int = 42, rows: list[Row] | None = None
) -> tuple[list[Row], list[Row], list[Row]]:
    """Largest remainders give exactly 105 test cases; balance all training prefixes."""
    full = load_data() if rows is None else rows
    rng = random.Random(seed)
    cells: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for r in full:
        cells[r["enterprise"], r["category"]].append(r)
    counts = {k: 3 * len(v) // 10 for k, v in cells.items()}
    ties = list(cells)
    rng.shuffle(ties)
    ties.sort(key=lambda k: 3 * len(cells[k]) % 10, reverse=True)
    for k in ties[: round(0.3 * len(full)) - sum(counts.values())]:
        counts[k] += 1
    test = []
    queues = {}
    for k, v in cells.items():
        rng.shuffle(v)
        test.extend(v[: counts[k]])
        queues[k] = v[counts[k] :]
    sizes = {k: len(v) for k, v in queues.items()}
    total = sum(sizes.values())
    train = []
    order = list(queues)
    rng.shuffle(order)
    for n in range(1, total + 1):
        k = max(
            (k for k in order if queues[k]),
            key=lambda k: n * sizes[k] / total - (sizes[k] - len(queues[k])),
        )
        train.append(queues[k].pop())
    rng.shuffle(test)
    return train, test, full


def vector(row: Row) -> np.ndarray:
    return np.array([row["factors"][f] for f in FACTORS], dtype=float)


def prior() -> np.ndarray:
    levels = np.array([0.875, 0.625, 0.375, 0.125])
    return np.column_stack(
        [
            1 - levels if f in ("technical_risk", "dependency_complexity") else levels
            for f in FACTORS
        ]
    )


class Prediction(NamedTuple):
    action: str
    action_index: int
    confidence: float
    probabilities: list[float]


class PortfolioScorer:
    """Fit empirical GAE centroids to verified rows, sharing sparse cells within each enterprise."""

    def __init__(self, train: Sequence[Row], *, empirical: bool = False):
        self.spaces: dict[tuple[str, str], Any] = {}
        self.centroids: dict[tuple[str, str], np.ndarray] = {}
        self.support: dict[tuple[str, str], np.ndarray] = {}
        base = prior()
        for enterprise in ENTERPRISES:
            sums = np.zeros((len(ACTIONS), 4, len(FACTORS)))
            counts = np.zeros((len(ACTIONS), 4))
            squares = np.zeros(len(FACTORS))
            for r in train:
                if r["enterprise"] == enterprise:
                    c = list(ACTIONS).index(r["category"])
                    a = ACTIONS[r["category"]].index(r["oracle_action"])
                    x = vector(r)
                    sums[c, a] += x
                    counts[c, a] += 1
                    squares += x * x
            rank_counts = counts.sum(axis=0)[:, None]
            rank_sums = sums.sum(axis=0)
            pooled = (rank_sums + base) / (rank_counts + 1)
            # Estimate predictive feature weights using within-rank dispersion.
            # Add 0.16 to each residual sum of squares to regularize sparse classes.
            within = np.maximum(
                0, squares - (rank_sums**2 / np.maximum(rank_counts, 1)).sum(axis=0)
            )
            precision = 1 / (0.16 + within)
            weights = precision / precision.mean()
            for i, (category, actions) in enumerate(ACTIONS.items()):
                n = counts[i, :, None]
                centers = (sums[i] + 6 * pooled) / (n + 6)
                if empirical:
                    centers = np.where(n > 0, sums[i] / np.maximum(n, 1), pooled)
                key = (enterprise, category)
                configured = {category: dict(zip(actions, centers.tolist()))}
                scorer = build_profile_scorer(
                    [category], list(actions), configured, n_factors=len(FACTORS)
                )
                scorer.set_kernel(DiagonalKernel.from_effective(weights))
                self.spaces[key] = scorer
                self.centroids[key] = scorer.mu[0].copy()
                self.support[key] = counts[i].copy()

    def predict(self, row: Row) -> Prediction:
        category = row["category"]
        result = self.spaces[row["enterprise"], category].score(
            vector(row), category_index=0
        )
        return Prediction(
            ACTIONS[category][result.action_index],
            int(result.action_index),
            float(result.confidence),
            np.asarray(result.probabilities).tolist(),
        )

    def importance(self, enterprise: str) -> dict[str, float]:
        variances = []
        for category in ACTIONS:
            k = (enterprise, category)
            observed = self.centroids[k][self.support[k] > 0]
            if len(observed) >= 2:
                variances.append(np.var(observed, axis=0))
        scores = np.mean(variances, axis=0) if variances else np.zeros(len(FACTORS))
        return dict(sorted(zip(FACTORS, map(float, scores)), key=lambda pair: -pair[1]))


def rate(correct: int, total: int) -> Row:
    if not 0 <= correct <= total:
        raise ValueError("Expected 0 <= correct <= total")
    if not total:
        return dict(correct=0, total=0, accuracy=None, ci95=None)
    p, z = correct / total, 1.96
    denom = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denom
    radius = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total**2)) / denom
    return dict(
        correct=correct,
        total=total,
        accuracy=p,
        ci95=[max(0.0, center - radius), min(1.0, center + radius)],
    )


def metrics(rows: Sequence[Row], predictions: Sequence[str]) -> Row:
    groups: dict[tuple[str, str], list[bool]] = defaultdict(list)
    matrix: dict[str, dict[str, Counter[str]]] = defaultdict(
        lambda: defaultdict(Counter)
    )
    flags = []
    for r, action in zip(rows, predictions, strict=True):
        correct = action == r["oracle_action"]
        flags.append(correct)
        for field in ("enterprise", "category"):
            groups[field, r[field]].append(correct)
        matrix[r["category"]][r["oracle_action"]][action] += 1
    return dict(
        overall=rate(sum(flags), len(flags)),
        confusion=matrix,
        **{
            f"per_{field}": {
                k: rate(sum(v), len(v)) for (f, k), v in groups.items() if f == field
            }
            for field in ("enterprise", "category")
        },
    )


def write_result(name: str, result: Row, figure: Any, runner: str) -> None:
    RESULTS.mkdir(exist_ok=True)
    series, chart = RESULTS / f"{name}.json", RESULTS / f"{name}.png"
    series.write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    figure.savefig(chart)
    paths = (FIXTURE, Path(__file__), Path(runner), series, chart)
    manifest = dict(
        experiment=result["experiment"],
        engine=version("graph-attention-engine"),
        sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
    )
    (RESULTS / f"{name}_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


class HostedReplay:
    """One space per native action surface; categories isolate enterprise and replicate."""

    def __init__(self, seeds: Sequence[int]):
        from graph_attention_engine.hosted import JMClient

        key = os.environ.get("JM_API_KEY")
        if not key:
            raise ValueError("JM_API_KEY is missing")
        self.client = JMClient(api_key=key, base_url=BASE_URL)
        self.ids: dict[str, str] = {}
        try:
            existing = {s.config.name: s for s in self.client.list_spaces().items}
            digest = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()[:8]
            for c, actions in ACTIONS.items():
                categories = [
                    self.category(seed, e, c) for seed in seeds for e in ENTERPRISES
                ]
                name = f"trmeric-eval-{digest}-{seeds[0]}-{len(seeds)}-{c}"
                initial = np.tile(prior().flatten(), len(categories)).tolist()
                if name in existing:
                    space = existing[name]
                    if (
                        space.config.categories != categories
                        or space.config.actions != list(actions)
                        or space.config.factors != list(FACTORS)
                        or space.config.prior != initial
                        or space.config.oracle_policy != "reported"
                        or space.revision
                        or any(
                            g.verified for g in self.client.gate(space.id).categories
                        )
                    ):
                        raise ValueError(
                            f"Existing space {name} is incompatible or already trained"
                        )
                else:
                    space = self.client.create_space(
                        name,
                        categories,
                        list(actions),
                        list(FACTORS),
                        oracle_policy="reported",
                        prior=initial,
                    )
                self.ids[c] = str(space.id)
        except Exception:
            self.client.close()
            raise

    @staticmethod
    def category(seed: int, enterprise: str, surface: str) -> str:
        return f"s{seed}-{enterprise}-{surface}"

    def score(self, r: Row, seed: int, reference: str) -> Any:
        return self.client.score(
            self.ids[r["category"]],
            self.category(seed, r["enterprise"], r["category"]),
            r["factors"],
            {"reference_id": f"s{seed}-{reference}"},
        )

    def train(self, row: Row, seed: int) -> None:
        from graph_attention_engine.hosted.errors import JMValidationError

        space_id = self.ids[row["category"]]
        receipt = self.score(row, seed, f"train-{row['id']}").receipt_id
        evidence = f"ev-{receipt}"
        try:
            self.client.verify(
                space_id,
                receipt,
                evidence,
                datetime.now(timezone.utc),
                row["oracle_action"],
            )
        except JMValidationError as exc:
            if exc.body != {"detail": "Observation time is invalid"}:
                raise
            # The installed SDK requires observed_at. HTTP Date has one-second resolution.
            time.sleep(1.1)
            response = requests.get(
                f"{BASE_URL}/health",
                params={"clock": time.time_ns()},
                headers={"Cache-Control": "no-cache"},
                timeout=10,
            )
            response.raise_for_status()
            self.client.verify(
                space_id,
                receipt,
                evidence,
                parsedate_to_datetime(response.headers["Date"]),
                row["oracle_action"],
            )
