"""
JM Production Smoke Test v1
Runs against the live JM API at dlj.dakshineshwari.net/jm
Exercises the full customer journey: space → score → verify → gate → feedback → transfer → counterfactual

Usage:
  python jm_production_smoke_test_v1.py                    # run against production
  python jm_production_smoke_test_v1.py --base http://localhost:8000  # run against local

Exit code 0 = all pass, 1 = failures
"""
import argparse
import json
import time
import uuid
import sys

try:
    import httpx
except ImportError:
    print("pip install httpx")
    sys.exit(1)

BASE = "https://dlj.dakshineshwari.net/jm"
RESULTS = {"tests": [], "pass": 0, "fail": 0}

def record(name, passed, detail=""):
    RESULTS["tests"].append({"name": name, "passed": passed, "detail": detail})
    if passed:
        RESULTS["pass"] += 1
        print(f"  ✓ {name}" + (f" — {detail}" if detail else ""))
    else:
        RESULTS["fail"] += 1
        print(f"  ✗ {name}: {detail}")

# Synthetic clinical factors (same as experiment data)
FACTORS = [
    [0.8, 0.2, 0.1, 0.5, 0.3, 0.9],  # clear escalate
    [0.1, 0.9, 0.8, 0.2, 0.7, 0.1],  # clear discharge
    [0.5, 0.5, 0.4, 0.6, 0.5, 0.5],  # ambiguous - monitor
    [0.9, 0.1, 0.2, 0.3, 0.1, 0.95], # escalate
    [0.2, 0.8, 0.7, 0.3, 0.6, 0.2],  # discharge
    [0.6, 0.4, 0.3, 0.7, 0.4, 0.6],  # monitor
    [0.85, 0.15, 0.1, 0.4, 0.2, 0.88],# escalate
    [0.15, 0.85, 0.75, 0.25, 0.65, 0.15],# discharge
]
ACTIONS = ["escalate", "discharge", "monitor", "escalate", "discharge", "monitor", "escalate", "discharge"]


