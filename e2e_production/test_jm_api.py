"""Live JM space, score, verify, gate, JEV, and usage smoke test."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graph_attention_engine.hosted import JMClient
from e2e_production.harness import E2EHarness


def main() -> int:
    h = E2EHarness("JM API Round-Trip")
    h.run_header()
    api_key = os.environ.get("JM_API_KEY")
    if not api_key:
        h.log("JM API key", "FAIL", "JM_API_KEY is required")
        h.summary()
        h.close()
        return 1

    created_space_id: str | None = None
    try:
        h.run_section("Health")
        response = h.jm_get("/health")
        h.assert_status("JM health", response, 200)
        if response.status_code == 200:
            h.assert_field("JM status", response.json(), "status", "ok")

        with JMClient(api_key=api_key, base_url=h.jm_url) as client:
            h.run_section("Spaces")
            spaces = client.list_spaces().items
            h.log("List spaces", "PASS", f"{len(spaces)} found")
            wanted = os.environ.get("JM_E2E_SPACE_ID")
            if wanted:
                matches = [space for space in spaces if str(space.id) == wanted]
                if not matches:
                    h.log("Test space", "FAIL", "JM_E2E_SPACE_ID not found")
                    return 1
                space = matches[0]
            else:
                reported = [space for space in spaces if space.config.evidence_policy == "reported"]
                if not reported:
                    if spaces:
                        h.log("Test space", "FAIL", "a reported-evidence space is required")
                        return 1
                    space = client.create_space(f"api-e2e-{uuid4().hex[:8]}", ["test"],
                                                ["accept", "decline"], ["signal"])
                    created_space_id = str(space.id)
                    h.log("Temporary space created", "PASS")
                else:
                    space = reported[0]
            if space.config.evidence_policy != "reported":
                h.log("Evidence policy", "FAIL", "test space must use reported evidence")
                return 1

            h.run_section("Score and verify")
            factors = {name: 0.5 for name in space.config.factors}
            before = client.usage()
            score = client.score(space.id, space.config.categories[0], factors,
                                 {"reference_id": f"api-e2e-{uuid4().hex[:8]}"})
            h.log("Score", "PASS", f"receipt {str(score.receipt_id)[:8]}")
            verify = client.verify(space.id, score.receipt_id, f"e2e-{uuid4().hex}",
                                   datetime.now(timezone.utc), score.action, factors=factors)
            h.assert_field("Verify verdict", {"verdict": verify.verdict}, "verdict", "CONFIRM")
            h.assert_field("Evidence source", {"source": verify.evidence_source}, "source", "reported")

            h.run_section("Gate, JEV, and usage")
            gate = client.gate(space.id)
            h.log("Gate", "PASS" if gate.categories else "FAIL",
                  f"{len(gate.categories)} categories")
            jev = client.jev(space.id)
            h.log("JEV", "PASS", f"scored={jev.scored}, paired={jev.paired}")
            usage = client.usage()
            h.assert_field("Score counted", {"delta": usage.scored - before.scored}, "delta", 1)
            h.assert_field("Verify counted", {"delta": usage.verified - before.verified}, "delta", 1)
    except Exception as exc:
        h.log("JM API round-trip", "FAIL", type(exc).__name__)
    finally:
        if created_space_id:
            try:
                h.assert_status("Delete temporary space", h.jm_delete(f"/v1/spaces/{created_space_id}"), 204)
            except Exception as exc:
                h.log("Delete temporary space", "FAIL", type(exc).__name__)
        h.summary()
        h.close()
    return h.exit_code()


if __name__ == "__main__":
    sys.exit(main())
