"""One admission boundary for every extractor. Only owner envelopes supply bindings."""

from __future__ import annotations

import asyncio
from collections import Counter
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException

from jm_hosted.middleware.errors import RateLimited
from jm_hosted.scoring import expertise_extraction as extraction
from jm_hosted.scoring.external_adapters import Plugin
from jm_hosted.scoring.extractor_adapters import ExtractorProtocol
from jm_hosted.scoring.expertise_geometry import Calibration, geometry_version, probe
from jm_hosted.storage.expertise_intake import Intake, digest


class ValidationPipeline:
    @staticmethod
    async def extract(
        adapter: ExtractorProtocol,
        source: extraction.ScanInput,
        units: list[extraction.Row | extraction.Turn],
        factors: list[str],
        bundle: extraction.Bundle | None,
        timeout: float,
    ) -> list[extraction.UnitInput]:
        if not adapter.supports(source.input.kind):
            raise HTTPException(422, "Unsupported extractor format")
        names = {f.casefold() for f in factors} | set(bundle.aliases if bundle else {})
        inputs = [extraction.evidence(unit, names) for unit in units]
        if adapter.info.kind != "deterministic":
            if (
                bundle is None
                or not bundle.provider_region
                or bundle.provider_region != adapter.region
                or bundle.provider_retention_days != 0
                or adapter.retention_days != 0
            ):
                raise HTTPException(403, "Provider is not approved")
            # A provider may omit supported values, but cannot repair invalid source evidence.
            for i, unit in enumerate(inputs):
                values, reason = extraction.normalize(unit, factors, bundle.aliases)
                if not values:
                    inputs[i] = extraction.UnitInput(
                        unit.binding, (), unit.reason or reason
                    )
        if isinstance(adapter, Plugin):
            adapter.factors = tuple(factors)
            adapter.source = [
                (unit.text if isinstance(unit, extraction.Turn) else
                 [{"name": f.name, "value": f.value, "unit": f.unit} for f in supported.fields])
                for unit, supported in zip(units, inputs, strict=True)
            ]
            timeout = adapter.timeout_seconds * (2 if adapter.info.kind == "llm" else 1)
        rows = tuple(unit.fields for unit in inputs)
        try:
            result = await asyncio.wait_for(adapter.extract(rows), timeout)
            if len(result) != len(rows):
                raise ValueError
            checked: list[extraction.UnitInput] = []
            for unit, fields in zip(inputs, result, strict=True):
                if (
                    not isinstance(fields, tuple)
                    or len(fields) > len(unit.fields)
                    or any(f not in unit.fields for f in fields)
                ):
                    raise ValueError
                index = len(checked)
                cap = adapter.confidence[index] if isinstance(adapter, Plugin) and adapter.confidence else 1.0
                uniform = isinstance(adapter, Plugin) and bool(adapter.uniform) and adapter.uniform[index]
                checked.append(extraction.UnitInput(unit.binding, fields, unit.reason, cap, uniform))
            return checked
        except RateLimited:
            raise
        except Exception:
            raise HTTPException(
                503, "Extraction unavailable", headers={"Retry-After": "15"}
            ) from None

    @staticmethod
    async def admit(
        tx: Intake,
        source: extraction.ScanInput,
        units: list[extraction.UnitInput],
        bundle: extraction.Bundle | None,
        row: dict[str, Any],
    ) -> dict[str, Any]:
        if bundle and not bundle.compatible(tx.tenant, tx.space, source):
            bundle = None
        cfg = tx.space.config
        items: list[dict[str, Any]] = []
        calibrated: dict[str, float] = (
            {k: v for k, v in bundle.confidence.items()} if bundle else {}
        )
        for index, unit in enumerate(units):
            factors, feature = extraction.normalize(
                unit, cfg.factors, bundle.aliases if bundle else {}
            )
            eid, cat = unit.binding.entity_id, unit.binding.category
            detail = unit.reason or (feature if not factors else None)
            if not eid or cat not in cfg.categories:
                detail = "ambiguous_entity"

            confidence = min(unit.confidence_cap, calibrated.get(feature, 0.0)) if not detail else 0.0
            items.append(
                dict(
                    candidate_id=str(uuid4()),
                    locator=index,
                    entity_id=str(eid) if eid else None,
                    category=cat if cat in cfg.categories else None,
                    confidence=confidence,
                    uniform_values=unit.uniform_values,
                    field_reason=detail,
                    factors=factors,
                    distance=None,
                    radius=None,
                    eligibility=None,
                )
            )
        mean = sum(i["confidence"] for i in items) / len(items)
        counts: Counter[str] = Counter()
        for item in items:
            cat = item["category"]
            reason = item["field_reason"]
            if bundle and mean < tx.policy.confidence_floor:
                reason = "source_quality"
            if not reason:
                evidence = await tx.evidence(UUID(item["entity_id"]))
                state = evidence.state if evidence else "unregistered"
                item["eligibility"] = state
                if state != "cold":
                    reason = {
                        "established": "established_entity",
                        "unregistered": "ambiguous_entity",
                    }.get(state, state)
            if not reason and (bundle is None or cat not in bundle.radius):
                reason = "uncalibrated"
            if not reason and item["confidence"] < tx.policy.confidence_floor:
                reason = "low_confidence"
            if not reason and bundle:
                try:
                    key = await tx.snapshot_key(
                        UUID(item["entity_id"]), cat, item["factors"]
                    )
                except HTTPException as exc:
                    if exc.status_code != 422:
                        raise
                    key = None
                if key is None:
                    reason = "factor_map_conflict"
                else:
                    cal = Calibration(
                        geometry_version(tx.space, tx.tenant, cat),
                        bundle.radius[cat],
                        bundle.version,
                    )
                    preview = await probe(
                        tx.session,
                        tx.request,
                        tx.tenant,
                        tx.space,
                        cat,
                        item["factors"],
                        cal,
                    )
                    item.update(
                        snapshot=key[0],
                        dependencies=key[1],
                        radius=cal.radius,
                        distance=preview.distance,
                        ranked=[r.model_dump(mode="json") for r in preview.ranked],
                    )
                    reason = "eligible" if preview.admitted else "outside_radius"
            item["reason"] = reason
            counts[reason] += 1
        return dict(
            scan_id=row["id"],
            expires_at=row["expires_at"].isoformat(),
            policy_version=tx.policy.revision,
            scorer_revision=tx.space.revision,
            extractor_version=source.extractor,
            source_kind=source.source_kind,
            source_ref=str(source.source_ref),
            source_version=source.source_version,
            input_kind=source.input.kind,
            calibration_version=bundle.version if bundle else None,
            calibration_digest=digest(bundle.calibration_record()) if bundle else None,
            segments_total=len(items),
            eligible_segments=counts["eligible"],
            eligible_entities=len(
                {i["entity_id"] for i in items if i["reason"] == "eligible"}
            ),
            distinct_subjects=len({i["entity_id"] for i in items if i["entity_id"]}),
            ingested=0,
            mean_confidence=mean,
            reason_counts=dict(counts),
            items=items,
        )
