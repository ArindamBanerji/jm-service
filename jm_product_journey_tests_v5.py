"""
JM Enterprise Brain — Product UI & User Journey Tests v5
Proper React SPA handling: wait_for_selector on every page load.
"""
import json, sys
from datetime import datetime
from playwright.sync_api import sync_playwright

BASE = "https://dlj.dakshineshwari.net/jm/brain/"
API_BASE = "https://dlj.dakshineshwari.net/jm"
DEMO_KEY = "jm_sk_TOrKxCwVN8fOCo9r0492sm3uzbq238V4bN0WqP1wV5w"
REACT_MARKER = "text=Enterprise Brain"
RESULTS = []

def record(name, passed, detail=""):
    RESULTS.append({"name": name, "status": "PASS" if passed else "FAIL", "detail": detail})
    print(f"  {chr(10003) if passed else chr(10007)} {name}" + (f" - {detail}" if detail and not passed else ""))

def wait_for_react(page):
    """Wait for React SPA to hydrate by checking for known content."""
    page.wait_for_selector(REACT_MARKER, timeout=10000)

def run_tests():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # === STAGE 1: DISCOVERY ===
        print("\n" + "=" * 60)
        print("STAGE 1: DISCOVERY")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(BASE, wait_until="networkidle", timeout=30000)
        try:
            wait_for_react(page)
        except Exception:
            record("D00-react-hydration", False, "React did not render")
            page.close()
            browser.close()
            return

        body = page.text_content("body") or ""

        record("D01-page-loads", len(body) > 100)
        record("D02-product-name", "Enterprise Brain" in body)
        record("D03-welcome-hero", "accumulated expertise" in body.lower() or "programmable" in body.lower())
        record("D04-register-link", "register" in body.lower() or "sign up" in body.lower())
        record("D05-demo-link", "demo" in body.lower())
        record("D06-docs-link", "quickstart" in body.lower() or "docs" in body.lower())
        record("D07-lost-key-link", "lost your key" in body.lower())
        record("D08-free-tier-mention", "10,000" in body or "free tier" in body.lower())
        page.close()

        # === STAGE 2: KEY INPUT & CONNECT ===
        print("\n" + "=" * 60)
        print("STAGE 2: KEY INPUT & CONNECT")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(BASE, wait_until="networkidle", timeout=30000)
        wait_for_react(page)

        # R01: Key input exists
        try:
            key_input = page.locator("input[type='password']")
            record("R01-key-input-exists", key_input.count() > 0)
        except Exception as e:
            record("R01-key-input-exists", False, str(e))

        # R02: Connect button exists
        try:
            btn = page.locator("button:has-text('Connect')")
            record("R02-connect-button", btn.count() > 0)
        except Exception as e:
            record("R02-connect-button", False, str(e))

        # R03: Fill key and connect
        connected = False
        try:
            page.fill("input[type='password']", DEMO_KEY)
            page.click("button:has-text('Connect')")
            page.wait_for_timeout(3000)
            # After connect, should see Dashboard or Onboarding
            body = page.text_content("body") or ""
            connected = ("Dashboard" in body or "Space" in body or
                        "Onboarding" in body or "decision" in body.lower() or
                        "Welcome" in body)
            record("R03-connect-works", connected, body[:80] if not connected else "")
        except Exception as e:
            record("R03-connect-works", False, str(e))

        # === STAGE 3: AUTHENTICATED PRODUCT ===
        print("\n" + "=" * 60)
        print("STAGE 3: AUTHENTICATED PRODUCT")
        print("=" * 60)

        if connected:
            body = page.text_content("body") or ""

            # A01: Dashboard content
            record("A01-dashboard-content", len(body) > 50)

            # A02: Sidebar navigation
            has_dashboard = "Dashboard" in body
            has_spaces = "Space" in body
            has_expert = "Expert" in body
            has_settings = "Settings" in body
            sections = sum([has_dashboard, has_spaces, has_expert, has_settings])
            record("A02-sidebar-nav", sections >= 3,
                   f"D={has_dashboard} S={has_spaces} E={has_expert} St={has_settings}")

            # A03: Navigate to Spaces
            try:
                page.click("text=Spaces", timeout=3000)
                page.wait_for_timeout(1000)
                body = page.text_content("body") or ""
                record("A03-spaces-page", "Space" in body or "space" in body)
            except Exception as e:
                record("A03-spaces-page", False, str(e))

            # A04: Navigate to Expert Panel
            try:
                page.click("text=Expert Panel", timeout=3000)
                page.wait_for_timeout(1000)
                body = page.text_content("body") or ""
                record("A04-expert-panel", "Expert" in body or "Review" in body or "Queue" in body)
            except Exception as e:
                record("A04-expert-panel", False, str(e))

            # A05: Navigate to Settings
            try:
                page.click("text=Settings", timeout=3000)
                page.wait_for_timeout(1000)
                body = page.text_content("body") or ""
                record("A05-settings-page", "Settings" in body or "API" in body or "Key" in body)
            except Exception as e:
                record("A05-settings-page", False, str(e))

            # A06: Navigate back to Dashboard
            try:
                page.click("text=Dashboard", timeout=3000)
                page.wait_for_timeout(1000)
                body = page.text_content("body") or ""
                record("A06-back-to-dashboard", "Dashboard" in body)
            except Exception as e:
                record("A06-back-to-dashboard", False, str(e))
        else:
            for name in ["A01-dashboard-content", "A02-sidebar-nav", "A03-spaces-page",
                         "A04-expert-panel", "A05-settings-page", "A06-back-to-dashboard"]:
                record(name, False, "skipped - could not connect")

        page.close()

        # === STAGE 4: API HEALTH ===
        print("\n" + "=" * 60)
        print("STAGE 4: API HEALTH")
        print("=" * 60)

        page = browser.new_page()

        try:
            resp = page.request.get(f"{API_BASE}/health")
            data = resp.json()
            record("API01-health", resp.status == 200 and data.get("status") == "ok",
                   f"v{data.get('version','?')}")
        except Exception as e:
            record("API01-health", False, str(e))

        try:
            resp = page.request.get(f"{API_BASE}/v1/spaces",
                                    headers={"Authorization": f"Bearer {DEMO_KEY}"})
            record("API02-spaces-authed", resp.status == 200)
        except Exception as e:
            record("API02-spaces-authed", False, str(e))

        page.close()

        # === STAGE 5: MOBILE ===
        print("\n" + "=" * 60)
        print("STAGE 5: MOBILE (375px)")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 375, "height": 812})
        page.goto(BASE, wait_until="networkidle", timeout=30000)
        try:
            wait_for_react(page)
            body = page.text_content("body") or ""
            record("M01-mobile-loads", "Enterprise Brain" in body)
        except Exception:
            record("M01-mobile-loads", False, "React timeout")

        try:
            scroll_w = page.evaluate("document.documentElement.scrollWidth")
            client_w = page.evaluate("document.documentElement.clientWidth")
            record("M02-no-hscroll", scroll_w <= client_w + 2,
                   f"scrollW={scroll_w}, clientW={client_w}")
        except Exception as e:
            record("M02-no-hscroll", False, str(e))

        try:
            key_input = page.locator("input[type='password']")
            box = key_input.bounding_box() if key_input.count() > 0 else None
            record("M03-mobile-key-input", box is not None and box["width"] > 150,
                   f"width={box['width']:.0f}" if box else "not found")
        except Exception as e:
            record("M03-mobile-key-input", False, str(e))

        page.close()
        browser.close()

    # === RESULTS ===
    print("\n" + "=" * 60)
    passed = sum(1 for r in RESULTS if r["status"] == "PASS")
    failed = sum(1 for r in RESULTS if r["status"] == "FAIL")
    print(f"RESULTS: {passed} passed, {failed} failed out of {len(RESULTS)}")
    print("=" * 60)
    if failed:
        print("\nFAILED:")
        for r in RESULTS:
            if r["status"] == "FAIL":
                print(f"  {r['name']}: {r['detail']}")
    with open("jm_product_journey_results_v5.json", "w") as f:
        json.dump({"timestamp": datetime.now().isoformat(), "passed": passed,
                   "failed": failed, "total": len(RESULTS), "results": RESULTS}, f, indent=2)
    print(f"\nSaved to jm_product_journey_results_v5.json")

if __name__ == "__main__":
    run_tests()
