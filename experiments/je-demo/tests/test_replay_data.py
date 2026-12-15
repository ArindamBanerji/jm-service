"""Contract tests for the embedded Score & Watch replay payload."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from generate_replay_data import build_payload


ROOT = Path(__file__).resolve().parents[3]
DATA_PATH = ROOT / "experiments" / "je-demo" / "replay_data.json"
REQUIRED = {
    "decision",
    "case_id",
    "source_case_id",
    "category",
    "category_name",
    "description",
    "frozen_correct",
    "learning_correct",
    "frozen_cumulative_accuracy",
    "learning_cumulative_accuracy",
    "frozen_recommendation",
    "learning_recommendation",
    "ground_truth_action",
}


def load_data() -> dict:
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


def canonical_without_hash(data: dict) -> bytes:
    payload = {key: value for key, value in data.items() if key != "sha256"}
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def test_replay_has_exactly_sixty_decisions() -> None:
    data = load_data()
    assert len(data["decisions"]) == 60
    assert [row["decision"] for row in data["decisions"]] == list(range(1, 61))


def test_each_decision_has_the_required_fields() -> None:
    for row in load_data()["decisions"]:
        assert REQUIRED <= row.keys()
        assert row["description"]
        assert not row["description"].endswith((",.", ";.", ":."))
        assert isinstance(row["frozen_correct"], bool)
        assert isinstance(row["learning_correct"], bool)


def test_cumulative_accuracies_match_decision_history() -> None:
    rows = load_data()["decisions"]
    frozen = learning = 0
    for position, row in enumerate(rows, 1):
        frozen += row["frozen_correct"]
        learning += row["learning_correct"]
        assert row["frozen_cumulative_accuracy"] == round(frozen / position, 6)
        assert row["learning_cumulative_accuracy"] == round(learning / position, 6)


def test_cumulative_accuracies_are_monotonic_recalculations() -> None:
    rows = load_data()["decisions"]
    for arm in ("frozen_cumulative_accuracy", "learning_cumulative_accuracy"):
        correct_key = "learning_correct" if arm.startswith("learning") else "frozen_correct"
        expected = []
        total = 0
        for position, row in enumerate(rows, 1):
            total += row[correct_key]
            expected.append(round(total / position, 6))
        assert [row[arm] for row in rows] == expected


def test_learning_finishes_ahead_of_frozen() -> None:
    rows = load_data()["decisions"]
    assert rows[-1]["learning_cumulative_accuracy"] > rows[-1]["frozen_cumulative_accuracy"]


def test_sha256_matches_the_embedded_payload_hash() -> None:
    data = load_data()
    assert data["sha256"] == hashlib.sha256(canonical_without_hash(data)).hexdigest()


def test_generation_is_deterministic() -> None:
    assert build_payload() == load_data()
