"""Resolve receipt-bound outcomes from a customer adapter or a sandbox fixture."""
from __future__ import annotations

from functools import lru_cache
import json
import os
import sys
from datetime import timedelta, timezone, datetime
from pathlib import Path
from typing import cast
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import HTTPException
from jm_hosted._typing import Request
from pydantic import AwareDatetime, TypeAdapter, ValidationError

from jm_hosted.models import EvidencePolicy, EvidenceSource, Name, Opaque, VerifyIn, Wire
from jm_hosted.scoring.oracle import Decision, EvidenceState, TrustedEvidence


class _FixtureRecord(Wire):
    tenant_id: Name
    space_id: UUID
    receipt_id: UUID
    reference_id: Opaque
    oracle_policy: Name
    evidence_id: Name
    observed_at: AwareDatetime
    executed_action: Name
    state: EvidenceState
    successful_action: Name | None = None


_fixture_records: TypeAdapter[list[_FixtureRecord]] = TypeAdapter(list[_FixtureRecord])


def _file_evidence(path: str, decision: Decision, policy: str, payload: VerifyIn) -> TrustedEvidence:
    try:
        records = _fixture_records.validate_json(Path(path).read_bytes(), strict=True)
    except (OSError, ValidationError):
        raise HTTPException(503, "Sandbox evidence file unavailable or invalid") from None
    matches = [r for r in records if r.tenant_id == decision.tenant and r.space_id == decision.space_id
               and r.receipt_id == decision.receipt_id and r.reference_id == decision.reference_id
               and r.oracle_policy == policy and r.evidence_id == payload.evidence_id]
    if not matches:
        raise HTTPException(404, "Evidence not found")
    if len(matches) != 1:
        raise HTTPException(503, "Duplicate sandbox evidence")
    record = matches[0]
    if ((record.state == "success" and record.successful_action != record.executed_action)
            or (record.state != "success" and record.successful_action is not None)):
        raise HTTPException(503, "Invalid sandbox evidence outcome")
    if record.executed_action != payload.executed_action or record.observed_at != payload.observed_at:
        raise HTTPException(422, "Action or observation time differs from sandbox evidence")
    return TrustedEvidence(record.tenant_id, record.receipt_id, record.reference_id, record.evidence_id,
                           record.observed_at, record.state, record.successful_action)


@lru_cache(maxsize=1)
def _registry(raw: str) -> dict[str, dict[str, dict[str, str]]]:
    registry = json.loads(raw)
    if not isinstance(registry, dict):
        raise ValueError("Invalid evidence registry")
    return registry


@lru_cache(maxsize=256)
def _decode_key(encoded: str) -> Ed25519PublicKey:
    return Ed25519PublicKey.from_public_bytes(bytes.fromhex(encoded))


def _public_key(tenant: str, policy: str, key_id: str) -> Ed25519PublicKey:
    try:
        registry = _registry(os.environ.get("JM_EVIDENCE_PUBLIC_KEYS", ""))
        policy_keys = registry[tenant][policy]
    except (ValueError, TypeError, KeyError):
        raise HTTPException(503, "Evidence verification keys unavailable") from None
    if not isinstance(policy_keys, dict):
        raise HTTPException(503, "Evidence verification keys unavailable")
    if key_id not in policy_keys:
        raise HTTPException(422, "Unrecognized evidence key")
    try:
        return _decode_key(policy_keys[key_id])
    except (ValueError, TypeError):
        raise HTTPException(503, "Evidence verification key invalid") from None


def require_quality_producer(tenant: str, policy: str) -> None:
    """An enabled space needs a provisioned measurement signer for its oracle policy."""
    try:
        keys = _registry(os.environ.get("JM_EVIDENCE_PUBLIC_KEYS", "{}"))[tenant][policy]
        if isinstance(keys, dict) and keys:
            for encoded in keys.values():
                _decode_key(encoded)
            return
    except (KeyError, TypeError, ValueError):
        pass
    raise HTTPException(422, "Configure a trusted measurement source for this oracle policy")


