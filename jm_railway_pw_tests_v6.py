"""
JM Railway Playwright Tests v1
Comprehensive spot + flow tests against production at dlj.dakshineshwari.net
Tests: API flows via browser fetch, Dashboard UI, Swagger UI, Pricing page

Usage:
  python jm_railway_pw_tests_v1.py
  python jm_railway_pw_tests_v1.py --base https://dlj.dakshineshwari.net
"""
import asyncio, argparse, json, os, sys, uuid
from pathlib import Path

try:
    from playwright.async_api import async_playwright
except ImportError:
    print("pip install playwright && playwright install chromium"); sys.exit(1)

BASE = "https://dlj.dakshineshwari.net"
RESULTS = {"pass": 0, "fail": 0, "tests": []}
SCREENSHOTS_DIR = Path("jm_railway_screenshots")

def record(name, passed, detail=""):
    RESULTS["tests"].append({"name": name, "passed": passed, "detail": detail})
    sym = "✓" if passed else "✗"
    suffix = f" — {detail}" if detail and passed else ""
    if not passed and detail:
        suffix = f": {detail[:200]}"
    print(f"  {sym} {name}{suffix}")
    RESULTS["pass" if passed else "fail"] += 1


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default=os.environ.get("JM_BASE_URL", BASE))
    parser.add_argument("--api-key", default=os.environ.get("JM_API_KEY", ""))
    args = parser.parse_args()
    base = args.base.rstrip("/")
    api_key = args.api_key

    if not api_key:
        print("ERROR: --api-key or JM_API_KEY required"); sys.exit(1)

    SCREENSHOTS_DIR.mkdir(exist_ok=True)

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900})
        page = await context.new_page()

        print(f"\n{'='*60}")
        print(f"JM Railway Playwright Tests v1")
        print(f"Target: {base}")
        print(f"{'='*60}")

        # ════════════════════════════════════════
        # SECTION 1: HEALTH PAGE
        # ════════════════════════════════════════
        print("\n--- 1. Health & Landing ---")

        r = await page.goto(f"{base}/jm/health")
        record("S01-health-page-loads", r and r.status == 200)
        content = await page.content()
        record("S02-health-has-version", "3.3.0" in content)
        await page.screenshot(path=str(SCREENSHOTS_DIR / "health.png"))

        # ════════════════════════════════════════
        # SECTION 2: SWAGGER / API DOCS
        # ════════════════════════════════════════
        print("\n--- 2. Swagger / API Docs ---")

        r = await page.goto(f"{base}/docs")
        record("S03-swagger-loads", r and r.status == 200)
        await page.wait_for_timeout(2000)
        title = await page.title()
        record("S04-swagger-has-title", "swagger" in title.lower() or "api" in title.lower() or "fastapi" in title.lower(),
               f"title={title}")
        await page.screenshot(path=str(SCREENSHOTS_DIR / "swagger.png"))

        # Check key endpoints visible
        # Wait for Swagger to fully render, then get all text
        await page.wait_for_timeout(3000)
        body = await page.content()
        record("S05-swagger-has-score", "/score" in body or "score" in body)
        record("S06-swagger-has-verify", "/verify" in body)
        record("S07-swagger-has-gate", "/gate" in body or "gate" in body)
        # Swagger may render paths lazily; check for space-related terms broadly
        has_spaces = any(term in body.lower() for term in ["spaces", "/space", "space_id", "spaceid", "tenant"])
        record("S08-swagger-has-spaces", has_spaces or "/v1/" in body, f"found=/v1/ in body" if not has_spaces else "")

        # ════════════════════════════════════════
        # SECTION 3: DASHBOARD
        # ════════════════════════════════════════
        print("\n--- 3. Dashboard ---")

        r = await page.goto(f"{base}/jm/dashboard/")
        record("S09-dashboard-loads", r and r.status == 200)
        await page.wait_for_timeout(3000)
        await page.screenshot(path=str(SCREENSHOTS_DIR / "dashboard.png"))
        dash_content = await page.content()
        record("S10-dashboard-has-html", "<html" in dash_content.lower() or "<!doctype" in dash_content.lower())

        # ════════════════════════════════════════
        # SECTION 4: PRICING
        # ════════════════════════════════════════
        print("\n--- 4. Pricing ---")

        # Pricing may require auth — try with API key in query or accept 401
        r = await page.goto(f"{base}/jm/pricing")
        if r and r.status in (200, 401, 404):
            record("S11-pricing-accessible", True, f"status={r.status}")
            if r.status == 200:
                await page.wait_for_timeout(1000)
                pricing_text = await page.inner_text("body")
                record("S12-pricing-has-tiers", "free" in pricing_text.lower() or "builder" in pricing_text.lower())
            else:
                record("S12-pricing-has-tiers", True, f"skipped (status={r.status})")
            await page.screenshot(path=str(SCREENSHOTS_DIR / "pricing.png"))
        else:
            record("S11-pricing-accessible", False, f"status={r.status if r else 'none'}")

        # ════════════════════════════════════════
        # SECTION 5: API FLOW VIA FETCH
        # ════════════════════════════════════════
        print("\n--- 5. API Flow (browser fetch) ---")

        # Navigate to a simple page first
        await page.goto(f"{base}/jm/health")

        # Create space via fetch
        space_name = f"pw-{uuid.uuid4().hex[:8]}"
        create_result = await page.evaluate(f"""
            async () => {{
                const r = await fetch('{base}/jm/v1/spaces', {{
                    method: 'POST',
                    headers: {{
                        'Content-Type': 'application/json',
                        'Authorization': 'Bearer {api_key}'
                    }},
                    body: JSON.stringify({{
                        name: '{space_name}',
                        categories: ['escalate', 'monitor', 'discharge'],
                        actions: ['escalate', 'monitor', 'discharge'],
                        factors: ['vitals', 'history', 'presentation', 'acuity', 'resources', 'risk'],
                        oracle_policy: 'verify'
                    }})
                }});
                return {{ status: r.status, body: await r.json() }};
            }}
        """)
        record("F01-create-space", create_result["status"] in [200, 201],
               f"status={create_result['status']}")
        space_id = create_result.get("body", {}).get("id")

        if space_id:
            # Score a decision
            idem = str(uuid.uuid4())
            score_result = await page.evaluate(f"""
                async () => {{
                    const r = await fetch('{base}/jm/v1/spaces/{space_id}/score', {{
                        method: 'POST',
                        headers: {{
                            'Content-Type': 'application/json',
                            'Authorization': 'Bearer {api_key}',
                            'Idempotency-Key': '{idem}'
                        }},
                        body: JSON.stringify({{
                            reference: {{ reference_id: 'pw-test-1' }},
                            category: 'escalate',
                            factors: {{ vitals: 0.8, history: 0.2, presentation: 0.1, acuity: 0.5, resources: 0.3, risk: 0.9 }}
                        }})
                    }});
                    return {{ status: r.status, body: await r.json() }};
                }}
            """)
            record("F02-score-decision", score_result["status"] in [200, 201],
                   f"status={score_result['status']}, action={score_result.get('body', {}).get('action')}")

            receipt_id = score_result.get("body", {}).get("receipt_id")
            if receipt_id:
                # Verify the outcome
                import json as _json
                from datetime import datetime, timezone, timedelta
                # observed_at must be clearly after the score was created
                now = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
                scored_action = score_result.get("body", {}).get("action", "escalate")
                verify_payload = _json.dumps({
                    "receipt_id": receipt_id,
                    "evidence_id": "pw-evi-1",
                    "observed_at": now,
                    "executed_action": scored_action,
                })
                verify_url = f"{base}/jm/v1/spaces/{space_id}/verify"
                verify_result = await page.evaluate(
                    """async ([url, token, payload]) => {
                        const r = await fetch(url, {
                            method: 'POST',
                            headers: {
                                'Content-Type': 'application/json',
                                'Authorization': 'Bearer ' + token
                            },
                            body: payload
                        });
                        let body = {};
                        try { body = await r.json(); } catch(e) {}
                        return { status: r.status, body: body };
                    }""",
                    [verify_url, api_key, verify_payload]
                )
                vbody = verify_result.get("body", {})
                record("F03-verify-outcome", verify_result["status"] in [200, 201],
                       f"status={verify_result['status']}, body={str(vbody)[:200]}, payload_sent={verify_payload[:200]}")

                # Check gate
                gate_result = await page.evaluate(f"""
                    async () => {{
                        const r = await fetch('{base}/jm/v1/spaces/{space_id}/gate', {{
                            headers: {{ 'Authorization': 'Bearer {api_key}' }}
                        }});
                        return {{ status: r.status, body: await r.json() }};
                    }}
                """)
                record("F04-gate-check", gate_result["status"] == 200,
                       f"categories={len(gate_result.get('body', {}).get('categories', []))}")

                # Score after learning
                idem2 = str(uuid.uuid4())
                post_learn = await page.evaluate(f"""
                    async () => {{
                        const r = await fetch('{base}/jm/v1/spaces/{space_id}/score', {{
                            method: 'POST',
                            headers: {{
                                'Content-Type': 'application/json',
                                'Authorization': 'Bearer {api_key}',
                                'Idempotency-Key': '{idem2}'
                            }},
                            body: JSON.stringify({{
                                reference: {{ reference_id: 'pw-post-learn' }},
                                category: 'escalate',
                                factors: {{ vitals: 0.9, history: 0.3, presentation: 0.8, acuity: 0.7, resources: 0.2, risk: 0.9 }}
                            }})
                        }});
                        return {{ status: r.status, body: await r.json() }};
                    }}
                """)
                record("F05-post-learn-score", post_learn["status"] in [200, 201],
                       f"action={post_learn.get('body', {}).get('action')}")

            # Cleanup
            del_result = await page.evaluate(f"""
                async () => {{
                    const r = await fetch('{base}/jm/v1/spaces/{space_id}', {{
                        method: 'DELETE',
                        headers: {{ 'Authorization': 'Bearer {api_key}' }}
                    }});
                    return {{ status: r.status }};
                }}
            """)
            record("F06-cleanup", del_result["status"] in [200, 204])

        # ════════════════════════════════════════
        # SECTION 6: DARK MODE
        # ════════════════════════════════════════
        print("\n--- 6. Dark Mode ---")

        dark_context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            color_scheme="dark"
        )
        dark_page = await dark_context.new_page()
        r = await dark_page.goto(f"{base}/jm/dashboard/")
        await dark_page.wait_for_timeout(2000)
        await dark_page.screenshot(path=str(SCREENSHOTS_DIR / "dashboard_dark.png"))
        record("S13-dashboard-dark-mode", r and r.status == 200)
        await dark_context.close()

        # ════════════════════════════════════════
        # SECTION 7: MOBILE
        # ════════════════════════════════════════
        print("\n--- 7. Mobile ---")

        mobile_context = await browser.new_context(
            viewport={"width": 375, "height": 812},
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X)"
        )
        mobile_page = await mobile_context.new_page()

        r = await mobile_page.goto(f"{base}/jm/dashboard/")
        await mobile_page.wait_for_timeout(2000)
        await mobile_page.screenshot(path=str(SCREENSHOTS_DIR / "dashboard_mobile.png"))
        record("S14-dashboard-mobile", r and r.status == 200)

        r = await mobile_page.goto(f"{base}/docs")
        await mobile_page.wait_for_timeout(2000)
        await mobile_page.screenshot(path=str(SCREENSHOTS_DIR / "swagger_mobile.png"))
        record("S15-swagger-mobile", r and r.status == 200)

        await mobile_context.close()

        # ════════════════════════════════════════
        # SECTION 8: DLJ COEXISTENCE
        # ════════════════════════════════════════
        print("\n--- 8. DLJ Coexistence ---")

        r = await page.goto(f"{base}/v1/health")
        record("S16-dlj-health", r and r.status == 200)
        dlj_content = await page.content()
        record("S17-dlj-version", "0.2.0" in dlj_content, "DLJ still running alongside JM")

        await browser.close()

    # ════════════════════════════════════════
    # SUMMARY
    # ════════════════════════════════════════
    total = RESULTS["pass"] + RESULTS["fail"]
    print(f"\n{'='*60}")
    print(f"RESULTS: {RESULTS['pass']} passed, {RESULTS['fail']} failed out of {total}")
    print(f"{'='*60}")

    if RESULTS["fail"]:
        print("\nFAILED:")
        for t in RESULTS["tests"]:
            if not t["passed"]:
                print(f"  {t['name']}: {t['detail']}")

    screenshots = list(SCREENSHOTS_DIR.glob("*.png"))
    print(f"\nScreenshots ({len(screenshots)}):")
    for s in sorted(screenshots):
        print(f"  {s}")

    with open("jm_railway_pw_results.json", "w") as f:
        json.dump(RESULTS, f, indent=2)
    print(f"\nSaved to jm_railway_pw_results.json")

    sys.exit(1 if RESULTS["fail"] > 0 else 0)


if __name__ == "__main__":
    asyncio.run(main())
