"""Run Enterprise Brain fixture workflows against a combined or standalone JM service."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib
import json
from pathlib import Path
import sys
from time import monotonic

import httpx

from fixtures.common import Api, CODES, Data, DemoError, Scenario, arguments

ERRORS = (DemoError, httpx.HTTPError, ValueError, KeyError, OSError)


def run(base: str, key: str | None, codes: list[str], *, email: str | None = None, cleanup: bool = False,
        screenshots: Path | None = None, dispatch_phase: str = "full") -> Data:
    start = monotonic()
    results: Data = {}
    report: Data = {"run_at": datetime.now(timezone.utc).isoformat(), "base_url": base, "scenarios": results}
    api = None
    try:
        api = Api(base, key, email)
        report["issuance_calendar"] = api.calendar
        for code in codes:
            tick = monotonic()
            case = Scenario(api, code)
            result = results[code] = case.report
            result["status"] = "fail"
            try:
                scenario = importlib.import_module("fixtures.seed_" + code)
                result["seed_ids"] = scenario.seed(case, dispatch_phase)
                if code == "eb06" and dispatch_phase == "baseline":
                    result["status"] = "baseline_only"
                else:
                    scenario.workflow(case)
                    if screenshots is not None:
                        from scenario_screenshots import capture
                        result["screenshots"] = capture(case, screenshots)
                    result["status"] = "pass"
            except ERRORS as exc:
                result["error"] = str(exc)
            finally:
                if cleanup:
                    try:
                        case.cleanup()
                        result["cleaned_up"] = True
                    except ERRORS as exc:
                        result.update(status="fail", cleanup_error=str(exc))
                result["duration_seconds"] = round(monotonic() - tick, 3)
    except ERRORS as exc:
        for code in codes:
            if code not in results:
                results[code] = {"status": "fail", "error": str(exc), "spaces": {}, "duration_seconds": 0}
    finally:
        if api:
            api.http.close()
    report["summary"] = {"passed": sum(r["status"] == "pass" for r in results.values()),
                         "failed": sum(r["status"] == "fail" for r in results.values()),
                         "baseline_only": sum(r["status"] == "baseline_only" for r in results.values()),
                         "total_duration": round(monotonic() - start, 3)}
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    arguments(parser)
    parser.add_argument("--scenarios", default=",".join(CODES))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--screenshots", action="store_true")
    parser.add_argument("--cleanup", action="store_true")
    parser.add_argument("--dispatch-phase", choices=["full", "baseline", "recent"], default="full")
    args = parser.parse_args()
    codes = list(dict.fromkeys(c.strip().lower() for c in args.scenarios.split(",")))
    if set(codes) - set(CODES):
        parser.error("Select one or more of " + ", ".join(CODES))
    if args.cleanup and args.dispatch_phase == "baseline" and "eb06" in codes:
        parser.error("Keep the baseline space for the recent dispatch phase.")
    report = run(args.base, args.api_key, codes, email=args.email, cleanup=args.cleanup,
                 screenshots=Path("scenario_screenshots") if args.screenshots else None,
                 dispatch_phase=args.dispatch_phase)
    encoded = json.dumps(report, indent=2, allow_nan=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded + "\n", encoding="utf-8")
        print(json.dumps(report["summary"]))
    else:
        print(encoded)
    return int(report["summary"]["failed"] > 0)


if __name__ == "__main__":
    sys.exit(main())