def resolve_evidence(request: Request, decision: Decision, policy: str,
                     payload: VerifyIn, evidence_policy: EvidencePolicy) -> tuple[TrustedEvidence, EvidenceSource]:
    debug = os.environ.get("JM_VERIFY_DEBUG", "").lower() in ("1", "true")
    if debug:
        print(f"[VD] resolve receipt={decision.receipt_id} input={payload.observed_at!r}", file=sys.stderr, flush=True)
    if payload.observed_at > datetime.now(timezone.utc) + timedelta(hours=24):
        if debug:
            print(f"[VD] resolve receipt={decision.receipt_id} rejected=future_over_24h", file=sys.stderr, flush=True)
        raise HTTPException(422, "Observation time is invalid")
    envelope = payload.signed_evidence
    if envelope is None:
        if payload.outcome_quality is not None:
            raise HTTPException(422, "Measured quality requires signed evidence")
        if evidence_policy == "attested_only":
            raise HTTPException(422, "Signed evidence required")
        environment = request.app.state.settings.jm_env
        if environment == "sandbox":
            path = os.environ.get("JM_SANDBOX_EVIDENCE_FILE")
            if path:
                if debug:
                    print(f"[VD] resolve receipt={decision.receipt_id} time_from=sandbox_file", file=sys.stderr, flush=True)
                return _file_evidence(path, decision, policy, payload), "reported"
        if environment in {"development", "sandbox"}:
            fixture = cast(TrustedEvidence | None, request.app.state.evidence.get(
                (decision.tenant, decision.receipt_id, payload.evidence_id)))
            if fixture is not None:
                if debug:
                    print(f"[VD] resolve receipt={decision.receipt_id} time_from=fixture observed_at={fixture.observed_at!r}",
                          file=sys.stderr, flush=True)
                if fixture.evidence_id != payload.evidence_id:
                    raise HTTPException(422, "Fixture evidence ID mismatch")
                return fixture, "reported"
        if debug:
            print(f"[VD] resolve receipt={decision.receipt_id} time_from=payload", file=sys.stderr, flush=True)
        return TrustedEvidence(decision.tenant, decision.receipt_id, decision.reference_id,
                               payload.evidence_id, payload.observed_at, "success",
                               payload.executed_action), "reported"

    try:
        observed_at = payload.observed_at.astimezone(timezone.utc)
    except OverflowError:
        if debug:
            print(f"[VD] resolve receipt={decision.receipt_id} rejected=utc_overflow", file=sys.stderr, flush=True)
        raise HTTPException(422, "Observation time is invalid") from None
    if debug:
        print(f"[VD] resolve receipt={decision.receipt_id} time_from=signed_payload utc={observed_at!r}",
              file=sys.stderr, flush=True)
    claims: dict[str, object] = {
        "protocol": "jm-evidence-v1",
        "key_id": envelope.key_id,
        "tenant_id": decision.tenant,
        "space_id": str(decision.space_id),
        "receipt_id": str(decision.receipt_id),
        "reference_id": decision.reference_id,
        "oracle_policy": policy,
        "evidence_id": payload.evidence_id,
        "observed_at": observed_at.isoformat(timespec="microseconds"),
        "executed_action": payload.executed_action,
        "state": envelope.state,
        "successful_action": envelope.successful_action,
    }
    if payload.outcome_quality is not None:
        claims.update(outcome_schema="quality_v1", outcome_quality=payload.outcome_quality)
    message = json.dumps(claims, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    key = _public_key(decision.tenant, policy, envelope.key_id)
    try:
        key.verify(bytes.fromhex(envelope.signature), message)
    except InvalidSignature:
        raise HTTPException(422, "Invalid evidence signature") from None
    if (envelope.state == "success") != (envelope.successful_action is not None):
        raise HTTPException(422, "Inconsistent evidence outcome")
    return TrustedEvidence(decision.tenant, decision.receipt_id, decision.reference_id,
                           payload.evidence_id, observed_at, envelope.state, envelope.successful_action), "attested"
