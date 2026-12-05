"""
Live validation of JM Service running in Docker.
Usage: python test_jm_docker_live.py [base_url]
Default base_url: http://localhost:8000
"""
import sys
import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
client = httpx.Client(base_url=BASE, timeout=10)
passed, failed = 0, 0


def check(name: str, fn):
    global passed, failed
    try:
        fn()
        print(f"  PASS  {name}")
        passed += 1
    except Exception as e:
        print(f"  FAIL  {name}: {e}")
        failed += 1


# ── 1. Health ──
def t_health():
    r = client.get("/v1/health")
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "ok"
    assert j["service"] == "judgment-memory"

check("health endpoint", t_health)


# ── 2. Register tenant ──
api_key = None
def t_register():
    global api_key
    r = client.post("/v1/register", json={"name": "docker-test"})
    assert r.status_code == 200
    j = r.json()
    assert "api_key" in j
    assert j["api_key"].startswith("jm_")
    api_key = j["api_key"]

check("register tenant", t_register)


def headers():
    return {"x-api-key": api_key}


# ── 3. Auth rejected without key ──
def t_no_auth():
    r = client.post("/v1/domains", json={"name": "x", "factors": ["a"], "categories": ["c"], "actions": ["y"]})
    # 401 if auth middleware runs first, 422 if Pydantic rejects first, 403 also valid
    assert r.status_code in (401, 403, 422), f"expected auth rejection, got {r.status_code}"

check("reject missing api key", t_no_auth)


# ── 4. Create domain ──
domain_id = None
def t_create_domain():
    global domain_id
    r = client.post("/v1/domains", json={
        "name": "Loan Approval",
        "factors": ["credit_score", "income", "debt_ratio"],
        "categories": ["personal", "business"],
        "actions": ["approve", "reject", "escalate"]
    }, headers=headers())
    assert r.status_code == 201
    j = r.json()
    assert "domain_id" in j
    domain_id = j["domain_id"]

check("create domain", t_create_domain)


# ── 5. List domains ──
def t_list_domains():
    r = client.get("/v1/domains", headers=headers())
    assert r.status_code == 200
    j = r.json()
    assert len(j["domains"]) >= 1
    assert any(d["domain_id"] == domain_id for d in j["domains"])

check("list domains", t_list_domains)


# ── 6. Score cold ──
decision_id = None
def t_score_cold():
    global decision_id
    r = client.post(f"/v1/domains/{domain_id}/score", json={
        "factors": {"credit_score": 0.8, "income": 0.7, "debt_ratio": 0.2},
        "category": "personal"
    }, headers=headers())
    assert r.status_code == 200
    j = r.json()
    assert "recommended_action" in j
    assert "confidence" in j
    assert "decision_id" in j
    assert j["recommended_action"] in ["approve", "reject", "escalate"]
    decision_id = j["decision_id"]

check("score (cold start)", t_score_cold)


# ── 7. Learn ──
def t_learn():
    r = client.post(f"/v1/domains/{domain_id}/learn", json={
        "decision_id": decision_id,
        "actual_action": "approve",
        "confirmed": True
    }, headers=headers())
    assert r.status_code == 200
    j = r.json()
    assert j["centroid_moved"] is True
    assert abs(j["learning_rate_used"] - 0.05) < 1e-9  # confirm rate

check("learn (confirm)", t_learn)


# ── 8. Duplicate learn rejected ──
def t_duplicate_learn():
    r = client.post(f"/v1/domains/{domain_id}/learn", json={
        "decision_id": decision_id,
        "actual_action": "approve",
        "confirmed": True
    }, headers=headers())
    assert r.status_code == 409

check("duplicate learn rejected", t_duplicate_learn)


# ── 9. Unknown factor rejected ──
def t_unknown_factor():
    r = client.post(f"/v1/domains/{domain_id}/score", json={
        "factors": {"credit_score": 0.8, "bogus_factor": 0.5},
        "category": "personal"
    }, headers=headers())
    assert r.status_code == 422

