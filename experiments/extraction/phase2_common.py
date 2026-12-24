"""Shared Phase 2 schemas, Anthropic helpers, and GAE scorer setup."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

import anthropic
import numpy as np
from gae.profile_scorer import ProfileScorer

ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / "artifacts" / "extraction"
HAIKU_MODEL = "claude-haiku-4-5-20251001"
SONNET_MODEL = "claude-sonnet-4-6"
DOMAINS: dict[str, dict[str, Any]] = {
    "insurance": {
        "factors": ["vitals", "history", "presentation", "acuity", "resources", "risk"],
        "categories": ["routine", "review", "escalate"],
        "actions": ["action_0", "action_1", "action_2", "action_3"],
    },
    "procurement": {
        "factors": ["urgency", "compliance_risk", "supplier_reliability", "cost_variance", "contract_alignment"],
        "categories": ["routine", "review", "escalate"],
        "actions": ["action_0", "action_1", "action_2", "action_3"],
    },
    "trading": {
        "factors": ["conviction", "risk_reward", "liquidity", "correlation", "thesis_alignment"],
        "categories": ["routine", "review", "escalate"],
        "actions": ["action_0", "action_1", "action_2", "action_3"],
    },
}


def client() -> anthropic.Anthropic:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is required")
    return anthropic.Anthropic(api_key=key)


def parse_json(text: str) -> Any:
    decoder = json.JSONDecoder()
    for marker in ("[", "{"):
        start = text.find(marker)
        while start >= 0:
            try:
                value, _ = decoder.raw_decode(text[start:])
                return value
            except json.JSONDecodeError:
                start = text.find(marker, start + 1)
    raise ValueError("response did not contain JSON")


def call_json(api: anthropic.Anthropic, model: str, system: str, user: str, max_tokens: int = 1200) -> Any:
    response = api.messages.create(
        model=model,
        max_tokens=max_tokens,
        extra_body={"temperature": 0},
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    text = "".join(getattr(block, "text", "") for block in response.content)
    return parse_json(text)


def scorer(domain: str, seed: int = 42) -> ProfileScorer:
    spec = DOMAINS[domain]
    rng = np.random.default_rng(seed)
    factors = len(spec["factors"])
    centroids = rng.uniform(0.15, 0.85, size=(3, 4, factors))
    return ProfileScorer(
        mu=np.asarray(centroids, dtype=np.float64),
        actions=list(spec["actions"]),
        categories=list(spec["categories"]),
        eta_override=0.02,
        auto_pause_on_amber=False,
    )


def train_scorer(domain: str, seed: int = 42, count: int = 200) -> ProfileScorer:
    model = scorer(domain, seed)
    rng = np.random.default_rng(seed + 1000)
    base = np.array(model.centroids, copy=True)
    for _ in range(count):
        category = int(rng.integers(0, 3))
        action = int(rng.integers(0, 4))
        factors = np.clip(base[category, action] + rng.normal(0.0, 0.035, base.shape[2]), 0.0, 1.0)
        result = model.score(factors, category)
        model.update(factors, category, result.action_index, result.action_index == action,
                     gt_action_index=action, confidence=result.confidence)
    return model


def clone_scorer(model: ProfileScorer) -> ProfileScorer:
    return copy.deepcopy(model)


def action_for(model: ProfileScorer, factors: list[float], category: str, domain: str) -> tuple[str, list[float]]:
    category_index = DOMAINS[domain]["categories"].index(category)
    result = model.score(np.asarray(factors, dtype=np.float64), category_index)
    return result.action_name, [float(value) for value in result.probabilities]


def example_prompt(example: dict[str, Any], factors: list[str]) -> str:
    values = ", ".join(f"{factor}: {example['factors'][factor]:.3f}" for factor in factors)
    return f"Text: {example['input']}\nCategory: {example['category']}\nFactors: {{{values}}}"