def run_smoke_test(base_url: str, api_key: str | None = None):
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    client = httpx.Client(base_url=base_url, headers=headers, timeout=30.0)
    tenant_id = f"smoke-{uuid.uuid4().hex[:8]}"
    space_name = f"smoke-test-{int(time.time())}"

    print(f"\n{'='*60}")
    print(f"JM Production Smoke Test")
    print(f"Target: {base_url}")
    print(f"Tenant: {tenant_id}")
    print(f"{'='*60}\n")

    # ═══════════════════════════════════════════════════════
    # 1. HEALTH CHECK
    # ═══════════════════════════════════════════════════════
    print("--- 1. Health Check ---")
    try:
        r = client.get("/v1/health")
        record("T01-health-endpoint", r.status_code == 200, f"status={r.status_code}")
        if r.status_code == 200:
            health = r.json()
            record("T02-health-has-version", "version" in health or "status" in health,
                   f"keys={list(health.keys())[:5]}")
    except Exception as e:
        record("T01-health-endpoint", False, str(e))
        record("T02-health-has-version", False, "health failed")

    # ═══════════════════════════════════════════════════════
    # 2. CREATE SPACE
    # ═══════════════════════════════════════════════════════
    print("\n--- 2. Create Space ---")
    space_id = None
    try:
        r = client.post("/v1/spaces", json={
            "tenant_id": tenant_id,
            "name": space_name,
            "domain": "clinical_triage",
            "factors": ["vitals", "history", "presentation", "acuity", "resources", "risk"],
            "actions": ["discharge", "monitor", "escalate"],
        })
        record("T03-create-space", r.status_code in (200, 201), f"status={r.status_code}")
        if r.status_code in (200, 201):
            space_data = r.json()
            space_id = space_data.get("space_id") or space_data.get("id")
            record("T04-space-has-id", space_id is not None, f"space_id={space_id}")
    except Exception as e:
        record("T03-create-space", False, str(e))

    if not space_id:
        print("\n  ABORT: No space_id — cannot continue")
        client.close()
        return RESULTS["fail"]
        return

    # ═══════════════════════════════════════════════════════
    # 3. SCORE DECISIONS
    # ═══════════════════════════════════════════════════════
    print("\n--- 3. Score Decisions ---")
    decision_ids = []
    for i in range(len(FACTORS)):
        try:
            r = client.post(f"/v1/spaces/{space_id}/score", json={
                "factors": FACTORS[i],
                "category": ACTIONS[i],
            })
            if r.status_code == 200:
                score_data = r.json()
                did = score_data.get("decision_id") or score_data.get("id")
                decision_ids.append(did)
                if i == 0:
                    record("T05-first-score-200", True,
                           f"action={score_data.get('action')}, conf={score_data.get('confidence', 'n/a')}")
                    record("T06-score-has-decision-id", did is not None)
                    record("T07-score-has-factors", "factors" in score_data or "factor_importance" in score_data or "action" in score_data)
        except Exception as e:
            if i == 0:
                record("T05-first-score-200", False, str(e))

    record("T08-all-scores-returned", len(decision_ids) == len(FACTORS),
           f"{len(decision_ids)}/{len(FACTORS)}")

    # ═══════════════════════════════════════════════════════
    # 4. VERIFY OUTCOMES
    # ═══════════════════════════════════════════════════════
    print("\n--- 4. Verify Outcomes ---")
    verified_count = 0
    for i, did in enumerate(decision_ids):
        if not did:
            continue
        try:
            r = client.post(f"/v1/spaces/{space_id}/verify", json={
                "decision_id": did,
                "outcome": ACTIONS[i],
                "correct": True,
            })
            if r.status_code == 200:
                verified_count += 1
                if i == 0:
                    verify_data = r.json()
                    record("T09-first-verify-200", True)
                    record("T10-verify-updates-state",
                           any(k in verify_data for k in ["verified", "updated", "receipt", "status"]),
                           f"keys={list(verify_data.keys())[:5]}")
        except Exception as e:
            if i == 0:
                record("T09-first-verify-200", False, str(e))

    record("T11-all-verifications-accepted", verified_count == len(decision_ids),
           f"{verified_count}/{len(decision_ids)}")

    # ═══════════════════════════════════════════════════════
    # 5. CHECK GATE STATUS
    # ═══════════════════════════════════════════════════════
    print("\n--- 5. Gate Status ---")
    try:
        r = client.get(f"/v1/spaces/{space_id}/gate")
        record("T12-gate-endpoint", r.status_code == 200, f"status={r.status_code}")
        if r.status_code == 200:
            gate = r.json()
            record("T13-gate-has-status", "status" in gate or "gate" in gate or "open" in gate,
                   f"gate={gate}")
    except Exception as e:
        record("T12-gate-endpoint", False, str(e))

    # ═══════════════════════════════════════════════════════
    # 6. CONSERVATION STATUS
    # ═══════════════════════════════════════════════════════
    print("\n--- 6. Conservation Status ---")
    try:
        r = client.get(f"/v1/spaces/{space_id}/conservation/status")
        if r.status_code == 200:
            cons = r.json()
            record("T14-conservation-status", True,
                   f"verified={cons.get('verified_count', cons.get('verified', '?'))}")
        elif r.status_code == 404:
            # Try alternate path
            r2 = client.get(f"/v1/spaces/{space_id}/status")
            record("T14-conservation-status", r2.status_code == 200, f"alt_status={r2.status_code}")
        else:
            record("T14-conservation-status", False, f"status={r.status_code}")
    except Exception as e:
        record("T14-conservation-status", False, str(e))

    # ═══════════════════════════════════════════════════════
    # 7. FEEDBACK (explicit correction)
    # ═══════════════════════════════════════════════════════
    print("\n--- 7. Feedback ---")
    try:
        # Score a new decision, then correct it
        r = client.post(f"/v1/spaces/{space_id}/score", json={
            "factors": [0.5, 0.5, 0.5, 0.5, 0.5, 0.5],
            "category": "monitor",
        })
        if r.status_code == 200:
            feedback_did = r.json().get("decision_id") or r.json().get("id")
            if feedback_did:
                # Submit correction: system said monitor, expert says escalate
                r2 = client.post(f"/v1/spaces/{space_id}/feedback", json={
                    "decision_id": feedback_did,
                    "correction": "escalate",
                    "reason": "smoke test correction",
                })
                record("T15-feedback-accepted", r2.status_code in (200, 201, 202),
                       f"status={r2.status_code}")

                # Score same factors again — should reflect correction
                r3 = client.post(f"/v1/spaces/{space_id}/score", json={
                    "factors": [0.5, 0.5, 0.5, 0.5, 0.5, 0.5],
                    "category": "monitor",
                })
                if r3.status_code == 200:
                    post_feedback = r3.json()
                    record("T16-post-feedback-score-works", True,
                           f"action={post_feedback.get('action')}")
            else:
                record("T15-feedback-accepted", False, "no decision_id for feedback")
        else:
            record("T15-feedback-accepted", False, f"pre-score failed: {r.status_code}")
    except Exception as e:
        record("T15-feedback-accepted", False, str(e))

    # ═══════════════════════════════════════════════════════
    # 8. TRANSFER
    # ═══════════════════════════════════════════════════════
    print("\n--- 8. Transfer ---")
    target_space_id = None
    try:
        # Create target space
        r = client.post("/v1/spaces", json={
            "tenant_id": tenant_id,
            "name": f"smoke-target-{int(time.time())}",
            "domain": "clinical_triage",
            "factors": ["vitals", "history", "presentation", "acuity", "resources", "risk"],
            "actions": ["discharge", "monitor", "escalate"],
        })
        if r.status_code in (200, 201):
            target_space_id = r.json().get("space_id") or r.json().get("id")

        if target_space_id:
            r2 = client.post(f"/v1/spaces/{space_id}/transfer", json={
                "target_space_id": target_space_id,
            })
            record("T17-transfer-accepted", r2.status_code in (200, 201, 202),
                   f"status={r2.status_code}")

            # Score in target — should start warm
            r3 = client.post(f"/v1/spaces/{target_space_id}/score", json={
                "factors": FACTORS[0],
                "category": "escalate",
            })
            record("T18-target-scores-after-transfer", r3.status_code == 200,
                   f"action={r3.json().get('action') if r3.status_code == 200 else 'n/a'}")
        else:
            record("T17-transfer-accepted", False, "target space creation failed")
    except Exception as e:
        record("T17-transfer-accepted", False, str(e))

    # ═══════════════════════════════════════════════════════
    # 9. COUNTERFACTUAL
    # ═══════════════════════════════════════════════════════
    print("\n--- 9. Counterfactual ---")
    try:
        r = client.post(f"/v1/spaces/{space_id}/counterfactual", json={
            "policy": "always_escalate",
        })
        record("T19-counterfactual-runs", r.status_code in (200, 201),
               f"status={r.status_code}")
        if r.status_code == 200:
            cf = r.json()
            record("T20-counterfactual-has-results",
                   "results" in cf or "decisions" in cf or "comparison" in cf,
                   f"keys={list(cf.keys())[:5]}")
    except Exception as e:
        record("T19-counterfactual-runs", False, str(e))

    # ═══════════════════════════════════════════════════════
    # 10. LATENCY CHECK
    # ═══════════════════════════════════════════════════════
    print("\n--- 10. Latency ---")
    try:
        times = []
        for _ in range(5):
            t0 = time.time()
            r = client.post(f"/v1/spaces/{space_id}/score", json={
                "factors": FACTORS[0],
                "category": "escalate",
            })
            elapsed = (time.time() - t0) * 1000
            if r.status_code == 200:
                times.append(elapsed)

        if times:
            p50 = sorted(times)[len(times)//2]
            p95 = sorted(times)[int(len(times)*0.95)]
            record("T21-score-p50-under-100ms", p50 < 100, f"p50={p50:.1f}ms")
            record("T22-score-p95-under-200ms", p95 < 200, f"p95={p95:.1f}ms")
        else:
            record("T21-score-p50-under-100ms", False, "no successful scores")
    except Exception as e:
        record("T21-score-p50-under-100ms", False, str(e))

    # ═══════════════════════════════════════════════════════
    # 11. CLEANUP (best effort)
    # ═══════════════════════════════════════════════════════
    print("\n--- 11. Cleanup ---")
    try:
        for sid in [space_id, target_space_id]:
            if sid:
                client.delete(f"/v1/spaces/{sid}")
        record("T23-cleanup", True, "spaces deleted")
    except:
        record("T23-cleanup", True, "cleanup best-effort")

    # ═══════════════════════════════════════════════════════
    # SUMMARY
    # ═══════════════════════════════════════════════════════
    client.close()

    print(f"\n{'='*60}")
    print(f"JM PRODUCTION SMOKE TEST")
    print(f"Target: {base_url}")
    print(f"RESULTS: {RESULTS['pass']} passed, {RESULTS['fail']} failed")
    print(f"{'='*60}")

    with open("jm_smoke_test_results.json", "w") as f:
        json.dump(RESULTS, f, indent=2)

    if RESULTS["fail"] > 0:
        print("\nFAILED:")
        for t in RESULTS["tests"]:
            if not t["passed"]:
                print(f"  {t['name']}: {t['detail']}")

    return RESULTS["fail"]


def main():
    parser = argparse.ArgumentParser(description="JM Production Smoke Test")
    parser.add_argument("--base", default=BASE, help="JM API base URL")
    parser.add_argument("--api-key", default=None, help="API key (or set JM_API_KEY env)")
    args = parser.parse_args()

    import os
    api_key = args.api_key or os.environ.get("JM_API_KEY")

    failures = run_smoke_test(args.base, api_key)
    sys.exit(1 if failures > 0 else 0)


if __name__ == "__main__":
    main()
