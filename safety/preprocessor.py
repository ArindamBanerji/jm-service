"""Project annotation metadata before it reaches a durable sink."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import unicodedata
from functools import lru_cache
from collections.abc import Iterable, Mapping
from typing import Any, Protocol

from dakshineshwari_common.pii_validator import validate_no_pii
from cryptography.hazmat.primitives.keywrap import InvalidUnwrap, aes_key_unwrap, aes_key_wrap
from fastapi import HTTPException
from sqlalchemy import select, union_all
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.postgresql import insert as pg_insert

from db.models import Annotator, AnnotatorAlias, AnnotatorAliasRegistry, Domain, Engine, LabelLog
from db.tenant_lock import lock_tenant

SCALAR_FIELDS = frozenset({
    "label_class", "label", "category", "tag", "annotator_id",
    "x", "y", "width", "height", "span_start", "span_end", "span_offset",
    "agreement_score", "confidence", "iaa", "image_url", "asset_uri",
    "file_reference", "created_at", "updated_at", "timestamp", "project_id",
    "item_id", "label_id", "start", "end", "verified_outcome", "verified", "action",
    "actual_action", "proposed_action", "request_key", "ground_truth",
    "source", "model_version",
})
OBJECT_FIELDS = frozenset({"annotation", "metadata", "bbox", "spans", "factors", "tags"})
CONTENT_FIELDS = frozenset({
    "text", "image_data", "raw_content", "base64", "content", "body",
    "full_text", "source_text", "image_bytes", "audio_data", "video_data",
})
_OPAQUE_ID_FIELDS = frozenset({"label_id", "item_id", "project_id", "request_key"})
_OPAQUE_ID = re.compile(r"(?:[0-9a-f]{32}|[0-9a-f]{64}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|annotation:[0-9a-f]{64})\Z", re.I)
_UUID_TOKEN = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)


def validate_factor_names(names: Iterable[str]) -> None:
    if validate_no_pii({"field": list(names)}):
        raise HTTPException(422, detail={"invalid_fields": ["factors.field"]})


def strip_content(record: Mapping[str, Any]) -> dict[str, Any]:
    """Copy only approved metadata, recursively dropping unknown fields."""
    def project(value: Mapping[str, Any]) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for key, child in value.items():
            if not isinstance(key, str):
                raise HTTPException(422, detail="Invalid metadata field")
            normalized = unicodedata.normalize("NFKC", key).casefold()
            if normalized in CONTENT_FIELDS:
                continue
            if key in {"image_url", "asset_uri", "file_reference"} and isinstance(child, str) and child.lower().startswith("data:"):
                continue
            if key in {"image_url", "asset_uri", "file_reference"} and child is not None and not isinstance(child, str):
                raise HTTPException(422, detail=f"Invalid field type at {key}")
            if key == "bbox" and isinstance(child, list):
                if len(child) != 4 or any(isinstance(number, bool) or not isinstance(number, (int, float))
                                          or not math.isfinite(number) for number in child):
                    raise HTTPException(422, detail="Invalid bbox coordinates")
            if key == "bbox" and isinstance(child, Mapping):
                if any(name in child and (isinstance(child[name], bool) or
                       not isinstance(child[name], (int, float)) or not math.isfinite(child[name]))
                       for name in ("x", "y", "width", "height")):
                    raise HTTPException(422, detail="Invalid bbox coordinates")
            if key == "factors" and isinstance(child, Mapping):
                if any(not isinstance(name, str) or isinstance(number, bool)
                       or not isinstance(number, (int, float)) or not math.isfinite(number)
                       for name, number in child.items()):
                    raise HTTPException(422, detail="Invalid factor values")
                validate_factor_names(child)
                clean[key] = dict(child)
            elif key in SCALAR_FIELDS:
                if isinstance(child, (Mapping, list, tuple)):
                    raise HTTPException(422, detail=f"Invalid field type at {key}")
                clean[key] = child
            elif key in OBJECT_FIELDS:
                if isinstance(child, Mapping):
                    clean[key] = project(child)
                elif isinstance(child, list):
                    clean[key] = [project(item) if isinstance(item, Mapping) else item for item in child]
                else:
                    raise HTTPException(422, detail=f"Invalid field type at {key}")
        return clean

    clean = project(record)

    def assert_stripped(value: Any) -> None:
        if isinstance(value, Mapping):
            for key, child in value.items():
                if unicodedata.normalize("NFKC", key).casefold() in CONTENT_FIELDS:
                    raise AssertionError("Content projection failed")
                assert_stripped(child)
        elif isinstance(value, list):
            for child in value:
                assert_stripped(child)

    assert_stripped(clean)
    try:
        json.dumps(clean, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, detail="Invalid metadata value") from exc
    return clean


class AnnotatorAliases:
    """Keep one tenant's digest-to-display mapping for an ingestion session."""

    def __init__(self, tenant_salt: str) -> None:
        self._salt = tenant_salt
        self._aliases: dict[str, str] = {}
        self._prefixes: dict[str, str] = {}

    def alias(self, annotator_id: str) -> str:
        if not isinstance(annotator_id, str) or not annotator_id:
            raise HTTPException(422, detail="Invalid annotator_id")
        digest = hashlib.sha256((annotator_id + self._salt).encode("utf-8")).hexdigest()
        existing = self._aliases.get(digest)
        if existing is not None:
            return existing
        prefix_length = 8
        while digest[:prefix_length] in self._prefixes and self._prefixes[digest[:prefix_length]] != digest:
            prefix_length += 2
        alias = f"Annotator A{len(self._aliases) + 1}"
        self._prefixes[digest[:prefix_length]] = digest
        self._aliases[digest] = alias
        return alias


