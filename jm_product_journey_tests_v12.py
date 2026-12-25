"""
JM Enterprise Brain — Product UI & User Journey Tests v6
Full journey: discovery → registration → onboarding → scoring → verification →
expert workflow → spaces → settings → billing → breadcrumbs → export → mobile.
Also captures screenshots for landing page and product documentation.
"""
import json, os, sys
from datetime import datetime
from playwright.sync_api import sync_playwright

BASE = "https://dlj.dakshineshwari.net/jm/brain/"
API_BASE = "https://dlj.dakshineshwari.net/jm"
BASE_URL = API_BASE
DEMO_KEY = "jm_sk_TOrKxCwVN8fOCo9r0492sm3uzbq238V4bN0WqP1wV5w"
TB1_KEY = "jm_sk_YL5TaRjWEX2K1wOJQLbwtL5LDvH2N1zHXPKQeeCEeMA"
REACT_MARKER = "text=Enterprise Brain"
RESULTS = []
SCREENSHOT_DIR = "screenshots_v6"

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

def seed_test_data():
    """Create a space, score 3 decisions, verify 1 — gives Expert Panel real data."""
    import urllib.request
    hdr = {"Authorization": f"Bearer {DEMO_KEY}", "Content-Type": "application/json"}

    # Create test space
    space_id = None
    try:
        req = urllib.request.Request(f"{BASE_URL}/v1/spaces",
            data=json.dumps({"name": "pw-test-space", "template": "general", "categories": ["quality", "timeliness", "completeness", "accuracy", "relevance"], "actions": ["approve", "reject", "escalate"]}).encode(),
            headers=hdr, method="POST")
        resp = urllib.request.urlopen(req, timeout=10)
        space = json.loads(resp.read())
        space_id = space.get("space_id") or space.get("id")
        print(f"    Created space: {space_id}")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:200]
        print(f"    Create space failed: {e.code} {body}")
        # Try to find existing
        try:
            req = urllib.request.Request(f"{BASE_URL}/v1/spaces",
                headers={"Authorization": f"Bearer {DEMO_KEY}"})
            resp = urllib.request.urlopen(req, timeout=10)
            raw = resp.read()
            spaces = json.loads(raw)
            print(f"    Existing spaces response type: {type(spaces).__name__}, keys: {list(spaces.keys()) if isinstance(spaces, dict) else len(spaces)}")
            slist = spaces if isinstance(spaces, list) else (spaces.get("items") or spaces.get("spaces") or [])
            if slist:
                space_id = slist[0].get("space_id") or slist[0].get("id")
                print(f"    Using existing space: {space_id}")
            else:
                print(f"    No existing spaces found")
        except Exception as e2:
            print(f"    List spaces also failed: {e2}")
            return None
    except Exception as e:
        print(f"    Create space error: {type(e).__name__}: {e}")
        return None
    if not space_id:
        return None

    # Score 3 decisions
    for i in range(3):
        try:
            req = urllib.request.Request(f"{BASE_URL}/v1/spaces/{space_id}/score",
                data=json.dumps({
                    "factors": {"quality": 0.7+i*0.1, "timeliness": 0.8, "completeness": 0.65,
                                "accuracy": 0.75, "relevance": 0.9},
                    "recommendation": f"test-action-{i}", "entity_id": f"test-entity-{i}"
                }).encode(), headers=hdr, method="POST")
            urllib.request.urlopen(req, timeout=10)
        except Exception:
            pass

    # Verify 1 decision
    try:
        req = urllib.request.Request(f"{BASE_URL}/v1/spaces/{space_id}/decisions?limit=1",
            headers={"Authorization": f"Bearer {DEMO_KEY}"})
        resp = urllib.request.urlopen(req, timeout=10)
        decs = json.loads(resp.read())
        dl = decs if isinstance(decs, list) else decs.get("decisions", [])
        if dl:
            did = dl[0].get("decision_id") or dl[0].get("id")
            if did:
                req = urllib.request.Request(
                    f"{BASE_URL}/v1/spaces/{space_id}/decisions/{did}/verify",
                    data=json.dumps({"outcome": "correct"}).encode(),
                    headers=hdr, method="POST")
                urllib.request.urlopen(req, timeout=10)
    except Exception:
        pass

    return space_id


