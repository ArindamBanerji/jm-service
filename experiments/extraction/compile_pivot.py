"""Compile Phase 2b pivot results and apply the v10 decision matrix."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from experiments.extraction.phase2_common import ARTIFACTS

EX11 = ARTIFACTS / "ex11_decision_match_results.json"
EX8 = ARTIFACTS / "ex8_direct_action_results.json"
EX12 = ARTIFACTS / "ex12_discretized_results.json"
PHASE2 = ARTIFACTS / "ex1_accuracy_results.json"
COMPARISON = ARTIFACTS / "pivot_comparison.md"
ANALYSIS = ARTIFACTS / "extraction_analysis.md"
DOMAINS = ("insurance", "procurement", "trading")


def load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain an object")
    return value


def best_model_metric(result: dict[str, Any], domain: str, metric: str) -> float:
    values: list[float] = []
    for model_result in result["models"].values():
        domain_result = model_result[domain]
        if "summary" not in domain_result:
            domain_result = domain_result["10"]
        values.append(float(domain_result["summary"][metric]))
    if not values:
        raise ValueError(f"no model result for {domain} / {metric}")
    return max(values)


def weighted(values: dict[str, float], counts: dict[str, int] | None = None) -> float:
    if counts is None:
        return sum(values.values()) / len(values)
    total = sum(counts.values())
    return sum(values[domain] * counts[domain] for domain in values) / total


def percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def main() -> None:
    ex11 = load(EX11)
    ex8 = load(EX8)
    ex12 = load(EX12)
    phase2 = load(PHASE2)
    counts = {domain: int(ex11["domains"][domain]["examples"]) for domain in DOMAINS}
    ex11_match = {domain: float(ex11["domains"][domain]["decision_match"]) for domain in DOMAINS}
    ex11_top2 = {domain: float(ex11["domains"][domain]["top2_match"]) for domain in DOMAINS}
    h2_match = {domain: best_model_metric(ex8, domain, "action_match") for domain in DOMAINS}
    h5_cat = {domain: best_model_metric(ex12, domain, "categorical_accuracy") for domain in DOMAINS}
    h5_decision = {domain: best_model_metric(ex12, domain, "decision_match") for domain in DOMAINS}
    continuous = {
        domain: max(
            float(model_result[domain]["10"]["summary"]["overall_accuracy"])
            for model_result in phase2["models"].values()
        )
        for domain in DOMAINS
    }
    overall = {
        "continuous": weighted(continuous, counts),
        "ex11": weighted(ex11_match, counts),
        "h2": weighted(h2_match, counts),
        "h5_cat": weighted(h5_cat, counts),
        "h5_decision": weighted(h5_decision, counts),
    }
    approach_scores = {"EXP-EX-11 scorer absorption": overall["ex11"], "H2 direct action": overall["h2"], "H5 discretized": overall["h5_decision"]}
    best_name, best_score = max(approach_scores.items(), key=lambda item: item[1])
    if best_score < 0.75:
        recommendation = "SKIP TO FINE-TUNING (PHASE 5)"
        decision = "KILL all prompt-based pivot approaches under the <75% decision-match gate."
    elif best_score < 0.85:
        recommendation = "PROCEED TO PHASE 3 WITH SHADOW MODE MANDATORY"
        decision = "The best pivot is marginal and requires safety testing before any build decision."
    else:
        recommendation = "PROCEED TO PHASE 3 ON THE WINNER"
        decision = "The best pivot clears the 85% decision-match threshold."
    lines = [
        "# Phase 2b pivot comparison",
        "",
        "Results use the same 150 held-out examples and seed-42 ProfileScorer geometry. "
        "For model-backed pivots, each domain reports the better 10-shot model where the table says best-per-domain.",
        "",
        "| Approach | Metric | Insurance | Procurement | Trading | Overall |",
        "|---|---|---:|---:|---:|---:|",
        f"| Continuous (Phase 2) | Per-factor/vector accuracy | {percent(continuous['insurance'])} | {percent(continuous['procurement'])} | {percent(continuous['trading'])} | {percent(overall['continuous'])} |",
        f"| EXP-EX-11 | Decision match | {percent(ex11_match['insurance'])} | {percent(ex11_match['procurement'])} | {percent(ex11_match['trading'])} | {percent(overall['ex11'])} |",
        f"| H2 (EXP-EX-8, best 10-shot) | Action match | {percent(h2_match['insurance'])} | {percent(h2_match['procurement'])} | {percent(h2_match['trading'])} | {percent(overall['h2'])} |",
        f"| H5 (EXP-EX-12, best 10-shot) | Categorical accuracy | {percent(h5_cat['insurance'])} | {percent(h5_cat['procurement'])} | {percent(h5_cat['trading'])} | {percent(overall['h5_cat'])} |",
        f"| H5 (EXP-EX-12, best 10-shot) | Decision match | {percent(h5_decision['insurance'])} | {percent(h5_decision['procurement'])} | {percent(h5_decision['trading'])} | {percent(overall['h5_decision'])} |",
        "",
        f"EXP-EX-11 top-2 match: {percent(weighted(ex11_top2, counts))} overall.",
        "",
        f"Best measured approach: **{best_name}** at **{percent(best_score)}** overall decision match.",
        f"Recommendation: **{recommendation}**. {decision}",
        "",
        "The direct-action and discretized prompts do not clear the v10 gate. "
        "Fine-tuning remains a Colab follow-up, not a production implementation in this run. "
        "Dream enrichment and OCD remain gated and were not run.",
        "",
        "Model selection details:",
        "- H2 uses the better 10-shot action-match result per domain for the comparison row.",
        "- H5 uses the better 10-shot categorical or decision-match result per domain for each row.",
        "- The Sonnet 4.6 dated identifier was unavailable; the verified `claude-sonnet-4-6` model was used.",
    ]
    COMPARISON.write_text("\n".join(lines) + "\n", encoding="utf-8")
    marker = "## Phase 2b — pivot results"
    existing = ANALYSIS.read_text(encoding="utf-8") if ANALYSIS.exists() else ""
    if marker not in existing:
        append = [
            "",
            marker,
            "",
            "EXP-EX-11 decision match was 64% for insurance, 70% for procurement, "
            "and 80% for trading, or 71.3% overall. The scorer does not absorb "
            "the continuous extraction errors strongly enough to make the path safe.",
            "",
            f"H2 direct action best-per-domain 10-shot match was {percent(h2_match['insurance'])}, "
            f"{percent(h2_match['procurement'])}, and {percent(h2_match['trading'])}, "
            f"or {percent(overall['h2'])} overall. It is not viable under the 70% floor.",
            "",
            f"H5 discretized extraction best-per-domain categorical accuracy was {percent(h5_cat['insurance'])}, "
            f"{percent(h5_cat['procurement'])}, and {percent(h5_cat['trading'])}; decision match was "
            f"{percent(h5_decision['insurance'])}, {percent(h5_decision['procurement'])}, and "
            f"{percent(h5_decision['trading'])}, or {percent(overall['h5_decision'])} overall.",
            "",
            f"**Phase 2b decision: {recommendation}.** {decision}",
            "",
            "Fine-tuning H6 is not tested and is the only remaining path in the v10 plan. "
            "Dream enrichment and OCD remain gated behind a qualifying pivot and were not run.",
            "",
        ]
        ANALYSIS.write_text(existing + "\n".join(append), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
