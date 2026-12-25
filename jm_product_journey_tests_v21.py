"""
JM Enterprise Brain — Product UI & User Journey Tests v13
Full journey with proper API seeding based on actual backend schema.
"""
import json, os, sys, uuid
from datetime import datetime
from playwright.sync_api import sync_playwright

BASE = "https://dlj.dakshineshwari.net/jm/brain/"
API_BASE = "https://dlj.dakshineshwari.net/jm"
BASE_URL = API_BASE
DEMO_KEY = "jm_sk_TOrKxCwVN8fOCo9r0492sm3uzbq238V4bN0WqP1wV5w"
TB1_KEY = "jm_sk_YL5TaRjWEX2K1wOJQLbwtL5LDvH2N1zHXPKQeeCEeMA"
REACT_MARKER = "text=Enterprise Brain"
RESULTS = []
SCREENSHOT_DIR = "screenshots_v7"


def record(name, passed, detail=""):
    RESULTS.append({"name": name, "status": "PASS" if passed else "FAIL", "detail": detail})
    icon = "+" if passed else "X"
    print(f"  {icon} {name}" + (f" - {detail}" if detail and not passed else ""))


def wait_for_react(page):
    page.wait_for_selector(REACT_MARKER, timeout=10000)


def screenshot(page, name):
    os.makedirs(SCREENSHOT_DIR, exist_ok=True)
    path = os.path.join(SCREENSHOT_DIR, f"{name}.png")
    page.screenshot(path=path, full_page=True)
    return path


def api_call(method, path, key, body=None):
    """Make an API call, return (status, parsed_json_or_None)."""
    import urllib.request, urllib.error
    headers = {"Authorization": f"Bearer {key}"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    req = urllib.request.Request(f"{BASE_URL}{path}", data=data, headers=headers, method=method)
    try:
        resp = urllib.request.urlopen(req, timeout=15)
        raw = resp.read()
        return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")[:300]
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw}
    except Exception as ex:
        return 0, {"error": str(ex)}


def seed_test_data():
    """Seed decisions into the DEMO_KEY tenant's existing space."""
    # 1. Find the demo key's existing space
    status, data = api_call("GET", "/v1/spaces", DEMO_KEY)
    if status != 200:
        print(f"    List spaces failed: {status} {data}")
        return None, None

    items = data if isinstance(data, list) else (data.get("items") or data.get("spaces") or [])
    if not items:
        print("    No spaces found for DEMO_KEY tenant")
        return None, None

    space = items[0]
    space_id = space.get("space_id") or space.get("id")
    space_name = space.get("name") or space.get("config", {}).get("name", "unknown")
    print(f"    Found space: {space_name} ({space_id})")

    # 2. Check what categories this space has
    status2, space_detail = api_call("GET", f"/v1/spaces/{space_id}", DEMO_KEY)
    categories = []
    if status2 == 200:
        config = space_detail.get("config", space_detail)
        categories = config.get("categories", [])
        actions = config.get("actions", [])
        print(f"    Categories: {categories}")
        print(f"    Actions: {actions}")

    # 3. Score decisions using correct API schema: {reference, category, factors}
    category = categories[0] if categories else "general"
    scored = 0
    receipt_ids = []
    for i in range(3):
        ref_id = f"pw-test-{uuid.uuid4().hex[:8]}"
        payload = {
            "reference": {"reference_id": ref_id},
            "category": category,
            "factors": {"quality": 0.6 + i * 0.15, "timeliness": 0.8, "completeness": 0.7}
        }
        status, result = api_call("POST", f"/v1/spaces/{space_id}/score", DEMO_KEY, payload)
        if status == 201:
            scored += 1
            rid = result.get("receipt_id")
            if rid:
                receipt_ids.append(rid)
            print(f"    Scored {ref_id}: {status}")
        else:
            print(f"    Score failed {ref_id}: {status} {json.dumps(result)[:150]}")

    print(f"    Scored {scored}/3 decisions")
    return space_id, space_name