class AliasLookup(Protocol):
    def alias(self, annotator_id: str) -> str: ...


class ResolvedAliases:
    def __init__(self, names: dict[str, str]) -> None:
        self._names = names

    def alias(self, annotator_id: str) -> str:
        return self._names[annotator_id]


async def _reserve_legacy_codes(session: AsyncSession, tenant: str) -> None:
    # Legacy workers stored display names but never persisted their digest.
    # Reserve their codes across all three sources of scoring attribution.
    projects = select(Domain.domain_id).where(Domain.tenant_id == tenant)
    historical = union_all(select(LabelLog.domain_id, LabelLog.annotator_id),
                           select(Engine.domain_id, Engine.annotator_id),
                           select(Annotator.domain_id, Annotator.annotator_id)).subquery()
    names = await session.scalars(select(historical.c.annotator_id).distinct().where(
        historical.c.domain_id.in_(projects), historical.c.annotator_id.like("Annotator A%")))
    for name in names:
        match = re.fullmatch(r"Annotator A([1-9][0-9]{0,18})", name or "")
        if match and (code := int(match[1])) < 2**63:
            session.add(AnnotatorAlias(tenant_id=tenant, code=code))


def _wrapping_key(master: str, tenant: str) -> bytes:
    return hmac.digest(master.encode(), b"DLJ alias wrapping v1\0" + tenant.encode(), "sha256")


def registry_salt(registry: AnnotatorAliasRegistry, active: str | None) -> bytes:
    reference = registry.salt_reference
    tenant = registry.tenant_id
    if reference.startswith("local:"):
        return bytes.fromhex(reference[6:])
    try:
        previous = json.loads(os.getenv("DLJ_ANNOTATOR_PREVIOUS_KEYS", "[]"))
        if not isinstance(previous, list) or not all(isinstance(k, str) and k for k in previous):
            raise ValueError
        for master in ([active] if active else []) + previous:
            if reference.startswith("wrap:"):
                try:
                    return aes_key_unwrap(_wrapping_key(master, tenant), base64.b64decode(reference[5:], validate=True))
                except InvalidUnwrap:
                    continue
            candidate = hmac.digest(master.encode(), tenant.encode(), "sha256")
            if hmac.compare_digest(reference, "key:" + hashlib.sha256(candidate).hexdigest()):
                return candidate
    except ValueError:
        pass
    raise HTTPException(503, detail="Annotator alias key unavailable")


def rewrap_registry(registry: AnnotatorAliasRegistry, active: str) -> None:
    """Re-encrypt the same tenant salt, preserving every allocated alias."""
    salt = registry_salt(registry, active)
    wrapped = aes_key_wrap(_wrapping_key(active, registry.tenant_id), salt)
    registry.salt_reference = "wrap:" + base64.b64encode(wrapped).decode("ascii")


