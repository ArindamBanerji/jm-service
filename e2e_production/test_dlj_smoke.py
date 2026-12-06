"""Read-only live DLJ and co-hosted JM availability checks."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from e2e_production.harness import E2EHarness


def main() -> int:
    h = E2EHarness("DLJ Smoke Test")
    h.run_header()
    try:
        h.run_section("DLJ health")
        response = h.dlj_get("/v1/health")
        if h.assert_status("DLJ health", response, 200):
            h.log("DLJ status", "PASS" if response.json().get("status") in {"healthy", "degraded"}
                  else "FAIL")

        h.run_section("Co-hosted JM health")
        response = h.jm_get("/health")
        if h.assert_status("JM health", response, 200):
            h.assert_field("JM status", response.json(), "status", "ok")

        h.run_section("DLJ frontend")
        h.assert_status("Frontend", h.dlj_get("/"), 200)

        h.run_section("Label health route")
        # The current router exposes POST /analyze, not GET /status.
        # Inspect its live OpenAPI contract without uploading production data.
        schema = h.dlj_get("/openapi.json")
        if h.assert_status("OpenAPI schema", schema, 200):
            methods = schema.json().get("paths", {}).get("/v1/label-health/analyze", {})
            h.log("Label health analyze mounted", "PASS" if "post" in methods else "FAIL")
    except Exception as exc:
        h.log("DLJ smoke", "FAIL", type(exc).__name__)
    finally:
        h.summary()
        h.close()
    return h.exit_code()


if __name__ == "__main__":
    sys.exit(main())