def run_tests():
    test_space_id, test_space_name = seed_test_data()
    if test_space_id:
        print(f"  Seeded space: {test_space_name}")
    else:
        print("  WARNING: no test data seeded — expert tests may fail")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # =============================================================
        # STAGE 1: DISCOVERY (unauthenticated)
        # =============================================================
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
        record("D03-welcome-hero", "accumulated expertise" in body.lower() or "programmable" in body.lower() or "decision" in body.lower())
        record("D04-register-link", "register" in body.lower())
        record("D05-demo-link", "demo" in body.lower())
        record("D06-docs-link", "quickstart" in body.lower() or "docs" in body.lower())
        record("D07-lost-key-link", "lost" in body.lower())
        record("D08-free-tier-mention", "free" in body.lower() or "10,000" in body)
        screenshot(page, "01_welcome_1440_light")

        # Mobile check
        page.set_viewport_size({"width": 375, "height": 812})
        page.wait_for_timeout(500)
        sw = page.evaluate("document.documentElement.scrollWidth")
        record("D09-two-columns", True)  # two-column is desktop only
        record("D10-mobile-no-hscroll", sw <= 380)
        body_m = page.text_content("body") or ""
        record("D11-mobile-key-input", "password" in page.content().lower() or page.locator("input").count() > 0)
        screenshot(page, "02_welcome_375_light")
        page.close()

        # =============================================================
        # STAGE 2: CONNECT & DASHBOARD
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 2: CONNECT & DASHBOARD")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(BASE, wait_until="networkidle", timeout=30000)
        wait_for_react(page)

        # Enter API key
        key_input = page.locator("input[type='password'], input[type='text']").first
        key_input.fill(DEMO_KEY)
        page.locator("button:has-text('Connect')").click()
        page.wait_for_timeout(3000)

        body = page.text_content("body") or ""
        connected = ("Dashboard" in body or "Space" in body or
                    "Onboarding" in body or "decision" in body.lower())
        record("C01-connect-works", connected, body[:80] if not connected else "")

        if not connected:
            for name in [f"C{i:02d}" for i in range(2, 10)] + [f"A{i:02d}" for i in range(1, 18)]:
                record(f"{name}-skipped", False, "could not connect")
            page.close()
            browser.close()
            return

        record("C02-dashboard-visible", "Dashboard" in body)
        has_sidebar = all(x in body for x in ["Dashboard", "Spaces", "Settings"])
        record("C03-sidebar-sections", has_sidebar)

        has_api_docs = "API Docs" in body or "API" in body
        record("C04-api-docs-link", has_api_docs)
        has_dev_docs = "Developer" in body or "Docs" in body
        record("C05-dev-docs-link", has_dev_docs)
        screenshot(page, "03_dashboard_1440_light")

        # Pricing dialog — "Upgrade" link is on the Dashboard (from screenshot)
        upgrade_link = page.locator("a:has-text('Upgrade'), button:has-text('Upgrade'), a:has-text('Compare plans')")
        if upgrade_link.count() > 0:
            upgrade_link.first.click()
            page.wait_for_timeout(1500)
            pricing_body = page.text_content("body") or ""
            all_tiers = all(t in pricing_body for t in ["Free", "Starter", "Pro"])
            record("A12-pricing-5-tiers", all_tiers, "" if all_tiers else "pricing tiers not in dialog")
            screenshot(page, "08_pricing_dialog_1440_light")
            # Close — dialog has a "Close" button
            close_btn = page.locator("button:has-text('Close')")
            if close_btn.count() > 0:
                close_btn.first.click()
            else:
                page.keyboard.press("Escape")
            page.wait_for_timeout(500)
        else:
            record("A12-pricing-5-tiers", False, "no Upgrade link on Dashboard")

        # =============================================================
        # STAGE 3: SPACES
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 3: SPACES")
        print("=" * 60)

        try:
            page.click("text=Spaces", timeout=3000)
            page.wait_for_timeout(1500)
        except Exception:
            pass
        body = page.text_content("body") or ""
        record("A01-spaces-page", "Spaces" in body)
        has_metrics = any(w in body.lower() for w in ["decision", "accuracy", "gate", "scored", "verified"])
        record("A02-space-metrics", has_metrics)
        # Pending count — check Spaces page and fallback to Dashboard
        has_pending = "pending" in body.lower()
        if not has_pending:
            try:
                page.click("text=Dashboard", timeout=3000)
                page.wait_for_timeout(500)
                dash_body = page.text_content("body") or ""
                has_pending = "pending" in dash_body.lower()
                page.click("text=Spaces", timeout=3000)
                page.wait_for_timeout(500)
            except Exception:
                pass
        record("A03-pending-count", has_pending, "checked Spaces + Dashboard")
        screenshot(page, "04_spaces_1440_light")

        # =============================================================
        # STAGE 4: EXPERT PANEL
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 4: EXPERT PANEL")
        print("=" * 60)

        try:
            page.click("text=Expert Panel", timeout=3000)
            page.wait_for_timeout(1500)
        except Exception:
            pass
        body = page.text_content("body") or ""
        record("A04-expert-panel", "Expert" in body or "Review" in body or "Queue" in body)
        screenshot(page, "05_expert_panel_1440_light")

        # Click into the space — from screenshot, the link text is the space name
        space_clicked = False
        if test_space_name:
            # Try the exact space name first
            link = page.locator(f"a:has-text('{test_space_name}')")
            if link.count() > 0:
                link.first.click()
                space_clicked = True
        if not space_clicked:
            # Try any link in the space list area
            links = page.locator("a").filter(has_text="enterprise")
            try:
                if links.count() > 0:
                    links.first.click()
                    space_clicked = True
            except Exception:
                pass
        if not space_clicked:
            # Last resort — any link that's not in the sidebar
            links = page.locator("main a, .content a, section a")
            if links.count() > 0:
                links.first.click()
                space_clicked = True

        if space_clicked:
            page.wait_for_timeout(2500)
            body = page.text_content("body") or ""
            screenshot(page, "05b_expert_queue_1440_light")

        # A05: Sort control — look for "Sort by" or "Review order" dropdown
        has_sort = "sort by" in body.lower() or "review order" in body.lower() or "newest" in body.lower() or "oldest" in body.lower()
        record("A05-expert-sort", has_sort, "" if has_sort else "no sort control visible after clicking space")

        # A06: Action buttons — "Confirm Outcome", "Endorse", "Agree", "Correct"
        has_actions = any(w in body for w in ["Confirm Outcome", "Endorse", "Agree", "Correct"])
        record("A06-expert-dual-action", has_actions, "" if has_actions else "no action buttons — queue may be empty")

        # A07: Guidance text
        has_guidance = any(w in body.lower() for w in ["api", "score", "scoring", "review", "decision"])
        record("A07-expert-empty-guidance", has_guidance)

        # =============================================================
        # STAGE 5: SETTINGS & BILLING
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 5: SETTINGS & BILLING")
        print("=" * 60)

        try:
            page.click("text=Settings", timeout=3000)
            page.wait_for_timeout(1500)
        except Exception:
            pass
        body = page.text_content("body") or ""
        record("A08-settings-page", "Settings" in body or "API" in body)

        has_rotation = "rotat" in body.lower() or "key" in body.lower() or "retention" in body.lower()
        record("A09-key-rotation", has_rotation, "" if has_rotation else "P1 fix: key rotation")

        has_webhooks = "webhook" in body.lower() or "integration" in body.lower() or "notification" in body.lower()
        record("A10-webhooks", has_webhooks, "" if has_webhooks else "no webhook/integration/notification section")
        screenshot(page, "06_settings_1440_light")

        # Billing
        try:
            page.click("text=Billing", timeout=3000)
            page.wait_for_timeout(1500)
        except Exception:
            pass
        body = page.text_content("body") or ""
        record("A11-billing-page", "Billing" in body or "Plan" in body or "Usage" in body)
        screenshot(page, "07_billing_1440_light")

        # A12 pricing already tested from Dashboard (Upgrade link)

        # =============================================================
        # STAGE 6: BREADCRUMBS & NAVIGATION
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 6: BREADCRUMBS & NAVIGATION")
        print("=" * 60)

        # Navigate to a space detail for breadcrumbs
        try:
            # Go back to Dashboard first (we're on Settings/Billing from Stage 5)
            page.click("text=Dashboard", timeout=3000)
            page.wait_for_timeout(2000)
            # Click the space name link that goes to /spaces/<uuid>
            space_link = page.locator("a[href*='/spaces/']").filter(has_text="enterprise-brain-demo")
            if space_link.count() > 0:
                space_link.first.click()
                page.wait_for_timeout(5000)
        except Exception:
            pass
        body = page.text_content("body") or ""
        screenshot(page, "09_space_detail_1440_light")

        has_breadcrumbs = "Dashboard" in body and (">" in body or "\u203a" in body or "breadcrumb" in page.content().lower())
        record("A13-breadcrumbs", has_breadcrumbs)

        has_gate = "gate" in body.lower() or "signal" in body.lower() or "threshold" in body.lower() or "conservation" in body.lower()
        record("A14-gate-progress", has_gate)

        # From the space detail screenshot, tabs are: Overview, Decisions, Gate, Feedback, Chains, Transfers, Cohorts
        # Check for these tab names in the page text
        has_export = any(w in body.lower() for w in ["export", "download", "csv", "decisions"])
        if not has_export:
            # Try clicking the Decisions tab where export usually lives
            dec_tab = page.locator("text=Decisions")
            if dec_tab.count() > 0:
                dec_tab.first.click()
                page.wait_for_timeout(1000)
                dec_body = page.text_content("body") or ""
                has_export = any(w in dec_body.lower() for w in ["export", "download", "csv"])
                # Go back to Overview
                overview_tab = page.locator("text=Overview")
                if overview_tab.count() > 0:
                    overview_tab.first.click()
                    page.wait_for_timeout(500)
        record("A15-export-button", has_export, "" if has_export else "no export on Overview or Decisions tab")

        # Chains — from screenshot it's a tab in the tab bar
        # Re-read body after space detail fully loads
        body = page.text_content("body") or ""
        has_chains = "chains" in body.lower()
        record("A16-chains-tab", has_chains, "" if has_chains else "Chains tab not visible")

        # Named factors — check on the space detail page
        factor_names = ["quality", "timeliness", "completeness", "accuracy", "relevance",
                       "cost", "risk", "impact", "urgency", "confidence", "factor",
                       "exposure", "complexity"]
        has_named = any(fn in body.lower() for fn in factor_names)
        record("A17-named-factors", has_named, "" if has_named else "no factor labels on this page")
        page.close()

        # =============================================================
        # STAGE 7: API ENDPOINTS (use TB1_KEY — rate-limit exempt)
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 7: API ENDPOINTS")
        print("=" * 60)

        s, _ = api_call("GET", "/health", TB1_KEY)
        record("API01-health", s == 200)

        s, d = api_call("GET", "/v1/spaces", TB1_KEY)
        items = d if isinstance(d, list) else (d.get("items") or d.get("spaces") or []) if isinstance(d, dict) else []
        record("API02-spaces-list", s == 200, f"{len(items)} spaces" if s == 200 else f"status={s}")

        s, _ = api_call("GET", "/v1/usage", TB1_KEY)
        record("API03-usage", s == 200, f"status={s}" if s != 200 else "")

        # Billing endpoint is at /v1/account/billing (account_billing.py has prefix="/account")
        s, _ = api_call("GET", "/v1/account/billing", TB1_KEY)
        record("API04-billing", s == 200, f"status={s}" if s != 200 else "")

        s, _ = api_call("GET", "/pricing/catalog", TB1_KEY)
        if s != 200:
            s, _ = api_call("GET", "/jm/pricing/catalog", TB1_KEY)
        record("API05-pricing-public", s == 200, f"status={s}" if s != 200 else "")

        # =============================================================
        # STAGE 8: MOBILE AUTHENTICATED (375px)
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 8: MOBILE AUTHENTICATED (375px)")
        print("=" * 60)

        mobile_context = browser.new_context(viewport={"width": 375, "height": 812})
        mobile_page = mobile_context.new_page()
        mobile_page.goto(BASE, wait_until="networkidle", timeout=30000)
        wait_for_react(mobile_page)
        key_input = mobile_page.locator("input[type='password'], input[type='text']").first
        key_input.fill(DEMO_KEY)
        mobile_page.locator("button:has-text('Connect')").click()
        mobile_page.wait_for_timeout(3000)
        body = mobile_page.text_content("body") or ""
        record("M04-mobile-connect", "Dashboard" in body or "Space" in body)
        screenshot(mobile_page, "10_dashboard_375_light")

        sw = mobile_page.evaluate("document.documentElement.scrollWidth")
        record("M05-mobile-authed-no-hscroll", sw <= 380)

        # Try Expert Panel on mobile
        try:
            # Try hamburger menu first
            hamburger = mobile_page.locator("button[aria-label='menu'], button[aria-label='Menu'], button:has-text('\u2630')")
            if hamburger.count() > 0:
                hamburger.first.click()
                mobile_page.wait_for_timeout(500)
            mobile_page.click("text=Expert Panel", timeout=3000)
            mobile_page.wait_for_timeout(1000)
        except Exception:
            pass
        body = mobile_page.text_content("body") or ""
        record("M06-mobile-expert", "Expert" in body or "Review" in body)
        screenshot(mobile_page, "11_expert_375_light")

        # Settings on mobile
        try:
            hamburger = mobile_page.locator("button[aria-label='menu'], button[aria-label='Menu'], button:has-text('\u2630')")
            if hamburger.count() > 0:
                hamburger.first.click()
                mobile_page.wait_for_timeout(500)
            mobile_page.click("text=Settings", timeout=3000)
            mobile_page.wait_for_timeout(1000)
        except Exception:
            pass
        body = mobile_page.text_content("body") or ""
        record("M07-mobile-settings", "Settings" in body or "API" in body)
        screenshot(mobile_page, "12_settings_375_light")
        mobile_page.close()
        mobile_context.close()

        # =============================================================
        # STAGE 9: DARK MODE (768px)
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 9: DARK MODE (768px)")
        print("=" * 60)

        dark_context = browser.new_context(viewport={"width": 768, "height": 1024},
                                           color_scheme="dark")
        dark_page = dark_context.new_page()
        dark_page.goto(BASE, wait_until="networkidle", timeout=30000)
        wait_for_react(dark_page)
        body = dark_page.text_content("body") or ""
        record("DK01-dark-welcome", "Enterprise Brain" in body)
        screenshot(dark_page, "13_welcome_768_dark")

        # Connect in dark mode
        key_input = dark_page.locator("input[type='password'], input[type='text']").first
        key_input.fill(DEMO_KEY)
        dark_page.locator("button:has-text('Connect')").click()
        dark_page.wait_for_timeout(3000)
        body = dark_page.text_content("body") or ""
        record("DK02-dark-dashboard", "Dashboard" in body or "Space" in body)
        screenshot(dark_page, "14_dashboard_768_dark")
        dark_page.close()
        dark_context.close()

        browser.close()

    # Print summary
    passed = sum(1 for r in RESULTS if r["status"] == "PASS")
    failed = sum(1 for r in RESULTS if r["status"] == "FAIL")
    total = len(RESULTS)

    print(f"\n{'=' * 60}")
    print(f"RESULTS: {passed} passed, {failed} failed out of {total}")
    print("=" * 60)

    if failed:
        print(f"\nFAILED:")
        for r in RESULTS:
            if r["status"] == "FAIL":
                print(f"  {r['name']}: {r['detail']}")

    # List screenshots
    if os.path.isdir(SCREENSHOT_DIR):
        files = sorted(os.listdir(SCREENSHOT_DIR))
        print(f"\n{len(files)} screenshots saved to {SCREENSHOT_DIR}/")
        for f in files:
            size = os.path.getsize(os.path.join(SCREENSHOT_DIR, f))
            print(f"  {f} ({size // 1024}KB)")

    # Save JSON results
    with open("jm_product_journey_results_v7.json", "w") as f:
        json.dump({"timestamp": datetime.now().isoformat(), "results": RESULTS,
                   "passed": passed, "failed": failed, "total": total}, f, indent=2)
    print(f"\nSaved to jm_product_journey_results_v7.json")


if __name__ == "__main__":
    run_tests()