async def aliases_for_session(session: AsyncSession, tenant: str,
                              identifiers: Iterable[str | None]) -> ResolvedAliases:
    """Allocate a batch under the same tenant lock and transaction as its scores."""
    names = dict.fromkeys(name for name in identifiers if name is not None)
    if not names:
        return ResolvedAliases({})
    if "" in names:
        raise HTTPException(422, detail="Invalid annotator_id")
    scoring = "score_fence" in session.info
    if not scoring:
        await lock_tenant(session, tenant)
    registry = await session.get(AnnotatorAliasRegistry, tenant, populate_existing=True)
    master = os.getenv("DLJ_ANNOTATOR_SALT_KEY") or os.getenv("WEBHOOK_ENCRYPTION_KEY")
    keyed_salt = hmac.digest(master.encode(), tenant.encode(), "sha256") if master else None
    reference = "key:" + hashlib.sha256(keyed_salt).hexdigest() if keyed_salt else None
    created_here = False
    if scoring and registry is None:
        registry = await session.scalar(pg_insert(AnnotatorAliasRegistry).values(
            tenant_id=tenant, next_code=1, salt_reference=reference or "local:" + secrets.token_hex(32)
        ).on_conflict_do_nothing().returning(AnnotatorAliasRegistry))
        if registry is None:
            registry = await session.get(AnnotatorAliasRegistry, tenant)
            assert registry is not None
        else:
            created_here = True
            await _reserve_legacy_codes(session, tenant)
    if registry is None:
        registry = AnnotatorAliasRegistry(tenant_id=tenant, next_code=1,
                                          salt_reference=reference or "local:" + secrets.token_hex(32))
        session.add(registry)
        await session.flush()
        await _reserve_legacy_codes(session, tenant)
    salt = registry_salt(registry, master)

    digests = {name: hashlib.sha256(name.encode() + salt).hexdigest() for name in names}
    codes: dict[str, int] = {}
    # The inserting transaction exclusively owns a fresh registry until commit.
    values = [] if created_here else list(digests.values())
    for start in range(0, len(values), 500):
        rows = await session.execute(select(AnnotatorAlias.digest, AnnotatorAlias.code).where(
            AnnotatorAlias.tenant_id == tenant, AnnotatorAlias.digest.in_(values[start:start + 500])))
        codes.update((digest, code) for digest, code in rows if digest is not None)
    missing = [digest for digest in digests.values() if digest not in codes]
    if scoring and missing and not created_here:
        # Known aliases are immutable. Only allocation requires the registry row.
        registry = await session.get(AnnotatorAliasRegistry, tenant, with_for_update=True, populate_existing=True)
        assert registry is not None
        rows = await session.execute(select(AnnotatorAlias.digest, AnnotatorAlias.code).where(
            AnnotatorAlias.tenant_id == tenant, AnnotatorAlias.digest.in_(missing)))
        codes.update((digest, code) for digest, code in rows if digest is not None)
        missing = [digest for digest in missing if digest not in codes]
    if missing:
        reserved = set(await session.scalars(select(AnnotatorAlias.code).where(
            AnnotatorAlias.tenant_id == tenant, AnnotatorAlias.digest.is_(None),
            AnnotatorAlias.code >= registry.next_code)))
        for digest in missing:
            while registry.next_code in reserved:
                registry.next_code += 1
            code = registry.next_code
            registry.next_code += 1
            session.add(AnnotatorAlias(tenant_id=tenant, digest=digest, code=code))
            codes[digest] = code
    return ResolvedAliases({name: f"Annotator A{codes[digest]}" for name, digest in digests.items()})


def pseudonymize_annotator(annotator_id: str, tenant_salt: str,
                           aliases: AliasLookup | None = None) -> str:
    """Standalone compatibility helper. Durable callers supply the database lookup."""
    return (aliases or _aliases_for_salt(tenant_salt)).alias(annotator_id)


@lru_cache(maxsize=256)
def _aliases_for_salt(tenant_salt: str) -> AnnotatorAliases:
    return AnnotatorAliases(tenant_salt)


def validate_fields(record: Mapping[str, Any]) -> list[str]:
    """Return schema paths only, without including matched values."""
    failures: list[str] = []

    def visit(value: Any, path: str) -> None:
        if isinstance(value, Mapping):
            for key, child in value.items():
                if key in _OPAQUE_ID_FIELDS and isinstance(child, str):
                    if _OPAQUE_ID.fullmatch(child):
                        continue
                    # UUID segments are opaque IDs, even inside a request key.
                    # Screen the surrounding text for PII as usual.
                    child = _UUID_TOKEN.sub("opaque", child)
                if key == "image_url" and isinstance(child, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", child):
                    continue
                segment = key if key in SCALAR_FIELDS | OBJECT_FIELDS else "field"
                visit(child, f"{path}.{segment}" if path else segment)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, f"{path}[{index}]")
        elif isinstance(value, str):
            if validate_no_pii({"field": value}):
                failures.append(path)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            if not math.isfinite(value):
                failures.append(path)
        elif value is not None and not isinstance(value, bool):
            failures.append(path)

    visit(record, "")
    return failures


