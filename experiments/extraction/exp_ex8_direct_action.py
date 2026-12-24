"""EXP-EX-8: classify the action directly from text without factor extraction."""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from experiments.extraction.phase2_common import ARTIFACTS, DOMAINS, HAIKU_MODEL, SONNET_MODEL
from experiments.extraction.pivot_common import (
    ACTION_DESCRIPTIONS,
    action_index_from_label,
    action_label,
    api_client,
    build_scorer,
    load_examples,
    load_few_shot,
    call_text,
)

OUTPUT = ARTIFACTS / "ex8_direct_action_results.json"
SHOTS = (0, 3, 5, 10)


def expected_actions(domain: str, examples: list[dict[str, Any]]) -> dict[str, int]:
    scorer = build_scorer(domain)
    expected: dict[str, int] = {}
    for example in examples:
        if example["domain"] != domain:
            continue
        factors = [float(example["factors"][factor]) for factor in DOMAINS[domain]["factors"]]
        result = scorer.score(factors, DOMAINS[domain]["categories"].index(example["category"]))
        expected[example["example_id"]] = result.action_index
    return expected


def prompt_for(domain: str, shots: list[dict[str, Any]], example: dict[str, Any], expected: dict[str, int]) -> tuple[str, str]:
    labels = "\n".join(f"- {description}" for description in ACTION_DESCRIPTIONS[domain])
    demonstrations = "\n\n".join(
        f"Text: {item['input']}\nCategory: {item['category']}\n"
        f"Action: {action_label(domain, expected[item['example_id']])}" for item in shots
    )
    system = (
        "You are a decision assistant. Given a category and context text, select the best action. "
        "Return ONLY one action label, nothing else. Do not extract or report factors."
    )
    user = (
        f"Available actions for {domain}:\n{labels}\n\n"
        + (demonstrations + "\n\n" if demonstrations else "")
        + f"Text: {example['input']}\nCategory: {example['category']}\nAction:"
    )
    return system, user


def parse_action(text: str, domain: str) -> int | None:
    normalized = text.strip().lower().strip("`'\".,:;!?()[]{}")
    exact = action_index_from_label(domain, normalized)
    if exact is not None:
        return exact
    for index, label in enumerate(ACTION_DESCRIPTIONS[domain]):
        bare = label.split(":", 1)[0]
        if re.search(rf"\b{re.escape(bare)}\b", text.lower()):
            return index
    return None


def run_one(model: str, domain: str, shots: list[dict[str, Any]], example: dict[str, Any], expected: dict[str, int]) -> dict[str, Any]:
    try:
        system, user = prompt_for(domain, shots, example, expected)
        text = call_text(api_client(), model, system, user, max_tokens=80)
        predicted = parse_action(text, domain)
        return {
            "example_id": example["example_id"],
            "expected_action_index": expected[example["example_id"]],
            "response": text,
            "predicted_action_index": predicted,
            "parse_success": predicted is not None,
            "error": None,
        }
    except Exception as exc:
        return {
            "example_id": example["example_id"],
            "expected_action_index": expected[example["example_id"]],
            "response": "",
            "predicted_action_index": None,
            "parse_success": False,
            "error": f"{type(exc).__name__}: {exc}",
        }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    matches = sum(row["predicted_action_index"] == row["expected_action_index"] for row in rows)
    parsed = sum(row["parse_success"] for row in rows)
    return {
        "examples": total,
        "action_match": matches / total if total else 0.0,
        "parse_success_rate": parsed / total if total else 0.0,
        "errors": sum(row["error"] is not None for row in rows),
    }


def run_model(model: str, examples: list[dict[str, Any]], output: dict[str, Any]) -> dict[str, Any]:
    model_result: dict[str, Any] = {}
    for domain in DOMAINS:
        domain_examples = [item for item in examples if item["domain"] == domain and item["split"] == "test"]
        few_shot = load_few_shot(domain)
        expected = expected_actions(domain, domain_examples + few_shot)
        model_result[domain] = {}
        for shot_count in SHOTS:
            shots = few_shot[:shot_count]
            with ThreadPoolExecutor(max_workers=6) as pool:
                futures = [pool.submit(run_one, model, domain, shots, example, expected) for example in domain_examples]
                rows = [future.result() for future in as_completed(futures)]
            rows.sort(key=lambda row: row["example_id"])
            model_result[domain][str(shot_count)] = {"summary": summarize(rows), "examples": rows}
            output["models"][model] = model_result
            OUTPUT.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
            print(model, domain, shot_count, model_result[domain][str(shot_count)]["summary"])
    return model_result


def main() -> None:
    examples = load_examples()
    output: dict[str, Any] = {"experiment": "EXP-EX-8", "seed": 42, "models": {}}
    haiku = run_model(HAIKU_MODEL, examples, output)
    haiku10 = {domain: haiku[domain]["10"]["summary"]["action_match"] for domain in DOMAINS}
    sonnet: dict[str, Any] | None = None
    if any(value < 0.85 for value in haiku10.values()):
        sonnet = run_model(SONNET_MODEL, examples, output)
    output["haiku_10_shot"] = haiku10
    output["sonnet_10_shot"] = (
        None if sonnet is None else {domain: sonnet[domain]["10"]["summary"]["action_match"] for domain in DOMAINS}
    )
    OUTPUT.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"haiku_10_shot": output["haiku_10_shot"], "sonnet_10_shot": output["sonnet_10_shot"]}, indent=2))


if __name__ == "__main__":
    main()
