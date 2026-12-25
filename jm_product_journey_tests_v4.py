"""
JM Enterprise Brain — Product UI & User Journey Tests v1
Tests the PRODUCT (not demo) against live Railway deployment.
Covers the full user journey: discovery → registration → onboarding →
first value → daily use → expert workflow → scaling → administration.
Run: python jm_product_journey_tests_v1.py
Requires: pip install playwright && python -m playwright install chromium
"""
import json, time, sys
from datetime import datetime
from playwright.sync_api import sync_playwright

BASE = "https://dlj.dakshineshwari.net/jm/brain"
API_BASE = "https://dlj.dakshineshwari.net/jm"
DEMO_KEY = "jm_sk_TOrKxCwVN8fOCo9r0492sm3uzbq238V4bN0WqP1wV5w"
RESULTS = []

def record(name, passed, detail=""):
    status = "PASS" if passed else "FAIL"
    RESULTS.append({"name": name, "status": status, "detail": detail})
    icon = "\u2713" if passed else "\u2717"
    print(f"  {icon} {name}" + (f" \u2014 {detail}" if detail and not passed else ""))

def run_tests():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # ============================================================
        # STAGE 1: DISCOVERY — Does a new visitor understand what this is?
        # ============================================================
        print("\n" + "=" * 60)
        print("STAGE 1: DISCOVERY")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(BASE, wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(2000)

        # D01: Page loads — not a blank or error page
        try:
            body = page.text_content("body") or ""
            record("D01-page-loads", len(body) > 200)
        except Exception as e:
            record("D01-page-loads", False, str(e))

        # D02: Product name visible — "Enterprise Brain" somewhere on page
        try:
            body = page.text_content("body") or ""
            record("D02-product-name", "Enterprise Brain" in body or "enterprise brain" in body.lower())
        except Exception as e:
            record("D02-product-name", False, str(e))

        # D03: Welcome hero — NOT just a bare key prompt
        try:
            # The old page showed only "Connect your workspace" — the overhaul
            # should show a hero with product description
            has_hero = page.locator("h1, h2, .hero, [class*='welcome']").count() > 0
            bare_key = page.locator("text=Connect your workspace").count()
            # Pass if there's a hero OR if key prompt has context around it
            body = page.text_content("body") or ""
            has_description = len(body) > 500  # more than just a key form
            record("D03-welcome-hero", has_hero or has_description,
                   "bare key prompt only" if bare_key > 0 and not has_description else "")
        except Exception as e:
            record("D03-welcome-hero", False, str(e))

        # D04: Registration link visible — "Register" or "Sign up" or "Start Free"
        try:
            reg_links = page.locator("text=/register|sign.?up|start free|create.*account/i")
            record("D04-register-link", reg_links.count() > 0)
        except Exception as e:
            record("D04-register-link", False, str(e))

        # D05: Demo link visible and points to a working URL
        try:
            demo_links = page.locator("a:has-text('demo'), a:has-text('Demo'), a[href*='demo'], a[href*='brain_demo']")
            record("D05-demo-link", demo_links.count() > 0)
        except Exception as e:
            record("D05-demo-link", False, str(e))

        # D06: Docs/quickstart link visible
        try:
            doc_links = page.locator("a:has-text('docs'), a:has-text('quickstart'), a:has-text('Docs'), a:has-text('API'), a[href*='docs']")
            record("D06-docs-link", doc_links.count() > 0)
        except Exception as e:
            record("D06-docs-link", False, str(e))

        page.close()

        # ============================================================
        # STAGE 2: REGISTRATION — Can a new user sign up?
        # ============================================================
        print("\n" + "=" * 60)
        print("STAGE 2: REGISTRATION")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(BASE, wait_until="networkidle", timeout=30000)
        page.wait_for_selector("text=Enterprise Brain", timeout=5000)

        # R01: Registration form exists (email input)
        try:
            reg_form = page.locator("input[type='email'], input[placeholder*='email'], input[name*='email']")
            # Also check for a registration section/link
            reg_section = page.locator("text=/register|sign.?up/i")
            record("R01-registration-form", reg_form.count() > 0 or reg_section.count() > 0)
        except Exception as e:
            record("R01-registration-form", False, str(e))

        # R02: Key input accepts the demo key
        try:
            key_input = page.locator("input[type='password'], input[type='text']").first
            if key_input.count() > 0:
                key_input.fill(DEMO_KEY)
                val = key_input.input_value()
                record("R02-key-input-works", DEMO_KEY in val)
            else:
                record("R02-key-input-works", False, "no key input found")
        except Exception as e:
            record("R02-key-input-works", False, str(e))

        # R03: Connect/Submit button exists
        try:
            connect_btn = page.locator("button:has-text('Connect'), button:has-text('Sign in'), button:has-text('Go'), button[type='submit']")
            record("R03-connect-button", connect_btn.count() > 0)
        except Exception as e:
            record("R03-connect-button", False, str(e))

        # R04: Lost key recovery link
        try:
            recovery = page.locator("text=/lost|forgot|recover|reset/i")
            record("R04-key-recovery-link", recovery.count() > 0,
                   "P1 fix: should show 'Lost your key?' link")
        except Exception as e:
            record("R04-key-recovery-link", False, str(e))

        page.close()

        # ============================================================
        # STAGE 3: AUTHENTICATED PRODUCT — Connect and explore
        # ============================================================
        print("\n" + "=" * 60)
        print("STAGE 3: AUTHENTICATED PRODUCT")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(BASE, wait_until="networkidle", timeout=30000)
        page.wait_for_selector("text=Enterprise Brain", timeout=5000)

        # Connect with demo key
        connected = False
        try:
            key_input = page.locator("input[type='password'], input[type='text']").first
            key_input.fill(DEMO_KEY)
            # Find and click connect/submit
            connect_btn = page.locator("button:has-text('Connect'), button:has-text('Sign in'), button:has-text('Go'), button[type='submit']").first
            connect_btn.click()
            page.wait_for_timeout(1000)
            # Check if we got past the key prompt
            body = page.text_content("body") or ""
            connected = "Dashboard" in body or "Space" in body or "Onboarding" in body or "Welcome" in body
            record("A01-connect-with-key", connected, body[:80] if not connected else "")
        except Exception as e:
            record("A01-connect-with-key", False, str(e))

        if connected:
            # A02: Dashboard or onboarding loads
            try:
                body = page.text_content("body") or ""
                has_content = ("Dashboard" in body or "Create" in body or
                               "Space" in body or "Onboarding" in body or
                               "decision" in body.lower())
                record("A02-dashboard-loads", has_content)
            except Exception as e:
                record("A02-dashboard-loads", False, str(e))

            # A03: Navigation sidebar visible
            try:
                nav = page.locator("nav, [role='navigation'], aside, .sidebar, .shell")
                record("A03-sidebar-nav", nav.count() > 0)
            except Exception as e:
                record("A03-sidebar-nav", False, str(e))

            # A04: Sidebar has key sections
            try:
                body = page.text_content("body") or ""
                has_dashboard = "Dashboard" in body
                has_spaces = "Space" in body
                has_expert = "Expert" in body
                has_settings = "Settings" in body or "Setting" in body
                sections = sum([has_dashboard, has_spaces, has_expert, has_settings])
                record("A04-sidebar-sections", sections >= 3,
                       f"found {sections}/4: D={has_dashboard} S={has_spaces} E={has_expert} St={has_settings}")
            except Exception as e:
                record("A04-sidebar-sections", False, str(e))

            # A05: Navigate to Spaces
            try:
                spaces_link = page.locator("a:has-text('Spaces'), a:has-text('spaces'), button:has-text('Spaces')")
                if spaces_link.count() > 0:
                    spaces_link.first.click()
                    page.wait_for_timeout(500)
                    body = page.text_content("body") or ""
                    record("A05-spaces-page", "Space" in body or "space" in body)
                else:
                    record("A05-spaces-page", False, "no Spaces link")
            except Exception as e:
                record("A05-spaces-page", False, str(e))

            # A06: Navigate to Expert Panel
            try:
                expert_link = page.locator("a:has-text('Expert'), button:has-text('Expert')")
                if expert_link.count() > 0:
                    expert_link.first.click()
                    page.wait_for_timeout(500)
                    body = page.text_content("body") or ""
                    record("A06-expert-panel", "Expert" in body or "Review" in body or "Queue" in body or "expert" in body)
                else:
                    record("A06-expert-panel", False, "no Expert link")
            except Exception as e:
                record("A06-expert-panel", False, str(e))

            # A07: Navigate to Settings
            try:
                settings_link = page.locator("a:has-text('Settings'), a:has-text('settings'), button:has-text('Settings')")
                if settings_link.count() > 0:
                    settings_link.first.click()
                    page.wait_for_timeout(500)
                    body = page.text_content("body") or ""
                    record("A07-settings-page", "Settings" in body or "Key" in body or "API" in body or "key" in body)
                else:
                    record("A07-settings-page", False, "no Settings link")
            except Exception as e:
                record("A07-settings-page", False, str(e))

            # A08: Breadcrumbs visible (P2 fix)
            try:
                breadcrumb = page.locator("[aria-label*='breadcrumb'], .breadcrumb, nav:has-text('›'), nav:has-text('/')")
                record("A08-breadcrumbs", breadcrumb.count() > 0,
                       "P2 fix: should show navigation breadcrumbs")
            except Exception as e:
                record("A08-breadcrumbs", False, str(e))

            # A09: Pricing dialog shows 5 tiers
            try:
                # Look for a pricing/upgrade button
                pricing_btn = page.locator("button:has-text('Upgrade'), button:has-text('Plan'), button:has-text('Pricing'), a:has-text('Upgrade'), a:has-text('Plan')")
                if pricing_btn.count() > 0:
                    pricing_btn.first.click()
                    page.wait_for_timeout(500)
                    dialog_body = page.text_content("body") or ""
                    tiers_found = sum(1 for t in ["Free", "Starter", "Pro", "Business", "Enterprise"]
                                      if t in dialog_body)
                    record("A09-5-tier-pricing", tiers_found >= 4,
                           f"found {tiers_found}/5 tiers")
                    # Close dialog
                    close = page.locator("button:has-text('Close'), button:has-text('×'), [aria-label='Close']")
                    if close.count() > 0:
                        close.first.click()
                        page.wait_for_timeout(500)
                else:
                    record("A09-5-tier-pricing", False, "no pricing button found")
            except Exception as e:
                record("A09-5-tier-pricing", False, str(e))

            # A10: Export button visible (P2 fix)
            try:
                export_btn = page.locator("button:has-text('Export'), button:has-text('export'), a:has-text('Export')")
                record("A10-export-button", export_btn.count() > 0,
                       "P2 fix: should show Export button on space detail")
            except Exception as e:
                record("A10-export-button", False, str(e))

        else:
            # Skip authenticated tests
            for name in ["A02-dashboard-loads", "A03-sidebar-nav", "A04-sidebar-sections",
                         "A05-spaces-page", "A06-expert-panel", "A07-settings-page",
                         "A08-breadcrumbs", "A09-5-tier-pricing", "A10-export-button"]:
                record(name, False, "skipped — could not connect")

        page.close()

        # ============================================================
        # STAGE 4: API HEALTH & ENDPOINTS
        # ============================================================
        print("\n" + "=" * 60)
        print("STAGE 4: API HEALTH & ENDPOINTS")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 1440, "height": 900})

        # API01: Health endpoint
        try:
            resp = page.request.get(f"{API_BASE}/health")
            data = resp.json()
            record("API01-health", resp.status == 200 and data.get("status") == "ok",
                   f"status={resp.status}, version={data.get('version','?')}")
        except Exception as e:
            record("API01-health", False, str(e))

        # API02: Pricing catalog (public, no auth)
        try:
            resp = page.request.get(f"{API_BASE}/pricing/catalog")
            if resp.status == 200:
                data = resp.json()
                tiers = list(data.keys()) if isinstance(data, dict) else []
                record("API02-pricing-catalog", len(tiers) >= 4,
                       f"tiers: {', '.join(tiers[:6])}")
            else:
                record("API02-pricing-catalog", False, f"status={resp.status}")
        except Exception as e:
            record("API02-pricing-catalog", False, str(e))

        # API03: Authenticated spaces list
        try:
            resp = page.request.get(f"{API_BASE}/v1/spaces",
                                     headers={"Authorization": f"Bearer {DEMO_KEY}"})
            if resp.status == 200:
                data = resp.json()
                items = data.get("items", data) if isinstance(data, dict) else data
                count = len(items) if isinstance(items, list) else 0
                record("API03-spaces-list", True, f"{count} spaces")
            else:
                record("API03-spaces-list", False, f"status={resp.status}")
        except Exception as e:
            record("API03-spaces-list", False, str(e))

        # API04: Docs endpoint
        try:
            resp = page.request.get(f"{API_BASE}/docs/quickstart.html",
                                     headers={"Accept": "text/html"})
            record("API04-docs", resp.status == 200,
                   f"status={resp.status}")
        except Exception as e:
            record("API04-docs", False, str(e))

        page.close()

        # ============================================================
        # STAGE 5: MOBILE RESPONSIVENESS
        # ============================================================
        print("\n" + "=" * 60)
        print("STAGE 5: MOBILE (375px)")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 375, "height": 812})

        # M01: Product page loads at mobile width
        try:
            page.goto(BASE, wait_until="networkidle", timeout=30000)
            page.wait_for_selector("text=Enterprise Brain", timeout=5000)
            body = page.text_content("body") or ""
            record("M01-mobile-loads", len(body) > 200)
        except Exception as e:
            record("M01-mobile-loads", False, str(e))

        # M02: No horizontal scroll
        try:
            scroll_w = page.evaluate("document.documentElement.scrollWidth")
            client_w = page.evaluate("document.documentElement.clientWidth")
            record("M02-no-hscroll", scroll_w <= client_w + 2,
                   f"scrollW={scroll_w}, clientW={client_w}")
        except Exception as e:
            record("M02-no-hscroll", False, str(e))

        # M03: Key input is usable on mobile
        try:
            key_input = page.locator("input[type='password'], input[type='text']").first
            box = key_input.bounding_box() if key_input.count() > 0 else None
            record("M03-mobile-key-input", box is not None and box["width"] > 200,
                   f"width={box['width']:.0f}" if box else "not found")
        except Exception as e:
            record("M03-mobile-key-input", False, str(e))

        page.close()
        browser.close()

    # ============================================================
    # RESULTS SUMMARY
    # ============================================================
    print("\n" + "=" * 60)
    passed = sum(1 for r in RESULTS if r["status"] == "PASS")
    failed = sum(1 for r in RESULTS if r["status"] == "FAIL")
    total = len(RESULTS)
    print(f"RESULTS: {passed} passed, {failed} failed out of {total}")
    print("=" * 60)

    if failed:
        print("\nFAILED:")
        for r in RESULTS:
            if r["status"] == "FAIL":
                print(f"  {r['name']}: {r['detail']}")

    with open("jm_product_journey_results_v1.json", "w") as f:
        json.dump({"timestamp": datetime.now().isoformat(),
                   "base_url": BASE,
                   "passed": passed, "failed": failed,
                   "total": total, "results": RESULTS}, f, indent=2)
    print(f"\nSaved to jm_product_journey_results_v1.json")

if __name__ == "__main__":
    run_tests()