def _annotator_fields(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, dict):
        if isinstance(value.get("annotator_id"), str):
            yield value
        for child in value.values():
            yield from _annotator_fields(child)
    elif isinstance(value, list):
        for child in value:
            yield from _annotator_fields(child)


async def preprocess_metadata(session: AsyncSession, tenant: str, record: Mapping[str, Any]) -> dict[str, Any]:
    clean = strip_content(record)
    aliases = await aliases_for_session(session, tenant, (field["annotator_id"] for field in _annotator_fields(clean)))
    return _validate_aliases(clean, aliases)


def preprocess(record: Mapping[str, Any], aliases: AliasLookup | None = None, *,
               include_text: bool = False, content_consent: bool = False) -> dict[str, Any]:
    clean = strip_content(record)
    if include_text and content_consent and record.get("text") is not None:
        value = record["text"]
        if not isinstance(value, str) or not value or len(value.encode("utf-8")) > 32 * 1024:
            raise HTTPException(422, detail="Invalid text content")
        clean["text"] = value

    return _validate_aliases(clean, aliases)


def _validate_aliases(clean: dict[str, Any], aliases: AliasLookup | None) -> dict[str, Any]:
    for field in _annotator_fields(clean):
        if aliases is None:
            raise HTTPException(422, detail="Unexpected annotator_id")
        field["annotator_id"] = aliases.alias(field["annotator_id"])
    failures = validate_fields(clean)
    if failures:
        raise HTTPException(422, detail={"invalid_fields": failures})
    return clean


def parse_annotation_json(payload: Any, max_records: int = 10_000) -> list[dict[str, Any]]:
    """Flatten bounded COCO, Label Studio, or row JSON into annotation records."""
    if isinstance(payload, dict):
        source = payload.get("annotations")
        if not isinstance(source, list):
            source = payload.get("records")
        if isinstance(source, list) and len(source) > max_records:
            raise HTTPException(422, detail="Invalid annotation JSON")
    elif isinstance(payload, list):
        count = 0
        for task in payload:
            annotations = task.get("annotations") if isinstance(task, dict) else None
            count += len(annotations) if isinstance(annotations, list) else 1
            if count > max_records:
                raise HTTPException(422, detail="Invalid annotation JSON")
    try:
        return _flatten_annotations(payload)
    except TypeError as exc:
        raise HTTPException(422, detail="Invalid annotation JSON") from exc


def _flatten_annotations(payload: Any) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if isinstance(payload, dict) and isinstance(payload.get("annotations"), list):
        categories = payload.get("categories", [])
        if not isinstance(categories, list):
            raise HTTPException(422, detail="Invalid annotation JSON")
        names = {str(entry["id"]): entry.get("name") for entry in categories
                 if isinstance(entry, dict) and "id" in entry}
        for annotation in payload["annotations"]:
            if not isinstance(annotation, dict):
                raise HTTPException(422, detail="Invalid annotation JSON")
            records.append({**annotation, "label_id": str(annotation.get("id", "")),
                            "category": names.get(str(annotation.get("category_id")),
                                                  annotation.get("category")),
                            "item_id": str(annotation.get("image_id", ""))})
    elif isinstance(payload, dict) and isinstance(payload.get("records"), list):
        records = payload["records"]
    elif isinstance(payload, list):
        for task in payload:
            if isinstance(task, dict) and isinstance(task.get("annotations"), list):
                data = task.get("data", {})
                if not isinstance(data, dict):
                    raise HTTPException(422, detail="Invalid annotation JSON")
                for annotation in task["annotations"]:
                    if not isinstance(annotation, dict):
                        raise HTTPException(422, detail="Invalid annotation JSON")
                    category = annotation.get("category")
                    results = annotation.get("result", [])
                    if not isinstance(results, list):
                        raise HTTPException(422, detail="Invalid annotation JSON")
                    for result in results:
                        if isinstance(result, dict) and isinstance(result.get("value"), dict):
                            value = result["value"]
                            for field in ("choices", "labels", "rectanglelabels"):
                                choices = value.get(field)
                                if isinstance(choices, list) and choices:
                                    category = choices[0]
                                    break
                    records.append({**data, **annotation,
                                    "label_id": f"{task.get('id', '')}:{annotation.get('id', '')}",
                                    "category": category,
                                    "annotator_id": annotation.get("completed_by")})
            else:
                records.append(task)
    else:
        raise HTTPException(422, detail="Invalid annotation JSON")
    if any(not isinstance(record, dict) for record in records):
        raise HTTPException(422, detail="Invalid annotation JSON")
    return records
