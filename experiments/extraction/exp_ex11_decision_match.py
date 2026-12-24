"""EXP-EX-11: test whether scorer geometry absorbs Phase 2 extraction error."""
from __future__ import annotations

import json
from typing import Any

import numpy as np

from experiments.extraction.phase2_common import ARTIFACTS, DOMAINS
from experiments.extraction.pivot_common import PHASE2_PATH, build_scorer, load_examples, score_example

OUTPUT = ARTIFACTS / "ex11_decision_match_results.json"


def load_phase2() -> dict[str, Any]:
    value = json.loads(PHASE2_PATH.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("ex1_accuracy_results.json must contain an object")
    return value


def best_model_for_domain(results: dict[str, Any], domain: str) -> tuple[str, dict[str, Any]]:
    candidates: list[tuple[float, str, dict[str, Any]]] = []
    for model_name, model_results in results["models"].items():
        summary = model_results[domain]["10"]["summary"]
        candidates.append((float(summary["factor_accuracy"]), model_name, model_results))
    if not candidates:
        raise ValueError(f"no Phase 2 model results for {domain}")
    accuracy, model_name, model_results = max(candidates, key=lambda item: item[0])
    return model_name, model_results


def extracted_factors(row: dict[str, Any], factors: list[str]) -> list[float] | None:
    prediction = row.get("prediction")
    if not isinstance(prediction, dict):
        return None
    values: list[float] = []
    for factor in factors:
        value = prediction.get(factor)
        if value is None:
            return None
        numeric = float(value)
        if not np.isfinite(numeric) or not 0 <= numeric <= 1:
            return None
        values.append(numeric)
    return values


def compare_domain(domain: str, examples: list[dict[str, Any]], phase2: dict[str, Any]) -> dict[str, Any]:
    scorer = build_scorer(domain)
    model_name, model_results = best_model_for_domain(phase2, domain)
    rows = {row["example_id"]: row for row in model_results[domain]["10"]["examples"]}
    factors = DOMAINS[domain]["factors"]
    matches = top2_matches = valid = 0
    deltas: list[float] = []
    worst_delta = 0.0
    flip_factor_counts = {factor: 0 for factor in factors}
    missing_extractions = 0
    for example in examples:
        truth_values = [float(example["factors"][factor]) for factor in factors]
        truth_result = score_example(scorer, example, domain, truth_values)
        prediction = extracted_factors(rows[example["example_id"]], factors)
        if prediction is None:
            missing_extractions += 1
            continue
        valid += 1
        extracted_result = score_example(scorer, example, domain, prediction)
        if truth_result.action_index == extracted_result.action_index:
            matches += 1
        truth_top2 = set(np.argsort(truth_result.probabilities)[-2:].tolist())
        extracted_top2 = set(np.argsort(extracted_result.probabilities)[-2:].tolist())
        top2_matches += int(truth_top2 == extracted_top2)
        absolute_deltas = [abs(a - b) for a, b in zip(truth_values, prediction)]
        deltas.extend(absolute_deltas)
        worst_delta = max(worst_delta, max(absolute_deltas, default=0.0))
        if truth_result.action_index != extracted_result.action_index:
            largest = max(range(len(factors)), key=lambda index: absolute_deltas[index])
            flip_factor_counts[factors[largest]] += 1
    denominator = len(examples)
    return {
        "model": model_name,
        "phase2_factor_accuracy": float(max(
            summary["factor_accuracy"]
            for model_name_value, model_value in phase2["models"].items()
            if model_name_value == model_name
            for summary in [model_value[domain]["10"]["summary"]]
        )),
        "examples": denominator,
        "valid_extractions": valid,
        "missing_extractions": missing_extractions,
        "decision_match": matches / denominator if denominator else 0.0,
        "top2_match": top2_matches / denominator if denominator else 0.0,
        "mean_absolute_factor_delta": float(np.mean(deltas)) if deltas else None,
        "worst_single_factor_delta": worst_delta,
        "flip_factor_counts": dict(sorted(flip_factor_counts.items(), key=lambda item: item[1], reverse=True)),
    }


def main() -> None:
    examples = load_examples()
    phase2 = load_phase2()
    results: dict[str, Any] = {
        "experiment": "EXP-EX-11",
        "seed": 42,
        "training_decisions": 200,
        "domains": {},
    }
    for domain in DOMAINS:
        domain_examples = [example for example in examples if example["domain"] == domain]
        results["domains"][domain] = compare_domain(domain, domain_examples, phase2)
        OUTPUT.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        print(domain, results["domains"][domain])
    total = sum(len([example for example in examples if example["domain"] == domain]) for domain in DOMAINS)
    overall_match = sum(
        results["domains"][domain]["decision_match"] * results["domains"][domain]["examples"]
        for domain in DOMAINS
    ) / total
    results["overall_decision_match"] = overall_match
    results["overall_top2_match"] = sum(
        results["domains"][domain]["top2_match"] * results["domains"][domain]["examples"]
        for domain in DOMAINS
    ) / total
    OUTPUT.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"overall_decision_match": overall_match, "overall_top2_match": results["overall_top2_match"]}, indent=2))


if __name__ == "__main__":
    main()
