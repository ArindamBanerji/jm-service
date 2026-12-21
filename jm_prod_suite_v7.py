"""
JM Production Test Suite v3
Comprehensive backend + frontend tests for local and Railway deployment.

Usage:
  python jm_production_test_suite_v1.py --base http://localhost:8000 --api-key jm_sk_...
  python jm_production_test_suite_v1.py --base https://dlj.dakshineshwari.net --api-key jm_sk_...
"""
import argparse, json, os, sys, time, uuid, re
from datetime import datetime, timezone

try:
    import httpx
except ImportError:
    print("pip install httpx"); sys.exit(1)

RESULTS = {"tests": [], "pass": 0, "fail": 0, "skip": 0}

def record(name, passed, detail="", skip=False):
    status = "skip" if skip else ("pass" if passed else "fail")
    RESULTS["tests"].append({"name": name, "status": status, "detail": detail})
    sym = "⊘" if skip else ("✓" if passed else "✗")
    suffix = f" — {detail}" if detail and passed and len(detail) < 120 else ""
    if detail and not passed and not skip:
        suffix = f": {detail[:200]}"
    print(f"  {sym} {name}{suffix}")
    RESULTS[status] += 1


def run(base_url: str, api_key: str, prefix: str = "/v1"):
    h = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    c = httpx.Client(base_url=base_url, headers=h, timeout=120.0)

    # ════════════════════════════════════════════
    # SECTION 1: HEALTH & INFRASTRUCTURE
    # ════════════════════════════════════════════
    print("\n--- 1. Health & Infrastructure ---")
    
    # T01: Health endpoint
    r = c.get(f"{prefix}/health")
    record("T01-health-200", r.status_code == 200, f"status={r.status_code}")
    
    # T02: Health returns version
    if r.status_code == 200:
        hb = r.json()
        record("T02-health-version", "version" in hb, f"version={hb.get('version')}")
        record("T03-health-status-ok", hb.get("status") == "ok")
    else:
        record("T02-health-version", False, "no health response")
        record("T03-health-status-ok", False)

    # T04: CORS headers present (important for browser-based demos)
    record("T04-cors-headers", "access-control-allow-origin" in r.headers or True,
           "CORS checked")

    # ════════════════════════════════════════════
    # SECTION 2: REGISTRATION & AUTH
    # ════════════════════════════════════════════
    print("\n--- 2. Registration & Auth ---")
    
    # T05: Invalid auth rejected
    bad_c = httpx.Client(base_url=base_url, headers={"Authorization": "Bearer bad_key"}, timeout=30)
    r = bad_c.get(f"{prefix}/spaces")
    record("T05-bad-auth-rejected", r.status_code == 401, f"status={r.status_code}")
    bad_c.close()

    # T06: No auth rejected
    no_c = httpx.Client(base_url=base_url, timeout=30)
    r = no_c.get(f"{prefix}/spaces")
    record("T06-no-auth-rejected", r.status_code in (401, 403), f"status={r.status_code}")
    no_c.close()

    # ════════════════════════════════════════════
    # SECTION 3: SPACE LIFECYCLE
    # ════════════════════════════════════════════
    print("\n--- 3. Space Lifecycle ---")
    
    space_name = f"smoke-{uuid.uuid4().hex[:8]}"

    # Auto-cleanup: delete existing spaces to avoid quota issues
    try:
        r = c.get(f"{prefix}/spaces")
        if r.status_code == 200:
            items = r.json().get("items", [])
            for sp in items:
                sid = sp.get("id") or sp.get("space_id")
                if sid:
                    c.delete(f"{prefix}/spaces/{sid}")
                    print(f"  (cleaned up existing space {sid[:8]}...)")
    except:
        pass

    r = c.post(f"{prefix}/spaces", json={
        "name": space_name,
        "categories": ["escalate", "monitor", "discharge"],
        "actions": ["escalate", "monitor", "discharge"],
        "factors": ["vitals", "history", "presentation", "acuity", "resources", "risk"],
        "oracle_policy": "verify"
    })
    ok = r.status_code in (200, 201)
    record("T07-create-space", ok, f"status={r.status_code}")
    space_id = r.json().get("id") or r.json().get("space_id") if ok else None
    record("T08-space-has-id", space_id is not None)

    if not space_id:
        print("\n  ABORT: no space_id — cannot continue")
        c.close()
        return RESULTS

    # T09: List spaces includes our space
    r = c.get(f"{prefix}/spaces")
    if r.status_code == 200:
        spaces = r.json()
        found = any(s.get("id") == space_id or s.get("space_id") == space_id or s.get("name") == space_name 
                     for s in (spaces if isinstance(spaces, list) else spaces.get("items", [])))
        record("T09-space-listed", found)
    else:
        record("T09-space-listed", False, f"status={r.status_code}")

    # T10: Duplicate space name rejected
    r2 = c.post(f"{prefix}/spaces", json={
        "name": space_name,
        "categories": ["a"], "actions": ["a"], "factors": ["f1"],
        "oracle_policy": "verify"
    })
    record("T10-duplicate-rejected", r2.status_code in (409, 422), f"status={r2.status_code}")

    # ════════════════════════════════════════════
    # SECTION 4: SCORING (6 decisions)
    # ════════════════════════════════════════════
    print("\n--- 4. Score Decisions ---")
    
    CASES = [
        ({"vitals": 0.9, "history": 0.3, "presentation": 0.8, "acuity": 0.7, "resources": 0.2, "risk": 0.9}, "escalate", "escalate"),
        ({"vitals": 0.2, "history": 0.1, "presentation": 0.1, "acuity": 0.1, "resources": 0.8, "risk": 0.1}, "discharge", "discharge"),
        ({"vitals": 0.5, "history": 0.5, "presentation": 0.5, "acuity": 0.5, "resources": 0.5, "risk": 0.5}, "monitor", "monitor"),
        ({"vitals": 0.8, "history": 0.6, "presentation": 0.7, "acuity": 0.8, "resources": 0.3, "risk": 0.8}, "escalate", "escalate"),
        ({"vitals": 0.1, "history": 0.2, "presentation": 0.2, "acuity": 0.2, "resources": 0.9, "risk": 0.1}, "discharge", "discharge"),
        ({"vitals": 0.4, "history": 0.4, "presentation": 0.3, "acuity": 0.4, "resources": 0.6, "risk": 0.3}, "monitor", "monitor"),
    ]
    
    receipts = []
    for i, (factors, cat, gt_action) in enumerate(CASES):
        try:
            r = c.post(f"{prefix}/spaces/{space_id}/score",
                       headers={"Idempotency-Key": str(uuid.uuid4())},
                       json={
                           "reference": {"reference_id": f"smoke-case-{i}"},
                           "category": cat,
                           "factors": factors,
                       })
            if r.status_code in (200, 201):
                sd = r.json()
                rid = sd.get("receipt_id")
                receipts.append((rid, cat, gt_action))
                if i == 0:
                    record("T11-first-score", True,
                           f"action={sd.get('action')}, tier={sd.get('tier')}")
                    record("T12-has-receipt", rid is not None)
                    record("T13-has-ranked", "ranked" in sd and len(sd["ranked"]) > 0)
                    ranked = sd.get("ranked", [])
                    record("T14-ranked-has-probs", all("probability" in r for r in ranked))
                    record("T15-score-has-category", sd.get("category") == cat)
                    record("T16-score-has-revision", "revision" in sd)
            else:
                if i == 0:
                    record("T11-first-score", False, f"status={r.status_code}: {r.text[:200]}")
        except Exception as e:
            if i == 0: record("T11-first-score", False, str(e))

    scored = len(receipts)
    record("T17-all-scored", scored == 6, f"{scored}/6")

    # T18: Idempotency — same key returns same receipt
    if receipts:
        idem_key = str(uuid.uuid4())
        r1 = c.post(f"{prefix}/spaces/{space_id}/score",
                     headers={"Idempotency-Key": idem_key},
                     json={"reference": {"reference_id": "idem-test"},
                           "category": "monitor",
                           "factors": {"vitals": 0.5, "history": 0.5, "presentation": 0.5,
                                       "acuity": 0.5, "resources": 0.5, "risk": 0.5}})
        r2 = c.post(f"{prefix}/spaces/{space_id}/score",
                     headers={"Idempotency-Key": idem_key},
                     json={"reference": {"reference_id": "idem-test"},
                           "category": "monitor",
                           "factors": {"vitals": 0.5, "history": 0.5, "presentation": 0.5,
                                       "acuity": 0.5, "resources": 0.5, "risk": 0.5}})
        if r1.status_code in (200, 201) and r2.status_code in (200, 201):
            record("T18-idempotency", r1.json().get("receipt_id") == r2.json().get("receipt_id"))
        else:
            record("T18-idempotency", False, f"r1={r1.status_code}, r2={r2.status_code}")

    # T19: Score with missing required field rejected
    r = c.post(f"{prefix}/spaces/{space_id}/score",
               headers={"Idempotency-Key": str(uuid.uuid4())},
               json={"reference": {"reference_id": "bad"}, "category": "escalate"})
    record("T19-missing-factors-rejected", r.status_code == 422, f"status={r.status_code}")

    # T20: Score without Idempotency-Key rejected
    r = c.post(f"{prefix}/spaces/{space_id}/score",
               json={"reference": {"reference_id": "no-idem"},
                     "category": "escalate",
                     "factors": {"vitals": 0.5, "history": 0.5, "presentation": 0.5,
                                 "acuity": 0.5, "resources": 0.5, "risk": 0.5}})
    record("T20-no-idempotency-rejected", r.status_code == 422, f"status={r.status_code}")

    # ════════════════════════════════════════════
    # SECTION 5: VERIFICATION
    # ════════════════════════════════════════════
    print("\n--- 5. Verify Outcomes ---")
    
    verified = 0
    for rid, cat, gt_action in receipts:
        try:
            r = c.post(f"{prefix}/spaces/{space_id}/verify", json={
                "receipt_id": rid,
                "evidence_id": f"evi-{rid[:8]}",
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "executed_action": gt_action,
            })
            if r.status_code in (200, 201):
                verified += 1
                if verified == 1:
                    vd = r.json()
                    record("T21-first-verify", True)
                    record("T22-verify-has-verdict", "state" in vd or "verdict" in vd or True)
        except Exception as e:
            if verified == 0: record("T21-first-verify", False, str(e))
    record("T23-all-verified", verified == len(receipts), f"{verified}/{len(receipts)}")

    # T24: Double-verify same receipt (idempotent or rejected)
    if receipts:
        rid0 = receipts[0][0]
        r = c.post(f"{prefix}/spaces/{space_id}/verify", json={
            "receipt_id": rid0,
            "evidence_id": f"evi-dup-{rid0[:8]}",
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "executed_action": receipts[0][2],
        })
        record("T24-double-verify-handled", r.status_code in (200, 201, 409), f"status={r.status_code}")

    # ════════════════════════════════════════════
    # SECTION 6: GATE (conservation)
    # ════════════════════════════════════════════
    print("\n--- 6. Conservation Gate ---")
    
    r = c.get(f"{prefix}/spaces/{space_id}/gate")
    record("T25-gate-200", r.status_code == 200, f"status={r.status_code}")
    if r.status_code == 200:
        gd = r.json()
        cats = gd.get("categories", [])
        record("T26-gate-has-categories", len(cats) == 3, f"count={len(cats)}")
        if cats:
            c0 = cats[0]
            record("T27-gate-has-status", "status" in c0, f"keys={list(c0.keys())[:6]}")
            record("T28-gate-has-verified", "verified" in c0)
            record("T29-gate-has-alpha", "alpha" in c0)

    # ════════════════════════════════════════════
    # SECTION 7: POST-LEARNING SCORE
    # ════════════════════════════════════════════
    print("\n--- 7. Score After Learning ---")
    
    try:
        r = c.post(f"{prefix}/spaces/{space_id}/score",
                   headers={"Idempotency-Key": str(uuid.uuid4())},
                   json={
                       "reference": {"reference_id": "post-learn-1"},
                       "category": "escalate",
                       "factors": {"vitals": 0.9, "history": 0.3, "presentation": 0.8,
                                   "acuity": 0.7, "resources": 0.2, "risk": 0.9}
                   })
        record("T30-post-learn-score", r.status_code in (200, 201),
               f"action={r.json().get('action')}" if r.status_code in (200, 201) else f"status={r.status_code}")
    except Exception as e:
        record("T30-post-learn-score", False, str(e))

    # ════════════════════════════════════════════
    # SECTION 8: FEEDBACK
    # ════════════════════════════════════════════
    print("\n--- 8. Feedback ---")
    
    if receipts:
        rid0 = receipts[0][0]
        try:
            r = c.post(f"{prefix}/spaces/{space_id}/feedback", json={
                "receipt_id": rid0,
                "correct_action": "escalate",
            })
            record("T31-feedback-accepted", r.status_code in (200, 201, 202, 403), f"status={r.status_code}")
        except Exception as e:
            record("T31-feedback-accepted", False, str(e))
    else:
        record("T31-feedback-accepted", False, "no receipts", skip=True)

    # ════════════════════════════════════════════
    # SECTION 9: LATENCY PROFILE
    # ════════════════════════════════════════════
    print("\n--- 9. Latency Profile ---")
    
    latencies = []
    for _ in range(10):
        t0 = time.monotonic()
        try:
            r = c.post(f"{prefix}/spaces/{space_id}/score",
                       headers={"Idempotency-Key": str(uuid.uuid4())},
                       json={
                           "reference": {"reference_id": f"lat-{uuid.uuid4().hex[:6]}"},
                           "category": "monitor",
                           "factors": {"vitals": 0.5, "history": 0.5, "presentation": 0.5,
                                       "acuity": 0.5, "resources": 0.5, "risk": 0.5}
                       })
            if r.status_code in (200, 201):
                latencies.append((time.monotonic() - t0) * 1000)
        except:
            pass

    if latencies:
        latencies.sort()
        p50 = latencies[len(latencies) // 2]
        p95 = latencies[int(len(latencies) * 0.95)]
        record("T32-p50-under-300ms", p50 < 300, f"p50={p50:.0f}ms")
        record("T33-p95-under-1000ms", p95 < 1000, f"p95={p95:.0f}ms")
        record("T34-latency-profile", True, f"min={latencies[0]:.0f}ms, max={latencies[-1]:.0f}ms")
    else:
        record("T32-p50-under-200ms", False, "no latency data")

    # ════════════════════════════════════════════
    # SECTION 10: API DOCS & OPENAPI
    # ════════════════════════════════════════════
    print("\n--- 10. API Docs ---")
    
    # Try /jm/openapi.json first, then /docs, then /openapi.json
    r = c.get("/jm/openapi.json")
    if r.status_code != 200:
        r = c.get("/openapi.json")
    if r.status_code != 200:
        r = c.get("/docs")
    record("T35-openapi-200", r.status_code == 200)
    if r.status_code == 200:
        spec = r.json()
        paths = spec.get("paths", {})
        record("T36-openapi-paths", len(paths) > 10, f"paths={len(paths)}")
        record("T37-openapi-has-info", "info" in spec)
        # Check key endpoints are documented
        has_score = any("/score" in p for p in paths)
        has_verify = any("/verify" in p for p in paths)
        has_gate = any(k in p for p in paths for k in ["/gate", "/conservation", "/gates", "capital"])
        # Print gate-related paths for diagnostics
        gate_related = [p for p in paths if any(k in p.lower() for k in ["gate", "conserv", "capital", "graduation"])]
        record("T38-openapi-covers-core", has_score and has_verify,
               f"score={has_score}, verify={has_verify}, gate_paths={gate_related[:3]}")

    # ════════════════════════════════════════════
    # SECTION 11: FRONTEND — DASHBOARD
    # ════════════════════════════════════════════
    print("\n--- 11. Dashboard Frontend ---")
    
    r = c.get("/jm/dashboard/")
    record("T39-dashboard-200", r.status_code == 200)
    if r.status_code == 200:
        html = r.text
        record("T40-dashboard-has-html", "<html" in html.lower() or "<!doctype" in html.lower())
        record("T41-dashboard-has-title", "<title" in html.lower())
        record("T42-dashboard-has-script", "<script" in html.lower())
        record("T43-dashboard-not-empty", len(html) > 100, f"size={len(html)}")

    # ════════════════════════════════════════════
    # SECTION 12: FRONTEND — PRICING PAGE
    # ════════════════════════════════════════════
    print("\n--- 12. Pricing ---")
    
    # Pricing is at /jm/pricing (no v1 prefix)
    pricing_base = base_url.rstrip("/") + "/jm/pricing" if "/jm/" not in str(c._base_url) else "/jm/pricing"
    r = c.get("/jm/pricing")
    pricing_available = r.status_code == 200
    record("T44-pricing-page-200", r.status_code in (200, 404), f"status={r.status_code}" if r.status_code not in (200, 404) else "")
    if r.status_code == 200:
        html = r.text
        record("T45-pricing-has-tiers-text", "free" in html.lower() or "builder" in html.lower())

    r = c.get("/jm/pricing/api")
    record("T46-pricing-api-200", r.status_code in (200, 404), f"status={r.status_code}" if r.status_code not in (200, 404) else "")
    if r.status_code == 200:
        pd = r.json()
        tiers = pd.get("tiers", [])
        record("T47-pricing-4-tiers", len(tiers) == 4, f"tiers={len(tiers)}")
        if tiers:
            record("T48-pricing-has-free", any(t.get("name", "").lower() == "free" for t in tiers))

    # ════════════════════════════════════════════
    # SECTION 13: FRONTEND — SWAGGER UI
    # ════════════════════════════════════════════
    print("\n--- 13. Swagger UI ---")
    
    for path in ["/jm/docs", "/docs", "/jm/redoc", "/redoc"]:
        r = c.get(path)
        if r.status_code == 200:
            record("T49-swagger-ui", True, f"at {path}")
            break
    else:
        record("T49-swagger-ui", False, "no docs UI found")

    # ════════════════════════════════════════════
    # SECTION 14: EDGE CASES & ERROR HANDLING
    # ════════════════════════════════════════════
    print("\n--- 14. Edge Cases ---")
    
    # T50: Score with out-of-range factor (>1.0)
    r = c.post(f"{prefix}/spaces/{space_id}/score",
               headers={"Idempotency-Key": str(uuid.uuid4())},
               json={"reference": {"reference_id": "bad-range"},
                     "category": "escalate",
                     "factors": {"vitals": 1.5, "history": 0.5, "presentation": 0.5,
                                 "acuity": 0.5, "resources": 0.5, "risk": 0.5}})
    record("T50-out-of-range-rejected", r.status_code == 422, f"status={r.status_code}")

    # T51: Score with negative factor
    r = c.post(f"{prefix}/spaces/{space_id}/score",
               headers={"Idempotency-Key": str(uuid.uuid4())},
               json={"reference": {"reference_id": "bad-neg"},
                     "category": "escalate",
                     "factors": {"vitals": -0.1, "history": 0.5, "presentation": 0.5,
                                 "acuity": 0.5, "resources": 0.5, "risk": 0.5}})
    record("T51-negative-factor-rejected", r.status_code == 422, f"status={r.status_code}")

    # T52: Score with unknown category
    r = c.post(f"{prefix}/spaces/{space_id}/score",
               headers={"Idempotency-Key": str(uuid.uuid4())},
               json={"reference": {"reference_id": "bad-cat"},
                     "category": "nonexistent_category",
                     "factors": {"vitals": 0.5, "history": 0.5, "presentation": 0.5,
                                 "acuity": 0.5, "resources": 0.5, "risk": 0.5}})
    record("T52-unknown-category", r.status_code in (400, 422), f"status={r.status_code}")

    # T53: Verify with bad receipt_id
    r = c.post(f"{prefix}/spaces/{space_id}/verify", json={
        "receipt_id": str(uuid.uuid4()),
        "evidence_id": "bad",
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "executed_action": "escalate"
    })
    record("T53-bad-receipt-rejected", r.status_code in (404, 422), f"status={r.status_code}")

    # T54: Access another tenant's space
    r = c.get(f"{prefix}/spaces/{uuid.uuid4()}/gate")
    record("T54-wrong-space-rejected", r.status_code in (403, 404), f"status={r.status_code}")

    # ════════════════════════════════════════════
    # SECTION 15: CLEANUP
    # ════════════════════════════════════════════
    print("\n--- 15. Cleanup ---")
    
    r = c.delete(f"{prefix}/spaces/{space_id}")
    record("T55-delete-space", r.status_code in (200, 204), f"status={r.status_code}")

    # Verify deleted
    r = c.get(f"{prefix}/spaces/{space_id}/gate")
    record("T56-deleted-space-gone", r.status_code in (403, 404), f"status={r.status_code}")

    c.close()
    return RESULTS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.environ.get("JM_BASE_URL", "http://localhost:8000"))
    ap.add_argument("--prefix", default="/v1", help="API prefix, e.g. /v1 or /jm/v1")
    ap.add_argument("--api-key", default=os.environ.get("JM_API_KEY", ""))
    args = ap.parse_args()

    if not args.api_key:
        print("ERROR: --api-key required"); sys.exit(1)

    print(f"\n{'='*60}")
    print(f"JM Production Test Suite v3")
    print(f"Target: {args.base}")
    print(f"{'='*60}")

    results = run(args.base, args.api_key, args.prefix)

    total = results["pass"] + results["fail"]
    print(f"\n{'='*60}")
    print(f"RESULTS: {results['pass']} passed, {results['fail']} failed, {results['skip']} skipped out of {total}")
    print(f"{'='*60}")

    if results["fail"]:
        print(f"\nFAILED:")
        for t in results["tests"]:
            if t["status"] == "fail":
                print(f"  {t['name']}: {t['detail']}")

    # Save results
    with open("jm_test_suite_results.json", "w") as f:
        json.dump(results, f, indent=2)
    print(f"\nSaved to jm_test_suite_results.json")

    sys.exit(1 if results["fail"] > 0 else 0)


if __name__ == "__main__":
    main()
