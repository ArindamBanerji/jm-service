"""Summarize CSV load evidence without treating missing data as a pass."""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


def percentile(values: Iterable[float], quantile: float) -> float | None:
    ordered = sorted(values)
    if not ordered:
        return None
    if not 0 <= quantile <= 1:
        raise ValueError("quantile must be in [0, 1]")
    position = (len(ordered) - 1) * quantile
    low = int(position)
    fraction = position - low
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] * (1 - fraction) + ordered[high] * fraction


def _latencies(rows: list[dict[str, str]], kind: str) -> dict[str, float | None]:
    values = [float(row["latency_ms"]) for row in rows
              if row.get("request_type") == kind and row.get("latency_ms") and
              200 <= int(row.get("status_code") or 0) < 300]
    return {"p50": percentile(values, 0.50), "p95": percentile(values, 0.95),
            "p99": percentile(values, 0.99), "max": max(values) if values else None}


def reconcile(rows: list[dict[str, str]], summary: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Compare committed score receipts with usage; outbox needs read-only DB evidence."""
    result: dict[str, dict[str, Any]] = {}
    for tenant_id, snapshot in summary.get("tenants", {}).items():
        if snapshot.get("plan") != "builder":
            continue
        issued = sum(row.get("tenant_id") == tenant_id and row.get("request_type") == "score"
                     and row.get("status_code") == "201" for row in rows)
        start, end = snapshot.get("start_scored"), snapshot.get("end_scored")
        usage_delta = end - start if isinstance(start, int) and isinstance(end, int) else None
        outbox_delta = snapshot.get("outbox_delta")
        status = ("PASS" if issued == usage_delta == outbox_delta else "FAIL") if isinstance(outbox_delta, int) and usage_delta is not None else "UNVERIFIED"
        result[tenant_id] = {"status": status, "score_receipts": issued,
                             "usage_delta": usage_delta, "outbox_delta": outbox_delta}
    return result


def analyze(path: Path, summary: dict[str, Any] | None = None) -> dict[str, Any]:
    with path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    if not rows:
        raise ValueError("CSV contains no request rows")
    recorded = summary or {}
    duration = recorded.get("duration_seconds")
    if duration is None:
        stamps = [int(row["timestamp_ms"]) for row in rows]
        duration = max((max(stamps) - min(stamps)) / 1000, 0.001)
    errors = Counter(row.get("status_code") or "connection" for row in rows
                     if not 200 <= int(row.get("status_code") or 0) < 300)
    nonquota = sum(count for status, count in errors.items() if status != "402")
    latency = {kind: _latencies(rows, kind) for kind in ("score", "verify", "read")}
    lag = [float(row["webhook_delivery_lag_ms"]) for row in rows
           if row.get("webhook_delivery_lag_ms")]
    meter = reconcile(rows, recorded)

    def threshold(value: float | None, limit: float) -> str:
        return "UNVERIFIED" if value is None else "PASS" if value < limit else "FAIL"

    checks = {
        "score_p50_lt_75ms": threshold(latency["score"]["p50"], 75),
        "score_p95_lt_150ms": threshold(latency["score"]["p95"], 150),
        "score_p99_lt_300ms": threshold(latency["score"]["p99"], 300),
        "verify_p95_lt_250ms": threshold(latency["verify"]["p95"], 250),
        "nonquota_error_rate_zero": "PASS" if nonquota == 0 else "FAIL",
        "meter_reconciliation": ("UNVERIFIED" if not meter or any(item["status"] == "UNVERIFIED" for item in meter.values())
                                  else "PASS" if all(item["status"] == "PASS" for item in meter.values()) else "FAIL"),
    }
    return {"rows": len(rows), "duration_seconds": duration, "throughput_rps": len(rows) / duration,
            "latency_ms": latency, "errors": dict(errors), "webhook_delivery_lag_ms": {
                "p50": percentile(lag, 0.50), "p95": percentile(lag, 0.95)},
            "reconciliation": meter, "checks": checks}


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze a jm-service load CSV")
    parser.add_argument("csv", type=Path)
    arguments = parser.parse_args()
    sidecar = arguments.csv.with_suffix(".summary.json")
    summary = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else {}
    print(json.dumps(analyze(arguments.csv, summary), indent=2))


if __name__ == "__main__":
    main()
