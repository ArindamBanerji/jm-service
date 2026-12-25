"""
JM Enterprise Brain — HF Demo Full Test Suite v3
Tests all 4 demo pages on live HF Space with pre-filled demo key.
Run: python jm_hf_demo_tests_v3.py
Requires: pip install playwright && python -m playwright install chromium
"""
import json, time, sys
from datetime import datetime
from playwright.sync_api import sync_playwright, expect

BASE = "https://abanerji-rgi-demo.static.hf.space"
DEMO_KEY = "jm_sk_TOrKxCwVN8fOCo9r0492sm3uzbq238V4bN0WqP1wV5w"
RESULTS = []

def record(name, passed, detail=""):
    status = "PASS" if passed else "FAIL"
    RESULTS.append({"name": name, "status": status, "detail": detail})
    icon = "✓" if passed else "✗"
    print(f"  {icon} {name}" + (f" — {detail}" if detail and not passed else ""))

def run_tests():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # ============================================================
        # SUITE 1: brain_demo.html — 12-tab EB Demo
        # ============================================================
        print("\n" + "=" * 60)
        print("SUITE 1: brain_demo.html (Enterprise Brain Demo)")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(f"{BASE}/brain_demo.html", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)

        # S1-01: Page loads
        try:
            title = page.title()
            record("BD01-page-loads", bool(title), title)
        except Exception as e:
            record("BD01-page-loads", False, str(e))

        # S1-02: Demo key pre-filled
        try:
            key_val = page.input_value("#api-key")
            record("BD02-demo-key-prefilled", DEMO_KEY in key_val)
        except Exception as e:
            record("BD02-demo-key-prefilled", False, str(e))

        # S1-03: "Use demo data" button visible
        try:
            btn = page.locator("#use-sample")
            record("BD03-use-demo-visible", btn.is_visible())
        except Exception as e:
            record("BD03-use-demo-visible", False, str(e))

        # S1-04: "Take the guided tour" button visible
        try:
            btn = page.locator("#tour-start")
            record("BD04-tour-btn-visible", btn.is_visible())
        except Exception as e:
            record("BD04-tour-btn-visible", False, str(e))

        # S1-05: Click "Use demo data" → tour starts
        try:
            page.click("#use-sample")
            page.wait_for_timeout(1000)
            tour_bar = page.locator("#tour-bar")
            is_visible = not tour_bar.get_attribute("hidden")
            tour_text = page.text_content("#tour-step") or ""
            record("BD05-demo-starts-tour", is_visible and "Step 1" in tour_text,
                   tour_text[:60])
        except Exception as e:
            record("BD05-demo-starts-tour", False, str(e))

        # S1-06: Step through all 6 tour stops
        try:
            steps_seen = 1
            for i in range(5):
                page.click("#tour-next")
                page.wait_for_timeout(800)
                txt = page.text_content("#tour-step") or ""
                if f"Step {i+2}" in txt:
                    steps_seen += 1
            record("BD06-tour-6-steps", steps_seen == 6, f"saw {steps_seen}/6 steps")
        except Exception as e:
            record("BD06-tour-6-steps", False, str(e))

        # S1-07: Finish tour → completion message
        try:
            page.click("#tour-next")  # "Finish tour" on step 6
            page.wait_for_timeout(1000)
            toast = page.locator(".tour-tip[role='status']")
            has_toast = toast.count() > 0 and "Tour complete" in (toast.first.text_content() or "")
            record("BD07-tour-completion-msg", has_toast)
        except Exception as e:
            record("BD07-tour-completion-msg", False, str(e))

        # S1-08: All 12 tabs exist
        try:
            tabs = page.locator("[data-tab]")
            count = tabs.count()
            record("BD08-12-tabs-exist", count >= 12, f"found {count} tabs")
        except Exception as e:
            record("BD08-12-tabs-exist", False, str(e))

        # S1-09: Click each tab — no console errors
        try:
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            tabs = page.locator("[data-tab]")
            for i in range(tabs.count()):
                tabs.nth(i).click()
                page.wait_for_timeout(300)
            record("BD09-all-tabs-clickable", len(errors) == 0,
                   f"{len(errors)} errors" if errors else "")
        except Exception as e:
            record("BD09-all-tabs-clickable", False, str(e))

        # S1-10: Connect with demo key → live API
        try:
            # Go back to Setup tab
            page.locator("[data-tab='setup']").click()
            page.wait_for_timeout(500)
            # Key should be pre-filled, click Connect
            connect_btn = page.locator("button:has-text('Connect')")
            if connect_btn.count() > 0:
                connect_btn.first.click()
                page.wait_for_timeout(3000)
                status = page.text_content("#status-text") or ""
                record("BD10-live-connect", "Connected" in status, status)
            else:
                record("BD10-live-connect", False, "No Connect button found")
        except Exception as e:
            record("BD10-live-connect", False, str(e))

        page.close()

        # ============================================================
        # SUITE 2: expert.html — 3-Layer Expert Demo
        # ============================================================
        print("\n" + "=" * 60)
        print("SUITE 2: expert.html (Expert Demo)")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(f"{BASE}/expert.html", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)

        # S2-01: Page loads
        try:
            title = page.title()
            record("EX01-page-loads", bool(title), title)
        except Exception as e:
            record("EX01-page-loads", False, str(e))

        # S2-02: Demo key pre-filled
        try:
            key_val = page.input_value("#api-key")
            record("EX02-demo-key-prefilled", DEMO_KEY in key_val)
        except Exception as e:
            record("EX02-demo-key-prefilled", False, str(e))

        # S2-03: 4 tabs exist (Knowledge, Feedback, Transfer, The Proof)
        try:
            tabs = page.locator("[role='tab']")
            count = tabs.count()
            record("EX03-4-tabs-exist", count >= 4, f"found {count} tabs")
        except Exception as e:
            record("EX03-4-tabs-exist", False, str(e))

        # S2-04: Click through each tab
        try:
            tabs = page.locator("[role='tab']")
            tab_names = []
            for i in range(tabs.count()):
                tabs.nth(i).click()
                page.wait_for_timeout(500)
                tab_names.append(tabs.nth(i).text_content() or f"tab{i}")
            record("EX04-tabs-clickable", len(tab_names) >= 4,
                   ", ".join(tab_names[:6]))
        except Exception as e:
            record("EX04-tabs-clickable", False, str(e))

        # S2-05: Connect with demo key
        try:
            form = page.locator("#connect-form")
            if form.count() > 0:
                form.locator("button[type='submit']").click()
                page.wait_for_timeout(3000)
                status = page.text_content("#space-status") or ""
                record("EX05-live-connect", "connect" not in status.lower() or "Connected" in status,
                       status[:60])
            else:
                record("EX05-live-connect", False, "No connect form")
        except Exception as e:
            record("EX05-live-connect", False, str(e))

        page.close()

        # ============================================================
        # SUITE 3: brain.html — Landing Page
        # ============================================================
        print("\n" + "=" * 60)
        print("SUITE 3: brain.html (Landing Page)")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(f"{BASE}/brain.html", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)

        # S3-01: Page loads with product name
        try:
            body = page.text_content("body") or ""
            record("LP01-page-loads", "Enterprise Brain" in body)
        except Exception as e:
            record("LP01-page-loads", False, str(e))

        # S3-02: All 5 pricing tiers present
        try:
            html = page.content()
            tiers = ["Free", "Starter", "Pro", "Business", "Enterprise"]
            found = [t for t in tiers if f"<h3>{t}</h3>" in html]
            record("LP02-5-tiers", len(found) == 5, f"found: {', '.join(found)}")
        except Exception as e:
            record("LP02-5-tiers", False, str(e))

        # S3-03: Correct prices
        try:
            html = page.content()
            prices_ok = ("$0" in html and "$49" in html and "$149" in html
                         and "$399" in html and "Custom" in html)
            record("LP03-correct-prices", prices_ok)
        except Exception as e:
            record("LP03-correct-prices", False, str(e))

        # S3-04: Starter shows 5 spaces (not 3)
        try:
            html = page.content()
            record("LP04-starter-5-spaces", "5 decision spaces" in html,
                   "3 spaces" if "3 decision spaces" in html else "5 spaces OK")
        except Exception as e:
            record("LP04-starter-5-spaces", False, str(e))

        # S3-05: Pro shows 15 spaces, NO drift
        try:
            # Find Pro card content
            pro_card = page.locator("article.plan:has(h3:text('Pro'))")
            pro_text = pro_card.text_content() or ""
            has_15 = "15 spaces" in pro_text
            no_drift = "drift" not in pro_text.lower() and "Drift" not in pro_text
            record("LP05-pro-15-no-drift", has_15 and no_drift,
                   f"15spaces={has_15}, noDrift={no_drift}")
        except Exception as e:
            record("LP05-pro-15-no-drift", False, str(e))

        # S3-06: NBP brain graphic visible
        try:
            imgs = page.locator("img")
            any_brain = False
            for i in range(imgs.count()):
                src = imgs.nth(i).get_attribute("src") or ""
                alt = imgs.nth(i).get_attribute("alt") or ""
                if "brain" in alt.lower() or "brain" in src.lower() or "data:image/jpeg" in src:
                    nat_w = imgs.nth(i).evaluate("el => el.naturalWidth")
                    if nat_w and nat_w > 100:
                        any_brain = True
                        break
            record("LP06-brain-graphic", any_brain)
        except Exception as e:
            record("LP06-brain-graphic", False, str(e))

        # S3-07: Architecture section
        try:
            body = page.text_content("body") or ""
            record("LP07-architecture", "Capture" in body and "Learn" in body)
        except Exception as e:
            record("LP07-architecture", False, str(e))

        # S3-08: Code snippet
        try:
            code = page.locator("pre, code")
            has_code = code.count() > 0
            record("LP08-code-snippet", has_code)
        except Exception as e:
            record("LP08-code-snippet", False, str(e))

        # S3-09: Demo links point to working URLs
        try:
            links = page.locator("a[href*='brain_demo'], a[href*='expert']")
            count = links.count()
            record("LP09-demo-links", count >= 2, f"found {count} demo links")
        except Exception as e:
            record("LP09-demo-links", False, str(e))

        page.close()

        # ============================================================
        # SUITE 4: Mobile Tests (375px)
        # ============================================================
        print("\n" + "=" * 60)
        print("SUITE 4: Mobile (375px)")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 375, "height": 812})

        # S4-01: Landing page — no horizontal scroll
        try:
            page.goto(f"{BASE}/brain.html", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)
            scroll_w = page.evaluate("document.documentElement.scrollWidth")
            client_w = page.evaluate("document.documentElement.clientWidth")
            record("M01-no-hscroll", scroll_w <= client_w + 2,
                   f"scrollW={scroll_w}, clientW={client_w}")
        except Exception as e:
            record("M01-no-hscroll", False, str(e))

        # S4-02: Pricing cards stack to 1 column at 375px
        try:
            cards = page.locator("article.plan")
            if cards.count() >= 2:
                box0 = cards.nth(0).bounding_box()
                box1 = cards.nth(1).bounding_box()
                # Stacked = second card's top is below first card's bottom
                stacked = box1["y"] > box0["y"] + box0["height"] - 5
                record("M02-pricing-stacked", stacked,
                       f"card0 bottom={box0['y']+box0['height']:.0f}, card1 top={box1['y']:.0f}")
            else:
                record("M02-pricing-stacked", False, "not enough cards")
        except Exception as e:
            record("M02-pricing-stacked", False, str(e))

        # S4-03: brain_demo mobile — tab bar scrollable
        try:
            page.goto(f"{BASE}/brain_demo.html", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)
            tabs_el = page.locator("#tabs")
            scroll_w = tabs_el.evaluate("el => el.scrollWidth")
            client_w = tabs_el.evaluate("el => el.clientWidth")
            record("M03-tabs-scrollable", scroll_w > client_w,
                   f"scrollW={scroll_w}, clientW={client_w}")
        except Exception as e:
            record("M03-tabs-scrollable", False, str(e))

        # S4-04: expert.html mobile loads
        try:
            page.goto(f"{BASE}/expert.html", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1000)
            body = page.text_content("body") or ""
            record("M04-expert-mobile", len(body) > 100)
        except Exception as e:
            record("M04-expert-mobile", False, str(e))

        page.close()

        # ============================================================
        # SUITE 5: Cross-Page Navigation
        # ============================================================
        print("\n" + "=" * 60)
        print("SUITE 5: Cross-Page Navigation")
        print("=" * 60)

        page = browser.new_page(viewport={"width": 1440, "height": 900})

        # S5-01: brain_demo has shared nav
        try:
            page.goto(f"{BASE}/brain_demo.html", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1000)
            nav = page.locator("nav[aria-label='Demo suite']")
            record("NAV01-brain-demo-nav", nav.count() > 0)
        except Exception as e:
            record("NAV01-brain-demo-nav", False, str(e))

        # S5-02: Current page highlighted
        try:
            current = page.locator("[aria-current='page']")
            text = current.first.text_content() if current.count() > 0 else ""
            record("NAV02-current-highlight", "Brain" in text, text)
        except Exception as e:
            record("NAV02-current-highlight", False, str(e))

        # S5-03: Navigate to expert via nav
        try:
            page.click("nav[aria-label='Demo suite'] a[href*='expert']")
            page.wait_for_url("**/expert.html", timeout=10000)
            record("NAV03-nav-to-expert", "expert" in page.url)
        except Exception as e:
            record("NAV03-nav-to-expert", False, str(e))

        # S5-04: Expert has same nav, expert highlighted
        try:
            current = page.locator("[aria-current='page']")
            text = current.first.text_content() if current.count() > 0 else ""
            record("NAV04-expert-highlighted", "Expert" in text, text)
        except Exception as e:
            record("NAV04-expert-highlighted", False, str(e))

        # S5-05: Navigate to index via nav
        try:
            page.click("nav[aria-label='Demo suite'] a[href*='index']")
            page.wait_for_url("**/index.html", timeout=10000)
            record("NAV05-nav-to-index", "index" in page.url)
        except Exception as e:
            record("NAV05-nav-to-index", False, str(e))

        # S5-06: Index has nav, JE highlighted
        try:
            current = page.locator("[aria-current='page']")
            text = current.first.text_content() if current.count() > 0 else ""
            record("NAV06-index-highlighted", "Judgment" in text or "Eval" in text, text)
        except Exception as e:
            record("NAV06-index-highlighted", False, str(e))

        page.close()
        browser.close()

    # ============================================================
    # RESULTS SUMMARY
    # ============================================================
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

    with open("jm_hf_demo_test_results_v3.json", "w") as f:
        json.dump({"timestamp": datetime.now().isoformat(),
                   "passed": passed, "failed": failed,
                   "total": len(RESULTS), "results": RESULTS}, f, indent=2)
    print(f"\nSaved to jm_hf_demo_test_results_v3.json")

if __name__ == "__main__":
    run_tests()
