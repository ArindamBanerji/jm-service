"""Synchronous client for the seven core jm-service operations."""
from __future__ import annotations

from datetime import datetime
from math import isfinite
from typing import Any, Literal, Mapping, cast
from uuid import UUID, uuid4

from pydantic import ValidationError

from ._http import _HTTP
from .errors import JMForbiddenError, JMValidationError
from .models import (
    Entity, EntityBatchResult, EntityConfig, EntityLink, EntityMap, EntityPage,
    EntityPatch, EntityType, DreamRule, DreamRun, DreamSchedule, GateView, Jev, Page,
    Reference, Score, Space, SpaceConfig, TimelinePage, Usage, Verification,
)


def _invalid(message: str) -> JMValidationError:
    return JMValidationError(422, {"detail": message})


def _uuid(value: UUID | str, field: str) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, AttributeError, TypeError) as exc:
        raise _invalid(f"{field} must be a UUID") from exc


def _limit(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 100:
        raise _invalid("limit must be an integer from 1 to 100")
    return value


def _factors(value: Mapping[str, float]) -> dict[str, float]:
    if not isinstance(value, Mapping) or not value:
        raise _invalid("factors must be a nonempty mapping")
    result: dict[str, float] = {}
    for name, number in value.items():
        if not isinstance(name, str) or not 1 <= len(name) <= 128 or not name.strip():
            raise _invalid("factor names must be nonblank strings of at most 128 characters")
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not isfinite(number) or not 0 <= number <= 1:
            raise _invalid("factor values must be finite numbers from 0 to 1")
        result[name] = float(number)
    return result


def _name(value: str, field: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 128 or not value.strip():
        raise _invalid(f"{field} must be a nonblank string of at most 128 characters")
    return value


def _object(value: Any) -> dict[str, Any]:
    return cast(dict[str, Any], value)


def _objects(value: Any) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], value)


