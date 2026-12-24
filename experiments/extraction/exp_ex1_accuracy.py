"""EXP-EX-1: few-shot factor extraction accuracy with caller-supplied category."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np

from experiments.extraction.phase2_common import ARTIFACTS, DOMAINS, HAIKU_MODEL, SONNET_MODEL, call_json, client

EXAMPLES_PATH = ARTIFACTS / "extraction_examples.json"
PHASE0_PATH = ARTIFACTS / "ex5_ambiguity_results.json"
OUTPUT = ARTIFACTS / "ex1_accuracy_results.json"
SHOTS = (0, 3, 5, 10)


def load_data() -> tuple[list[dict[str, Any]], float]:
    examples = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))
    phase0 = json.loads(PHASE0_PATH.read_text(encoding="utf-8"))
    return examples, float(phase0["analysis"]["tolerance"])


def prompt_for(domain: str, shots: list[dict[str, Any]], example: dict[str, Any]) -> tuple[str, str]:
    factors = DOMAINS[domain]["factors"]
    schema = (
        f"Domain {domain}. The caller supplies category={example['category']}. "
        f"Extract exactly these factors: {', '.join(factors)}. Every value must be finite and from 0 to 1."
    )
    demonstrations = "\n\n".join(
        f"Example input: {item['input']}\nCategory: {item['category']}\n"
        f"Gold factors: {json.dumps(item['factors'], sort_keys=True)}" for item in shots
    )
    user = (demonstrations + "\n\n" if demonstrations else "") + (
        f"Extract factors from this input.\nInput: {example['input']}\nCategory: {example['category']}\n"
        "Return only a JSON object with the factor keys."
    )
    return schema, user


def parse_prediction(value: Any, factors: list[str]) -> dict[str, float | None]:
    if not isinstance(value, dict):
        return {factor: None for factor in factors}
    prediction: dict[str, float | None] = {}
    for factor in factors:
        try:
            raw = float(value[factor])
            prediction[factor] = raw if np.isfinite(raw) and 0 <= raw <= 1 else None
        except (KeyError, TypeError, ValueError):
            prediction[factor] = None
    return prediction


def run_one(model_name: str, domain: str, shots: list[dict[str, Any]], example: dict[str, Any]) -> dict[str, Any]:
    system, user = prompt_for(domain, shots, example)
    try:
        value = call_json(client(), model_name, system, user, max_tokens=500)
        error = None
    except Exception as exc:
        value = {}
        error = f"{type(exc).__name__}: {exc}"
    prediction = parse_prediction(value, DOMAINS[domain]["factors"])
    return {"example_id": example["example_id"], "prediction": prediction, "error": error}


def aggregate(rows: list[dict[str, Any]], examples: list[dict[str, Any]], domain: str, tolerance: float) -> dict[str, Any]:
    by_id = {row["example_id"]: row for row in rows}
    factors = DOMAINS[domain]["factors"]
    matched = strict = total = 0
    full = strict_full = 0
    per_factor: dict[str, int] = {factor: 0 for factor in factors}
    per_factor_strict: dict[str, int] = {factor: 0 for factor in factors}
    for example in examples:
        row = by_id[example["example_id"]]
        prediction = row["prediction"]
        all_match = all_strict = True
        for factor in factors:
            value = prediction[factor]
            truth = float(example["factors"][factor])
            is_match = value is not None and abs(value - truth) <= tolerance
            is_strict = value is not None and abs(value - truth) <= 0.05
            matched += int(is_match)
            strict += int(is_strict)
            total += 1
            per_factor[factor] += int(is_match)
            per_factor_strict[factor] += int(is_strict)
            all_match &= is_match
            all_strict &= is_strict
        full += int(all_match)
        strict_full += int(all_strict)
    return {
        "factor_accuracy": matched / total,
        "strict_factor_accuracy": strict / total,
        "overall_accuracy": full / len(examples),
        "strict_overall_accuracy": strict_full / len(examples),
        "per_factor_accuracy": {factor: per_factor[factor] / len(examples) for factor in factors},
        "per_factor_strict_accuracy": {factor: per_factor_strict[factor] / len(examples) for factor in factors},
        "errors": sum(row["error"] is not None for row in rows),
    }


def run_model(model_name: str, examples: list[dict[str, Any]], tolerance: float) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for domain in DOMAINS:
        domain_examples = [item for item in examples if item["domain"] == domain]
        few_shot = [item for item in domain_examples if item["split"] == "few_shot"]
        test_examples = [item for item in domain_examples if item["split"] == "test"]
        result[domain] = {}
        for shot_count in SHOTS:
            shots = few_shot[:shot_count]
            rows: list[dict[str, Any]] = []
            with ThreadPoolExecutor(max_workers=6) as pool:
                futures = [pool.submit(run_one, model_name, domain, shots, example) for example in test_examples]
                for future in as_completed(futures):
                    rows.append(future.result())
            rows.sort(key=lambda row: row["example_id"])
            result[domain][str(shot_count)] = {
                "summary": aggregate(rows, test_examples, domain, tolerance),
                "examples": rows,
            }
            OUTPUT.write_text(json.dumps({"tolerance": tolerance, "models": {model_name: result}}, indent=2) + "\n", encoding="utf-8")
            print(model_name, domain, shot_count, result[domain][str(shot_count)]["summary"]["overall_accuracy"])
    return result


def main() -> None:
    examples, tolerance = load_data()
    haiku = run_model(HAIKU_MODEL, examples, tolerance)
    haiku10 = {domain: haiku[domain]["10"]["summary"]["overall_accuracy"] for domain in DOMAINS}
    sonnet: dict[str, Any] | None = None
    if any(value < 0.85 for value in haiku10.values()):
        sonnet = run_model(SONNET_MODEL, examples, tolerance)
    sonnet10 = None if sonnet is None else {domain: sonnet[domain]["10"]["summary"]["overall_accuracy"] for domain in DOMAINS}
    final = {
        "tolerance": tolerance,
        "models": {HAIKU_MODEL: haiku, **({SONNET_MODEL: sonnet} if sonnet is not None else {})},
        "haiku_10_shot": haiku10,
        "sonnet_10_shot": sonnet10,
        "phase_2_gate": {
            "haiku_all_below_70": all(value < 0.70 for value in haiku10.values()),
            "sonnet_below_85": (
                sonnet is not None
                and sonnet10 is not None
                and all(value < 0.85 for value in sonnet10.values())
            ),
            "proceed_to_phase_2_5": any(value >= 0.70 for value in haiku10.values()),
        },
    }
    OUTPUT.write_text(json.dumps(final, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"haiku_10_shot": haiku10, "sonnet_10_shot": sonnet10, "gate": final["phase_2_gate"]}, indent=2))


if __name__ == "__main__":
    main()
