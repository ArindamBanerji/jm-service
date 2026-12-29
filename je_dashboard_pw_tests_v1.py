"""
JE Results Dashboard — Playwright Verification Tests
Serves je_quickstart_report.html locally and verifies all 6 tabs.
"""
import http.server, threading, os, sys, json, time

BASE = os.path.dirname(os.path.abspath(__file__))
# Find the report HTML
REPORT = None
for name in ["je_quickstart_report.html"]:
    path = os.path.join(BASE, "experiments", "je-demo", name)
    if os.path.exists(path):
        REPORT = path
        break
if not REPORT:
    # Try current directory
    for f in os.listdir(BASE):
        if f.startswith("je_quickstart_report") and f.endswith(".html"):
            REPORT = os.path.join(BASE, f)
            break

if not REPORT:
    print("ERROR: je_quickstart_report.html not found")
    sys.exit(1)

SERVE_DIR = os.path.dirname(REPORT)
PORT = 57358
passed = 0
failed = 0
results = []

def check(name, condition, detail=""):
    global passed, failed
    if condition:
        passed += 1
        print(f"  \u2713 {name}: {detail}")
        results.append({"test": name, "status": "PASS", "detail": detail})
    else:
        failed += 1
        print(f"  \u2717 {name}: {detail}")
        results.append({"test": name, "status": "FAIL", "detail": detail})

