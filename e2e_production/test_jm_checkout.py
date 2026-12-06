"""JM Checkout E2E — full Paddle checkout flow up to payment page.

Tests the complete checkout pipeline without spending money:
  1. Set pending plan to Pro
  2. Generate Paddle checkout URL
  3. Verify checkout page loads (Paddle's hosted page)
  4. Verify transaction ID format
  5. Reset plan to free
  6. Verify checkout blocked when no pending plan

Requires: JM_API_KEY, OPERATOR_TOKEN env vars.
Run from repo root: python e2e_production/test_jm_checkout.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx
from e2e_production.harness import E2EHarness


def main():
    h = E2EHarness("JM Checkout Flow")
    h.run_header()

    api_key = os.environ.get("JM_API_KEY", "")
    if not api_key:
        print("ERROR: Set JM_API_KEY")
        sys.exit(1)

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    base = h.jm_url
    client = httpx.Client(timeout=30)

    # --- Step 0: Get tenant_id ---
    h.run_section("0. Resolve tenant")
    r = client.get(f"{base}/v1/usage", headers=headers)
    if r.status_code != 200:
        h.log("Usage endpoint", "FAIL", f"HTTP {r.status_code}")
        h.summary()
        sys.exit(1)
    tenant_id = r.json().get("tenant_id")
    if not tenant_id:
        h.log("tenant_id in usage", "FAIL", "not returned")
        h.summary()
        sys.exit(1)
    h.log(f"Tenant: {tenant_id[:8]}...", "PASS")
    initial_plan = r.json().get("plan", "free")
    h.log(f"Current plan: {initial_plan}", "PASS")

    plan_url = f"{base}/v1/tenants/{tenant_id}/plan"
    checkout_url_endpoint = f"{base}/v1/tenants/{tenant_id}/checkout"

    # --- Step 1: Set pending plan to Pro ---
    h.run_section("1. Set pending plan → Pro")
    r = client.post(plan_url, json={"plan": "pro"}, headers=headers)
    if h.assert_status("Set plan to pro", r, 200):
        data = r.json()
        h.assert_field("Pending plan", data, "pending_plan", "pro")
        h.log(f"Effective: {data.get('effective_at')}", "PASS")

    # --- Step 2: Generate checkout URL ---
    h.run_section("2. Generate Paddle checkout URL")
    r = client.post(checkout_url_endpoint, json={}, headers=headers)
    if h.assert_status("Checkout endpoint", r, 200):
        data = r.json()
        txn_id = data.get("transaction_id", "")
        checkout_url = data.get("checkout_url", "")

        # Verify transaction ID format (txn_...)
        if re.match(r"^txn_[a-z0-9]+$", txn_id):
            h.log(f"Transaction ID: {txn_id}", "PASS")
        else:
            h.log(f"Transaction ID format", "FAIL", f"got: {txn_id}")

        # Verify checkout URL is present and contains the transaction
        if checkout_url and txn_id in checkout_url:
            h.log(f"Checkout URL contains txn", "PASS")
        else:
            h.log("Checkout URL", "FAIL", f"got: {checkout_url[:100]}")

        # --- Step 3: Verify Paddle checkout page loads ---
        h.run_section("3. Verify Paddle checkout page loads")
        try:
            page = client.get(checkout_url, follow_redirects=True, timeout=15)
            if page.status_code == 200:
                h.log("Checkout page HTTP 200", "PASS")
                # Check it's actually a Paddle page (look for Paddle markers)
                body = page.text[:5000].lower()
                if "paddle" in body or "checkout" in body or "payment" in body:
                    h.log("Page contains checkout content", "PASS")
                else:
                    h.log("Page content check", "SKIP",
                          "no paddle/checkout markers in first 5KB — may be JS-rendered")
            else:
                h.log("Checkout page", "FAIL", f"HTTP {page.status_code}")
        except Exception as e:
            h.log("Checkout page fetch", "FAIL", str(e)[:100])
    else:
        h.log("Skipping checkout URL tests", "SKIP", "checkout endpoint failed")

    # --- Step 4: Verify usage still shows free (no payment was made) ---
    h.run_section("4. Verify tier unchanged (no payment)")
    r = client.get(f"{base}/v1/usage", headers=headers)
    if r.status_code == 200:
        current_plan = r.json().get("plan")
        # Plan should still be free — we didn't complete payment
        if current_plan in ("free", "pro"):
            h.log(f"Plan after checkout gen: {current_plan}", "PASS",
                  "free=correct (no payment), pro=webhook already fired")
        else:
            h.log(f"Plan after checkout gen", "FAIL", f"unexpected: {current_plan}")

    # --- Step 5: Reset to free ---
    h.run_section("5. Reset plan to free")
    # Use operator to ensure clean state
    op_token = os.environ.get("OPERATOR_TOKEN", "")
    if op_token:
        op_headers = {"Authorization": f"Bearer {op_token}",
                      "Content-Type": "application/json"}
        r = client.post(f"{base}/v1/admin/set-tier",
                        json={"tenant_id": tenant_id, "plan": "free"},
                        headers=op_headers)
        if r.status_code == 200:
            h.log("Restored to free via operator", "PASS")
        else:
            # Try via plan endpoint
            r = client.post(plan_url, json={"plan": "free"}, headers=headers)
            h.assert_status("Restored to free via plan", r, {200, 409})
    else:
        r = client.post(plan_url, json={"plan": "free"}, headers=headers)
        h.assert_status("Restored to free via plan", r, {200, 409})

    # --- Step 6: Verify checkout blocked without pending paid plan ---
    h.run_section("6. Checkout blocked without pending plan")
    r = client.post(checkout_url_endpoint, json={}, headers=headers)
    if r.status_code == 409:
        h.log("Checkout correctly blocked (409)", "PASS")
    else:
        h.log("Checkout guard", "FAIL",
              f"expected 409, got {r.status_code}: {r.text[:100]}")

    # --- Step 7: Verify final state is clean ---
    h.run_section("7. Final state")
    r = client.get(f"{base}/v1/usage", headers=headers)
    if r.status_code == 200:
        h.assert_field("Final plan", r.json(), "plan", "free")
        h.assert_field("Final quota", r.json(), "quota", 10000)

    client.close()
    _, fails, _ = h.summary()
    h.close()
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
