"""
Capture 3 screenshots from the JE Results Dashboard for the landing page.
Serves je_quickstart_report.html locally and captures:
  1. Overview tab (hero +12.4pp)
  2. Conservation tab (slider at final checkpoint)
  3. Learning Curve tab
"""
import http.server, threading, os, time

BASE = os.environ.get("CLAUDE_JM", os.path.dirname(os.path.abspath(__file__)))
REPORT = os.path.join(BASE, "experiments", "je-demo", "je_quickstart_report.html")
OUT = os.path.join(BASE, "experiments", "je-demo", "screenshots_je")
PORT = 57360

if not os.path.exists(REPORT):
    print(f"ERROR: {REPORT} not found")
    exit(1)

os.makedirs(OUT, exist_ok=True)
SERVE_DIR = os.path.dirname(REPORT)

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
page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)

page.goto(url, wait_until="networkidle", timeout=15000)
time.sleep(1)

# 1. Overview tab (should be default)
print("Capturing Overview tab...")
page.screenshot(path=os.path.join(OUT, "je_dashboard_overview.png"), full_page=False)
print(f"  Saved: je_dashboard_overview.png ({os.path.getsize(os.path.join(OUT, 'je_dashboard_overview.png'))//1024}KB)")

# 2. Conservation tab
print("Capturing Conservation tab...")
tabs = page.query_selector_all("[role='tab'], button[data-tab], .tab-btn, nav button, nav a")
for tab in tabs:
    txt = (tab.inner_text() or "").strip().lower()
    if "conserv" in txt:
        tab.click()
        break
time.sleep(0.5)
# Move slider to final checkpoint
slider = page.query_selector("input[type='range'], [role='slider']")
if slider:
    slider.evaluate("el => { el.value = el.max; el.dispatchEvent(new Event('input')); }")
    time.sleep(0.3)
page.screenshot(path=os.path.join(OUT, "je_dashboard_conservation.png"), full_page=False)
print(f"  Saved: je_dashboard_conservation.png ({os.path.getsize(os.path.join(OUT, 'je_dashboard_conservation.png'))//1024}KB)")

# 3. Learning Curve tab
print("Capturing Learning Curve tab...")
tabs = page.query_selector_all("[role='tab'], button[data-tab], .tab-btn, nav button, nav a")
for tab in tabs:
    txt = (tab.inner_text() or "").strip().lower()
    if "learn" in txt or "curve" in txt:
        tab.click()
        break
time.sleep(0.5)
page.screenshot(path=os.path.join(OUT, "je_dashboard_curve.png"), full_page=False)
print(f"  Saved: je_dashboard_curve.png ({os.path.getsize(os.path.join(OUT, 'je_dashboard_curve.png'))//1024}KB)")

browser.close()
pw.stop()
server.shutdown()

print(f"\n{'='*60}")
for f in ["je_dashboard_overview.png", "je_dashboard_conservation.png", "je_dashboard_curve.png"]:
    path = os.path.join(OUT, f)
    if os.path.exists(path):
        print(f"  {f}: {os.path.getsize(path)//1024}KB")
    else:
        print(f"  {f}: MISSING")
print(f"{'='*60}")
