"""Inspect a sample of the SWE-Decision routing dataset."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
INPUT_PATH = ROOT / "swe_decision_routing_sample.json"
OUTPUT_PATH = ROOT / "step0_output.txt"


def truncate(value: Any, limit: int) -> str:
    """Render a value as JSON where possible, truncating long text."""
    if isinstance(value, str):
        rendered = value
    else:
        rendered = json.dumps(value, ensure_ascii=False, default=str)
    if len(rendered) <= limit:
        return rendered
    return rendered[: limit - 3] + "..."


def format_distribution(counter: Counter[str], limit: int = 20) -> str:
    """Format a counter in descending count order, then value order."""
    ordered = sorted(counter.items(), key=lambda item: (-item[1], item[0]))[:limit]
    return json.dumps(ordered, ensure_ascii=False)


def main() -> None:
    with INPUT_PATH.open(encoding="utf-8") as handle:
        rows = json.load(handle)

    if not isinstance(rows, list):
        raise TypeError(f"Expected a list of rows, got {type(rows).__name__}")

    row_dicts = [row for row in rows if isinstance(row, dict)]
    if len(row_dicts) != len(rows):
        raise TypeError("Every dataset row must be a JSON object")

    output: list[str] = []
    output.append(f"Total rows: {len(row_dicts)}")
    columns = sorted({key for row in row_dicts for key in row})
    output.append(f"Column names: {columns}")

    option_counts = Counter(len(row.get("options", [])) for row in row_dicts)
    output.append(f"Option count distribution: {dict(sorted(option_counts.items()))}")

    option_ids = [
        option["id"]
        for row in row_dicts
        for option in row.get("options", [])
        if isinstance(option, dict) and "id" in option
    ]
    unique_option_ids = sorted(set(option_ids))
    output.append(f"Unique option ID count: {len(unique_option_ids)}")
    output.append(f"First 20 sorted option IDs: {unique_option_ids[:20]}")

    if row_dicts:
        sample_row = {
            key: truncate(value, 250) for key, value in row_dicts[0].items()
        }
        output.append(f"Full sample row (fields truncated to 250 chars):\n{json.dumps(sample_row, indent=2, ensure_ascii=False)}")

    output.append("Target field for first 5 rows (type and value truncated to 200 chars):")
    for index, row in enumerate(row_dicts[:5]):
        target = row.get("target")
        output.append(
            f"  row {index}: type={type(target).__name__}; value={truncate(target, 200)}"
        )

    gold_distribution = Counter(str(row.get("gold_label")) for row in row_dicts)
    implied_distribution = Counter(
        str(row.get("probability_implied_label")) for row in row_dicts
    )
    output.append(f"gold_label value distribution (top 20): {format_distribution(gold_distribution)}")
    output.append(
        "probability_implied_label value distribution (top 20): "
        f"{format_distribution(implied_distribution)}"
    )

    disagreements = [
        row
        for row in row_dicts
        if row.get("gold_label") != row.get("probability_implied_label")
    ]
    disagreement_rate = len(disagreements) / len(row_dicts) if row_dicts else 0.0
    output.append(
        f"Disagreement count: {len(disagreements)}; rate: {disagreement_rate:.6f}"
    )
    output.append("Disagreement examples (up to 3):")
    for index, row in enumerate(disagreements[:3]):
        output.append(
            f"  example {index + 1}: gold_label={row.get('gold_label')!r}; "
            f"implied_label={row.get('probability_implied_label')!r}; "
            f"target={truncate(row.get('target'), 1000)}"
        )

    report = "\n".join(output) + "\n"
    print(report, end="")
    OUTPUT_PATH.write_text(report, encoding="utf-8")


if __name__ == "__main__":
    main()
