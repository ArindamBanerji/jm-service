"""Capture the dashboard at the supported responsive widths and themes.

The script uses the real in-memory FastAPI application and the built dashboard
bundle. It deliberately keeps all seed data local so the screenshots are
repeatable and cannot call an external service.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, cast
from uuid import UUID, uuid4

import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

from jm_hosted.main import create_app
from jm_hosted.scoring.graduation import GraduationLedger


ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = ROOT / "screenshots"
HOST = "127.0.0.1"
PORT = 8765
HEADERS = {"X-API-Key": "demo-owner-a"}


def _seed(app: Any) -> str:
    app.state.entity_feature_tenants.add("tenant-a")
    with TestClient(app) as client:
        space_response = client.post("/v1/spaces", headers=HEADERS, json={
            "name": "Operations QA", "categories": ["routine", "urgent", "followup"],
            "actions": ["accept", "reject"], "factors": ["risk", "urgency"],
            "oracle_policy": "fixture",
        })
        space_response.raise_for_status()
        space_id = space_response.json()["id"]
        for index in range(20):
            category = ["routine", "urgent", "followup"][index % 3]
            scored = client.post(
                f"/v1/spaces/{space_id}/score",
                headers={**HEADERS, "Idempotency-Key": str(uuid4())},
                json={"reference": {"reference_id": f"qa-case-{index}"},
                      "category": category,
                      "factors": {"risk": 0.25 + (index % 4) / 10, "urgency": 0.4}},
            )
            scored.raise_for_status()
            score = scored.json()
            verified = client.post(
                f"/v1/spaces/{space_id}/verify", headers=HEADERS,
                json={"receipt_id": score["receipt_id"], "evidence_id": f"qa-evidence-{index}",
                      "observed_at": datetime.now(timezone.utc).isoformat(),
                      "executed_action": score["action"]},
            )
            verified.raise_for_status()

        for name, entity_type in (("Northwind Account", "customer"), ("Summit Initiative", "initiative")):
            entity = client.post("/v1/entities", headers=HEADERS, json={
                "entity_type": entity_type, "display_name": name,
                "state": {"region": "west", "tier": "priority"}, "space_id": space_id,
            })
            entity.raise_for_status()

        # One durable closure keeps the screenshot representative of a real
        # operational state while the other categories remain visible.
        app.state.regime_closed.add(("tenant-a", UUID(space_id), "urgent"))
        ledger = GraduationLedger()
        ledger.record_transition("tenant-a", UUID(space_id), "routine", "SHADOW", "PROPOSE",
                                 {"verified_count": 20, "correct_count": 18,
                                  "accuracy": 0.9, "conservation_check": "OPEN"},
                                 "threshold_met")
        app.state.graduation_ledgers[("tenant-a", UUID(space_id))] = ledger

        # Populate the feedback view with one review item without changing the
        # scorer's conservation behavior.
        config = client.put(f"/v1/spaces/{space_id}/feedback/config", headers=HEADERS,
                            json={"enabled": True, "min_feedback_before_update": 1})
        config.raise_for_status()
        correction_score = client.post(
            f"/v1/spaces/{space_id}/score", headers={**HEADERS, "Idempotency-Key": str(uuid4())},
            json={"reference": {"reference_id": "qa-feedback"}, "category": "routine",
                  "factors": {"risk": 0.8, "urgency": 0.7}},
        )
        correction_score.raise_for_status()
        score = correction_score.json()
        client.post(f"/v1/spaces/{space_id}/feedback", headers=HEADERS,
                    json={"receipt_id": score["receipt_id"],
                          "correct_action": "reject" if score["action"] == "accept" else "accept"}).raise_for_status()

        # Exercise connector initialization so the dashboard shows all three
        # registered providers in mock mode with stable zero-error metrics.
        connectors = client.get("/v1/dashboard/connectors", headers=HEADERS)
        connectors.raise_for_status()
    return space_id


def main() -> None:
    SCREENSHOTS.mkdir(exist_ok=True)
    app = create_app(in_memory=True)
    # The dashboard is mounted at /jm in the combined deployment. Add the
    # judgment route alias so the standalone screenshot server matches that
    # public path.
    from jm_hosted.routers import judgment
    app.include_router(judgment.router, prefix="/jm/v1")
    _seed(app)
    config = uvicorn.Config(app, host=HOST, port=PORT, log_level="warning", lifespan="on")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            import urllib.request
            urllib.request.urlopen(f"http://{HOST}:{PORT}/jm/dashboard/", timeout=1)
            break
        except Exception:
            time.sleep(0.1)
    else:
        raise RuntimeError("Dashboard server did not start")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        for tab, hash_name in (("overview", "overview"), ("entities", "entities"), ("connectors", "connectors")):
            for width in (375, 768, 1440):
                for theme in ("light", "dark"):
                    page = browser.new_page(viewport={"width": width, "height": 900},
                                            color_scheme=cast(Literal["light", "dark"], theme))
                    page.add_init_script("localStorage.setItem('jm_api_key', 'demo-owner-a');")
                    page.goto(f"http://{HOST}:{PORT}/jm/dashboard/#{hash_name}", wait_until="networkidle")
                    if theme == "dark":
                        page.get_by_role("button", name="Dark mode").click()
                    page.wait_for_timeout(150)
                    page.screenshot(path=str(SCREENSHOTS / f"{tab}_{width}_{theme}.png"), full_page=True)
                    page.close()
        browser.close()
    server.should_exit = True
    thread.join(timeout=5)

    captures = sorted(SCREENSHOTS.glob("*.png"))
    if len(captures) != 18 or any(path.stat().st_size == 0 for path in captures):
        raise RuntimeError(f"Expected 18 non-empty screenshots, found {len(captures)}")
    print(f"Captured {len(captures)} screenshots in {SCREENSHOTS}")


if __name__ == "__main__":
    main()
