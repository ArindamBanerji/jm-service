"""Contract and held-out learnability checks for the fictional Trmeric portfolio."""

import json
import random
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pytest

from experiments.trmeric.generate_initiatives import (
    DATA_DIR,
    FACTORS,
    Initiative,
    decide,
    generate,
)

FIXTURE = DATA_DIR / "synthetic_initiatives_350.json"
EXPECTED_MIX = {
    "NovaTech": {
        "compliance": 25,
        "tech_modernization": 50,
        "field_ops": 25,
        "vendor_eval": 20,
    },
    "GreenScale": {
        "compliance": 50,
        "tech_modernization": 25,
        "field_ops": 20,
        "vendor_eval": 20,
    },
    "FieldForce": {
        "compliance": 20,
        "tech_modernization": 25,
        "field_ops": 50,
        "vendor_eval": 20,
    },
}
ACTIONS = {
    "compliance": {"prioritize", "defer", "escalate", "restructure"},
    "tech_modernization": {"approve", "defer", "redirect", "kill"},
    "field_ops": {"dispatch", "reassign", "escalate", "defer"},
    "vendor_eval": {"select", "shortlist", "reject", "renegotiate"},
}


@pytest.fixture(scope="module")
def rows() -> list[Initiative]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_deterministic(tmp_path: Path) -> None:
    out = tmp_path / "portfolio.json"
    command = [
        sys.executable,
        str(DATA_DIR.parent / "generate_initiatives.py"),
        "--seed",
        "42",
        "--out",
        str(out),
    ]
    for _ in range(2):
        subprocess.run(command, cwd=tmp_path, check=True)
        assert out.read_bytes() == FIXTURE.read_bytes()
    assert generate(43) != generate(42)


def test_counts(rows: list[Initiative]) -> None:
    assert len(rows) == len({r["id"] for r in rows}) == 350
    for name, code, count in (
        ("NovaTech", "NT", 120),
        ("GreenScale", "GS", 115),
        ("FieldForce", "FF", 115),
    ):
        assert {r["id"] for r in rows if r["enterprise"] == name} == {
            f"TRM-{code}-{i:04d}" for i in range(1, count + 1)
        }


def test_categories(rows: list[Initiative]) -> None:
    for name, expected in EXPECTED_MIX.items():
        assert (
            Counter(r["category"] for r in rows if r["enterprise"] == name) == expected
        )


def test_actions(rows: list[Initiative]) -> None:
    for name in EXPECTED_MIX:
        for category, expected in ACTIONS.items():
            assert {
                r["oracle_action"]
                for r in rows
                if r["enterprise"] == name and r["category"] == category
            } == expected


def test_factors(rows: list[Initiative]) -> None:
    expected = {
        "strategic_alignment",
        "projected_roi",
        "resource_availability",
        "technical_risk",
        "dependency_complexity",
        "sponsor_engagement",
    }
    for r in rows:
        assert r["factors"].keys() == expected
        assert all(isinstance(v, float) and 0 <= v <= 1 for v in r["factors"].values())
        assert (
            decide(r["enterprise"], r["category"], r["factors"])[0]
            == r["oracle_action"]
        )
    for roi in (0.0, 1.0):
        f = dict.fromkeys(expected, 0.5)
        f.update(sponsor_engagement=0.05, projected_roi=roi)
        assert decide("GreenScale", "compliance", f)[0] == "defer"


def test_difficulty_distribution(rows: list[Initiative]) -> None:
    counts = Counter(r["difficulty"] for r in rows)
    for label, target in (("easy", 0.40), ("medium", 0.35), ("hard", 0.25)):
        assert abs(counts[label] / len(rows) - target) <= 0.05
    for r in rows:
        _, evidence = decide(r["enterprise"], r["category"], r["factors"])
        if r["difficulty"] == "hard":
            assert evidence.opposing_axes >= 2
        elif r["difficulty"] == "medium":
            assert evidence.opposing_axes >= 1


def test_text_nonempty(rows: list[Initiative]) -> None:
    assert len({r["text"] for r in rows}) == len(rows)
    for r in rows:
        assert r["enterprise"] in r["text"]
        assert 2 <= r["text"].count(".") <= 3


def test_oracle_not_random(rows: list[Initiative]) -> None:
    """Five held-out folds. Estimate centroids using only the other four folds."""
    x = np.array([[r["factors"][f] for f in FACTORS] for r in rows])
    cells: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for i, r in enumerate(rows):
        cells[r["enterprise"], r["category"], r["oracle_action"]].append(i)
    folds: list[list[int]] = [[] for _ in range(5)]
    rng = random.Random(2026)
    offset = 0
    for ids in cells.values():
        rng.shuffle(ids)
        for j, i in enumerate(ids):
            folds[(offset + j) % 5].append(i)
        offset = (offset + len(ids)) % 5

    hits = 0
    dominant = {
        "NovaTech": "technical_risk",
        "GreenScale": "sponsor_engagement",
        "FieldForce": "resource_availability",
    }
    for fold in folds:
        held = set(fold)
        for enterprise, expected_axis in dominant.items():
            train = [
                i
                for i, r in enumerate(rows)
                if r["enterprise"] == enterprise and i not in held
            ]
            centers = {}
            residual = np.zeros(len(FACTORS))
            for (name, category, action), ids in cells.items():
                if name == enterprise:
                    vectors = x[[i for i in ids if i not in held]]
                    center = vectors.mean(axis=0)
                    centers[category, action] = center
                    residual += np.square(vectors - center).sum(axis=0)
            # Fraction of each axis's variance explained by the training labels.
            total = np.square(x[train] - x[train].mean(axis=0)).sum(axis=0)
            assert FACTORS[int(np.argmax(1 - residual / total))] == expected_axis
            for i in fold:
                r = rows[i]
                if r["enterprise"] == enterprise:
                    category = r["category"]
                    predicted = min(
                        sorted(ACTIONS[category]),
                        key=lambda a: np.square(x[i] - centers[category, a]).sum(),
                    )
                    hits += int(predicted == r["oracle_action"])
    assert hits / len(rows) > 0.70
