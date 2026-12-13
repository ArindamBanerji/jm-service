"""Small local entity scorer used by the v2 pilot and offline fixtures.

The local store deliberately mirrors the hosted issuance contract: entity state is
revisioned, a score captures the extracted vector, and a replay returns the
original result even after the entity changes.  SQLite is optional persistence;
the default is an in-memory store suitable for tests and notebooks.
"""
from __future__ import annotations

import json
import math
import sqlite3
import threading
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, cast
from uuid import UUID, uuid4

from .models import Entity, EntityType, Gate, Ranked, Reference, Score, Verification


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _merge(base: dict[str, Any], patch: Mapping[str, Any]) -> dict[str, Any]:
    result = deepcopy(base)
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, Mapping) and isinstance(result.get(key), Mapping):
            result[key] = _merge(dict(result[key]), value)
        else:
            result[key] = deepcopy(value)
    return result


class LocalEntityStore:
    """Revisioned entity memory with deterministic, dependency-free scoring."""

    def __init__(self, categories: list[str], actions: list[str], factors: list[str],
                 state_path: str | Path | None = None, *, tau: float = 0.1) -> None:
        axes = {"categories": categories, "actions": actions, "factors": factors}
        for label, values in axes.items():
            if not values or any(not isinstance(value, str) or not value for value in values):
                raise ValueError(f"{label} must contain nonblank names")
            if len(set(values)) != len(values):
                raise ValueError(f"{label} must contain unique names")
        if len(actions) < 2 or tau <= 0 or not math.isfinite(tau):
            raise ValueError("actions must contain at least two names and tau must be positive")
        self.categories, self.actions, self.factors = list(categories), list(actions), list(factors)
        self.tau = float(tau)
        self.state_path = Path(state_path) if state_path is not None else None
        self._lock = threading.RLock()
        self._entities: dict[UUID, Entity] = {}
        self._maps: dict[tuple[str, str], dict[str, Any]] = {}
        self._scores: dict[str, Score] = {}
        self._score_factors: dict[str, list[float]] = {}
        self._score_entities: dict[str, UUID] = {}
        self._edges: dict[str, list[str]] = {}
        self._dependencies: dict[str, dict[str, list[Any]]] = {}
        self._verified: dict[str, bool] = {}
        self._events: dict[UUID, list[dict[str, Any]]] = {}
        self._centroids: dict[tuple[str, str], list[float]] = {
            (category, action): [0.5] * len(factors)
            for category in self.categories for action in self.actions
        }
        if self.state_path is not None and self.state_path.is_file():
            self._load()

    def close(self) -> None:
        """Flush the current snapshot; connections are intentionally short-lived."""
        with self._lock:
            self._flush()

    def __enter__(self) -> "LocalEntityStore":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def _connect(self) -> sqlite3.Connection:
        assert self.state_path is not None
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.state_path, timeout=30)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS entities (
                id TEXT PRIMARY KEY, entity_type TEXT NOT NULL, state TEXT NOT NULL,
                metadata TEXT NOT NULL, revision INTEGER NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS maps (
                entity_type TEXT NOT NULL, category TEXT NOT NULL, definition TEXT NOT NULL,
                PRIMARY KEY(entity_type, category)
            );
            CREATE TABLE IF NOT EXISTS scores (
                receipt_id TEXT PRIMARY KEY, entity_id TEXT NOT NULL, category TEXT NOT NULL,
                reference TEXT NOT NULL, factors TEXT NOT NULL, response TEXT NOT NULL,
                verified INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS events (
                id TEXT PRIMARY KEY, entity_id TEXT NOT NULL, event_type TEXT NOT NULL,
                event_data TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """
        )
        return connection

    def _load(self) -> None:
        with self._connect() as connection:
            for row in connection.execute("SELECT id,entity_type,state,metadata,revision,created_at,updated_at FROM entities"):
                entity_id = UUID(row[0])
                self._entities[entity_id] = Entity(
                    id=entity_id, entity_type=row[1], state=json.loads(row[2]), metadata=json.loads(row[3]),
                    display_name=row[1], revision=row[4], last_seq=0,
                    created_at=datetime.fromisoformat(row[5]), updated_at=datetime.fromisoformat(row[6]),
                )
            for row in connection.execute("SELECT entity_type,category,definition FROM maps"):
                self._maps[(row[0], row[1])] = json.loads(row[2])
            for row in connection.execute("SELECT receipt_id,entity_id,category,factors,response,verified FROM scores"):
                self._scores[row[0]] = Score.model_validate(json.loads(row[4]))
                self._score_factors[row[0]] = json.loads(row[3])
                self._score_entities[row[0]] = UUID(row[1])
                self._verified[row[0]] = bool(row[5])
            for row in connection.execute("SELECT id,entity_id,event_type,event_data,created_at FROM events ORDER BY created_at"):
                self._events.setdefault(UUID(row[1]), []).append({
                    "id": UUID(row[0]), "event_type": row[2], "event_data": json.loads(row[3]),
                    "source": "api", "created_at": datetime.fromisoformat(row[4]),
                })
            saved_centroids = connection.execute("SELECT value FROM meta WHERE key='centroids'").fetchone()
            for key, value in connection.execute("SELECT key,value FROM meta WHERE key IN ('edges','dependencies')"):
                if key == "edges":
                    self._edges = json.loads(value)
                else:
                    self._dependencies = json.loads(value)
            if saved_centroids is not None:
                raw = json.loads(saved_centroids[0])
                self._centroids = {(category, action): list(values)
                                   for category, actions in raw.items()
                                   for action, values in actions.items()}

    def _flush(self) -> None:
        if self.state_path is None:
            return
        with self._connect() as connection:
            connection.execute("DELETE FROM entities")
            connection.execute("DELETE FROM maps")
            connection.execute("DELETE FROM scores")
            connection.execute("DELETE FROM events")
            connection.execute("DELETE FROM meta")
            for entity in self._entities.values():
                connection.execute("INSERT INTO entities VALUES (?,?,?,?,?,?,?)", (
                    str(entity.id), entity.entity_type, _json(entity.state), _json(entity.metadata),
                    entity.revision, entity.created_at.isoformat(), entity.updated_at.isoformat()))
            for (entity_type, category), definition in self._maps.items():
                connection.execute("INSERT INTO maps VALUES (?,?,?)", (entity_type, category, _json(definition)))
            for receipt, score in self._scores.items():
                score_entity_id = str(self._score_entities.get(receipt, ""))
                category = score.category
                connection.execute("INSERT INTO scores VALUES (?,?,?,?,?,?,?)", (
                    receipt, score_entity_id, category, "{}", _json(self._score_factors[receipt]),
                    _json(score.model_dump(mode="json")), int(self._verified.get(receipt, False))))
            for entity_id, events in self._events.items():
                for event in events:
                    connection.execute("INSERT INTO events VALUES (?,?,?,?,?)", (
                        str(event["id"]), str(entity_id), event["event_type"],
                        _json(event["event_data"]), event["created_at"].isoformat()))
            centroids: dict[str, dict[str, list[float]]] = {}
            for (category, action), values in self._centroids.items():
                centroids.setdefault(category, {})[action] = values
            connection.execute("INSERT INTO meta VALUES (?,?)", ("centroids", _json(centroids)))
            connection.executemany("INSERT INTO meta VALUES (?,?)", (("edges", _json(self._edges)),
                                   ("dependencies", _json(self._dependencies))))

    def _event(self, entity_id: UUID, event_type: str, data: Mapping[str, Any] | None = None) -> None:
        self._events.setdefault(entity_id, []).append({
            "id": uuid4(), "event_type": event_type, "event_data": dict(data or {}),
            "source": "api", "created_at": _now(),
        })

    def create_entity(self, entity_type: str, state: Mapping[str, Any], *,
                      metadata: Mapping[str, Any] | None = None) -> Entity:
        if entity_type not in {"person", "project", "initiative", "system", "customer"}:
            raise ValueError("invalid entity_type")
        with self._lock:
            now = _now()
            entity = Entity(id=uuid4(), entity_type=cast(EntityType, entity_type), display_name=entity_type,
                            state=dict(state), metadata=dict(metadata or {}), created_at=now,
                            updated_at=now)
            self._entities[entity.id] = entity
            self._event(entity.id, "created")
            self._flush()
            return entity

    def get_entity(self, entity_id: UUID | str) -> Entity:
        with self._lock:
            entity = self._entities.get(UUID(str(entity_id)))
            if entity is None:
                raise KeyError("entity not found")
            return entity

    def update_entity(self, entity_id: UUID | str, state_patch: Mapping[str, Any], *,
                      if_revision: int | None = None) -> Entity:
        with self._lock:
            current = self.get_entity(entity_id)
            if if_revision is not None and if_revision != current.revision:
                raise ValueError("entity revision conflict")
            updated = current.model_copy(update={
                "state": _merge(current.state, state_patch), "revision": current.revision + 1,
                "updated_at": _now(),
            })
            self._entities[updated.id] = updated
            self._event(updated.id, "updated", {"fields": list(state_patch)})
            self._flush()
            return updated

    def delete_entity(self, entity_id: UUID | str) -> None:
        with self._lock:
            entity = UUID(str(entity_id))
            self._entities.pop(entity, None)
            self._events.pop(entity, None)
            for receipt in list(self._score_factors):
                if self._score_entities.get(receipt) == entity or any(dep[0] == str(entity) for dep in
                                                                      self._dependencies.get(receipt, {}).values()):
                    self._dependencies.pop(receipt, None)
                    self._scores.pop(receipt, None)
                    self._verified.pop(receipt, None)
                    self._score_factors.pop(receipt, None)
                    self._score_entities.pop(receipt, None)
                    for events in self._events.values():
                        events[:] = [ev for ev in events if ev["event_data"].get("receipt_id") != receipt]
            for edge, (a, b, _) in list(self._edges.items()):
                if str(entity) in (a, b):
                    self._unlink(edge)
            self._flush()

    def _unlink(self, edge: str) -> None:
        a, b, _ = self._edges.pop(edge)
        for key in (UUID(a), UUID(b)):
            if key in self._entities:
                endpoint = self._entities[key]
                self._entities[key] = endpoint.model_copy(update={"revision": endpoint.revision + 1})

    def delete_entity_link(self, edge_id: UUID | str) -> None:
        with self._lock:
            self._unlink(str(edge_id))
            self._flush()

    def create_entity_link(self, source_id: UUID | str, target_id: UUID | str, relationship: str) -> str:
        declarations = {"intake": ("project", "system", 1, 1), "member": ("project", "person", 32, 32),
                        "parent": ("project", "project", 1, 32)}
        with self._lock:
            source, target = self.get_entity(source_id), self.get_entity(target_id)
            a, b = str(source.id), str(target.id)
            pair = declarations.get(relationship)
            if not pair or (source.entity_type, target.entity_type) != pair[:2] or a == b:
                raise ValueError("Invalid directed relationship")
            edges = [(s, t) for s, t, r in self._edges.values() if r == relationship]
            if (a, b) in edges or sum(s == a for s, _ in edges) >= pair[2] or sum(t == b for _, t in edges) >= pair[3]:
                raise ValueError("Relationship cardinality exceeded")
            if relationship == "parent":
                parents = dict(edges)
                node = b
                for _ in range(9):
                    if node == a:
                        raise ValueError("Hierarchy cycle")
                    if node not in parents:
                        break
                    node = parents[node]
                else:
                    raise ValueError("Hierarchy traversal limit")
            key = str(uuid4())
            self._edges[key] = [a, b, relationship]
            for endpoint in (source, target):
                self._entities[endpoint.id] = endpoint.model_copy(update={"revision": endpoint.revision + 1})
            self._flush()
            return key

    def set_entity_map(self, entity_type: str, category: str, mapping: Mapping[str, Any]) -> None:
        if category not in self.categories:
            raise ValueError("unknown category")
        if set(mapping) != set(self.factors):
            raise ValueError("mapping must define every factor exactly once")
        with self._lock:
            key = (entity_type, category)
            if key in self._maps:
                raise ValueError("entity map is immutable")
            self._maps[key] = dict(mapping)
            self._flush()

    @staticmethod
    def _read(state: Mapping[str, Any], path: str) -> Any:
        node: Any = state
        for part in path.removeprefix("state.").split("."):
            if not isinstance(node, Mapping) or part not in node:
                return None
            node = node[part]
        return node

    def _extract(self, entity: Entity, category: str, dependencies: dict[str, list[Any]]) -> tuple[list[float], list[str]]:
        mapping = self._maps.get((entity.entity_type, category))
        if mapping is None:
            raise ValueError("entity map is not configured")
        values: list[float] = []
        defaulted: list[str] = []
        for factor in self.factors:
            spec = mapping[factor]
            path = spec.get("path", "") if isinstance(spec, Mapping) else str(spec)
            value = self._read(entity.state, path)
            if isinstance(spec, Mapping) and (link := spec.get("linked_entity")):
                from .models import LinkedEntity
                rule = LinkedEntity.model_validate(link)
                neighbors = []
                for edge_id, (a, b, relation) in sorted(self._edges.items()):
                    start, end = (a, b) if rule.direction == "out" else (b, a)
                    if start == str(entity.id) and relation == rule.relationship:
                        peer = self.get_entity(end)
                        dependencies[edge_id] = [end, peer.revision, 1]
                        neighbors.append(self._read(peer.state, path))
                if len(neighbors) > (1 if rule.aggregate == "unique" else rule.limit):
                    raise ValueError("Linked field exceeds declared bound")
                if not neighbors or None in neighbors:
                    value = None
                else:
                    lower, upper = float(spec["minimum"]), float(spec["maximum"])
                    if upper <= lower or not all(isinstance(n, (int, float)) and not isinstance(n, bool)
                                           and math.isfinite(n) for n in neighbors):
                        raise ValueError("Invalid linked numeric value")
                    bounded = [max(lower, min(upper, n)) for n in neighbors]
                    value = min(bounded) if rule.aggregate == "min" else max(bounded) if rule.aggregate == "max" else math.fsum(bounded) / len(bounded)
            if value is None:
                values.append(0.5); defaulted.append(factor); continue
            if isinstance(spec, Mapping) and spec.get("kind") == "boolean":
                value = 1.0 if value is True else 0.0 if value is False else None
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                raise ValueError(f"invalid value for factor {factor}")
            if isinstance(spec, Mapping):
                lo, hi = spec.get("minimum"), spec.get("maximum")
            else:
                lo, hi = None, None
            number = float(value)
            if lo is not None and hi is not None:
                if not math.isfinite(float(lo)) or not math.isfinite(float(hi)) or float(hi) <= float(lo):
                    raise ValueError(f"invalid bounds for factor {factor}")
                number = (number - float(lo)) / (float(hi) - float(lo))
            values.append(min(1.0, max(0.0, number)))
        return values, defaulted

    def score_entity(self, entity_id: UUID | str, category: str, reference: Reference | Mapping[str, Any], *,
                     idempotency_key: UUID | str | None = None,
                     agent_id: UUID | str | None = None) -> Score:
        with self._lock:
            entity = self.get_entity(entity_id)
            ref = Reference.model_validate(reference)
            receipt = str(idempotency_key or uuid4())
            if receipt in self._scores:
                return self._scores[receipt]
            dependencies: dict[str, list[Any]] = {}
            factors, _ = self._extract(entity, category, dependencies)
            distances = [sum((x - y) ** 2 for x, y in zip(factors, self._centroids[(category, action)]))
                         for action in self.actions]
            weights = [math.exp(-distance / self.tau) for distance in distances]
            total = sum(weights)
            ranked = [Ranked(action=action, probability=weight / total, distance=distance)
                      for action, weight, distance in zip(self.actions, weights, distances)]
            ranked.sort(key=lambda item: (-item.probability, self.actions.index(item.action)))
            score = Score(receipt_id=UUID(receipt), action=ranked[0].action, ranked=ranked,
                          confidence=ranked[0].probability, category=category, tier="SHADOW",
                          revision=entity.revision)
            self._scores[receipt], self._score_factors[receipt] = score, factors
            self._score_entities[receipt] = entity.id
            if dependencies:
                self._dependencies[receipt] = dependencies
            self._verified[receipt] = False
            event_data: dict[str, Any] = {"receipt_id": receipt, "category": category}
            if agent_id is not None:
                event_data["agent_id"] = str(UUID(str(agent_id)))
            self._event(entity.id, "scored", event_data)
            self._flush()
            return score

    def verify(self, receipt_id: UUID | str, executed_action: str) -> Verification:
        with self._lock:
            receipt = str(UUID(str(receipt_id)))
            score = self._scores[receipt]
            if self._verified.get(receipt):
                raise ValueError("receipt already verified")
            self._verified[receipt] = True
            factors = self._score_factors[receipt]
            category = score.category
            action = score.action if executed_action == score.action else executed_action
            if action not in self.actions:
                raise ValueError("unknown executed action")
            centroid = self._centroids[(category, action)]
            for index, value in enumerate(factors):
                centroid[index] = min(1.0, max(0.0, centroid[index] + 0.05 * (value - centroid[index])))
            gate = Gate(category=category, verified=1, alpha=1.0, q=1.0 if action == score.action else 0.0,
                        signal=1.0 if action == score.action else 0.0, theta=None, status="CLOSED")
            result = Verification(receipt_id=score.receipt_id, evidence_id=f"local-{receipt[:16]}",
                                  verdict="CONFIRM" if action == score.action else "OVERRIDE",
                                  resolved_action=action, gate=gate, learned=True, revision=score.revision)
            self._flush()
            return result

    def timeline(self, entity_id: UUID | str) -> list[dict[str, Any]]:
        with self._lock:
            return deepcopy(self._events.get(UUID(str(entity_id)), []))


EntityStore = LocalEntityStore