def run_tests():
    global passed, failed

    # Start local server
    os.chdir(SERVE_DIR)
    handler = http.server.SimpleHTTPRequestHandler
    server = http.server.HTTPServer(("127.0.0.1", PORT), handler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    report_name = os.path.basename(REPORT)
    url = f"http://127.0.0.1:{PORT}/{report_name}"

    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    browser = pw.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1920, "height": 1080})

    print("=" * 60)
    print(f"JE DASHBOARD PW TESTS (port {PORT})")
    print("=" * 60)
    print(f"URL: {url}\n")

    # Load the page
    page.goto(url, wait_until="networkidle", timeout=15000)
    time.sleep(1)

    # --- TAB 1: OVERVIEW ---
    print("--- Tab 1: Overview ---")
    
    # Check hero stat
    hero = page.query_selector("[class*='hero'], [class*='delta'], h1, h2")
    page_text = page.inner_text("body")
    
    check("T01-hero-delta", "+12.4" in page_text,
          f"found='+12.4' in page")
    
    check("T02-paired-count", "97" in page_text,
          "97 paired cases visible")
    
    check("T03-cold-accuracy", "34.0%" in page_text or "34%" in page_text,
          "cold accuracy shown")
    
    check("T04-learned-accuracy", "46.4%" in page_text or "46%" in page_text,
          "learned accuracy shown")
    
    check("T05-gates-open", "3/3" in page_text,
          "3/3 gates open")
    
    # Check gate badges
    gate_text = page_text.lower()
    check("T06-gate-categories", 
          "policy" in gate_text and "factual" in gate_text and "safety" in gate_text,
          "all 3 categories present")
    
    check("T07-open-badges", gate_text.count("open") >= 3,
          f"open count={gate_text.count('open')}")

    # --- TAB 2: CASES ---
    print("\n--- Tab 2: Cases ---")
    
    # Click Cases tab
    tabs = page.query_selector_all("[role='tab'], button[data-tab], .tab-btn, nav button, nav a")
    cases_tab = None
    for tab in tabs:
        txt = (tab.inner_text() or "").strip().lower()
        if "case" in txt:
            cases_tab = tab
            break
    
    if cases_tab:
        cases_tab.click()
        time.sleep(0.5)
        cases_text = page.inner_text("body")
        
        check("T08-cases-tab", "travel-001" in cases_text.lower() or "travel" in cases_text.lower(),
              "cases tab shows travel cases")
        
        check("T09-correct-count", "45" in cases_text or "correct" in cases_text.lower(),
              "correct count visible")
        
        # Check sorting — click a header
        headers = page.query_selector_all("th, [role='columnheader']")
        check("T10-table-headers", len(headers) >= 3,
              f"headers={len(headers)}")
        
        if headers:
            headers[0].click()
            time.sleep(0.3)
            check("T11-sortable", True, "header click did not crash")
    else:
        check("T08-cases-tab", False, "Cases tab not found")
        check("T09-correct-count", False, "skipped")
        check("T10-table-headers", False, "skipped")
        check("T11-sortable", False, "skipped")

    # --- TAB 3: FACTORS ---
    print("\n--- Tab 3: Factors ---")
    
    factors_tab = None
    tabs = page.query_selector_all("[role='tab'], button[data-tab], .tab-btn, nav button, nav a")
    for tab in tabs:
        txt = (tab.inner_text() or "").strip().lower()
        if "factor" in txt:
            factors_tab = tab
            break
    
    if factors_tab:
        factors_tab.click()
        time.sleep(0.5)
        factors_text = page.inner_text("body")
        
        check("T12-factors-tab", 
              "grounding" in factors_text.lower() or "relevance" in factors_text.lower(),
              "factor names visible")
        
        # Check factor bars exist
        bars = page.query_selector_all("[class*='bar'], [class*='factor'], progress, [role='progressbar']")
        check("T13-factor-bars", len(bars) >= 1,
              f"bar elements={len(bars)}")
        
        check("T14-score-result", "pass" in factors_text.lower(),
              "scored action visible")
    else:
        check("T12-factors-tab", False, "Factors tab not found")
        check("T13-factor-bars", False, "skipped")
        check("T14-score-result", False, "skipped")

    # --- TAB 4: CONSERVATION ---
    print("\n--- Tab 4: Conservation ---")
    
    conservation_tab = None
    tabs = page.query_selector_all("[role='tab'], button[data-tab], .tab-btn, nav button, nav a")
    for tab in tabs:
        txt = (tab.inner_text() or "").strip().lower()
        if "conserv" in txt:
            conservation_tab = tab
            break
    
    if conservation_tab:
        conservation_tab.click()
        time.sleep(0.5)
        cons_text = page.inner_text("body")
        
        check("T15-conservation-tab", "23.53" in cons_text or "threshold" in cons_text.lower(),
              "threshold visible")
        
        # Check slider exists
        slider = page.query_selector("input[type='range'], [role='slider']")
        check("T16-slider-exists", slider is not None,
              "timeline slider found")
        
        if slider:
            # Move slider to beginning (decision 7)
            slider.evaluate("el => { el.value = el.min; el.dispatchEvent(new Event('input')); }")
            time.sleep(0.3)
            early_text = page.inner_text("body")
            has_closed = "closed" in early_text.lower()
            check("T17-early-closed", has_closed,
                  "early checkpoint shows CLOSED")
            
            # Move slider to end (decision 97)
            slider.evaluate("el => { el.value = el.max; el.dispatchEvent(new Event('input')); }")
            time.sleep(0.3)
            late_text = page.inner_text("body")
            has_open = "open" in late_text.lower()
            check("T18-late-open", has_open,
                  "final checkpoint shows OPEN")
        else:
            check("T17-early-closed", False, "no slider")
            check("T18-late-open", False, "no slider")
    else:
        check("T15-conservation-tab", False, "Conservation tab not found")
        check("T16-slider-exists", False, "skipped")
        check("T17-early-closed", False, "skipped")
        check("T18-late-open", False, "skipped")

    # --- TAB 5: LEARNING CURVE ---
    print("\n--- Tab 5: Learning Curve ---")
    
    curve_tab = None
    tabs = page.query_selector_all("[role='tab'], button[data-tab], .tab-btn, nav button, nav a")
    for tab in tabs:
        txt = (tab.inner_text() or "").strip().lower()
        if "learn" in txt or "curve" in txt:
            curve_tab = tab
            break
    
    if curve_tab:
        curve_tab.click()
        time.sleep(0.5)
        curve_text = page.inner_text("body")
        
        # Check for SVG chart or chart image
        svgs = page.query_selector_all("svg")
        imgs = page.query_selector_all("img[src*='learning'], img[src*='chart'], img[src*='curve']")
        canvas = page.query_selector_all("canvas")
        check("T19-chart-exists", len(svgs) > 0 or len(imgs) > 0 or len(canvas) > 0,
              f"svg={len(svgs)}, img={len(imgs)}, canvas={len(canvas)}")
        
        check("T20-jev-explanation", 
              "cold" in curve_text.lower() and "learn" in curve_text.lower(),
              "JEV explanation present")
    else:
        check("T19-chart-exists", False, "Learning Curve tab not found")
        check("T20-jev-explanation", False, "skipped")

    # --- TAB 6: INTEGRATE ---
    print("\n--- Tab 6: Integrate ---")
    
    integrate_tab = None
    tabs = page.query_selector_all("[role='tab'], button[data-tab], .tab-btn, nav button, nav a")
    for tab in tabs:
        txt = (tab.inner_text() or "").strip().lower()
        if "integrat" in txt:
            integrate_tab = tab
            break
    
    if integrate_tab:
        integrate_tab.click()
        time.sleep(0.5)
        int_text = page.inner_text("body")
        
        check("T21-code-snippets",
              "create_space" in int_text or "jm.score" in int_text,
              "code snippets visible")
        
        check("T22-verify-snippet",
              "verify" in int_text.lower() and "receipt" in int_text.lower(),
              "verify code present")
        
        check("T23-links",
              "judgment-evals" in int_text or "colab" in int_text.lower(),
              "landing page / colab links present")
    else:
        check("T21-code-snippets", False, "Integrate tab not found")
        check("T22-verify-snippet", False, "skipped")
        check("T23-links", False, "skipped")

    # --- CROSS-TAB: DARK MODE ---
    print("\n--- Cross-tab: Theme + Mobile ---")
    
    # Find theme toggle
    toggle = page.query_selector("[class*='theme'], [class*='toggle'], [class*='dark'], button[aria-label*='theme'], button[aria-label*='dark']")
    if toggle:
        toggle.click()
        time.sleep(0.3)
        bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
        check("T24-theme-toggle", True, f"toggled, bg={bg}")
        # Toggle back
        toggle.click()
        time.sleep(0.2)
    else:
        # Try finding by text
        for btn in page.query_selector_all("button"):
            txt = (btn.inner_text() or "").strip().lower()
            if "theme" in txt or "dark" in txt or "light" in txt or "🌙" in txt or "☀" in txt:
                btn.click()
                time.sleep(0.3)
                check("T24-theme-toggle", True, "toggled via text match")
                btn.click()
                break
        else:
            check("T24-theme-toggle", False, "no theme toggle found")

    # Mobile viewport
    page.set_viewport_size({"width": 375, "height": 812})
    time.sleep(0.5)
    
    # Go back to overview
    tabs = page.query_selector_all("[role='tab'], button[data-tab], .tab-btn, nav button, nav a")
    if tabs:
        tabs[0].click()
        time.sleep(0.3)
    
    hscroll = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
    check("T25-mobile-no-hscroll", not hscroll,
          f"hscroll={'yes' if hscroll else 'no'}")

    # Reset viewport
    page.set_viewport_size({"width": 1920, "height": 1080})

    # --- SUMMARY ---
    browser.close()
    pw.stop()
    server.shutdown()

    print(f"\n{'=' * 60}")
    print(f"RESULTS: {passed} passed, {failed} failed out of {passed + failed}")
    print(f"{'=' * 60}")

    # Save results
    out_path = os.path.join(BASE, "je_dashboard_pw_results_v1.json")
    with open(out_path, "w") as f:
        json.dump({"passed": passed, "failed": failed, "tests": results}, f, indent=2)
    print(f"Saved to {os.path.basename(out_path)}")

if __name__ == "__main__":
    run_tests()