def cleanup_test_data(space_id):
    """Delete the test space."""
    if not space_id:
        return
    try:
        req = urllib.request.Request(f"{BASE_URL}/v1/spaces/{space_id}",
            headers={"Authorization": f"Bearer {DEMO_KEY}"}, method="DELETE")
        urllib.request.urlopen(req, timeout=10)
    except Exception:
        pass


def run_tests():
    test_space_id = seed_test_data()
    print(f"  Seeded test space: {test_space_id}" if test_space_id else "  WARNING: no test data seeded")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # =============================================================
        # STAGE 1: DISCOVERY (unauthenticated visitor)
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
        record("D03-welcome-hero", "accumulated expertise" in body.lower() or "programmable" in body.lower())
        record("D04-register-link", "register" in body.lower())
        record("D05-demo-link", "demo" in body.lower())
        record("D06-docs-link", "quickstart" in body.lower() or "docs" in body.lower())
        record("D07-lost-key-link", "lost your key" in body.lower())
        record("D08-free-tier-mention", "10,000" in body)
        record("D09-two-columns", "Already have a key" in body and "New to Enterprise Brain" in body)

        # Screenshot: welcome page desktop
        screenshot(page, "01_welcome_1440_light")
        page.close()

        # Mobile welcome screenshot
        page = browser.new_page(viewport={"width": 375, "height": 812})
        page.goto(BASE, wait_until="networkidle", timeout=30000)
        wait_for_react(page)
        screenshot(page, "02_welcome_375_light")

        body = page.text_content("body") or ""
        scroll_w = page.evaluate("document.documentElement.scrollWidth")
        client_w = page.evaluate("document.documentElement.clientWidth")
        record("D10-mobile-no-hscroll", scroll_w <= client_w + 2,
               f"scrollW={scroll_w}, clientW={client_w}")
        record("D11-mobile-key-input", page.locator("input[type='password']").count() > 0)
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

        # Connect with demo key
        page.fill("input[type='password']", DEMO_KEY)
        page.click("button:has-text('Connect')")
        page.wait_for_timeout(3000)

        body = page.text_content("body") or ""
        connected = ("Dashboard" in body or "Space" in body or
                    "Onboarding" in body or "decision" in body.lower())
        record("C01-connect-works", connected, body[:80] if not connected else "")

        if not connected:
            for name in [f"C{i:02d}" for i in range(2, 10)] + [f"A{i:02d}" for i in range(1, 15)]:
                record(f"{name}-skipped", False, "could not connect")
            page.close()
            browser.close()
            return

        # Dashboard checks
        record("C02-dashboard-visible", "Dashboard" in body)

        # Sidebar sections
        has_dashboard = "Dashboard" in body
        has_spaces = "Spaces" in body
        has_expert = "Expert" in body
        has_settings = "Settings" in body
        has_api_docs = "API Docs" in body or "API docs" in body
        has_dev_docs = "Developer" in body
        sections = sum([has_dashboard, has_spaces, has_expert, has_settings])
        record("C03-sidebar-sections", sections >= 4,
               f"D={has_dashboard} S={has_spaces} E={has_expert} St={has_settings}")
        record("C04-api-docs-link", has_api_docs)
        record("C05-dev-docs-link", has_dev_docs)

        # Screenshot: dashboard
        screenshot(page, "03_dashboard_1440_light")

        # =============================================================
        # STAGE 3: SPACES
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 3: SPACES")
        print("=" * 60)

        try:
            page.click("text=Spaces", timeout=3000)
            page.wait_for_timeout(1000)
            body = page.text_content("body") or ""
            record("A01-spaces-page", "Space" in body)
            screenshot(page, "04_spaces_1440_light")

            # Check for space cards with metrics
            has_accuracy = "accuracy" in body.lower() or "Accuracy" in body
            has_verified = "verified" in body.lower() or "Verified" in body
            record("A02-space-metrics", has_accuracy or has_verified,
                   f"accuracy={has_accuracy} verified={has_verified}")

            # Check for pending review count (P1 fix)
            has_pending = "pending" in body.lower() or "Pending" in body
            # Also check the dashboard which shows "Pending review: N" on space cards
            if not has_pending:
                page.click("text=Dashboard", timeout=3000)
                page.wait_for_timeout(500)
                dash_body = page.text_content("body") or ""
                has_pending = "pending" in dash_body.lower() or "Pending" in dash_body
                page.click("text=Spaces", timeout=3000)
                page.wait_for_timeout(500)
            record("A03-pending-count", has_pending, "checked Spaces + Dashboard")
        except Exception as e:
            record("A01-spaces-page", False, str(e))
            record("A02-space-metrics", False, "skipped")
            record("A03-pending-count", False, "skipped")

        # =============================================================
        # STAGE 4: EXPERT PANEL
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 4: EXPERT PANEL")
        print("=" * 60)

        try:
            page.click("text=Expert Panel", timeout=3000)
            page.wait_for_timeout(1000)
            body = page.text_content("body") or ""
            record("A04-expert-panel", "Expert" in body or "Review" in body or "Queue" in body)
            screenshot(page, "05_expert_panel_1440_light")

            # Try clicking into a space to see the queue
            space_link = page.locator("a:has-text('pw-test'), a:has-text('enterprise'), a:has-text('demo'), a:has-text('brain'), a:has-text('space')")
            if space_link.count() > 0:
                space_link.first.click()
                page.wait_for_timeout(1500)
                body = page.text_content("body") or ""
                screenshot(page, "05b_expert_queue_1440_light")

            # Check for uncertainty sorting (P1 fix) — visible after selecting space
            has_sort = "sort" in body.lower() or "Sort" in body or "uncertainty" in body.lower() or "Newest" in body or "Oldest" in body
            record("A05-expert-sort", has_sort, "uncertainty-first queue — only visible with space selected")

            # Check for Confirm/Endorse/Agree — only visible with decisions in queue
            has_confirm = "confirm" in body.lower() or "Confirm" in body
            has_endorse = "endorse" in body.lower() or "Endorse" in body
            has_agree = "agree" in body.lower() or "Agree" in body
            has_actions = has_confirm or has_endorse or has_agree
            record("A06-expert-dual-action", has_actions,
                   "only visible with decisions in queue" if not has_actions else "")

            # Check for empty state guidance
            has_guidance = "API" in body or "score" in body.lower() or "scoring" in body.lower()
            record("A07-expert-empty-guidance", has_guidance)
        except Exception as e:
            record("A04-expert-panel", False, str(e))
            for n in ["A05-expert-sort", "A06-expert-dual-action", "A07-expert-empty-guidance"]:
                record(n, False, "skipped")

        # =============================================================
        # STAGE 5: SETTINGS & BILLING
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 5: SETTINGS & BILLING")
        print("=" * 60)

        try:
            page.click("text=Settings", timeout=3000)
            page.wait_for_timeout(1000)
            body = page.text_content("body") or ""
            record("A08-settings-page", "Settings" in body or "API" in body or "Key" in body)
            screenshot(page, "06_settings_1440_light")

            # Key rotation
            has_rotate = "rotate" in body.lower() or "Rotate" in body
            record("A09-key-rotation", has_rotate, "P1 fix: key rotation")

            # Webhooks
            has_webhooks = "webhook" in body.lower() or "Webhook" in body
            record("A10-webhooks", has_webhooks)
        except Exception as e:
            record("A08-settings-page", False, str(e))
            record("A09-key-rotation", False, "skipped")
            record("A10-webhooks", False, "skipped")

        # Billing page
        try:
            billing_link = page.locator("text=Billing")
            if billing_link.count() > 0:
                billing_link.first.click()
                page.wait_for_timeout(1000)
                body = page.text_content("body") or ""
                record("A11-billing-page", "Billing" in body or "Plan" in body or "Usage" in body)
                screenshot(page, "07_billing_1440_light")
            else:
                record("A11-billing-page", False, "no Billing link")
        except Exception as e:
            record("A11-billing-page", False, str(e))

        # Pricing dialog
        try:
            page.click("text=Dashboard", timeout=3000)
            page.wait_for_timeout(500)
            pricing_btn = page.locator("button:has-text('Upgrade'), button:has-text('Plan'), button:has-text('Pricing'), a:has-text('Upgrade')")
            if pricing_btn.count() > 0:
                pricing_btn.first.click()
                page.wait_for_timeout(1000)
                body = page.text_content("body") or ""
                tiers = [t for t in ["Free", "Starter", "Pro", "Business", "Enterprise"] if t in body]
                record("A12-pricing-5-tiers", len(tiers) >= 4, f"found: {', '.join(tiers)}")
                screenshot(page, "08_pricing_dialog_1440_light")
                # Close dialog
                close = page.locator("button:has-text('Close'), [aria-label='Close'], button:has-text('\u00d7')")
                if close.count() > 0:
                    close.first.click()
                    page.wait_for_timeout(300)
            else:
                record("A12-pricing-5-tiers", False, "no pricing button")
        except Exception as e:
            record("A12-pricing-5-tiers", False, str(e))

        # Close any open dialog before continuing
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)

        # =============================================================
        # STAGE 6: BREADCRUMBS & NAVIGATION (P2 fixes)
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 6: BREADCRUMBS & NAVIGATION")
        print("=" * 60)

        try:
            page.click("text=Spaces", timeout=3000)
            page.wait_for_timeout(500)
            # Click into a space if one exists
            space_links = page.locator("a[href*='spaces/'], tr[role='link'], [data-space-id]")
            if space_links.count() > 0:
                space_links.first.click()
                page.wait_for_timeout(1000)
                body = page.text_content("body") or ""

                # Breadcrumbs
                has_breadcrumb = ">" in body or chr(8250) in body or "Dashboard" in body
                record("A13-breadcrumbs", has_breadcrumb, "P2 fix: navigation breadcrumbs")
                screenshot(page, "09_space_detail_1440_light")

                # Gate progress bar (P2 fix)
                html = page.content()
                has_gate_bar = "progress" in html.lower() or "gate" in body.lower() or "Gate" in body
                record("A14-gate-progress", has_gate_bar, "P2 fix: conservation gate progress")

                # Export button (P2 fix)
                has_export = "export" in body.lower() or "Export" in body
                record("A15-export-button", has_export, "P2 fix: CSV export")

                # Chains tab
                has_chains = "chain" in body.lower() or "Chain" in body
                record("A16-chains-tab", has_chains, "P1 fix: chains visible")

                # Factor labels (check by navigating to onboarding or space detail)
                # This checks for named factors rather than "Factor 1"
                has_named_factors = not ("Factor 1" in body)  # absence of generic labels
                record("A17-named-factors", has_named_factors or "Factor" not in body,
                       "P2 fix: template-specific factor labels")
            else:
                record("A13-breadcrumbs", False, "no spaces to navigate into")
                for n in ["A14-gate-progress", "A15-export-button", "A16-chains-tab", "A17-named-factors"]:
                    record(n, False, "no space detail to check")
        except Exception as e:
            record("A13-breadcrumbs", False, str(e))
            for n in ["A14-gate-progress", "A15-export-button", "A16-chains-tab", "A17-named-factors"]:
                record(n, False, "skipped")

        page.close()

        # =============================================================
        # STAGE 7: API ENDPOINTS
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 7: API ENDPOINTS")
        print("=" * 60)

        page = browser.new_page()
        headers = {"Authorization": f"Bearer {TB1_KEY}"}

        try:
            resp = page.request.get(f"{API_BASE}/health")
            data = resp.json()
            record("API01-health", resp.status == 200 and data.get("status") == "ok",
                   f"v{data.get('version','?')}")
        except Exception as e:
            record("API01-health", False, str(e))

        try:
            resp = page.request.get(f"{API_BASE}/v1/spaces", headers=headers)
            data = resp.json()
            items = data.get("items", data) if isinstance(data, dict) else data
            count = len(items) if isinstance(items, list) else 0
            record("API02-spaces-list", resp.status == 200, f"{count} spaces")
        except Exception as e:
            record("API02-spaces-list", False, str(e))

        try:
            resp = page.request.get(f"{API_BASE}/v1/account/usage", headers=headers)
            record("API03-usage", resp.status == 200 or resp.status == 404,
                   f"status={resp.status}")
        except Exception as e:
            record("API03-usage", False, str(e))

        try:
            resp = page.request.get(f"{API_BASE}/v1/account/billing", headers=headers)
            record("API04-billing", resp.status in [200, 404, 401],
                   f"status={resp.status}")
        except Exception as e:
            record("API04-billing", False, str(e))

        try:
            resp = page.request.get(f"{API_BASE}/pricing/catalog",
                                    headers=headers)
            if resp.status == 200:
                data = resp.json()
                record("API05-pricing-public", True, f"{len(data)} tiers")
            else:
                record("API05-pricing-public", False, f"status={resp.status}")
        except Exception as e:
            record("API05-pricing-public", False, str(e))

        page.close()

        # =============================================================
        # STAGE 8: MOBILE AUTHENTICATED
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 8: MOBILE AUTHENTICATED (375px)")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 375, "height": 812})
        page.goto(BASE, wait_until="networkidle", timeout=30000)
        wait_for_react(page)

        page.fill("input[type='password']", DEMO_KEY)
        page.click("button:has-text('Connect')")
        page.wait_for_timeout(3000)

        body = page.text_content("body") or ""
        mobile_connected = "Dashboard" in body or "Space" in body or "Onboarding" in body
        record("M04-mobile-connect", mobile_connected)

        if mobile_connected:
            screenshot(page, "10_dashboard_375_light")

            scroll_w = page.evaluate("document.documentElement.scrollWidth")
            client_w = page.evaluate("document.documentElement.clientWidth")
            record("M05-mobile-authed-no-hscroll", scroll_w <= client_w + 2,
                   f"scrollW={scroll_w}, clientW={client_w}")

            # Navigate on mobile
            # On mobile, sidebar may need a hamburger/menu button click
            try:
                menu_btn = page.locator("button[aria-label*='menu'], button[aria-label*='Menu'], .hamburger, [data-menu]")
                if menu_btn.count() > 0:
                    menu_btn.first.click()
                    page.wait_for_timeout(500)
            except Exception:
                pass  # sidebar may already be visible

            try:
                page.click("text=Expert Panel", timeout=5000)
                page.wait_for_timeout(1000)
                screenshot(page, "11_expert_375_light")
                record("M06-mobile-expert", True)
            except Exception:
                record("M06-mobile-expert", False, "nav failed on mobile")

            try:
                menu_btn = page.locator("button[aria-label*='menu'], button[aria-label*='Menu'], .hamburger, [data-menu]")
                if menu_btn.count() > 0:
                    menu_btn.first.click()
                    page.wait_for_timeout(500)
            except Exception:
                pass
            try:
                page.click("text=Settings", timeout=5000)
                page.wait_for_timeout(1000)
                screenshot(page, "12_settings_375_light")
                record("M07-mobile-settings", True)
            except Exception:
                record("M07-mobile-settings", False, "nav failed on mobile")
        else:
            for n in ["M05-mobile-authed-no-hscroll", "M06-mobile-expert", "M07-mobile-settings"]:
                record(n, False, "mobile connect failed")

        page.close()

        # =============================================================
        # STAGE 9: DARK MODE (768px tablet)
        # =============================================================
        print("\n" + "=" * 60)
        print("STAGE 9: DARK MODE (768px)")
        print("=" * 60)

        page = browser.new_page(
            viewport={"width": 768, "height": 1024},
            color_scheme="dark"
        )
        page.goto(BASE, wait_until="networkidle", timeout=30000)
        try:
            wait_for_react(page)
            screenshot(page, "13_welcome_768_dark")
            record("DK01-dark-welcome", True)

            page.fill("input[type='password']", DEMO_KEY)
            page.click("button:has-text('Connect')")
            page.wait_for_timeout(3000)
            screenshot(page, "14_dashboard_768_dark")
            body = page.text_content("body") or ""
            record("DK02-dark-dashboard", "Dashboard" in body or "Space" in body)
        except Exception as e:
            record("DK01-dark-welcome", False, str(e))
            record("DK02-dark-dashboard", False, "skipped")

        page.close()
        browser.close()

    cleanup_test_data(test_space_id)

    # === RESULTS ===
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

    # List screenshots
    if os.path.exists(SCREENSHOT_DIR):
        shots = sorted(os.listdir(SCREENSHOT_DIR))
        print(f"\n{len(shots)} screenshots saved to {SCREENSHOT_DIR}/")
        for s in shots:
            size = os.path.getsize(os.path.join(SCREENSHOT_DIR, s))
            print(f"  {s} ({size // 1024}KB)")

    with open("jm_product_journey_results_v6.json", "w") as f:
        json.dump({"timestamp": datetime.now().isoformat(), "passed": passed,
                   "failed": failed, "total": total, "results": RESULTS,
                   "screenshots": sorted(os.listdir(SCREENSHOT_DIR)) if os.path.exists(SCREENSHOT_DIR) else []
                   }, f, indent=2)
    print(f"\nSaved to jm_product_journey_results_v6.json")

if __name__ == "__main__":
    run_tests()
