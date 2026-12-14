"""Deterministic HubSpot-to-JM entity resolution.

The pipeline is intentionally provider-neutral after normalization.  It keeps
source bindings and indexes in memory for the scaffold; the worker can persist
the same decisions to ``resolution_candidates`` in V3.1-02.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
import re
from typing import Any
from uuid import uuid4


@dataclass(frozen=True)
class ResolutionCandidate:
    source_id: str
    candidate_entity_id: str
    confidence: float
    match_method: str
    status: str = "pending"
    candidate_id: str = field(default_factory=lambda: str(uuid4()))
    new_entity_id: str | None = None


@dataclass(frozen=True)
class ResolutionResult:
    entity_id: str
    action: str
    confidence: float
    match_method: str
    candidate: ResolutionCandidate | None = None
    links: tuple[dict[str, Any], ...] = ()


@dataclass
class ResolutionMetrics:
    merges: int = 0
    created: int = 0
    candidates: int = 0
    links: int = 0
    false_merges: int = 0
    false_links: int = 0

    @property
    def false_merge_rate(self) -> float:
        return self.false_merges / self.merges if self.merges else 0.0

    @property
    def false_link_rate(self) -> float:
        return self.false_links / self.links if self.links else 0.0


def normalize_email(value: Any) -> str:
    return str(value or "").strip().casefold()


def normalize_name(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


def normalized_levenshtein(left: str, right: str) -> float:
    """Return Levenshtein similarity in ``[0, 1]`` (1 means identical)."""
    a, b = normalize_name(left), normalize_name(right)
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, 1):
        current = [i]
        for j, char_b in enumerate(b, 1):
            current.append(min(current[-1] + 1, previous[j] + 1,
                               previous[j - 1] + (char_a != char_b)))
        previous = current
    return 1.0 - previous[-1] / max(len(a), len(b))


class ResolutionPipeline:
    """Resolve normalized events and maintain cross-entity links."""

    def __init__(self, *, threshold: float = 0.90, review_floor: float = 0.80) -> None:
        if not 0.0 < threshold <= 1.0:
            raise ValueError("threshold must be in (0, 1]")
        if not 0.0 <= review_floor <= threshold:
            raise ValueError("review_floor must be in [0, threshold]")
        self.threshold = threshold
        self.review_floor = review_floor
        self.entities: dict[str, dict[str, Any]] = {}
        self.source_index: dict[tuple[str, str], str] = {}
        self.email_index: dict[tuple[str, str], str] = {}
        self.candidates: list[ResolutionCandidate] = []
        self.links: list[dict[str, Any]] = []
        self.metrics_state = ResolutionMetrics()
        self._batch_baseline: dict[str, int] | None = None
        self.last_batch_metrics: dict[str, float | int] = {}

    def resolve(self, event: Mapping[str, Any]) -> ResolutionResult:
        source_id = str(event.get("source_id", ""))
        source = str(event.get("source", "hubspot"))
        entity_type = str(event.get("entity_type", ""))
        if not source_id or not entity_type:
            raise ValueError("normalized events require source_id and entity_type")
        existing = self.source_index.get((source, source_id))
        if existing is not None:
            self._update_entity(existing, event)
            links = tuple(self._resolve_links(event, existing))
            return ResolutionResult(existing, "updated", 1.0, "source_id", links=links)

        email = normalize_email(event.get("email"))
        email_key = (entity_type, email)
        entity_id: str | None = self.email_index.get(email_key) if email else None
        confidence = 1.0 if entity_id else 0.0
        method = "email" if entity_id else "new"
        candidate: ResolutionCandidate | None = None
        action = "merged" if entity_id else "created"
        if entity_id is None:
            entity_id, confidence, method = self._name_match(entity_type, str(event.get("display_name", "")))
            if entity_id is not None:
                if confidence >= self.threshold:
                    action = "merged"
                elif confidence >= self.review_floor:
                    candidate = ResolutionCandidate(source_id, entity_id, confidence, "name")
                    self.candidates.append(candidate)
                    self.metrics_state.candidates += 1
                    action = "created_with_candidate"
                    entity_id = None
                else:
                    action = "created"
                    method = "new"
                    entity_id = None

        if entity_id is None:
            entity_id = f"{source}:{entity_type}:{source_id}"
            self.entities[entity_id] = self._entity_record(entity_id, event)
            self.metrics_state.created += 1
            if candidate is not None:
                candidate = replace(candidate, new_entity_id=entity_id)
                self.candidates[-1] = candidate
        else:
            self._update_entity(entity_id, event)
            self.metrics_state.merges += 1
        self.source_index[(source, source_id)] = entity_id
        if email:
            self.email_index[email_key] = entity_id
        # Associations can arrive before their target object; replay all known
        # association hints whenever a new source binding becomes available.
        for record in self.entities.values():
            for source_key in record.get("source_ids", []):
                related_event = {
                    "source": event.get("source", "hubspot"),
                    "source_id": source_key,
                    "entity_type": record.get("entity_type"),
                    "associations": record.get("associations", {}),
                    "links": record.get("links", []),
                }
                self._resolve_links(related_event, str(record["id"]))
        links = tuple(self._resolve_links(event, entity_id))
        return ResolutionResult(entity_id, action, confidence, method, candidate, links)

    def _update_entity(self, entity_id: str, event: Mapping[str, Any]) -> None:
        """Apply an event without erasing fields absent from a partial update."""
        entity = self.entities[entity_id]
        old_email = normalize_email(entity.get("email"))
        patch = self._entity_patch(event)
        entity.update(patch)
        if old_email and old_email != normalize_email(entity.get("email")):
            self.email_index.pop((str(entity.get("entity_type", "")), old_email), None)
        properties = dict(entity.get("metadata", {}).get("properties", {}))
        properties.update(dict(event.get("properties") or {}))
        entity.setdefault("metadata", {})["properties"] = properties

    def _name_match(self, entity_type: str, display_name: str) -> tuple[str | None, float, str]:
        best_id: str | None = None
        best_score = 0.0
        for entity_id, entity in self.entities.items():
            if entity.get("entity_type") != entity_type:
                continue
            score = normalized_levenshtein(display_name, str(entity.get("display_name", "")))
            if score > best_score:
                best_id, best_score = entity_id, score
        return best_id, best_score, "name" if best_id else "new"

    @staticmethod
    def _entity_record(entity_id: str, event: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "id": entity_id,
            "entity_type": str(event.get("entity_type", "")),
            "display_name": str(event.get("display_name") or event.get("source_id") or "Unknown entity"),
            "email": normalize_email(event.get("email")) or None,
            "metadata": {"source": event.get("source", "hubspot"), "properties": dict(event.get("properties") or {})},
            "source_ids": [str(event.get("source_id", ""))],
            "associations": dict(event.get("associations") or {}),
            "links": list(event.get("links") or []),
        }

    @staticmethod
    def _entity_patch(event: Mapping[str, Any]) -> dict[str, Any]:
        source_id = str(event.get("source_id", ""))
        patch: dict[str, Any] = {
            "metadata": {"source": event.get("source", "hubspot"), "properties": dict(event.get("properties") or {})},
            "source_ids": [source_id],
        }
        if event.get("identity_fields_present", True) and event.get("display_name"):
            patch["display_name"] = str(event["display_name"])
        if normalize_email(event.get("email")):
            patch["email"] = normalize_email(event.get("email"))
        if event.get("associations"):
            patch["associations"] = dict(event["associations"])
        if event.get("links"):
            patch["links"] = list(event["links"])
        return patch

    def _resolve_links(self, event: Mapping[str, Any], source_entity_id: str) -> list[dict[str, Any]]:
        associations = event.get("associations") or {}
        requested: list[tuple[str, str, str]] = []
        entity_type = str(event.get("entity_type", ""))
        source = str(event.get("source", "hubspot"))
        for link in event.get("links") or []:
            if not isinstance(link, Mapping):
                continue
            target_source_id = link.get("target_source_id") or link.get("target_id")
            if target_source_id:
                requested.append((str(link.get("rel") or link.get("link_type") or "related"),
                                  str(target_source_id), str(link.get("target_type") or "")))
        if entity_type == "contact" and associations.get("associatedCompanyId"):
            requested.append(("company", str(associations["associatedCompanyId"]), "company"))
        if entity_type == "deal":
            requested.extend(("contact", str(item), "contact") for item in associations.get("contactIds", []))
            requested.extend(("company", str(item), "company") for item in associations.get("companyIds", []))
        added: list[dict[str, Any]] = []
        for link_type, target_source_id, target_type in requested:
            target_id = self.source_index.get((source, target_source_id))
            if target_id is None or target_id == source_entity_id:
                continue
            if self.entities.get(target_id, {}).get("entity_type") != target_type:
                continue
            row = {"source_entity_id": source_entity_id, "target_entity_id": target_id,
                   "link_type": link_type, "confidence": 1.0, "metadata": {"source": source}}
            if not any(all(row[key] == existing[key] for key in ("source_entity_id", "target_entity_id", "link_type"))
                       for existing in self.links):
                self.links.append(row)
                self.metrics_state.links += 1
                added.append(row)
        return added

    def record_false_merge(self) -> None:
        self.metrics_state.false_merges += 1

    def record_false_link(self) -> None:
        self.metrics_state.false_links += 1

    def metrics(self) -> dict[str, Any]:
        state = self.metrics_state
        return {"merges": state.merges, "created": state.created, "candidates": state.candidates,
                "links": state.links, "false_merges": state.false_merges, "false_links": state.false_links,
                "false_merge_rate": state.false_merge_rate, "false_link_rate": state.false_link_rate,
                "last_batch": self.last_batch_metrics}  # type: ignore[dict-item]

    def begin_batch(self) -> None:
        self._batch_baseline = {"merges": self.metrics_state.merges, "created": self.metrics_state.created,
                                "candidates": self.metrics_state.candidates, "links": self.metrics_state.links,
                                "false_merges": self.metrics_state.false_merges, "false_links": self.metrics_state.false_links}

    def end_batch(self) -> dict[str, float | int]:
        baseline = self._batch_baseline or {key: 0 for key in ("merges", "created", "candidates", "links", "false_merges", "false_links")}
        merges = self.metrics_state.merges - baseline["merges"]
        links = self.metrics_state.links - baseline["links"]
        self.last_batch_metrics = {
            "merges": merges, "created": self.metrics_state.created - baseline["created"],
            "candidates": self.metrics_state.candidates - baseline["candidates"], "links": links,
            "false_merges": self.metrics_state.false_merges - baseline["false_merges"],
            "false_links": self.metrics_state.false_links - baseline["false_links"],
            "false_merge_rate": (self.metrics_state.false_merges - baseline["false_merges"]) / merges if merges else 0.0,
            "false_link_rate": (self.metrics_state.false_links - baseline["false_links"]) / links if links else 0.0,
        }
        self._batch_baseline = None
        return self.last_batch_metrics

    def accept_candidate(self, candidate_id: str) -> dict[str, Any]:
        candidate = next((item for item in self.candidates if item.candidate_id == candidate_id), None)
        if candidate is None:
            raise KeyError(candidate_id)
        target = self.entities.get(candidate.candidate_entity_id)
        source = self.entities.get(candidate.new_entity_id or "")
        if target is None or source is None:
            raise ValueError("candidate entity is no longer available")
        target["source_ids"] = list(dict.fromkeys(target.get("source_ids", []) + source.get("source_ids", [])))
        target["metadata"] = {**target.get("metadata", {}), **source.get("metadata", {})}
        for key, value in list(self.source_index.items()):
            if value == source["id"]:
                self.source_index[key] = target["id"]
        if source.get("email"):
            self.email_index[(str(source.get("entity_type")), normalize_email(source["email"]))] = target["id"]
        self.entities.pop(source["id"], None)
        self.candidates.remove(candidate)
        return {"candidate_id": candidate_id, "status": "accepted", "entity_id": target["id"]}

    def reject_candidate(self, candidate_id: str) -> dict[str, Any]:
        candidate = next((item for item in self.candidates if item.candidate_id == candidate_id), None)
        if candidate is None:
            raise KeyError(candidate_id)
        self.candidates.remove(candidate)
        return {"candidate_id": candidate_id, "status": "rejected", "entity_id": candidate.new_entity_id}

    def pending_candidates(self) -> list[ResolutionCandidate]:
        return list(self.candidates)

    def iter_entities(self) -> Iterable[dict[str, Any]]:
        return self.entities.values()