check("unknown factor rejected", t_unknown_factor)


# ── 10. Unknown category rejected ──
def t_unknown_category():
    r = client.post(f"/v1/domains/{domain_id}/score", json={
        "factors": {"credit_score": 0.8, "income": 0.7, "debt_ratio": 0.2},
        "category": "nonexistent"
    }, headers=headers())
    assert r.status_code == 422

check("unknown category rejected", t_unknown_category)


# ── 11. Compounding — train 100 decisions, measure improvement ──
def t_compounding():
    import random
    random.seed(42)

    def ground_truth(credit, income, debt):
        if credit > 0.7 and debt < 0.3:
            return "approve"
        elif credit < 0.4 or debt > 0.7:
            return "reject"
        return "escalate"

    # Train 80 decisions
    for _ in range(80):
        c, i, d = random.random(), random.random(), random.random()
        gt = ground_truth(c, i, d)
        r = client.post(f"/v1/domains/{domain_id}/score", json={
            "factors": {"credit_score": c, "income": i, "debt_ratio": d},
            "category": "personal"
        }, headers=headers())
        did = r.json()["decision_id"]
        client.post(f"/v1/domains/{domain_id}/learn", json={
            "decision_id": did,
            "actual_action": gt,
            "confirmed": True
        }, headers=headers())

    # Measure accuracy on 20 test cases
    correct = 0
    total = 20
    for _ in range(total):
        c, i, d = random.random(), random.random(), random.random()
        gt = ground_truth(c, i, d)
        r = client.post(f"/v1/domains/{domain_id}/score", json={
            "factors": {"credit_score": c, "income": i, "debt_ratio": d},
            "category": "personal"
        }, headers=headers())
        if r.json()["recommended_action"] == gt:
            correct += 1

    accuracy = correct / total
    assert accuracy >= 0.5, f"accuracy {accuracy:.0%} below 50% after 80 learns"
    print(f"         accuracy: {accuracy:.0%} ({correct}/{total})", flush=True)

check("compounding (80 train, 20 test)", t_compounding)


# ── 12. Diagnostics ──
def t_diagnostics():
    r = client.get(f"/v1/domains/{domain_id}/diagnostics", headers=headers())
    assert r.status_code == 200, f"diagnostics returned {r.status_code}"
    j = r.json()
    assert isinstance(j, dict), f"expected dict, got {type(j)}"
    assert len(j) > 0, f"diagnostics empty"
    print(f"         keys: {sorted(j.keys())}")

check("diagnostics endpoint", t_diagnostics)


# ── 13. State export ──
def t_state_export():
    r = client.get(f"/v1/domains/{domain_id}/state", headers=headers())
    assert r.status_code == 200
    j = r.json()
    assert isinstance(j, dict)
    assert len(str(j)) > 100  # non-trivial state

check("state export", t_state_export)


# ── 14. Multi-tenant isolation ──
def t_multi_tenant():
    r2 = client.post("/v1/register", json={"name": "tenant-2"})
    key2 = r2.json()["api_key"]
    h2 = {"x-api-key": key2}
    # Tenant 2 should see no domains
    r = client.get("/v1/domains", headers=h2)
    assert r.status_code == 200
    assert len(r.json()["domains"]) == 0
    # Tenant 2 can't access tenant 1's domain
    r = client.get(f"/v1/domains/{domain_id}/diagnostics", headers=h2)
    assert r.status_code == 404

check("multi-tenant isolation", t_multi_tenant)


# ── Summary ──
print(f"\n{'='*50}")
print(f"  {passed} passed, {failed} failed  —  {BASE}")
if failed:
    print("  *** FAILURES DETECTED ***")
    sys.exit(1)
else:
    print("  ALL CHECKS PASSED")
    sys.exit(0)