class JMClient:
    """Typed, synchronous access to the hosted scoring API.

    Keep the same idempotency key when retrying a score after an uncertain result.
    """

    def __init__(self, api_key: str | None = None, base_url: str | None = None,
                 timeout: float = 10.0, max_retries: int = 2) -> None:
        self._http = _HTTP(api_key, base_url, timeout, max_retries)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> JMClient:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def create_space(self, name: str, categories: list[str], actions: list[str],
                     factors: list[str], oracle_policy: str = "default",
                     prior: list[float] | None = None) -> Space:
        try:
            config = SpaceConfig(name=name, categories=categories, actions=actions,
                                 factors=factors, prior=prior, oracle_policy=oracle_policy)
        except ValidationError as exc:
            raise _invalid("invalid space configuration") from exc
        for axis in (config.categories, config.actions, config.factors):
            if any(not item.strip() for item in axis) or len(set(axis)) != len(axis):
                raise _invalid("space axes must have distinct, nonblank names")
        if not config.name.strip() or not config.oracle_policy.strip():
            raise _invalid("space name and oracle_policy must be nonblank")
        if config.prior is not None and len(config.prior) != (
            len(config.categories) * len(config.actions) * len(config.factors)
        ):
            raise _invalid("prior length must match the space axes")
        return Space.model_validate(self._http.request("POST", "/v1/spaces",
                                                      json=config.model_dump(mode="json")))

    def list_spaces(self, limit: int = 50, cursor: str | None = None) -> Page[Space]:
        params: dict[str, str | int] = {"limit": _limit(limit)}
        if cursor is not None:
            if not isinstance(cursor, str) or not cursor:
                raise _invalid("cursor must be a nonempty string")
            params["cursor"] = cursor
        return Page[Space].model_validate(self._http.request("GET", "/v1/spaces", params=params))

    def score(self, space_id: UUID | str, category: str, factors: Mapping[str, float] | None,
              reference: Reference | Mapping[str, Any], *,
              idempotency_key: UUID | str | None = None,
              entity_id: UUID | str | None = None,
              agent_id: UUID | str | None = None, task_id: UUID | str | None = None) -> Score:
        space = _uuid(space_id, "space_id")
        try:
            ref = Reference.model_validate(reference)
        except ValidationError as exc:
            raise _invalid("invalid reference") from exc
        key = str(uuid4()) if idempotency_key is None else _uuid(idempotency_key, "idempotency_key")
        body: dict[str, Any] = {"reference": ref.model_dump(mode="json"),
                                "category": _name(category, "category")}
        if factors is not None:
            body["factors"] = _factors(factors)
        if entity_id is not None:
            body["entity_id"] = _uuid(entity_id, "entity_id")
        if agent_id is not None:
            body["agent_id"] = _uuid(agent_id, "agent_id")
        if task_id is not None:
            body["task_id"] = _uuid(task_id, "task_id")
        return Score.model_validate(self._http.request("POST", f"/v1/spaces/{space}/score",
                                                     json=body, idempotency_key=key))

    def score_entity(self, space_id: UUID | str, category: str, entity_id: UUID | str,
                     reference: Reference | Mapping[str, Any], *,
                     factors: Mapping[str, float] | None = None,
                     idempotency_key: UUID | str | None = None,
                     agent_id: UUID | str | None = None, task_id: UUID | str | None = None) -> Score:
        """Score a subject using its server-side, revisioned factor map."""
        return self.score(space_id, category, factors, reference,
                          idempotency_key=idempotency_key, entity_id=entity_id,
                          agent_id=agent_id, task_id=task_id)

    def send_event(self, payload: Mapping[str, Any], idempotency_key: str | None = None) -> dict[str, Any]:
        """Send one arbitrary JSON object to the generic webhook endpoint.

        The server applies the tenant's JSONPath mapping and queues the
        normalized event for Dream enrichment.  Reuse ``idempotency_key`` when
        retrying after an uncertain response.
        """
        if not isinstance(payload, Mapping):
            raise _invalid("payload must be a mapping")
        if idempotency_key is not None and (
            not isinstance(idempotency_key, str) or not 1 <= len(idempotency_key) <= 128
        ):
            raise _invalid("idempotency_key must contain 1 to 128 characters")
        return _object(self._http.request(
            "POST", "/v1/events", json=dict(payload), idempotency_key=idempotency_key or str(uuid4()),
        ))

    def judgment_capital(self, space_id: UUID | str) -> dict[str, Any]:
        """Return estimate-labelled institutional knowledge value for a space."""
        space = _uuid(space_id, "space_id")
        return _object(self._http.request("GET", f"/v1/spaces/{space}/judgment-capital"))

    def graduation(self, space_id: UUID | str, *, category: str | None = None,
                   limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        """Return the append-only autonomy transition history for a space."""
        space = _uuid(space_id, "space_id")
        params: dict[str, Any] = {"limit": _limit(limit)}
        if category is not None:
            params["category"] = _name(category, "category")
        if cursor is not None:
            if not isinstance(cursor, str) or not cursor:
                raise _invalid("cursor must be a nonempty string")
            params["cursor"] = cursor
        return _object(self._http.request("GET", f"/v1/spaces/{space}/graduation", params=params))

    def graduation_export(self, space_id: UUID | str, format: Literal["json", "csv"] = "json") -> Any:
        """Export the graduation ledger as JSON or CSV."""
        space = _uuid(space_id, "space_id")
        if format not in {"json", "csv"}:
            raise _invalid("format must be json or csv")
        if format == "json":
            return self._http.request("GET", f"/v1/spaces/{space}/graduation/export",
                                      params={"format": format})
        return self._http.request("GET", f"/v1/spaces/{space}/graduation/export",
                                  params={"format": format}, allow_text=True)

    def counterfactual(self, space_id: UUID | str, policy_override: Mapping[str, Any] | None = None,
                       window: int = 200) -> dict[str, Any]:
        """Replay a bounded decision window under an alternate policy."""
        space = _uuid(space_id, "space_id")
        if isinstance(window, bool) or not isinstance(window, int) or not 0 <= window <= 1000:
            raise _invalid("window must be an integer from 0 to 1000")
        if policy_override is not None and not isinstance(policy_override, Mapping):
            raise _invalid("policy_override must be a mapping")
        return _object(self._http.request("POST", f"/v1/spaces/{space}/counterfactual", json={
            "policy_override": dict(policy_override or {}), "decision_window": window,
        }))

    def counterfactual_compare(self, space_id: UUID | str,
                               policies: list[Mapping[str, Any]], window: int = 200) -> list[dict[str, Any]]:
        """Compare up to three alternate policies against one shared window."""
        space = _uuid(space_id, "space_id")
        if isinstance(window, bool) or not isinstance(window, int) or not 0 <= window <= 1000:
            raise _invalid("window must be an integer from 0 to 1000")
        if not isinstance(policies, list) or not 1 <= len(policies) <= 3:
            raise _invalid("policies must contain between 1 and 3 entries")
        body_policies: list[dict[str, Any]] = []
        for policy in policies:
            if not isinstance(policy, Mapping) or not isinstance(policy.get("name"), str) or not policy["name"].strip():
                raise _invalid("each policy requires a nonblank name")
            overrides = policy.get("overrides", {})
            if not isinstance(overrides, Mapping):
                raise _invalid("policy overrides must be mappings")
            body_policies.append({"name": policy["name"], "overrides": dict(overrides)})
        return _objects(self._http.request("POST", f"/v1/spaces/{space}/counterfactual/compare", json={
            "policies": body_policies, "decision_window": window,
        }, allow_list=True))

    def create_entity(self, entity_type: EntityType, state: Mapping[str, Any], *,
                      space_id: UUID | str | None = None, external_id: UUID | str | None = None,
                      display_name: str | None = None, external_key: str | None = None,
                      metadata: Mapping[str, Any] | None = None) -> Entity:
        body: dict[str, Any] = {"entity_type": entity_type, "state": dict(state)}
        if space_id is not None:
            body["space_id"] = _uuid(space_id, "space_id")
        if external_id is not None:
            body["external_id"] = _uuid(external_id, "external_id")
        if display_name is not None:
            body["display_name"] = _name(display_name, "display_name")
        if external_key is not None:
            body["external_key"] = _name(external_key, "external_key")
        if metadata is not None:
            if not isinstance(metadata, Mapping):
                raise _invalid("metadata must be a mapping")
            body["metadata"] = dict(metadata)
        return Entity.model_validate(self._http.request("POST", "/v1/entities", json=body))

    def list_entities(self, limit: int = 50, cursor: str | None = None,
                      entity_type: EntityType | None = None) -> EntityPage:
        params: dict[str, Any] = {"limit": _limit(limit)}
        if cursor is not None:
            if not isinstance(cursor, str) or not cursor:
                raise _invalid("cursor must be a nonempty string")
            params["cursor"] = cursor
        if entity_type is not None:
            params["entity_type"] = entity_type
        return EntityPage.model_validate(self._http.request("GET", "/v1/entities", params=params))

    def get_entity(self, entity_id: UUID | str) -> Entity:
        entity = _uuid(entity_id, "entity_id")
        return Entity.model_validate(self._http.request("GET", f"/v1/entities/{entity}"))

    def update_entity(self, entity_id: UUID | str, *, state: Mapping[str, Any] | None = None,
                      metadata: Mapping[str, Any] | None = None, display_name: str | None = None,
                      if_revision: int | None = None) -> Entity:
        if state is None and metadata is None and display_name is None:
            raise _invalid("at least one entity field is required")
        if if_revision is not None and (isinstance(if_revision, bool) or if_revision < 1):
            raise _invalid("if_revision must be a positive integer")
        body: dict[str, Any] = {}
        if state is not None:
            body["state"] = dict(state)
        if metadata is not None:
            body["metadata"] = dict(metadata)
        if display_name is not None:
            body["display_name"] = _name(display_name, "display_name")
        params = {"if_revision": if_revision} if if_revision is not None else None
        entity = _uuid(entity_id, "entity_id")
        return Entity.model_validate(self._http.request("PATCH", f"/v1/entities/{entity}",
                                                        json=body, params=params))

    def delete_entity(self, entity_id: UUID | str) -> None:
        entity = _uuid(entity_id, "entity_id")
        self._http.request("DELETE", f"/v1/entities/{entity}", allow_empty=True)

    def entity_timeline(self, entity_id: UUID | str, limit: int = 50,
                        cursor: str | None = None) -> TimelinePage:
        entity = _uuid(entity_id, "entity_id")
        params: dict[str, Any] = {"limit": _limit(limit)}
        if cursor is not None:
            if not isinstance(cursor, str) or not cursor:
                raise _invalid("cursor must be a nonempty string")
            params["cursor"] = cursor
        return TimelinePage.model_validate(self._http.request(
            "GET", f"/v1/entities/{entity}/timeline", params=params))

    def batch_entities(self, items: list[Mapping[str, Any]]) -> EntityBatchResult:
        if not isinstance(items, list) or not 1 <= len(items) <= 500:
            raise _invalid("items must contain between 1 and 500 entities")
        return EntityBatchResult.model_validate(self._http.request(
            "POST", "/v1/entities/batch", json={"items": [dict(item) for item in items]}))

    def put_entity_map(self, space_id: UUID | str, fields: Mapping[str, Any],
                       mappings: list[Mapping[str, Any]]) -> EntityMap:
        space = _uuid(space_id, "space_id")
        body = {"fields": dict(fields), "mappings": [dict(item) for item in mappings]}
        return EntityMap.model_validate(self._http.request(
            "PUT", f"/v1/spaces/{space}/entity-config", json=body))

    def get_entity_map(self, space_id: UUID | str) -> EntityMap:
        space = _uuid(space_id, "space_id")
        return EntityMap.model_validate(self._http.request(
            "GET", f"/v1/spaces/{space}/entity-config"))

    def create_dream_rule(self, space_id: UUID | str, name: str, rule_type: str,
                          definition: Mapping[str, Any]) -> DreamRule:
        space = _uuid(space_id, "space_id")
        if rule_type not in {"stale_field_decay", "recompute"}:
            raise _invalid("rule_type must be stale_field_decay or recompute")
        body = {"name": _name(name, "name"), "rule_type": rule_type, "definition": dict(definition)}
        return DreamRule.model_validate(self._http.request(
            "POST", f"/v1/spaces/{space}/dream/rules", json=body))

    def list_dream_rules(self, space_id: UUID | str) -> Page[DreamRule]:
        space = _uuid(space_id, "space_id")
        return Page[DreamRule].model_validate(self._http.request(
            "GET", f"/v1/spaces/{space}/dream/rules"))

    def run_dream(self, space_id: UUID | str, rule_id: UUID | str) -> DreamRun:
        space, rule = _uuid(space_id, "space_id"), _uuid(rule_id, "rule_id")
        return DreamRun.model_validate(self._http.request(
            "POST", f"/v1/spaces/{space}/dream/runs", json={"rule_id": rule}))

    def list_dream_runs(self, space_id: UUID | str, limit: int = 50) -> Page[DreamRun]:
        space = _uuid(space_id, "space_id")
        params = {"limit": _limit(limit)}
        return Page[DreamRun].model_validate(self._http.request(
            "GET", f"/v1/spaces/{space}/dream/runs", params=params))

    def set_dream_schedule(self, space_id: UUID | str, rule_id: UUID | str,
                           interval_seconds: int, *, enabled: bool = False) -> DreamSchedule:
        space, rule = _uuid(space_id, "space_id"), _uuid(rule_id, "rule_id")
        if isinstance(interval_seconds, bool) or not 60 <= interval_seconds <= 604800:
            raise _invalid("interval_seconds must be between 60 and 604800")
        return DreamSchedule.model_validate(self._http.request(
            "POST", f"/v1/spaces/{space}/dream/schedules",
            json={"rule_id": rule, "interval_seconds": interval_seconds, "enabled": enabled}))

    def toggle_dream_schedule(self, space_id: UUID | str, schedule_id: UUID | str,
                              *, enabled: bool) -> DreamSchedule:
        space, schedule = _uuid(space_id, "space_id"), _uuid(schedule_id, "schedule_id")
        return DreamSchedule.model_validate(self._http.request(
            "PATCH", f"/v1/spaces/{space}/dream/schedules/{schedule}", params={"enabled": enabled}))

    def create_entity_config(self, entity_id: UUID | str, space_id: UUID | str,
                             factor_map: Mapping[str, str], extractor_version: int = 1) -> EntityConfig:
        entity = _uuid(entity_id, "entity_id")
        body = {"space_id": _uuid(space_id, "space_id"), "factor_map": dict(factor_map),
                "extractor_version": extractor_version}
        return EntityConfig.model_validate(self._http.request(
            "POST", f"/v1/entities/{entity}/config", json=body))

    def get_entity_config(self, entity_id: UUID | str,
                          space_id: UUID | str | None = None) -> EntityConfig:
        entity = _uuid(entity_id, "entity_id")
        params = {"space_id": _uuid(space_id, "space_id")} if space_id is not None else None
        return EntityConfig.model_validate(self._http.request(
            "GET", f"/v1/entities/{entity}/config", params=params))

    def create_entity_link(self, entity_id: UUID | str, target_entity_id: UUID | str,
                           link_type: str, *, confidence: float | None = None,
                           metadata: Mapping[str, Any] | None = None) -> EntityLink:
        entity = _uuid(entity_id, "entity_id")
        body: dict[str, Any] = {"target_entity_id": _uuid(target_entity_id, "target_entity_id"),
                                "link_type": _name(link_type, "link_type")}
        if confidence is not None:
            if not isinstance(confidence, (int, float)) or not isfinite(confidence) or not 0 <= confidence <= 1:
                raise _invalid("confidence must be a finite number from 0 to 1")
            body["confidence"] = float(confidence)
        if metadata is not None:
            body["metadata"] = dict(metadata)
        return EntityLink.model_validate(self._http.request(
            "POST", f"/v1/entities/{entity}/links", json=body))

    def list_entity_links(self, entity_id: UUID | str) -> list[EntityLink]:
        entity = _uuid(entity_id, "entity_id")
        body = self._http.request("GET", f"/v1/entities/{entity}/links", allow_list=True)
        items = body.get("items", []) if isinstance(body, dict) else body
        return [EntityLink.model_validate(item) for item in items]

    def delete_entity_link(self, entity_id: UUID | str, link_id: UUID | str) -> None:
        entity, link = _uuid(entity_id, "entity_id"), _uuid(link_id, "link_id")
        self._http.request("DELETE", f"/v1/entities/{entity}/links/{link}", allow_empty=True)

    def page_entity_links(self, entity_id: UUID | str, relationship: str, direction: str, *,
                          limit: int = 50, cursor: str | None = None) -> Page[EntityLink]:
        entity = _uuid(entity_id, "entity_id")
        params: dict[str, Any] = {"direction": direction, "relationship": relationship, "limit": _limit(limit)}
        if cursor:
            params["cursor"] = cursor
        return Page[EntityLink].model_validate(self._http.request("GET", f"/v1/entities/{entity}/links/page", params=params))

    def verify(self, space_id: UUID | str, receipt_id: UUID | str, evidence_id: str,
               observed_at: datetime, executed_action: str, *,
               signed_evidence: Mapping[str, Any] | None = None,
               factors: Mapping[str, float] | None = None, task_id: UUID | str | None = None) -> Verification:
        space = _uuid(space_id, "space_id")
        receipt = _uuid(receipt_id, "receipt_id")
        if not isinstance(observed_at, datetime) or observed_at.tzinfo is None or observed_at.utcoffset() is None:
            raise _invalid("observed_at must be a timezone-aware datetime")
        body: dict[str, Any] = {"receipt_id": receipt, "evidence_id": _name(evidence_id, "evidence_id"),
                                "observed_at": observed_at.isoformat(),
                                "executed_action": _name(executed_action, "executed_action")}
        if task_id is not None:
            body["task_id"] = _uuid(task_id, "task_id")
        if signed_evidence is not None:
            if not isinstance(signed_evidence, Mapping):
                raise _invalid("signed_evidence must be a mapping")
            if set(signed_evidence) != {"key_id", "state", "successful_action", "signature"}:
                raise _invalid("signed_evidence has missing or unknown fields")
            key_id = signed_evidence["key_id"]
            state = signed_evidence["state"]
            successful_action = signed_evidence["successful_action"]
            signature = signed_evidence["signature"]
            if (not isinstance(key_id, str) or not 1 <= len(key_id) <= 64
                    or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-" for c in key_id)):
                raise _invalid("signed_evidence key_id is invalid")
            if not isinstance(state, str) or state not in {"pending", "review", "immature", "ambiguous", "success"}:
                raise _invalid("signed_evidence state is invalid")
            if state == "success":
                _name(successful_action, "successful_action")
            elif successful_action is not None:
                raise _invalid("successful_action must be null unless state is success")
            if (not isinstance(signature, str) or len(signature) != 128
                    or any(c not in "0123456789abcdef" for c in signature)):
                raise _invalid("signed_evidence signature must be 128 lowercase hex characters")
            body["signed_evidence"] = dict(signed_evidence)
        if factors is not None:
            body["factors"] = _factors(factors)
        return Verification.model_validate(self._http.request("POST", f"/v1/spaces/{space}/verify", json=body))

    def gate(self, space_id: UUID | str) -> GateView:
        space = _uuid(space_id, "space_id")
        return GateView.model_validate(self._http.request("GET", f"/v1/spaces/{space}/gate"))

    def feedback(self, space_id: UUID | str, receipt_id: UUID | str, correct_action: str) -> dict[str, Any]:
        """Submit an explicit correction for a scored receipt."""
        space, receipt = _uuid(space_id, "space_id"), _uuid(receipt_id, "receipt_id")
        return _object(self._http.request("POST", f"/v1/spaces/{space}/feedback",
                                  json={"receipt_id": receipt, "correct_action": _name(correct_action, "correct_action")}))

    def implicit_feedback(self, space_id: UUID | str, receipt_id: UUID | str,
                          signal_type: Literal["accepted", "overridden"],
                          chosen_action: str | None = None) -> dict[str, Any]:
        """Submit a weak usage signal; overrides may provide the chosen action."""
        if signal_type not in {"accepted", "overridden"}:
            raise _invalid("signal_type must be accepted or overridden")
        space, receipt = _uuid(space_id, "space_id"), _uuid(receipt_id, "receipt_id")
        body: dict[str, Any] = {"receipt_id": receipt, "signal_type": signal_type}
        if chosen_action is not None:
            body["chosen_action"] = _name(chosen_action, "chosen_action")
        return _object(self._http.request("POST", f"/v1/spaces/{space}/feedback/implicit", json=body))

    def feedback_stats(self, space_id: UUID | str) -> dict[str, Any]:
        space = _uuid(space_id, "space_id")
        return _object(self._http.request("GET", f"/v1/spaces/{space}/feedback/stats"))

    def feedback_config(self, space_id: UUID | str, **kwargs: Any) -> dict[str, Any]:
        allowed = {"implicit_weight", "explicit_weight", "min_feedback_before_update", "enabled"}
        if set(kwargs) - allowed:
            raise _invalid("unknown feedback config field")
        space = _uuid(space_id, "space_id")
        return _object(self._http.request("PUT", f"/v1/spaces/{space}/feedback/config", json=kwargs))

    def validate_transfer(self, recipient_space_id: UUID | str, donor_space_id: UUID | str,
                          mapping: Mapping[str, Mapping[str, str]] | None = None) -> dict[str, Any]:
        recipient, donor = _uuid(recipient_space_id, "recipient_space_id"), _uuid(donor_space_id, "donor_space_id")
        body: dict[str, Any] = {"donor_space_id": donor}
        if mapping is not None:
            if not isinstance(mapping, Mapping):
                raise _invalid("mapping must be a mapping")
            body["mapping"] = {str(axis): dict(values) for axis, values in mapping.items()}
        return _object(self._http.request("POST", f"/v1/spaces/{recipient}/transfer/validate", json=body))

    def apply_transfer(self, recipient_space_id: UUID | str, donor_space_id: UUID | str,
                       mapping: Mapping[str, Mapping[str, str]] | None = None,
                       *, confirm_overwrite: bool = False) -> dict[str, Any]:
        recipient, donor = _uuid(recipient_space_id, "recipient_space_id"), _uuid(donor_space_id, "donor_space_id")
        if not isinstance(confirm_overwrite, bool):
            raise _invalid("confirm_overwrite must be a boolean")
        body: dict[str, Any] = {"donor_space_id": donor, "confirm_overwrite": confirm_overwrite}
        if mapping is not None:
            if not isinstance(mapping, Mapping):
                raise _invalid("mapping must be a mapping")
            body["mapping"] = {str(axis): dict(values) for axis, values in mapping.items()}
        return _object(self._http.request("POST", f"/v1/spaces/{recipient}/transfer/apply", json=body, retry=False))

    def transfer_history(self, space_id: UUID | str) -> dict[str, Any]:
        space = _uuid(space_id, "space_id")
        return _object(self._http.request("GET", f"/v1/spaces/{space}/transfer/history"))

    def revert_transfer(self, space_id: UUID | str) -> dict[str, Any]:
        space = _uuid(space_id, "space_id")
        return _object(self._http.request("POST", f"/v1/spaces/{space}/transfer/revert", json={}, retry=False))

    def regimes(self, space_id: UUID | str) -> dict[str, Any]:
        space = _uuid(space_id, "space_id")
        return _object(self._http.request("GET", f"/v1/spaces/{space}/regimes"))

    def resolve_regime(self, space_id: UUID | str, regime_id: UUID | str, resolution: str) -> dict[str, Any]:
        space, regime = _uuid(space_id, "space_id"), _uuid(regime_id, "regime_id")
        if resolution not in {"adapted", "reverted", "acknowledged"}:
            raise _invalid("resolution must be adapted, reverted or acknowledged")
        return _object(self._http.request("POST", f"/v1/spaces/{space}/regimes/{regime}/resolve",
                                  json={"resolution": resolution}))

    def timeline(self, space_id: UUID | str, from_dt: datetime, to_dt: datetime, *,
                 limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        space = _uuid(space_id, "space_id")
        if (not isinstance(from_dt, datetime) or from_dt.tzinfo is None
                or not isinstance(to_dt, datetime) or to_dt.tzinfo is None):
            raise _invalid("from_dt and to_dt must be timezone-aware datetimes")
        params: dict[str, Any] = {"from": from_dt.isoformat(), "to": to_dt.isoformat(), "limit": _limit(limit)}
        if cursor is not None:
            params["cursor"] = cursor
        return _object(self._http.request("GET", f"/v1/spaces/{space}/timeline", params=params))

    def entity_validity(self, entity_id: UUID | str) -> dict[str, Any]:
        entity = _uuid(entity_id, "entity_id")
        return _object(self._http.request("GET", f"/v1/entities/{entity}/validity"))

    def space_diff(self, space_id: UUID | str, from_dt: datetime, to_dt: datetime) -> dict[str, Any]:
        space = _uuid(space_id, "space_id")
        if (not isinstance(from_dt, datetime) or from_dt.tzinfo is None
                or not isinstance(to_dt, datetime) or to_dt.tzinfo is None):
            raise _invalid("from_dt and to_dt must be timezone-aware datetimes")
        return _object(self._http.request("GET", f"/v1/spaces/{space}/diff",
                                  params={"from": from_dt.isoformat(), "to": to_dt.isoformat()}))

    def qualification_status(self, space_id: UUID | str) -> dict[str, Any]:
        space = _uuid(space_id, "space_id")
        return _object(self._http.request("GET", f"/v1/spaces/{space}/qualification"))

    def jev(self, space_id: UUID | str) -> Jev:
        space = _uuid(space_id, "space_id")
        try:
            response = self._http.request("GET", f"/v1/spaces/{space}/jev")
        except JMForbiddenError:
            response = self._http.request("GET", f"/v1/spaces/{space}/jev/report")
        return Jev.model_validate(response)

    def usage(self) -> Usage:
        return Usage.model_validate(self._http.request("GET", "/v1/usage"))
