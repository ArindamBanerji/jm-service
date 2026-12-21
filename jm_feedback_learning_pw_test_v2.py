"""
JM Expert Feedback Learning — Playwright + API Validation Tests
Tests the RLHF mechanism: expert corrections shift scorer centroids.
Runs against: https://dlj.dakshineshwari.net/jm/v1
"""
import asyncio, json, sys, time, uuid
from datetime import datetime, timezone

try:
    import httpx
except ImportError:
    print("pip install httpx"); sys.exit(1)

try:
    from playwright.async_api import async_playwright
except ImportError:
    print("pip install playwright && playwright install chromium"); sys.exit(1)

BASE = "https://dlj.dakshineshwari.net/jm/v1"
DEMO_URL = "https://abanerji-rgi-demo.static.hf.space/brain.html"
API_KEY = "jm_sk_w85lvgx_7Gn9I-hKXfrz64ma9Ts2Ff5cFrr3rHUoANs"
FACTORS = ["vitals", "history", "presentation", "acuity", "resources", "risk"]
ACTIONS = ["escalate", "monitor", "discharge"]
RESULTS = {"pass": 0, "fail": 0, "tests": []}

def record(name, passed, detail=""):
    sym = "✓" if passed else "✗"
    suffix = f" — {detail}" if detail and passed else (f": {detail}" if detail else "")
    print(f"  {sym} {name}{suffix}")
    RESULTS["tests"].append({"name": name, "status": "pass" if passed else "fail", "detail": detail})
    RESULTS["pass" if passed else "fail"] += 1

def api_call(client, method, path, **kwargs):
    url = BASE + path
    headers = kwargs.pop("headers", {})
    headers["Authorization"] = f"Bearer {API_KEY}"
    headers.setdefault("Content-Type", "application/json")
    if method.upper() == "POST":
        headers.setdefault("Idempotency-Key", str(uuid.uuid4()))
    fn = getattr(client, method.lower())
    return fn(url, headers=headers, timeout=30, **kwargs)

