"""Build the deterministic, offline replay payload for the JE demo."""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "exp_rgi_compounding_results.json"
CLINICAL = ROOT / "synthetic_clinical_200.json"
OUTPUT = Path(__file__).resolve().parent / "replay_data.json"
ACTION_NAMES = ("discharge", "monitor", "escalate", "refer_specialist")
REPLAY_SIZE = 60


def one_line(text: str) -> str:
    """Keep the clinical source text readable in a compact case card."""
    words = " ".join(text.split()).split()
    result = ""
    for word in words:
        candidate = f"{result} {word}".strip()
        if len(candidate) > 176:
            break
        result = candidate
    return result.rstrip(" .,;:") + "."


def payload_without_hash(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": "je-replay/1",
        "source": "exp_rgi_compounding_results.json",
        "cohort": "development",
        "seed": 0,
        "stream_seed": 80000,
        "selection_seed": 42,
        "decisions": entries,
    }


def build_payload() -> dict[str, Any]:
    results = json.loads(RESULTS.read_text(encoding="utf-8"))
    clinical = json.loads(CLINICAL.read_text(encoding="utf-8"))
    run = results["sweep"]["development"]["runs"][0]
    panel = run["panels"][0]

    source_order = list(range(len(clinical)))
    random.Random(42).shuffle(source_order)
    frozen_predictions = panel["frozen"]["predictions"][:REPLAY_SIZE]
    learning_predictions = panel["learning"]["predictions"][:REPLAY_SIZE]
    labels = panel["labels"][:REPLAY_SIZE]
    entries: list[dict[str, Any]] = []
    frozen_total = 0
    learning_total = 0
    for index, (frozen, learning, truth) in enumerate(
        zip(frozen_predictions, learning_predictions, labels, strict=True)
    ):
        source = clinical[source_order[index]]
        frozen_correct = frozen == truth
        learning_correct = learning == truth
        frozen_total += frozen_correct
        learning_total += learning_correct
        entries.append(
            {
                "decision": index + 1,
                "case_id": panel["case_ids"][index],
                "source_case_id": source["id"],
                "category": source["category"],
                "category_name": source["category"].replace("_", " ").title(),
                "description": one_line(source["text"]),
                "frozen_correct": frozen_correct,
                "learning_correct": learning_correct,
                "frozen_cumulative_accuracy": round(frozen_total / (index + 1), 6),
                "learning_cumulative_accuracy": round(learning_total / (index + 1), 6),
                "frozen_recommendation": ACTION_NAMES[frozen],
                "learning_recommendation": ACTION_NAMES[learning],
                "ground_truth_action": ACTION_NAMES[truth],
            }
        )

    payload = payload_without_hash(entries)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    payload["sha256"] = hashlib.sha256(canonical).hexdigest()
    return payload


def main() -> None:
    OUTPUT.write_text(
        json.dumps(build_payload(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"Wrote {OUTPUT} ({OUTPUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
