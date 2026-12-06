"""Live JM tier override, quota, scoring, and restoration smoke test."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graph_attention_engine.hosted import JMClient
from e2e_production.harness import E2EHarness


class _Abort(Exception):
    """Stop dependent checks after a recorded failure, then restore the tier."""


def main() -> int:
    h = E2EHarness("JM Billing Round-Trip")
    h.run_header()
    api_key = os.environ.get("JM_API_KEY")
    operator_token = os.environ.get("OPERATOR_TOKEN")
    if not api_key or not operator_token:
        h.log("Credentials", "FAIL", "JM_API_KEY and OPERATOR_TOKEN are required")
        h.summary()
        h.close()
        return 1

    initial_plan: str | None = None
    tenant_id: str | None = None
    changed = False
    created_space_id: str | None = None
    with JMClient(api_key=api_key, base_url=h.jm_url) as client:
        try:
            h.run_section("Baseline")
            before = client.usage()
            initial_plan = before.plan
            response = h.jm_get("/v1/usage")
            if not h.assert_status("Usage with tenant ID", response, 200):
                raise _Abort
            tenant_id = response.json().get("tenant_id")
            if not tenant_id:
                h.log("Tenant ID", "FAIL", "missing from usage response")
                raise _Abort
            expected = os.environ.get("JM_E2E_TENANT_ID")
            if expected and tenant_id != expected:
                h.log("Tenant ID guard", "FAIL", "API key belongs to another tenant")
                raise _Abort
            h.log("Baseline plan", "PASS", initial_plan)

            h.run_section("Override to Pro")
            response = h.jm_operator_post("/v1/admin/set-tier", {"tenant_id": tenant_id, "plan": "pro"})
            if not h.assert_status("Set Pro", response, 200):
                raise _Abort
            changed = True
            h.assert_field("New plan", response.json(), "plan", "pro")
            h.assert_field("Previous plan", response.json(), "previous_plan", initial_plan)
            pro = client.usage()
            h.assert_field("Pro plan visible", {"plan": pro.plan}, "plan", "pro")
            h.assert_field("Pro quota", {"quota": pro.quota}, "quota", 50_000)

            h.run_section("Score on Pro")
            spaces = client.list_spaces().items
            if not spaces:
                space = client.create_space(f"billing-e2e-{uuid4().hex[:8]}", ["test"],
                                            ["accept", "decline"], ["signal"])
                created_space_id = str(space.id)
                h.log("Temporary space created", "PASS")
            else:
                space = spaces[0]
            scored = 0
            for _ in range(5):
                result = client.score(space.id, space.config.categories[0],
                                      {name: 0.5 for name in space.config.factors},
                                      {"reference_id": f"billing-e2e-{uuid4().hex[:8]}"})
                if result.receipt_id:
                    scored += 1
            h.assert_field("Five scores accepted", {"scored": scored}, "scored", 5)
            after = client.usage()
            h.assert_field("Usage increased", {"delta": after.scored - pro.scored}, "delta", 5)
        except _Abort:
            pass
        except Exception as exc:
            h.log("Billing round-trip", "FAIL", type(exc).__name__)
        finally:
            if created_space_id:
                try:
                    h.assert_status("Delete temporary space", h.jm_delete(f"/v1/spaces/{created_space_id}"), 204)
                except Exception as exc:
                    h.log("Delete temporary space", "FAIL", type(exc).__name__)
            if changed and tenant_id and initial_plan:
                h.run_section("Restore original tier")
                try:
                    response = h.jm_operator_post("/v1/admin/set-tier",
                                                  {"tenant_id": tenant_id, "plan": initial_plan})
                    if h.assert_status("Restore tier", response, 200):
                        h.assert_field("Restored plan", {"plan": client.usage().plan},
                                       "plan", initial_plan)
                except Exception as exc:
                    h.log("Restore tier", "FAIL", type(exc).__name__)
    h.summary()
    h.close()
    return h.exit_code()


if __name__ == "__main__":
    sys.exit(main())
