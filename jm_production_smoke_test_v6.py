"""
JM Production Smoke Test v3
Runs against the live JM API — matches actual SpaceCreate/ScoreIn/VerifyIn schemas.

Usage:
  python jm_production_smoke_test_v3.py --base http://localhost:8000 --api-key jm_sk_...
  python jm_production_smoke_test_v3.py --base https://dlj.dakshineshwari.net --api-key jm_sk_...
"""
import argparse, json, os, sys, time, uuid
from datetime import datetime, timezone

try:
    import httpx
except ImportError:
    print("pip install httpx"); sys.exit(1)

RESULTS = {"tests": [], "pass": 0, "fail": 0}

def record(name, passed, detail=""):
    RESULTS["tests"].append({"name": name, "passed": passed, "detail": detail})
    sym = "✓" if passed else "✗"
    suffix = f" — {detail}" if detail and len(detail) < 80 else ""
    if detail and not passed:
        suffix = f": {detail}"
    print(f"  {sym} {name}{suffix}")
    RESULTS["pass" if passed else "fail"] += 1


def run(base_url: str, api_key: str):
    h = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    c = httpx.Client(base_url=base_url, headers=h, timeout=30.0)

    CATEGORIES = ["discharge", "monitor", "escalate"]
    ACTIONS = ["discharge", "monitor", "escalate"]
    FACTORS = ["vitals", "history", "presentation", "acuity", "resources", "risk"]

    # Test cases: factor dicts + expected category + ground truth action
    CASES = [
        ({"vitals": 0.8, "history": 0.2, "presentation": 0.1, "acuity": 0.5, "resources": 0.3, "risk": 0.9}, "escalate", "escalate"),
        ({"vitals": 0.1, "history": 0.9, "presentation": 0.8, "acuity": 0.2, "resources": 0.7, "risk": 0.1}, "discharge", "discharge"),
        ({"vitals": 0.5, "history": 0.5, "presentation": 0.4, "acuity": 0.6, "resources": 0.5, "risk": 0.5}, "monitor", "monitor"),
        ({"vitals": 0.9, "history": 0.1, "presentation": 0.2, "acuity": 0.3, "resources": 0.1, "risk": 0.95}, "escalate", "escalate"),
        ({"vitals": 0.2, "history": 0.8, "presentation": 0.7, "acuity": 0.3, "resources": 0.6, "risk": 0.2}, "discharge", "discharge"),
        ({"vitals": 0.6, "history": 0.4, "presentation": 0.3, "acuity": 0.7, "resources": 0.4, "risk": 0.6}, "monitor", "monitor"),
    ]

    space_name = f"smoke-{uuid.uuid4().hex[:8]}"
    print(f"\n{'='*60}\nJM Production Smoke Test v3\nTarget: {base_url}\nSpace: {space_name}\n{'='*60}\n")

    # ── 1. HEALTH ──
    print("--- 1. Health ---")
    try:
        r = c.get("/v1/health")
        record("T01-health", r.status_code == 200, f"status={r.status_code}, body={r.json()}")
    except Exception as e:
        record("T01-health", False, str(e)); c.close(); return RESULTS["fail"]

    # ── 2. CREATE SPACE ──
    print("\n--- 2. Create Space ---")
    space_id = None
    try:
        r = c.post("/v1/spaces", json={
            "name": space_name,
            "categories": CATEGORIES,
            "actions": ACTIONS,
            "factors": FACTORS,
            "oracle_policy": "nearest",
        })
        ok = r.status_code in (200, 201)
        record("T02-create-space", ok, f"status={r.status_code}")
        if ok:
            d = r.json()
            space_id = d.get("space_id") or d.get("id") or d.get("space", {}).get("id")
            record("T03-space-id", space_id is not None, f"id={space_id}")
        else:
            record("T03-space-id", False, r.text[:200])
    except Exception as e:
        record("T02-create-space", False, str(e))

    if not space_id:
        print("\n  ABORT: no space_id"); c.close(); return RESULTS["fail"]

    # ── 3. SCORE ──
    print("\n--- 3. Score Decisions ---")
    receipts = []  # (receipt_id, category, ground_truth_action)
    for i, (factors, cat, gt_action) in enumerate(CASES):
        try:
            r = c.post(f"/v1/spaces/{space_id}/score", headers={"Idempotency-Key": str(uuid.uuid4())}, json={
                "reference": {"reference_id": f"smoke-case-{i}"},
                "category": cat,
                "factors": factors,
            })
            if r.status_code in (200, 201):
                sd = r.json()
                rid = sd.get("receipt_id")
                receipts.append((rid, cat, gt_action))
                if i == 0:
                    record("T04-first-score", True,
                           f"action={sd.get('action')}, tier={sd.get('tier')}, conf={sd.get('confidence')}")
                    record("T05-has-receipt", rid is not None)
                    record("T06-has-ranked", "ranked" in sd and len(sd["ranked"]) > 0)
            else:
                if i == 0:
                    record("T04-first-score", False, f"status={r.status_code}: {r.text[:200]}")
        except Exception as e:
            if i == 0: record("T04-first-score", False, str(e))

    record("T07-all-scored", len(receipts) == len(CASES), f"{len(receipts)}/{len(CASES)}")

    # ── 4. VERIFY ──
    print("\n--- 4. Verify Outcomes ---")
    verified = 0
    for i, (rid, cat, gt_action) in enumerate(receipts):
        if not rid: continue
        try:
            now = datetime.now(timezone.utc).isoformat()
            r = c.post(f"/v1/spaces/{space_id}/verify", json={
                "receipt_id": rid,
                "evidence_id": f"smoke-ev-{i}",
                "observed_at": now,
                "executed_action": gt_action,
            })
            if r.status_code in (200, 201):
                verified += 1
                if i == 0:
                    vd = r.json()
                    record("T08-first-verify", True, f"keys={list(vd.keys())[:6]}")
            else:
                if i == 0:
                    record("T08-first-verify", False, f"status={r.status_code}: {r.text[:200]}")
        except Exception as e:
            if i == 0: record("T08-first-verify", False, str(e))

    record("T09-all-verified", verified == len(receipts), f"{verified}/{len(receipts)}")

    # ── 5. GATE ──
    print("\n--- 5. Gate ---")
    try:
        r = c.get(f"/v1/spaces/{space_id}/gate")
        record("T10-gate", r.status_code == 200, f"status={r.status_code}")
        if r.status_code in (200, 201):
            gd = r.json()
            cats = gd.get("categories", [])
            record("T11-gate-has-categories", len(cats) > 0, f"count={len(cats)}")
    except Exception as e:
        record("T10-gate", False, str(e))

    # ── 6. SCORE AFTER LEARNING ──
    print("\n--- 6. Score After Learning ---")
    try:
        r = c.post(f"/v1/spaces/{space_id}/score", headers={"Idempotency-Key": str(uuid.uuid4())}, json={
            "reference": {"reference_id": "smoke-post-learn"},
            "category": "escalate",
            "factors": CASES[0][0],
        })
        record("T12-post-learn-score", r.status_code in (200, 201),
               f"action={r.json().get('action')}" if r.status_code in (200, 201) else f"status={r.status_code}")
    except Exception as e:
        record("T12-post-learn-score", False, str(e))

    # ── 7. LATENCY ──
    print("\n--- 7. Latency ---")
    try:
        times = []
        for _ in range(5):
            t0 = time.time()
            r = c.post(f"/v1/spaces/{space_id}/score", headers={"Idempotency-Key": str(uuid.uuid4())}, json={
                "reference": {"reference_id": f"smoke-lat-{_}"},
                "category": "monitor",
                "factors": {"vitals": 0.5, "history": 0.5, "presentation": 0.5, "acuity": 0.5, "resources": 0.5, "risk": 0.5},
            })
            if r.status_code in (200, 201):
                times.append((time.time() - t0) * 1000)
        if times:
            p50 = sorted(times)[len(times)//2]
            p95 = sorted(times)[-1]
            record("T13-p50-under-100ms", p50 < 100, f"p50={p50:.1f}ms")
            record("T14-p95-under-500ms", p95 < 500, f"p95={p95:.1f}ms")
    except Exception as e:
        record("T13-p50-under-100ms", False, str(e))

    # ── 8. SWAGGER ──
    print("\n--- 8. API Docs ---")
    try:
        r = c.get("/jm/openapi.json")
        record("T15-openapi-json", r.status_code == 200, f"status={r.status_code}")
        if r.status_code in (200, 201):
            spec = r.json()
            paths = len(spec.get("paths", {}))
            record("T16-openapi-has-paths", paths > 50, f"paths={paths}")
    except Exception as e:
        record("T15-openapi-json", False, str(e))

    # ── 9. DASHBOARD ──
    print("\n--- 9. Dashboard ---")
    try:
        r = c.get("/jm/dashboard/")
        record("T17-dashboard-serves", r.status_code == 200, f"status={r.status_code}")
    except Exception as e:
        record("T17-dashboard-serves", False, str(e))

    # ── 10. PRICING ──
    print("\n--- 10. Pricing ---")
    try:
        r = c.get("/jm/pricing/api")
        record("T18-pricing-api", r.status_code == 200, f"status={r.status_code}")
        if r.status_code in (200, 201):
            tiers = r.json().get("tiers", r.json() if isinstance(r.json(), list) else [])
            record("T19-pricing-has-tiers", len(tiers) >= 1, f"tiers={len(tiers)}")
    except Exception as e:
        record("T18-pricing-api", False, str(e))

    # ── SUMMARY ──
    c.close()
    print(f"\n{'='*60}")
    print(f"RESULTS: {RESULTS['pass']} passed, {RESULTS['fail']} failed out of {RESULTS['pass']+RESULTS['fail']}")
    print(f"{'='*60}")

    with open("jm_smoke_test_results_v3.json", "w") as f:
        json.dump(RESULTS, f, indent=2)

    if RESULTS["fail"] > 0:
        print("\nFAILED:")
        for t in RESULTS["tests"]:
            if not t["passed"]:
                print(f"  {t['name']}: {t['detail']}")

    return RESULTS["fail"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="https://dlj.dakshineshwari.net")
    p.add_argument("--api-key", default=None)
    args = p.parse_args()
    api_key = args.api_key or os.environ.get("JM_API_KEY")
    if not api_key:
        print("ERROR: --api-key or JM_API_KEY env required"); sys.exit(1)
    sys.exit(1 if run(args.base, api_key) > 0 else 0)

if __name__ == "__main__":
    main()
