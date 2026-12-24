"""Shared scorer, corpus, and Anthropic helpers for Phase 2b pivots."""
from __future__ import annotations

import json
from typing import Any

import anthropic
import numpy as np
from gae.profile_scorer import ProfileScorer

from experiments.extraction.phase2_common import ARTIFACTS, DOMAINS, HAIKU_MODEL, SONNET_MODEL

EXAMPLES_PATH = ARTIFACTS / "extraction_examples.json"
PHASE2_PATH = ARTIFACTS / "ex1_accuracy_results.json"

ACTION_LABELS: dict[str, list[str]] = {
    "insurance": ["escalate", "monitor", "discharge", "refer"],
    "procurement": ["approve", "reject", "escalate", "hold"],
    "trading": ["buy", "sell", "hold", "reduce"],
}

ACTION_DESCRIPTIONS: dict[str, list[str]] = {
    "insurance": [
        "escalate: send the case for urgent senior or emergency review",
        "monitor: continue observation with no immediate intervention",
        "discharge: close the case with routine follow-up",
        "refer: route the case to a specialist service",
    ],
    "procurement": [
        "approve: authorize the purchase under the current evidence",
        "reject: decline the purchase because it is not acceptable",
        "escalate: send the purchase for urgent senior review",
        "hold: pause the purchase while evidence or approvals are obtained",
    ],
    "trading": [
        "buy: increase the position",
        "sell: exit or reduce the position because the thesis is unfavorable",
        "hold: keep the position unchanged",
        "reduce: decrease exposure without fully exiting",
    ],
}

FACTOR_DESCRIPTIONS: dict[str, dict[str, str]] = {
    "insurance": {
        "vitals": "low=stable or normal, medium=mildly abnormal, high=significantly abnormal, critical=life-threatening",
        "history": "low=unremarkable history, medium=minor history, high=important history, critical=major prior event",
        "presentation": "low=minor presentation, medium=moderate symptoms, high=serious symptoms, critical=acute crisis",
        "acuity": "low=non-urgent, medium=soon review, high=urgent, critical=emergency",
        "resources": "low=resources readily available, medium=some constraint, high=limited support, critical=no viable support",
        "risk": "low=low risk, medium=moderate risk, high=high risk, critical=imminent risk",
    },
    "procurement": {
        "urgency": "low=no time pressure, medium=near-term need, high=urgent need, critical=production-stopping urgency",
        "compliance_risk": "low=fully compliant, medium=minor gap, high=material gap, critical=severe violation",
        "supplier_reliability": "low=unreliable supplier, medium=mixed history, high=reliable supplier, critical=exceptional reliability",
        "cost_variance": "low=on budget, medium=small variance, high=large variance, critical=extreme variance",
        "contract_alignment": "low=misaligned, medium=partial alignment, high=aligned, critical=exactly aligned",
    },
    "trading": {
        "conviction": "low=weak thesis, medium=tentative thesis, high=strong thesis, critical=exceptional conviction",
        "risk_reward": "low=poor payoff, medium=balanced payoff, high=attractive payoff, critical=exceptional payoff",
        "liquidity": "low=illiquid, medium=limited liquidity, high=liquid, critical=exceptionally liquid",
        "correlation": "low=independent, medium=some correlation, high=high correlation, critical=near duplicate exposure",
        "thesis_alignment": "low=contradicts thesis, medium=partially aligned, high=aligned, critical=strongly aligned",
    },
}


def load_examples() -> list[dict[str, Any]]:
    value = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))
    if not isinstance(value, list):
        raise ValueError("extraction_examples.json must contain an array")
    tests = [item for item in value if item.get("split") == "test"]
    if len(tests) != 150:
        raise ValueError(f"expected 150 test examples, found {len(tests)}")
    return tests


def load_few_shot(domain: str) -> list[dict[str, Any]]:
    all_examples = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))
    shots = [item for item in all_examples if item.get("domain") == domain and item.get("split") == "few_shot"]
    if len(shots) != 10:
        raise ValueError(f"expected 10 few-shot examples for {domain}, found {len(shots)}")
    return shots


def build_scorer(domain: str, seed: int = 42) -> ProfileScorer:
    spec = DOMAINS[domain]
    rng = np.random.default_rng(seed)
    centroids = rng.uniform(0.15, 0.85, size=(3, 4, len(spec["factors"])))
    scorer = ProfileScorer(
        mu=np.asarray(centroids, dtype=np.float64),
        actions=[f"action_{index}" for index in range(4)],
        categories=list(spec["categories"]),
        eta_override=0.02,
        auto_pause_on_amber=False,
    )
    training_rng = np.random.default_rng(seed + 1000)
    for _ in range(200):
        category_index = int(training_rng.integers(0, 3))
        factors = training_rng.uniform(0.0, 1.0, len(spec["factors"]))
        result = scorer.score(factors, category_index)
        correct = bool(training_rng.integers(0, 2))
        scorer.update(
            factors,
            category_index,
            result.action_index,
            correct,
            confidence=result.confidence,
        )
    return scorer


def category_index(domain: str, category: str) -> int:
    return DOMAINS[domain]["categories"].index(category)


def score_example(scorer: ProfileScorer, example: dict[str, Any], domain: str, factors: list[float]) -> Any:
    return scorer.score(np.asarray(factors, dtype=np.float64), category_index(domain, example["category"]))


def action_label(domain: str, action_index: int) -> str:
    return ACTION_LABELS[domain][action_index]


def action_index_from_label(domain: str, label: str) -> int | None:
    normalized = label.strip().lower().strip("`'\".,:;!?()[]{}")
    for index, candidate in enumerate(ACTION_LABELS[domain]):
        if normalized == candidate:
            return index
    return None


def api_client() -> anthropic.Anthropic:
    import os

    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is required")
    return anthropic.Anthropic(api_key=key)


def response_text(response: Any) -> str:
    return "".join(getattr(block, "text", "") for block in response.content)


def call_text(api: anthropic.Anthropic, model: str, system: str, user: str, max_tokens: int = 300) -> str:
    response = api.messages.create(
        model=model,
        max_tokens=max_tokens,
        extra_body={"temperature": 0},
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    return response_text(response)


