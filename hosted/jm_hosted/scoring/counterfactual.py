"""Read-only replay of historical decisions under alternate policy parameters."""
from __future__ import annotations

import copy
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

import numpy as np

from jm_hosted.models import SpaceCreate
from jm_hosted.scoring.counterfactual_result import (
    CategoryComparison,
    ChangedDecision,
    CounterfactualResult,
)
from jm_hosted.scoring.gate import category_gate
from jm_hosted.scoring.oracle import Decision
from jm_hosted.scoring.scorer_wrapper import score_factors


DEFAULT_POLICY: dict[str, Any] = {
    "penalty_ratio": 3.0,
    "gate_threshold": 0.75,
    "gate_min_verified": 20,
    "action_weights": {},
    "freeze_categories": [],
}
_SAFE_ACTION_WORDS = (
    "escalate", "reject", "deny", "wait", "waitlist", "refer", "monitor",
    "hold", "cancel", "skip", "decline", "no",
)


def _finite(value: Any, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{name} must be a finite number") from None
    if not np.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


class CounterfactualEngine:
    """Replay decisions against an isolated scorer clone.

    The supplied scorer is treated as immutable.  Only the deep copy receives
    replay updates, and the stored historical recommendations remain the
    original-policy comparator.
    """

    def __init__(
        self,
        config: SpaceCreate,
        scorer: Any,
        decisions: Sequence[Decision],
        outcomes: Mapping[UUID, str | None],
        *, closed_categories: set[str] | None = None,
    ) -> None:
        self.config = config
        self.scorer = scorer
        self.decisions = tuple(sorted(decisions, key=lambda item: (item.scored_at, str(item.receipt_id))))
        self.outcomes = outcomes
        self.closed_categories = frozenset(closed_categories or ())

    @property
    def policy_original(self) -> dict[str, Any]:
        return copy.deepcopy(DEFAULT_POLICY)

    def _validate_policy(self, override: Mapping[str, Any]) -> dict[str, Any]:
        unknown = set(override) - set(DEFAULT_POLICY)
        if unknown:
            raise ValueError(f"Unsupported policy parameter(s): {', '.join(sorted(unknown))}")
        normalized: dict[str, Any] = {}
        if "penalty_ratio" in override:
            value = _finite(override["penalty_ratio"], "penalty_ratio")
            if value <= 0:
                raise ValueError("penalty_ratio must be greater than zero")
            normalized["penalty_ratio"] = value
        if "gate_threshold" in override:
            value = _finite(override["gate_threshold"], "gate_threshold")
            if not 0 <= value <= 1:
                raise ValueError("gate_threshold must be between 0 and 1")
            normalized["gate_threshold"] = value
        if "gate_min_verified" in override:
            value = override["gate_min_verified"]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError("gate_min_verified must be a nonnegative integer")
            normalized["gate_min_verified"] = value
        if "action_weights" in override:
            value = override["action_weights"]
            if not isinstance(value, Mapping):
                raise ValueError("action_weights must be an object")
            weights: dict[str, float] = {}
            for action, weight in value.items():
                if action not in self.config.actions:
                    raise ValueError(f"Unknown action weight: {action}")
                number = _finite(weight, f"action_weights.{action}")
                if number < 0:
                    raise ValueError("action weights must be nonnegative")
                weights[str(action)] = number
            normalized["action_weights"] = weights
        if "freeze_categories" in override:
            value = override["freeze_categories"]
            if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                raise ValueError("freeze_categories must be a list of category names")
            unknown_categories = set(value) - set(self.config.categories)
            if unknown_categories:
                raise ValueError(f"Unknown frozen category: {', '.join(sorted(unknown_categories))}")
            normalized["freeze_categories"] = list(dict.fromkeys(value))
        return normalized

    @staticmethod
    def _reset_counters(scorer: Any) -> None:
        scorer.decision_count = 0
        scorer._verified_count = {index: 0 for index in range(scorer.n_categories)}
        scorer._correct_count = {index: 0 for index in range(scorer.n_categories)}
        scorer._centroid_drift = {index: 0.0 for index in range(scorer.n_categories)}
        scorer._conservation_status = "GREEN"
        scorer._paused_by_conservation = False
        scorer._gated_count = 0
        scorer._applied_count = 0
        scorer.counts = np.zeros_like(scorer.counts)
        scorer._category_states = None
        scorer._decision_buffer = None
        scorer._backend = None
        scorer._backend_versions = {}

    @staticmethod
    def _risky_action(action: str, actions: Sequence[str]) -> bool:
        lowered = action.lower()
        if any(word in lowered for word in _SAFE_ACTION_WORDS):
            return False
        known_safe = any(any(word in candidate.lower() for word in _SAFE_ACTION_WORDS) for candidate in actions)
        return not known_safe or action == actions[0]

    def _choose_action(self, ranked: Sequence[Any], policy: Mapping[str, Any]) -> str:
        weights = policy.get("action_weights", {})
        penalty_ratio = float(policy.get("penalty_ratio", DEFAULT_POLICY["penalty_ratio"]))
        utilities: list[tuple[float, int, str]] = []
        for index, item in enumerate(ranked):
            weight = float(weights.get(item.action, 1.0))
            utility = float(item.probability) * weight
            if self._risky_action(item.action, self.config.actions):
                utility /= penalty_ratio
            utilities.append((utility, -index, item.action))
        return max(utilities, key=lambda item: (item[0], item[1]))[2]

    def replay(self, space_id: UUID | str, policy_override: Mapping[str, Any] | None = None,
               decision_window: int = 200) -> CounterfactualResult:
        if isinstance(decision_window, bool) or not isinstance(decision_window, int) or not 0 <= decision_window <= 1000:
            raise ValueError("decision_window must be an integer between 0 and 1000")
        override = self._validate_policy(policy_override or {})
        selected = self.decisions[-decision_window:] if decision_window else ()
        effective_policy = copy.deepcopy(DEFAULT_POLICY)
        effective_policy.update(override)
        if not override:
            actions = {item.receipt_id: item.recommended_action for item in selected}
        else:
            clone = copy.deepcopy(self.scorer)
            self._reset_counters(clone)
            actions = {}
        windows: defaultdict[str, deque[Decision]] = defaultdict(lambda: deque(maxlen=100))
        simulated_finals: dict[UUID, str] = {}
        original_correct: dict[str, list[bool]] = defaultdict(list)
        override_correct: dict[str, list[bool]] = defaultdict(list)
        changed: list[ChangedDecision] = []
        prevented = introduced = recommendations_changed = 0
        freeze = set(effective_policy.get("freeze_categories", []))

        for decision in selected:
            windows[decision.category].append(decision)
            original = decision.recommended_action
            if override:
                if decision.category in freeze:
                    action = original
                else:
                    if len(decision.factors) != len(self.config.factors):
                        raise ValueError("Policy replay requires retained decision factors")
                    category_index = self.config.categories.index(decision.category)
                    ranked = score_factors(clone, np.asarray(decision.factors, dtype=np.float64), category_index)
                    action = self._choose_action(ranked, effective_policy)
            else:
                action = actions[decision.receipt_id]
            outcome = self.outcomes.get(decision.receipt_id)
            original_is_correct = outcome == original if outcome is not None else None
            override_is_correct = outcome == action if outcome is not None else None
            if action != original:
                recommendations_changed += 1
                if len(changed) < 20:
                    changed.append(ChangedDecision(decision.receipt_id, decision.category, original, action,
                                                   outcome, original_is_correct, override_is_correct))
            if outcome is not None:
                simulated_finals[decision.receipt_id] = "CONFIRM" if override_is_correct else "OVERRIDE"
                original_correct[decision.category].append(original_is_correct is True)
                override_correct[decision.category].append(override_is_correct is True)
                old_costly = (not original_is_correct) and self._risky_action(original, self.config.actions)
                new_costly = (not override_is_correct) and self._risky_action(action, self.config.actions)
                prevented += int(old_costly and not new_costly)
                introduced += int(new_costly and not old_costly)
                if not override or decision.category in freeze or decision.category in self.closed_categories:
                    continue
                gate = category_gate(decision.category, windows[decision.category], simulated_finals)
                if (gate.status == "OPEN" and gate.verified >= effective_policy["gate_min_verified"]
                        and (gate.q or 0.0) >= effective_policy["gate_threshold"]):
                    clone.update(np.asarray(decision.factors, dtype=np.float64),
                                 category_index=self.config.categories.index(decision.category),
                                 action_index=self.config.actions.index(action),
                                 correct=override_is_correct is True,
                                 gt_action_index=self.config.actions.index(outcome) if outcome in self.config.actions else None,
                                 confidence=decision.confidence)

        outcomes_total = sum(len(values) for values in original_correct.values())
        original_total = sum(sum(values) for values in original_correct.values())
        override_total = sum(sum(values) for values in override_correct.values())
        accuracy_original = original_total / outcomes_total if outcomes_total else 0.0
        accuracy_override = override_total / outcomes_total if outcomes_total else 0.0
        comparisons = [
            CategoryComparison(
                category=category,
                original_accuracy=sum(original_correct[category]) / len(original_correct[category]),
                override_accuracy=sum(override_correct[category]) / len(override_correct[category]),
                delta=(sum(override_correct[category]) - sum(original_correct[category])) / len(original_correct[category]),
                decisions_with_outcomes=len(original_correct[category]),
            )
            for category in sorted(original_correct)
        ]
        return CounterfactualResult(
            policy_original=self.policy_original,
            policy_override=override,
            window_size=decision_window,
            decisions_replayed=len(selected),
            decisions_with_outcomes=outcomes_total,
            recommendations_changed=recommendations_changed,
            accuracy_original=round(accuracy_original, 6),
            accuracy_override=round(accuracy_override, 6),
            accuracy_delta_pp=round((accuracy_override - accuracy_original) * 100, 6),
            costly_misses_prevented=prevented,
            costly_misses_introduced=introduced,
            per_category_comparison=comparisons,
            changed_decisions=changed[:20],
        )


__all__ = ["CounterfactualEngine", "DEFAULT_POLICY"]
