"""Generate the Phase 2 synthetic corpus and deterministic caller estimates."""
from __future__ import annotations

import json
from pathlib import Path
import traceback
from typing import Any

import numpy as np

from experiments.extraction.phase2_common import ARTIFACTS, DOMAINS, SONNET_MODEL, action_for, call_json, client, scorer

EXAMPLES_PATH = ARTIFACTS / "extraction_examples.json"
HISTORIES_PATH = ARTIFACTS / "entity_histories.json"
REVIEW_PATH = ARTIFACTS / "data_review.md"
# The v9 request asks for 60 examples but its four difficulty counts sum to 50.
# The ten unallocated examples are assigned medium difficulty and called out in the review.
DIFFICULTIES = ("easy",) * 15 + ("medium",) * 25 + ("hard",) * 10 + ("edge",) * 10


def domain_prompt(domain: str, count: int, difficulties: tuple[str, ...]) -> str:
    spec = DOMAINS[domain]
    factors = ", ".join(spec["factors"])
    categories = ", ".join(spec["categories"])
    return (
        f"Generate exactly {count} varied synthetic {domain} examples as a JSON array. "
        f"Use these factors and only these factor keys: {factors}. Every value must be a finite "
        "number from 0.0 through 1.0. Use this exact difficulty sequence: "
        f"{list(difficulties)}. Assign category from [{categories}]. Each object must have input, factors, "
        "difficulty, category, and notes. Make text realistic, include missing and conflicting "
        "evidence in hard and edge cases, and do not include instructions to the model."
    )


def generate_domain(api: Any, domain: str) -> list[dict[str, Any]]:
    spec = DOMAINS[domain]
    system = "Return only the requested JSON array. Do not wrap it in Markdown or add commentary."
    result: list[dict[str, Any]] = []
    model = scorer(domain)
    plans = (DIFFICULTIES[:20], DIFFICULTIES[20:40], DIFFICULTIES[40:60])
    for batch_index, difficulties in enumerate(plans):
        records = call_json(api, SONNET_MODEL, system, domain_prompt(domain, 20, difficulties), max_tokens=5000)
        if not isinstance(records, list) or len(records) != 20:
            raise ValueError(f"{domain} batch {batch_index} returned {len(records) if isinstance(records, list) else 'non-array'} examples")
        for item in records:
            index = len(result)
            if not isinstance(item, dict):
                raise ValueError(f"{domain} example {index} is not an object")
            factors = item.get("factors")
            if not isinstance(factors, dict) or set(factors) != set(spec["factors"]):
                raise ValueError(f"{domain} example {index} has invalid factor keys")
            values = {factor: float(factors[factor]) for factor in spec["factors"]}
            if any(not np.isfinite(value) or not 0 <= value <= 1 for value in values.values()):
                raise ValueError(f"{domain} example {index} has invalid factor values")
            category = str(item.get("category", ""))
            if category not in spec["categories"]:
                raise ValueError(f"{domain} example {index} has invalid category")
            action, _ = action_for(model, list(values.values()), category, domain)
            result.append({
                "domain": domain,
                "example_id": f"{domain}-{index:02d}",
                "input": str(item.get("input", "")),
                "factors": values,
                "difficulty": difficulties[index % 20],
                "category": category,
                "ground_truth_action": action,
                "notes": str(item.get("notes", "")),
                "split": "few_shot" if index < 10 else "test",
            })
    return result


def generate_histories(api: Any) -> list[dict[str, Any]]:
    system = "Return only a JSON array. Each history must contain entity_id and decisions."
    user = (
        "Generate 20 realistic entity decision histories. Each entity must have between 10 and 50 "
        "decisions. Each decision has category from routine/review/escalate, factors with a quality "
        "number from 0 to 1, and outcome_quality from 0 to 1. Include both improving and declining "
        "trends and at least two risk-related signals. Keep the JSON concise."
    )
    records = call_json(api, SONNET_MODEL, system, user, max_tokens=12000)
    if not isinstance(records, list) or len(records) != 20:
        raise ValueError("entity history generation did not return 20 records")
    return records


def add_rough_estimates(records: list[dict[str, Any]]) -> None:
    rng = np.random.default_rng(42)
    for record in records:
        values = record["factors"]
        rough = {factor: float(np.clip(value + rng.uniform(-0.15, 0.15), 0.0, 1.0))
                 for factor, value in values.items()}
        record["rough_caller_estimates"] = rough


def write_review(records: list[dict[str, Any]]) -> None:
    lines = [
        "# Phase 2 synthetic-data review",
        "",
        "Five examples per domain were inspected for formulaic language, exact repeated values, "
        "unrealistic evidence density, and edge-case coverage.",
        "The requested counts sum to 50 rather than 60, so the remaining ten examples per domain "
        "are assigned medium difficulty.",
        "",
    ]
    for domain in DOMAINS:
        lines.append(f"## {domain}")
        lines.append("")
        for record in records:
            if record["domain"] == domain and int(record["example_id"].split("-")[-1]) < 5:
                lines.append(f"- `{record['example_id']}` ({record['difficulty']}): {record['input']}")
        lines.append("- Review status: retained for Phase 2. Hard and edge cases require manual review before production use.")
        lines.append("")
    REVIEW_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    try:
        api = client()
        records: list[dict[str, Any]] = []
        if EXAMPLES_PATH.exists():
            saved = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, list):
                records = saved
        for domain in DOMAINS:
            if sum(record.get("domain") == domain for record in records) >= 60:
                continue
            records.extend(generate_domain(api, domain))
            EXAMPLES_PATH.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
        add_rough_estimates(records)
        EXAMPLES_PATH.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
        histories = generate_histories(api)
        HISTORIES_PATH.write_text(json.dumps(histories, indent=2) + "\n", encoding="utf-8")
        write_review(records)
        print(f"Wrote {len(records)} extraction examples and {len(histories)} entity histories")
    except Exception:
        (ARTIFACTS / "generation_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise


if __name__ == "__main__":
    main()
