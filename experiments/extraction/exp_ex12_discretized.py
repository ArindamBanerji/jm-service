"""EXP-EX-12: classify factors into four bins before scoring."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import numpy as np

from experiments.extraction.phase2_common import ARTIFACTS, DOMAINS, HAIKU_MODEL, SONNET_MODEL, call_json
from experiments.extraction.pivot_common import (
    FACTOR_DESCRIPTIONS,
    PHASE2_PATH,
    api_client,
    build_scorer,
    load_examples,
    load_few_shot,
    score_example,
)

OUTPUT = ARTIFACTS / "ex12_discretized_results.json"
BIN_CENTERS = {"low": 0.125, "medium": 0.375, "high": 0.625, "critical": 0.875}
SHARED_GUIDANCE = (
    "Use exactly one label per factor: low=[0.0,0.25), medium=[0.25,0.50), "
    "high=[0.50,0.75), critical=[0.75,1.0]. Return only a JSON object."
)


def bin_label(value: float) -> str:
    if value < 0.25:
        return "low"
    if value < 0.50:
        return "medium"
    if value < 0.75:
        return "high"
    return "critical"


def truth_bins(example: dict[str, Any], domain: str) -> dict[str, str]:
    return {factor: bin_label(float(example["factors"][factor])) for factor in DOMAINS[domain]["factors"]}


def prompt_for(domain: str, shots: list[dict[str, Any]], example: dict[str, Any]) -> tuple[str, str]:
    factors = DOMAINS[domain]["factors"]
    descriptions = "\n".join(f"- {factor}: {FACTOR_DESCRIPTIONS[domain][factor]}" for factor in factors)
    demonstrations = "\n\n".join(
        f"Text: {item['input']}\nCategory: {item['category']}\n"
        f"Bins: {json.dumps(truth_bins(item, domain), sort_keys=True)}" for item in shots
    )
    system = (
        "Extract factor states from the text. The caller supplies the category; do not infer or change it. "
        f"Factors for {domain}:\n{descriptions}\n{SHARED_GUIDANCE}"
    )
    user = (
        (demonstrations + "\n\n" if demonstrations else "")
        + f"Text: {example['input']}\nCategory: {example['category']}\n"
        + "Return the categorical factor object now."
    )
    return system, user


def parse_bins(value: Any, factors: list[str]) -> dict[str, str | None]:
    if not isinstance(value, dict):
        return {factor: None for factor in factors}
    parsed: dict[str, str | None] = {}
    for factor in factors:
        candidate = value.get(factor)
        parsed[factor] = candidate.strip().lower() if isinstance(candidate, str) and candidate.strip().lower() in BIN_CENTERS else None
    return parsed


def run_one(model: str, domain: str, shots: list[dict[str, Any]], example: dict[str, Any]) -> dict[str, Any]:
    try:
        system, user = prompt_for(domain, shots, example)
        response = call_json(api_client(), model, system, user, max_tokens=300)
        prediction = parse_bins(response, DOMAINS[domain]["factors"])
        return {"example_id": example["example_id"], "prediction": prediction, "error": None}
    except Exception as exc:
        return {
            "example_id": example["example_id"],
            "prediction": {factor: None for factor in DOMAINS[domain]["factors"]},
            "error": f"{type(exc).__name__}: {exc}",
        }


def phase2_rows_for_domain(domain: str) -> dict[str, dict[str, Any]]:
    phase2 = json.loads(PHASE2_PATH.read_text(encoding="utf-8"))
    candidates: list[tuple[float, list[dict[str, Any]]]] = []
    for model_results in phase2["models"].values():
        candidates.append((float(model_results[domain]["10"]["summary"]["factor_accuracy"]), model_results[domain]["10"]["examples"]))
    return {row["example_id"]: row for _, rows in [max(candidates, key=lambda item: item[0])] for row in rows}


def summarize(rows: list[dict[str, Any]], examples: list[dict[str, Any]], domain: str) -> dict[str, Any]:
    by_id = {row["example_id"]: row for row in rows}
    factors = DOMAINS[domain]["factors"]
    categorical_correct = 0
    categorical_total = len(examples) * len(factors)
    full_vectors = 0
    decision_matches = 0
    scorer = build_scorer(domain)
    continuous_rows = phase2_rows_for_domain(domain)
    rescued = 0
    rescued_per_factor = {factor: 0 for factor in factors}
    parse_failures = 0
    for example in examples:
        gold = truth_bins(example, domain)
        prediction = by_id[example["example_id"]]["prediction"]
        all_correct = True
        for factor in factors:
            is_correct = prediction[factor] == gold[factor]
            categorical_correct += int(is_correct)
            all_correct &= is_correct
            continuous_value = continuous_rows[example["example_id"]]["prediction"].get(factor)
            continuous_bin = None if continuous_value is None else bin_label(float(continuous_value))
            if not is_correct and prediction[factor] is None:
                parse_failures += 1
            if is_correct and continuous_bin != gold[factor]:
                rescued += 1
                rescued_per_factor[factor] += 1
        full_vectors += int(all_correct)
        if all(value is not None for value in prediction.values()):
            centers = [BIN_CENTERS[prediction[factor]] for factor in factors]
            truth = [float(example["factors"][factor]) for factor in factors]
            predicted_result = score_example(scorer, example, domain, centers)
            truth_result = score_example(scorer, example, domain, truth)
            decision_matches += int(predicted_result.action_index == truth_result.action_index)
    return {
        "examples": len(examples),
        "categorical_accuracy": categorical_correct / categorical_total if categorical_total else 0.0,
        "categorical_vector_accuracy": full_vectors / len(examples) if examples else 0.0,
        "decision_match": decision_matches / len(examples) if examples else 0.0,
        "parse_failures": parse_failures,
        "continuous_wrong_discrete_correct": rescued,
        "rescued_per_factor": rescued_per_factor,
    }


def run_model(model: str, examples: list[dict[str, Any]], output: dict[str, Any]) -> dict[str, Any]:
    model_result: dict[str, Any] = {}
    for domain in DOMAINS:
        domain_examples = [item for item in examples if item["domain"] == domain]
        shots = load_few_shot(domain)
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [pool.submit(run_one, model, domain, shots, example) for example in domain_examples]
            rows = [future.result() for future in as_completed(futures)]
        rows.sort(key=lambda row: row["example_id"])
        model_result[domain] = {"summary": summarize(rows, domain_examples, domain), "examples": rows}
        output["models"][model] = model_result
        OUTPUT.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
        print(model, domain, model_result[domain]["summary"])
    return model_result


def main() -> None:
    examples = load_examples()
    output: dict[str, Any] = {"experiment": "EXP-EX-12", "seed": 42, "bin_centers": BIN_CENTERS, "models": {}}
    haiku = run_model(HAIKU_MODEL, examples, output)
    haiku10 = {domain: haiku[domain]["summary"]["categorical_accuracy"] for domain in DOMAINS}
    sonnet: dict[str, Any] | None = None
    if any(value < 0.80 for value in haiku10.values()):
        sonnet = run_model(SONNET_MODEL, examples, output)
    output["haiku_10_shot"] = haiku10
    output["sonnet_10_shot"] = None if sonnet is None else {
        domain: sonnet[domain]["summary"]["categorical_accuracy"] for domain in DOMAINS
    }
    OUTPUT.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"haiku_10_shot": output["haiku_10_shot"], "sonnet_10_shot": output["sonnet_10_shot"]}, indent=2))


if __name__ == "__main__":
    main()
