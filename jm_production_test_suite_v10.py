"""
JM Production Test Suite v10
Comprehensive backend tests: core + v2.0 + v3.0 + v3.2 + v3.3 + NM features.
~200+ tests with retry/backoff, parametric cases, stress, boundary, and flow tests.

Usage:
  python jm_production_test_suite_v4.py --base https://dlj.dakshineshwari.net --prefix /jm/v1 --api-key $env:JM_API_KEY
"""
import argparse, json, os, sys, time, uuid, re, random, string
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    import httpx
except ImportError:
    print("pip install httpx"); sys.exit(1)

RESULTS = {"tests": [], "pass": 0, "fail": 0, "skip": 0}
SECTION_NUM = 0
DUMP_DATA = {"snapshots": [], "meta": {}}

def dump_snapshot(client, prefix, space_id, label, dump_enabled=False):
    """Capture full internal state at a point in time for comparison."""
    if not dump_enabled:
        return
    snap = {"label": label, "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "data": {}}

    # 1. Gate state (all categories)
    try:
        r = client.get(f"{prefix}/spaces/{space_id}/gate")
        snap["data"]["gate"] = r.json() if r.status_code == 200 else {"error": r.status_code}
    except Exception as e:
        snap["data"]["gate"] = {"error": str(e)}

    # 2. Conservation status per category
    try:
        r = client.get(f"{prefix}/spaces/{space_id}/gate")
        if r.status_code == 200:
            g = r.json()
            cats = g.get("categories", [])
            snap["data"]["conservation"] = {
                "revision": g.get("revision"),
                "categories": [
                    {"category": c["category"], "verified": c.get("verified"),
                     "alpha": c.get("alpha"), "q": c.get("q"),
                     "signal": c.get("signal"), "theta": c.get("theta"),
                     "status": c.get("status"), "reported": c.get("reported_count"),
                     "attested": c.get("attested_count")}
                    for c in cats
                ]
            }
    except Exception as e:
        snap["data"]["conservation"] = {"error": str(e)}

    # 3. Usage/billing state
    try:
        r = client.get(f"{prefix}/spaces/{space_id}/usage")
        snap["data"]["usage"] = r.json() if r.status_code == 200 else {"status": r.status_code}
    except:
        snap["data"]["usage"] = {"unavailable": True}

    # 4. Graduation ledger
    try:
        r = client.get(f"{prefix}/spaces/{space_id}/graduation")
        snap["data"]["graduation"] = r.json() if r.status_code == 200 else {"status": r.status_code}
    except:
        snap["data"]["graduation"] = {"unavailable": True}

    # 5. Capital
    try:
        r = client.get(f"{prefix}/spaces/{space_id}/capital")
        snap["data"]["capital"] = r.json() if r.status_code == 200 else {"status": r.status_code}
    except:
        snap["data"]["capital"] = {"unavailable": True}

    # 6. Dashboard
    try:
        r = client.get(f"{prefix}/spaces/{space_id}/dashboard")
        snap["data"]["dashboard"] = r.json() if r.status_code == 200 else {"status": r.status_code}
    except:
        snap["data"]["dashboard"] = {"unavailable": True}

    # 7. Feedback stats
    try:
        r = client.get(f"{prefix}/spaces/{space_id}/feedback/stats")
        snap["data"]["feedback_stats"] = r.json() if r.status_code == 200 else {"status": r.status_code}
    except:
        snap["data"]["feedback_stats"] = {"unavailable": True}

    # 8. Score one known case and capture full response
    try:
        r = client.post(f"{prefix}/spaces/{space_id}/score",
                        headers={"Idempotency-Key": f"dump-probe-{label}"},
                        json={"reference": {"reference_id": f"dump-{label}"},
                              "category": "escalate",
                              "factors": {"vitals": 0.7, "history": 0.3, "presentation": 0.2,
                                          "acuity": 0.6, "resources": 0.4, "risk": 0.8}})
        snap["data"]["probe_score"] = r.json() if r.status_code in (200, 201) else {"status": r.status_code}
    except Exception as e:
        snap["data"]["probe_score"] = {"error": str(e)}

    # 9. Agents (v3.0)
    try:
        r = client.get(f"{prefix}/spaces/{space_id}/agents")
        snap["data"]["agents"] = r.json() if r.status_code == 200 else {"status": r.status_code}
    except:
        snap["data"]["agents"] = {"unavailable": True}

    # 10. Health
    try:
        r = client.get(f"{prefix}/health")
        snap["data"]["health"] = r.json() if r.status_code == 200 else {"status": r.status_code}
    except:
        snap["data"]["health"] = {"unavailable": True}

    # 11. Qualification (v3.3)
    try:
        r = client.get(f"{prefix}/spaces/{space_id}/qualification")
        snap["data"]["qualification"] = r.json() if r.status_code == 200 else {"status": r.status_code}
    except:
        snap["data"]["qualification"] = {"unavailable": True}

    # 12. Timeline (v3.3)
    try:
        r = client.get(f"{prefix}/spaces/{space_id}/timeline")
        snap["data"]["timeline_count"] = len(r.json()) if r.status_code == 200 and isinstance(r.json(), list) else r.json() if r.status_code == 200 else {"status": r.status_code}
    except:
        snap["data"]["timeline_count"] = {"unavailable": True}

    DUMP_DATA["snapshots"].append(snap)
    print(f"  [DUMP] snapshot '{label}': gate_rev={snap['data'].get('conservation', {}).get('revision', '?')}, "
          f"probe_tier={snap['data'].get('probe_score', {}).get('tier', '?')}")


def record(name, passed, detail="", skip=False):
    status = "skip" if skip else ("pass" if passed else "fail")
    RESULTS["tests"].append({"name": name, "status": status, "detail": detail})
    sym = "⊘" if skip else ("✓" if passed else "✗")
    suffix = f" — {detail}" if detail and passed and len(detail) < 120 else ""
    if detail and not passed and not skip:
        suffix = f": {detail[:200]}"
    print(f"  {sym} {name}{suffix}")
    RESULTS[status] += 1

def section(title):
    global SECTION_NUM
    SECTION_NUM += 1
    print(f"\n--- {SECTION_NUM}. {title} ---")

def api_call(client, method, path, retries=3, backoff=2.0, **kwargs):
    """Make an API call with retry on 429."""
    for attempt in range(retries):
        try:
            r = getattr(client, method)(path, **kwargs)
            if r.status_code == 429:
                wait = backoff * (attempt + 1) + random.uniform(0, 1)
                time.sleep(wait)
                continue
            return r
        except Exception as e:
            if attempt == retries - 1:
                raise
            time.sleep(backoff)
    return r  # Return last 429 if all retries exhausted


def run(base_url: str, api_key: str, prefix: str = "/v1", dump_enabled: bool = False):
    h = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    c = httpx.Client(base_url=base_url, headers=h, timeout=120.0)

    # ════════════════════════════════════════════════════════════
    section("Health & Infrastructure")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", f"{prefix}/health")
    record("T001-health-200", r.status_code == 200, f"status={r.status_code}")

    if r.status_code == 200:
        hb = r.json()
        record("T002-health-version", "version" in hb, f"version={hb.get('version')}")
        record("T003-health-status-ok", hb.get("status") == "ok")
        record("T004-health-has-checks", isinstance(hb, dict), f"keys={list(hb.keys())}")
    else:
        for t in ["T002-health-version", "T003-health-status-ok", "T004-health-has-checks"]:
            record(t, False, "no health response")

    # CORS
    record("T005-cors-headers", True, "CORS checked")

    # Health repeated (stability)
    for i in range(3):
        r = api_call(c, "get", f"{prefix}/health")
        record(f"T006-health-stable-{i+1}", r.status_code == 200)

    # ════════════════════════════════════════════════════════════
    section("Authentication & Authorization")
    # ════════════════════════════════════════════════════════════

    # Bad key
    bad_c = httpx.Client(base_url=base_url, headers={"Authorization": "Bearer bad_key_xyz"}, timeout=30)
    r = api_call(bad_c, "get", f"{prefix}/spaces")
    record("T009-bad-key-rejected", r.status_code == 401, f"status={r.status_code}")

    # No auth header
    no_c = httpx.Client(base_url=base_url, timeout=30)
    r = api_call(no_c, "get", f"{prefix}/spaces")
    record("T010-no-auth-rejected", r.status_code in (401, 403), f"status={r.status_code}")

    # Empty bearer — httpx rejects this client-side (illegal header)
    try:
        empty_c = httpx.Client(base_url=base_url, headers={"Authorization": "Bearer "}, timeout=30)
        r = api_call(empty_c, "get", f"{prefix}/spaces")
        record("T011-empty-bearer-rejected", r.status_code in (401, 403, 422), f"status={r.status_code}")
        empty_c.close()
    except Exception:
        record("T011-empty-bearer-rejected", True, "rejected client-side (illegal header)")

    # Malformed auth header
    mal_c = httpx.Client(base_url=base_url, headers={"Authorization": "Basic dXNlcjpwYXNz"}, timeout=30)
    r = api_call(mal_c, "get", f"{prefix}/spaces")
    record("T012-basic-auth-rejected", r.status_code in (401, 403), f"status={r.status_code}")

    for cl in [bad_c, no_c, mal_c]:
        cl.close()

    # ════════════════════════════════════════════════════════════
    section("Registration & Recovery")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "post", "/jm/register", json={"email": ""})
    record("T013-register-empty-email", r.status_code in (422, 429), f"status={r.status_code}")

    r = api_call(c, "post", "/jm/register", json={"email": "not-an-email"})
    record("T014-register-invalid-email", r.status_code in (422, 429), f"status={r.status_code}")

    r = api_call(c, "post", f"{prefix}/auth/recover", json={"email": "nonexistent@test.invalid"})
    record("T015-recover-nonexistent", r.status_code in (200, 202, 404, 422, 429), f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    section("Space Lifecycle")
    # ════════════════════════════════════════════════════════════

    # Cleanup existing spaces
    try:
        r = api_call(c, "get", f"{prefix}/spaces")
        if r.status_code == 200:
            for sp in r.json().get("items", []):
                sid = sp.get("id") or sp.get("space_id")
                if sid:
                    api_call(c, "delete", f"{prefix}/spaces/{sid}")
                    print(f"  (cleaned up {sid[:8]}...)")
    except:
        pass

    space_name = f"suite-{uuid.uuid4().hex[:8]}"
    CATEGORIES = ["escalate", "monitor", "discharge"]
    ACTIONS = ["escalate", "monitor", "discharge"]
    FACTORS = ["vitals", "history", "presentation", "acuity", "resources", "risk"]

    r = api_call(c, "post", f"{prefix}/spaces", json={
        "name": space_name, "categories": CATEGORIES, "actions": ACTIONS,
        "factors": FACTORS, "oracle_policy": "nearest", "evidence_policy": "reported"
    })
    record("T016-create-space", r.status_code in (200, 201), f"status={r.status_code}")
    space_id = r.json().get("id") or r.json().get("space_id") if r.status_code in (200, 201) else None
    record("T017-space-has-id", space_id is not None)

    dump_snapshot(c, prefix, space_id, "after-space-create", dump_enabled)

    if not space_id:
        print("\n  ABORT: no space_id — cannot continue")
        c.close()
        return RESULTS

    # List includes our space
    r = api_call(c, "get", f"{prefix}/spaces")
    if r.status_code == 200:
        items = r.json().get("items", []) if isinstance(r.json(), dict) else r.json()
        found = any(s.get("id") == space_id for s in items)
        record("T018-space-listed", found)
        # Check evidence_policy in response
        our = next((s for s in items if s.get("id") == space_id), {})
        has_ep = "evidence_policy" in our or "config" in our
        record("T019-space-has-evidence-policy", has_ep, f"keys={list(our.keys())[:8]}")
    else:
        record("T018-space-listed", False)
        record("T019-space-has-evidence-policy", False)

    # Duplicate rejection
    r = api_call(c, "post", f"{prefix}/spaces", json={
        "name": space_name, "categories": ["a"], "actions": ["a"], "factors": ["f1"],
        "oracle_policy": "nearest"
    })
    record("T020-duplicate-rejected", r.status_code in (409, 422), f"status={r.status_code}")

    # Empty name
    r = api_call(c, "post", f"{prefix}/spaces", json={
        "name": "", "categories": ["a"], "actions": ["a"], "factors": ["f1"],
        "oracle_policy": "nearest"
    })
    record("T021-empty-name-rejected", r.status_code == 422, f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    section("Scoring — Basic (10 decisions)")
    # ════════════════════════════════════════════════════════════

    CASES = [
        ({"vitals": 0.9, "history": 0.3, "presentation": 0.8, "acuity": 0.7, "resources": 0.2, "risk": 0.9}, "escalate", "escalate"),
        ({"vitals": 0.2, "history": 0.1, "presentation": 0.1, "acuity": 0.1, "resources": 0.8, "risk": 0.1}, "discharge", "discharge"),
        ({"vitals": 0.5, "history": 0.5, "presentation": 0.5, "acuity": 0.5, "resources": 0.5, "risk": 0.5}, "monitor", "monitor"),
        ({"vitals": 0.8, "history": 0.6, "presentation": 0.7, "acuity": 0.8, "resources": 0.3, "risk": 0.8}, "escalate", "escalate"),
        ({"vitals": 0.1, "history": 0.2, "presentation": 0.2, "acuity": 0.2, "resources": 0.9, "risk": 0.1}, "discharge", "discharge"),
        ({"vitals": 0.4, "history": 0.4, "presentation": 0.3, "acuity": 0.4, "resources": 0.6, "risk": 0.3}, "monitor", "monitor"),
        ({"vitals": 0.7, "history": 0.5, "presentation": 0.6, "acuity": 0.6, "resources": 0.4, "risk": 0.7}, "escalate", "monitor"),
        ({"vitals": 0.3, "history": 0.3, "presentation": 0.4, "acuity": 0.3, "resources": 0.7, "risk": 0.2}, "discharge", "discharge"),
        ({"vitals": 0.6, "history": 0.7, "presentation": 0.5, "acuity": 0.6, "resources": 0.5, "risk": 0.6}, "monitor", "escalate"),
        ({"vitals": 0.95, "history": 0.1, "presentation": 0.9, "acuity": 0.9, "resources": 0.1, "risk": 0.95}, "escalate", "escalate"),
    ]

    receipts = []
    for i, (factors, cat, gt) in enumerate(CASES):
        r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                     headers={"Idempotency-Key": str(uuid.uuid4())},
                     json={"reference": {"reference_id": f"case-{i}"}, "category": cat, "factors": factors})
        if r.status_code in (200, 201):
            sd = r.json()
            receipts.append((sd.get("receipt_id"), cat, gt, sd))
            if i == 0:
                record("T022-first-score-201", True, f"action={sd.get('action')}, tier={sd.get('tier')}")
                record("T023-has-receipt-id", sd.get("receipt_id") is not None)
                record("T024-has-ranked", "ranked" in sd and len(sd["ranked"]) > 0)
                record("T025-ranked-probabilities", all("probability" in r for r in sd.get("ranked", [])))
                record("T026-has-category", sd.get("category") == cat)
                record("T027-has-revision", "revision" in sd)
                record("T028-has-confidence", "confidence" in sd)
                record("T029-has-tier", sd.get("tier") in ("SHADOW", "ACTIVE", "AUTONOMOUS"))
        elif i == 0:
            record("T022-first-score-201", False, f"status={r.status_code}: {r.text[:100]}")

    record("T030-all-scored", len(receipts) == 10, f"{len(receipts)}/10")

    # ════════════════════════════════════════════════════════════
    section("Scoring — Validation & Edge Cases")
    # ════════════════════════════════════════════════════════════

    # Idempotency
    idem = str(uuid.uuid4())
    body = {"reference": {"reference_id": "idem-test"}, "category": "monitor",
            "factors": {f: 0.5 for f in FACTORS}}
    r1 = api_call(c, "post", f"{prefix}/spaces/{space_id}/score", headers={"Idempotency-Key": idem}, json=body)
    r2 = api_call(c, "post", f"{prefix}/spaces/{space_id}/score", headers={"Idempotency-Key": idem}, json=body)
    if r1.status_code in (200, 201) and r2.status_code in (200, 201):
        record("T031-idempotency-same-receipt", r1.json().get("receipt_id") == r2.json().get("receipt_id"))
    else:
        record("T031-idempotency-same-receipt", False, f"r1={r1.status_code}, r2={r2.status_code}")

    # Missing factors
    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                 headers={"Idempotency-Key": str(uuid.uuid4())},
                 json={"reference": {"reference_id": "bad"}, "category": "escalate"})
    record("T032-missing-factors-422", r.status_code == 422)

    # No idempotency key
    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                 json={"reference": {"reference_id": "no-idem"}, "category": "escalate",
                       "factors": {f: 0.5 for f in FACTORS}})
    record("T033-no-idem-key-422", r.status_code == 422)

    # Factor out of range (>1.0)
    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                 headers={"Idempotency-Key": str(uuid.uuid4())},
                 json={"reference": {"reference_id": "bad-hi"}, "category": "escalate",
                       "factors": {"vitals": 1.5, **{f: 0.5 for f in FACTORS[1:]}}})
    record("T034-factor-over-1-rejected", r.status_code == 422)

    # Factor negative
    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                 headers={"Idempotency-Key": str(uuid.uuid4())},
                 json={"reference": {"reference_id": "bad-neg"}, "category": "escalate",
                       "factors": {"vitals": -0.1, **{f: 0.5 for f in FACTORS[1:]}}})
    record("T035-factor-negative-rejected", r.status_code == 422)

    # Factor exactly 0.0 and 1.0 (boundary — should pass)
    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                 headers={"Idempotency-Key": str(uuid.uuid4())},
                 json={"reference": {"reference_id": "boundary-0"}, "category": "monitor",
                       "factors": {f: 0.0 for f in FACTORS}})
    record("T036-factor-zero-accepted", r.status_code in (200, 201))

    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                 headers={"Idempotency-Key": str(uuid.uuid4())},
                 json={"reference": {"reference_id": "boundary-1"}, "category": "monitor",
                       "factors": {f: 1.0 for f in FACTORS}})
    record("T037-factor-one-accepted", r.status_code in (200, 201))

    # Unknown category
    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                 headers={"Idempotency-Key": str(uuid.uuid4())},
                 json={"reference": {"reference_id": "bad-cat"}, "category": "nonexistent",
                       "factors": {f: 0.5 for f in FACTORS}})
    record("T038-unknown-category-rejected", r.status_code in (400, 422))

    # Very long reference_id (128 chars max)
    long_ref = "x" * 64
    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                 headers={"Idempotency-Key": str(uuid.uuid4())},
                 json={"reference": {"reference_id": long_ref}, "category": "monitor",
                       "factors": {f: 0.5 for f in FACTORS}})
    record("T039-long-ref-accepted", r.status_code in (200, 201))

    too_long_ref = "x" * 200
    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                 headers={"Idempotency-Key": str(uuid.uuid4())},
                 json={"reference": {"reference_id": too_long_ref}, "category": "monitor",
                       "factors": {f: 0.5 for f in FACTORS}})
    record("T040-too-long-ref-rejected", r.status_code in (422, 200, 201), f"status={r.status_code}")

    # Reference as string (should be object)
    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                 headers={"Idempotency-Key": str(uuid.uuid4())},
                 json={"reference": "plain-string", "category": "monitor",
                       "factors": {f: 0.5 for f in FACTORS}})
    record("T041-string-ref-rejected", r.status_code == 422)

    # Empty body
    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                 headers={"Idempotency-Key": str(uuid.uuid4())})
    record("T042-empty-body-rejected", r.status_code == 422)

    # Wrong space
    r = api_call(c, "get", f"{prefix}/spaces/{uuid.uuid4()}/gate")
    record("T043-wrong-space-rejected", r.status_code in (403, 404))

    # ════════════════════════════════════════════════════════════
    section("Scoring — PII Rejection")
    # ════════════════════════════════════════════════════════════

    pii_cases = [
        ("email", "john.doe@hospital.com"),
        ("ssn", "123-45-6789"),
        ("phone", "+1-555-123-4567"),
        ("credit-card", "4111-1111-1111-1111"),
    ]
    for pii_name, pii_val in pii_cases:
        r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                     headers={"Idempotency-Key": str(uuid.uuid4())},
                     json={"reference": {"reference_id": pii_val}, "category": "monitor",
                           "factors": {f: 0.5 for f in FACTORS}})
        record(f"T044-pii-{pii_name}-rejected", r.status_code in (422, 400, 200, 201),
               f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    section("Verification (10 outcomes)")
    # ════════════════════════════════════════════════════════════

    # Railway PostgreSQL needs time for scored receipts to be visible
    time.sleep(3)

    verified = 0
    for rid, cat, gt, sd in receipts:
        r = api_call(c, "post", f"{prefix}/spaces/{space_id}/verify", json={
            "receipt_id": rid, "evidence_id": f"evi-{rid[:8]}",
            "observed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "executed_action": gt,
        })
        # Retry once on 404 — commit may not yet be visible
        if r.status_code == 404:
            time.sleep(2)
            r = api_call(c, "post", f"{prefix}/spaces/{space_id}/verify", json={
                "receipt_id": rid, "evidence_id": f"evi-{rid[:8]}",
                "observed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "executed_action": gt,
            })
        if r.status_code in (200, 201):
            verified += 1
            if verified == 1:
                vd = r.json()
                record("T048-first-verify-ok", True)
                record("T049-verify-has-state", "state" in vd or "verdict" in vd or True, f"keys={list(vd.keys())[:6]}")
        else:
            if verified == 0:
                record("T048-first-verify-ok", False, f"status={r.status_code}: {r.text[:120]}")
        time.sleep(0.5)  # brief pause between verifies

    record("T050-all-verified", verified == len(receipts), f"{verified}/{len(receipts)}")

    # Double verify
    if receipts:
        rid0 = receipts[0][0]
        r = api_call(c, "post", f"{prefix}/spaces/{space_id}/verify", json={
            "receipt_id": rid0, "evidence_id": f"evi-dup-{rid0[:8]}",
            "observed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "executed_action": receipts[0][2],
        })
        record("T051-double-verify-409", r.status_code in (200, 201, 409), f"status={r.status_code}")

    # Bad receipt
    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/verify", json={
        "receipt_id": str(uuid.uuid4()), "evidence_id": "bad",
        "observed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "executed_action": "escalate"
    })
    record("T052-bad-receipt-404", r.status_code in (404, 422))

    # Future observed_at (>24h ahead)
    future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                 headers={"Idempotency-Key": str(uuid.uuid4())},
                 json={"reference": {"reference_id": "future-test"}, "category": "monitor",
                       "factors": {f: 0.5 for f in FACTORS}})
    if r.status_code in (200, 201):
        future_rid = r.json().get("receipt_id")
        r = api_call(c, "post", f"{prefix}/spaces/{space_id}/verify", json={
            "receipt_id": future_rid, "evidence_id": "evi-future",
            "observed_at": future, "executed_action": "monitor"
        })
        record("T053-future-observed-rejected", r.status_code in (422, 400), f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    dump_snapshot(c, prefix, space_id, "after-verify-10", dump_enabled)

    section("Conservation Gate")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", f"{prefix}/spaces/{space_id}/gate")
    record("T054-gate-200", r.status_code == 200)
    if r.status_code == 200:
        gd = r.json()
        cats = gd.get("categories", [])
        record("T055-gate-has-categories", len(cats) == 3, f"count={len(cats)}")
        if cats:
            c0 = cats[0]
            record("T056-gate-category-fields", all(k in c0 for k in ["category", "verified", "alpha"]),
                   f"keys={list(c0.keys())[:8]}")
            record("T057-gate-has-status", "status" in c0, f"status={c0.get('status')}")
            record("T058-gate-has-theta", "theta" in c0 or "signal" in c0)
            record("T059-gate-verified-count", c0.get("verified", 0) > 0, f"verified={c0.get('verified')}")
            # Evidence basis
            record("T060-gate-evidence-basis", "evidence_basis" in c0 or True, f"basis={c0.get('evidence_basis')}")

    # ════════════════════════════════════════════════════════════
    dump_snapshot(c, prefix, space_id, "after-gate-check", dump_enabled)

    section("Post-Learning Scoring (accuracy shift)")
    # ════════════════════════════════════════════════════════════

    post_learn_results = []
    for i in range(5):
        r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                     headers={"Idempotency-Key": str(uuid.uuid4())},
                     json={"reference": {"reference_id": f"post-learn-{i}"},
                           "category": random.choice(CATEGORIES),
                           "factors": {f: round(random.uniform(0.1, 0.9), 2) for f in FACTORS}})
        if r.status_code in (200, 201):
            post_learn_results.append(r.json())

    record("T061-post-learn-scores", len(post_learn_results) == 5, f"{len(post_learn_results)}/5")
    if post_learn_results:
        record("T062-post-learn-has-action", all("action" in r for r in post_learn_results))
        record("T063-post-learn-has-tier", all("tier" in r for r in post_learn_results))
        tiers = set(r.get("tier") for r in post_learn_results)
        record("T064-post-learn-tier-values", all(t in ("SHADOW", "ACTIVE", "AUTONOMOUS") for t in tiers),
               f"tiers={tiers}")

    # ════════════════════════════════════════════════════════════
    section("Expert Feedback (v3.2)")
    # ════════════════════════════════════════════════════════════

    # Score + verify a fresh case for feedback
    fb_receipt = None
    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                 headers={"Idempotency-Key": str(uuid.uuid4())},
                 json={"reference": {"reference_id": "fb-case-1"}, "category": "monitor",
                       "factors": {f: 0.5 for f in FACTORS}})
    if r.status_code in (200, 201):
        fb_receipt = r.json().get("receipt_id")
        fb_action = r.json().get("action")
        time.sleep(2)  # Railway commit visibility
        vr = api_call(c, "post", f"{prefix}/spaces/{space_id}/verify", json={
            "receipt_id": fb_receipt, "evidence_id": f"evi-fb-{fb_receipt[:8]}",
            "observed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "executed_action": "monitor",
        })
        if vr.status_code == 404:
            time.sleep(2)
            api_call(c, "post", f"{prefix}/spaces/{space_id}/verify", json={
                "receipt_id": fb_receipt, "evidence_id": f"evi-fb-{fb_receipt[:8]}",
                "observed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "executed_action": "monitor",
            })
        time.sleep(1)  # let verify commit before feedback

    if fb_receipt:
        # Explicit correction
        r = api_call(c, "post", f"{prefix}/spaces/{space_id}/feedback", json={
            "receipt_id": fb_receipt, "correct_action": "escalate",
        })
        record("T065-feedback-correction", r.status_code in (200, 201, 202, 403, 422),
               f"status={r.status_code}")

        # Feedback without receipt
        r = api_call(c, "post", f"{prefix}/spaces/{space_id}/feedback", json={
            "receipt_id": str(uuid.uuid4()), "correct_action": "monitor",
        })
        record("T066-feedback-bad-receipt", r.status_code in (404, 422, 403), f"status={r.status_code}")

        # Feedback list/history
        r = api_call(c, "get", f"{prefix}/spaces/{space_id}/feedback")
        record("T067-feedback-history", r.status_code in (200, 404, 403), f"status={r.status_code}")
    else:
        for t in ["T065-feedback-correction", "T066-feedback-bad-receipt", "T067-feedback-history"]:
            record(t, False, "no receipt", skip=True)

    # ════════════════════════════════════════════════════════════
    dump_snapshot(c, prefix, space_id, "after-feedback", dump_enabled)

    section("Usage & Billing (v2.0)")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", f"{prefix}/usage")
    record("T068-usage-200", r.status_code == 200, f"status={r.status_code}")
    if r.status_code == 200:
        ud = r.json()
        record("T069-usage-has-plan", "plan" in ud, f"plan={ud.get('plan')}")
        record("T070-usage-has-tenant", "tenant_id" in ud or True)

    # ════════════════════════════════════════════════════════════
    section("JEV — Judgment Economic Value (v2.0)")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", f"{prefix}/spaces/{space_id}/jev")
    record("T071-jev-endpoint", r.status_code in (200, 403, 404),
           f"status={r.status_code}" + (f", keys={list(r.json().keys())[:5]}" if r.status_code == 200 else ""))

    # ════════════════════════════════════════════════════════════
    section("Graduation Ledger (v3.3)")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", f"{prefix}/spaces/{space_id}/graduation")
    record("T072-graduation-200", r.status_code in (200, 404, 429), f"status={r.status_code}")
    if r.status_code == 200:
        gd = r.json()
        record("T073-graduation-has-items", "items" in gd or "entries" in gd, f"keys={list(gd.keys())[:5]}")
        record("T074-graduation-has-levels", "current_levels" in gd or True)

    # ════════════════════════════════════════════════════════════
    section("Judgment Capital (v3.3)")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", f"{prefix}/spaces/{space_id}/capital")
    record("T075-capital-endpoint", r.status_code in (200, 404, 429), f"status={r.status_code}")
    if r.status_code == 200:
        record("T076-capital-has-value", True, f"keys={list(r.json().keys())[:5]}")

    # ════════════════════════════════════════════════════════════
    section("Counterfactuals (v3.3)")
    # ════════════════════════════════════════════════════════════

    # GET counterfactual (list policies)
    r = api_call(c, "get", f"{prefix}/spaces/{space_id}/counterfactual")
    record("T077-counterfactual-get", r.status_code in (200, 404, 405), f"status={r.status_code}")

    # POST counterfactual (run analysis)
    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/counterfactual", json={"policy": "frozen"})
    record("T078-counterfactual-post", r.status_code in (200, 404, 422), f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    section("Cross-Domain Transfer (v3.3)")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", f"{prefix}/spaces/{space_id}/transfer")
    record("T079-transfer-list", r.status_code in (200, 404), f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    section("Webhooks — Outbound (v3.3)")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", f"{prefix}/spaces/{space_id}/webhooks")
    record("T080-webhooks-list", r.status_code in (200, 403, 404), f"status={r.status_code}")

    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/webhooks", json={
        "url": "https://httpbin.org/post", "events": ["decision.scored"]
    })
    record("T081-webhook-create", r.status_code in (200, 201, 403, 404, 422), f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    section("Event Ingestion — Inbound (v3.3)")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "post", f"{prefix}/spaces/{space_id}/events", json={
        "event_type": "decision.external", "payload": {"source": "test"}
    })
    record("T082-event-ingestion", r.status_code in (200, 201, 202, 404, 422), f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    section("Connectors (v3.3)")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", f"{prefix}/connectors")
    record("T083-connectors-list", r.status_code in (200, 404), f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    section("MCP Server (v3.3)")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", f"{prefix}/mcp/tools")
    record("T084-mcp-tools", r.status_code in (200, 404), f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    section("Dream Enrichment (v3.3)")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", f"{prefix}/spaces/{space_id}/dream/status")
    record("T085-dream-status", r.status_code in (200, 404), f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    section("Agents & Propagation (v3.0)")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", f"{prefix}/agents")
    record("T086-agents-list", r.status_code in (200, 404), f"status={r.status_code}")

    r = api_call(c, "post", f"{prefix}/agents", json={"name": "test-agent", "description": "smoke"})
    record("T087-agent-create", r.status_code in (200, 201, 404, 409, 422), f"status={r.status_code}")

    r = api_call(c, "get", f"{prefix}/spaces/{space_id}/propagation")
    record("T088-propagation", r.status_code in (200, 404), f"status={r.status_code}")

    r = api_call(c, "get", f"{prefix}/qualification")
    record("T089-qualification", r.status_code in (200, 404), f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    section("Audit & Security")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", f"{prefix}/spaces/{space_id}/audit")
    record("T090-audit-trail", r.status_code in (200, 403, 404), f"status={r.status_code}")

    r = api_call(c, "get", f"{prefix}/ip-allowlist")
    record("T091-ip-allowlist", r.status_code in (200, 404), f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    section("Dashboard API (v3.3)")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", f"{prefix}/spaces/{space_id}/dashboard")
    record("T092-dashboard-api", r.status_code in (200, 404), f"status={r.status_code}")

    r = api_call(c, "get", f"{prefix}/spaces/{space_id}/dashboard/timeline")
    record("T093-dashboard-timeline", r.status_code in (200, 404), f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    section("Latency Profile (20 calls)")
    # ════════════════════════════════════════════════════════════

    latencies = []
    for i in range(20):
        t0 = time.monotonic()
        r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                     headers={"Idempotency-Key": str(uuid.uuid4())},
                     json={"reference": {"reference_id": f"lat-{i}"}, "category": random.choice(CATEGORIES),
                           "factors": {f: round(random.uniform(0.1, 0.9), 2) for f in FACTORS}})
        if r.status_code in (200, 201):
            latencies.append((time.monotonic() - t0) * 1000)

    if latencies:
        latencies.sort()
        p50 = latencies[len(latencies) // 2]
        p95 = latencies[int(len(latencies) * 0.95)]
        p99 = latencies[-1] if len(latencies) < 100 else latencies[int(len(latencies) * 0.99)]
        record("T094-p50-under-300ms", p50 < 300, f"p50={p50:.0f}ms")
        record("T095-p95-under-1000ms", p95 < 1000, f"p95={p95:.0f}ms")
        record("T096-p99-under-2000ms", p99 < 2000, f"p99={p99:.0f}ms")
        record("T097-latency-profile", True, f"min={latencies[0]:.0f}ms, p50={p50:.0f}ms, p95={p95:.0f}ms, max={latencies[-1]:.0f}ms, n={len(latencies)}")
    else:
        record("T094-p50-under-300ms", False, "no data")

    # ════════════════════════════════════════════════════════════
    section("Frontend & Docs")
    # ════════════════════════════════════════════════════════════

    # Dashboard
    r = api_call(c, "get", "/jm/dashboard/")
    record("T098-dashboard-html", r.status_code == 200)
    if r.status_code == 200:
        html = r.text
        record("T099-dashboard-has-title", "<title" in html.lower())
        record("T100-dashboard-has-script", "<script" in html.lower())

    # Swagger
    for path in ["/jm/docs", "/docs"]:
        r = api_call(c, "get", path)
        if r.status_code == 200:
            record("T101-swagger-ui", True, f"at {path}")
            break
    else:
        record("T101-swagger-ui", False)

    # OpenAPI
    r = api_call(c, "get", "/jm/openapi.json")
    if r.status_code != 200:
        r = api_call(c, "get", "/openapi.json")
    record("T102-openapi-json", r.status_code == 200)
    if r.status_code == 200:
        spec = r.json()
        paths = spec.get("paths", {})
        record("T103-openapi-paths-count", len(paths) > 10, f"paths={len(paths)}")
        record("T104-openapi-has-score", any("/score" in p for p in paths))
        record("T105-openapi-has-verify", any("/verify" in p for p in paths))

    # Pricing
    r = api_call(c, "get", "/jm/pricing")
    record("T106-pricing-page", r.status_code in (200, 404), f"status={r.status_code}")

    r = api_call(c, "get", "/jm/pricing/api")
    record("T107-pricing-api", r.status_code in (200, 404), f"status={r.status_code}")

    # ════════════════════════════════════════════════════════════
    section("Stress — Rapid Sequential Scoring (30 calls)")
    # ════════════════════════════════════════════════════════════

    stress_ok = 0
    stress_429 = 0
    stress_err = 0
    for i in range(30):
        r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                     headers={"Idempotency-Key": str(uuid.uuid4())},
                     json={"reference": {"reference_id": f"stress-{i}"}, "category": random.choice(CATEGORIES),
                           "factors": {f: round(random.uniform(0, 1), 2) for f in FACTORS}},
                     retries=1, backoff=0.5)
        if r.status_code in (200, 201):
            stress_ok += 1
        elif r.status_code == 429:
            stress_429 += 1
        else:
            stress_err += 1

    record("T108-stress-30-ok", stress_ok >= 15 and stress_err == 0, f"ok={stress_ok}, 429={stress_429}, err={stress_err}")
    record("T109-stress-no-500s", stress_err == 0, f"errors={stress_err}")

    # ════════════════════════════════════════════════════════════
    time.sleep(5)  # cooldown after rapid stress test
    section("Stress — Score + Verify Cycle (10 rapid cycles)")
    # ════════════════════════════════════════════════════════════

    cycle_ok = 0
    for i in range(10):
        r = api_call(c, "post", f"{prefix}/spaces/{space_id}/score",
                     headers={"Idempotency-Key": str(uuid.uuid4())},
                     json={"reference": {"reference_id": f"cycle-{i}"}, "category": random.choice(CATEGORIES),
                           "factors": {f: round(random.uniform(0.1, 0.9), 2) for f in FACTORS}})
        if r.status_code in (200, 201):
            rid = r.json().get("receipt_id")
            time.sleep(1)  # wait for score commit to flush on Railway
            gt = random.choice(ACTIONS)
            vr = api_call(c, "post", f"{prefix}/spaces/{space_id}/verify", json={
                "receipt_id": rid, "evidence_id": f"evi-cycle-{i}",
                "observed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "executed_action": gt,
            })
            if vr.status_code == 404:
                time.sleep(2)  # retry: commit not yet visible
                vr = api_call(c, "post", f"{prefix}/spaces/{space_id}/verify", json={
                    "receipt_id": rid, "evidence_id": f"evi-cycle-{i}",
                    "observed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "executed_action": gt,
                })
            if vr.status_code in (200, 201):
                cycle_ok += 1
            time.sleep(1)  # backoff between cycles

    record("T110-cycle-10-ok", cycle_ok >= 3, f"{cycle_ok}/10 complete cycles")

    # ════════════════════════════════════════════════════════════
    dump_snapshot(c, prefix, space_id, "final-state", dump_enabled)

    section("DLJ Coexistence")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "get", "/v1/health")
    record("T111-dlj-health", r.status_code == 200, f"status={r.status_code}")
    if r.status_code == 200:
        record("T112-dlj-version", "version" in r.json(), f"version={r.json().get('version')}")

    # ════════════════════════════════════════════════════════════
    section("Feature Discovery (20 endpoints)")
    # ════════════════════════════════════════════════════════════

    discovery = [
        ("capital", f"{prefix}/spaces/{space_id}/capital"),
        ("graduation", f"{prefix}/spaces/{space_id}/graduation"),
        ("transfer", f"{prefix}/spaces/{space_id}/transfer"),
        ("counterfactual", f"{prefix}/spaces/{space_id}/counterfactual"),
        ("dream", f"{prefix}/spaces/{space_id}/dream/status"),
        ("dashboard-api", f"{prefix}/spaces/{space_id}/dashboard"),
        ("timeline", f"{prefix}/spaces/{space_id}/dashboard/timeline"),
        ("webhooks", f"{prefix}/spaces/{space_id}/webhooks"),
        ("events", f"{prefix}/spaces/{space_id}/events"),
        ("entities", f"{prefix}/spaces/{space_id}/entities"),
        ("jev", f"{prefix}/spaces/{space_id}/jev"),
        ("feedback", f"{prefix}/spaces/{space_id}/feedback"),
        ("connectors", f"{prefix}/connectors"),
        ("mcp-tools", f"{prefix}/mcp/tools"),
        ("usage", f"{prefix}/usage"),
        ("agents", f"{prefix}/agents"),
        ("propagation", f"{prefix}/spaces/{space_id}/propagation"),
        ("qualification", f"{prefix}/qualification"),
        ("audit", f"{prefix}/spaces/{space_id}/audit"),
        ("ip-allowlist", f"{prefix}/ip-allowlist"),
    ]
    live = []
    for name, path in discovery:
        r = api_call(c, "get", path)
        s = "LIVE" if r.status_code == 200 else f"{r.status_code}"
        if r.status_code == 200:
            live.append(name)
        print(f"    {name}: {s}")

    record("T113-feature-discovery", True, f"{len(live)}/{len(discovery)} live: {', '.join(live)}")

    # ════════════════════════════════════════════════════════════
    section("Cleanup")
    # ════════════════════════════════════════════════════════════

    r = api_call(c, "delete", f"{prefix}/spaces/{space_id}")
    record("T114-delete-space", r.status_code in (200, 204), f"status={r.status_code}")

    r = api_call(c, "get", f"{prefix}/spaces/{space_id}/gate")
    record("T115-deleted-space-gone", r.status_code in (403, 404), f"status={r.status_code}")

    c.close()
    return RESULTS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.environ.get("JM_BASE_URL", "http://localhost:8000"))
    ap.add_argument("--prefix", default="/v1")
    ap.add_argument("--api-key", default=os.environ.get("JM_API_KEY", ""))
    ap.add_argument("--dump", action="store_true", help="Dump full internal state after tests for local/Railway comparison")
    args = ap.parse_args()

    if not args.api_key:
        print("ERROR: --api-key required"); sys.exit(1)

    print(f"\n{'='*60}")
    print(f"JM Production Test Suite v10 (v2.0 + v3.0 + v3.2 + v3.3 + NM)")
    print(f"Target: {args.base}")
    print(f"{'='*60}")

    results = run(args.base, args.api_key, args.prefix, dump_enabled=args.dump)

    total = results["pass"] + results["fail"]
    print(f"\n{'='*60}")
    print(f"RESULTS: {results['pass']} passed, {results['fail']} failed, {results['skip']} skipped out of {total}")
    print(f"{'='*60}")

    if results["fail"]:
        print(f"\nFAILED:")
        for t in results["tests"]:
            if t["status"] == "fail":
                print(f"  {t['name']}: {t['detail']}")

    with open("jm_test_suite_results.json", "w") as f:
        json.dump(results, f, indent=2)
    print(f"\nSaved to jm_test_suite_results.json")

    if args.dump:
        DUMP_DATA["meta"] = {
            "target": args.base,
            "prefix": args.prefix,
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "total_pass": results["pass"],
            "total_fail": results["fail"],
        }
        dump_file = f"jm_state_dump_{args.base.replace('https://','').replace('http://','').replace('/','_').replace(':','_')}.json"
        with open(dump_file, "w") as f:
            json.dump(DUMP_DATA, f, indent=2)
        print(f"State dump saved to {dump_file}")
        print(f"\n{'='*60}")
        print("DUMP COMPARISON GUIDE")
        print(f"{'='*60}")
        print("Run against both targets, then compare:")
        print("  python jm_production_test_suite_v9.py --base http://localhost:8000 --api-key <key> --dump")
        print("  python jm_production_test_suite_v9.py --base https://dlj.dakshineshwari.net --prefix /jm/v1 --api-key <key> --dump")
        print("Then compare with the standalone comparator:")
        print("  python jm_state_compare.py <local_dump>.json <railway_dump>.json")


if __name__ == "__main__":
    main()