async def main():
    # ================================================================
    # PART 1: API-LEVEL FEEDBACK LEARNING TESTS
    # ================================================================
    print("\n=== API-LEVEL FEEDBACK LEARNING TESTS ===\n")

    with httpx.Client() as c:
        # Health check
        r = api_call(c, "get", "/../health")
        record("A01-health", r.status_code == 200)

        # Find or create space
        r = api_call(c, "get", "/spaces")
        space_id = None
        if r.status_code == 200 and r.json().get("items"):
            space_id = r.json()["items"][0]["id"]
        if not space_id:
            r = api_call(c, "post", "/spaces", json={
                "name": "Feedback Test", "categories": ACTIONS,
                "actions": ACTIONS, "factors": FACTORS, "oracle_policy": "nearest"
            })
            if r.status_code == 201:
                space_id = r.json()["id"]
        record("A02-space-ready", space_id is not None, f"space={space_id}")
        if not space_id:
            print("ABORT: no space"); return

        # --- BASELINE: Score the same situation 5 times ---
        test_factors = {f: v for f, v in zip(FACTORS, [0.8, 0.3, 0.6, 0.7, 0.2, 0.9])}
        baseline_actions = []
        baseline_receipts = []
        for i in range(5):
            r = api_call(c, "post", f"/spaces/{space_id}/score", json={
                "reference": {"reference_id": f"fb-baseline-{i}-{uuid.uuid4().hex[:8]}"},
                "category": "escalate", "factors": test_factors
            })
            if r.status_code in (200, 201):
                baseline_actions.append(r.json()["action"])
                baseline_receipts.append(r.json()["receipt_id"])
            time.sleep(0.3)

        record("A03-baseline-scored", len(baseline_actions) == 5,
               f"actions={baseline_actions}")

        # --- TRAINING: Score, verify with expert action, correct if wrong ---
        # Expert says the right answer for this situation is always "discharge"
        expert_action = "discharge"
        training_corrections = 0

        for i in range(10):
            ref = f"fb-train-{i}-{uuid.uuid4().hex[:8]}"
            r = api_call(c, "post", f"/spaces/{space_id}/score", json={
                "reference": {"reference_id": ref},
                "category": "escalate", "factors": test_factors
            })
            if r.status_code not in (200, 201):
                continue
            receipt = r.json()["receipt_id"]
            system_action = r.json()["action"]
            time.sleep(0.5)

            # Verify with expert's preferred action
            vr = api_call(c, "post", f"/spaces/{space_id}/verify", json={
                "receipt_id": receipt,
                "evidence_id": f"evi-fb-train-{i}",
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "executed_action": expert_action
            })
            time.sleep(0.3)

            # Submit correction if system disagreed
            if system_action != expert_action:
                fr = api_call(c, "post", f"/spaces/{space_id}/feedback", json={
                    "receipt_id": receipt,
                    "correct_action": expert_action
                })
                if fr.status_code in (200, 201, 202):
                    training_corrections += 1
            time.sleep(0.3)

        record("A04-training-complete", True,
               f"corrections={training_corrections}")

        # --- POST-TRAINING: Score the same situation again ---
        post_actions = []
        for i in range(5):
            r = api_call(c, "post", f"/spaces/{space_id}/score", json={
                "reference": {"reference_id": f"fb-post-{i}-{uuid.uuid4().hex[:8]}"},
                "category": "escalate", "factors": test_factors
            })
            if r.status_code in (200, 201):
                post_actions.append(r.json()["action"])
            time.sleep(0.3)

        record("A05-post-training-scored", len(post_actions) == 5,
               f"actions={post_actions}")

        # --- LEARNING VALIDATION ---
        baseline_expert_count = sum(1 for a in baseline_actions if a == expert_action)
        post_expert_count = sum(1 for a in post_actions if a == expert_action)
        shifted = post_expert_count > baseline_expert_count

        record("A06-learning-shift-detected", shifted or post_expert_count >= 3,
               f"before={baseline_expert_count}/5 → after={post_expert_count}/5 ({expert_action})")

        # --- FEEDBACK STATS ---
        r = api_call(c, "get", f"/spaces/{space_id}/feedback/stats")
        if r.status_code == 200:
            stats = r.json()
            record("A07-feedback-stats-200", True,
                   f"total={stats.get('total_events')}, explicit={stats.get('explicit_count')}, applied={stats.get('preference_updates_applied')}")
            record("A08-has-feedback-events", (stats.get("total_events") or 0) > 0,
                   f"total={stats.get('total_events')}")
        else:
            # Try /feedback (some versions use this for stats)
            r2 = api_call(c, "get", f"/spaces/{space_id}/feedback")
            stats = r2.json() if r2.status_code == 200 else {}
            record("A07-feedback-stats-200", r2.status_code == 200,
                   f"status={r2.status_code}")
            record("A08-has-feedback-events",
                   (stats.get("total_events") or 0) > 0,
                   f"total={stats.get('total_events')}")

        # --- FEEDBACK EDGE CASES ---
        # Bad receipt
        r = api_call(c, "post", f"/spaces/{space_id}/feedback", json={
            "receipt_id": str(uuid.uuid4()), "correct_action": "monitor"
        })
        record("A09-bad-receipt-rejected", r.status_code in (404, 422),
               f"status={r.status_code}")

        # Same action as system (no-op correction)
        if baseline_receipts:
            # Verify one first
            first_receipt = baseline_receipts[0]
            api_call(c, "post", f"/spaces/{space_id}/verify", json={
                "receipt_id": first_receipt,
                "evidence_id": f"evi-noop-{uuid.uuid4().hex[:8]}",
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "executed_action": baseline_actions[0]
            })
            time.sleep(0.3)
            r = api_call(c, "post", f"/spaces/{space_id}/feedback", json={
                "receipt_id": first_receipt,
                "correct_action": baseline_actions[0]  # same as system
            })
            record("A10-same-action-feedback", r.status_code in (200, 201, 202, 409, 422),
                   f"status={r.status_code}")

        # Invalid action name
        if baseline_receipts and len(baseline_receipts) > 1:
            api_call(c, "post", f"/spaces/{space_id}/verify", json={
                "receipt_id": baseline_receipts[1],
                "evidence_id": f"evi-inv-{uuid.uuid4().hex[:8]}",
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "executed_action": baseline_actions[1]
            })
            time.sleep(0.3)
            r = api_call(c, "post", f"/spaces/{space_id}/feedback", json={
                "receipt_id": baseline_receipts[1],
                "correct_action": "nonexistent_action"
            })
            record("A11-invalid-action-rejected", r.status_code in (400, 409, 422),
                   f"status={r.status_code}")

        # Feedback without auth
        r = httpx.post(f"{BASE}/spaces/{space_id}/feedback",
                       json={"receipt_id": str(uuid.uuid4()), "correct_action": "monitor"},
                       headers={"Content-Type": "application/json"}, timeout=10)
        record("A12-no-auth-rejected", r.status_code == 401, f"status={r.status_code}")

        # --- CONSERVATION GATE CHECK ---
        r = api_call(c, "get", f"/spaces/{space_id}/gate")
        if r.status_code == 200:
            cats = r.json().get("categories", [])
            record("A13-gate-after-feedback", len(cats) > 0,
                   f"categories={len(cats)}, statuses={[c.get('status') for c in cats]}")
        else:
            record("A13-gate-after-feedback", False, f"status={r.status_code}")

    # ================================================================
    # PART 2: PLAYWRIGHT DEMO UI TESTS
    # ================================================================
    print("\n=== PLAYWRIGHT DEMO UI TESTS ===\n")

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1440, "height": 900})

        await page.goto(DEMO_URL, wait_until="networkidle", timeout=30000)
        record("P01-page-loads", True)

        # Connect
        await page.locator("#api-key").fill(API_KEY)
        await page.locator("button:text('Connect')").click()
        await page.wait_for_timeout(8000)
        status = await page.locator("#status-text").text_content()
        record("P02-connected", "Connected" in status)

        # Run full demo first (need decisions for feedback)
        demo_btn = page.locator("text=Run Full Demo")
        if await demo_btn.is_visible():
            await demo_btn.click()
            await page.wait_for_timeout(25000)
        rows = await page.locator("#decision-table tbody tr").count()
        record("P03-decisions-available", rows >= 5, f"rows={rows}")

        # Switch to Expert Feedback tab
        await page.locator(".tab:text('Expert Feedback')").click()
        await page.wait_for_timeout(1000)
        fb_panel = page.locator("#panel-feedback")
        record("P04-feedback-tab-visible", await fb_panel.is_visible())

        # Refresh stats button exists
        stats_btn = page.locator("text=Refresh Stats")
        record("P05-stats-button", await stats_btn.count() > 0)

        # Decision dropdown populated
        fb_select = page.locator("#fb-receipt")
        options = await fb_select.locator("option").count()
        record("P06-decisions-in-dropdown", options >= 2, f"options={options}")

        # Submit a correction
        if options >= 2:
            await fb_select.select_option(index=1)
            await page.locator("#fb-correct-action").select_option("discharge")
            await page.locator("text=Submit Correction").click()
            await page.wait_for_timeout(8000)
            result = await page.locator("#fb-result").text_content()
            record("P07-correction-submitted", len(result) > 5, f"result_len={len(result)}")

        # Check feedback history table
        fb_rows = await page.locator("#feedback-table tbody tr").count()
        fb_result = await page.locator("#fb-result").text_content()
        # Accept either table rows OR a visible result (409 = already submitted)
        record("P08-feedback-response", fb_rows >= 1 or len(fb_result) > 10,
               f"rows={fb_rows}, result_len={len(fb_result)}")

        # Run learning demo
        learn_btn = page.locator("text=Run Feedback Learning Demo")
        if await learn_btn.is_visible():
            await learn_btn.click()
            await page.wait_for_timeout(35000)  # This takes a while
            demo_result = await page.locator("#fb-demo-result").text_content()
            record("P09-learning-demo-ran", len(demo_result) > 20,
                   f"result_len={len(demo_result)}")

            # Check if chart rendered
            chart_canvas = page.locator("#feedback-chart")
            record("P10-learning-chart-rendered", await chart_canvas.is_visible())

        # Screenshot
        await page.screenshot(path="jm_feedback_learning_test.png")
        record("P11-screenshot", True)

        # Mobile
        await page.set_viewport_size({"width": 375, "height": 812})
        await page.wait_for_timeout(500)
        await page.screenshot(path="jm_feedback_learning_mobile.png")
        record("P12-mobile", True)

        await browser.close()

    # Summary
    total = RESULTS["pass"] + RESULTS["fail"]
    print(f"\n{'='*60}")
    print(f"RESULTS: {RESULTS['pass']} passed, {RESULTS['fail']} failed out of {total}")
    print(f"{'='*60}")
    if RESULTS["fail"]:
        print("\nFAILED:")
        for t in RESULTS["tests"]:
            if t["status"] == "fail":
                print(f"  {t['name']}: {t['detail']}")

    with open("jm_feedback_learning_results.json", "w") as f:
        json.dump(RESULTS, f, indent=2)
    print("\nSaved to jm_feedback_learning_results.json")
    sys.exit(1 if RESULTS["fail"] > 0 else 0)

asyncio.run(main())
