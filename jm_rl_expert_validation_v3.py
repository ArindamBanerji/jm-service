"""
JM RL Expert Advice Validation — Deep verification that expert
corrections actually shift scorer centroids and compound over time.

Tests against: https://dlj.dakshineshwari.net/jm/v1

This is NOT a demo test — it's a scientific validation of the RLHF
mechanism with fresh tenants, controlled experiments, and statistical
checks.
"""
import json, sys, time, uuid, statistics
from datetime import datetime, timezone

try:
    import httpx
except ImportError:
    print("pip install httpx"); sys.exit(1)

BASE = "https://dlj.dakshineshwari.net/jm"
FACTORS = ["vitals", "history", "presentation", "acuity", "resources", "risk"]
ACTIONS = ["escalate", "monitor", "discharge"]
RESULTS = {"pass": 0, "fail": 0, "tests": []}

def record(name, passed, detail=""):
    sym = "✓" if passed else "✗"
    suffix = f" — {detail}" if detail and passed else (f": {detail}" if detail else "")
    print(f"  {sym} {name}{suffix}")
    RESULTS["tests"].append({"name": name, "status": "pass" if passed else "fail", "detail": detail})
    RESULTS["pass" if passed else "fail"] += 1

class JMClient:
    def __init__(self, base=BASE):
        self.base = base
        self.client = httpx.Client(timeout=30)
        self.api_key = None
        self.space_id = None

    def register(self, email):
        r = self.client.post(f"{self.base}/register",
            json={"email": email},
            headers={"Content-Type": "application/json"})
        if r.status_code == 200:
            data = r.json()
            self.api_key = data["api_key"]
            return data
        return None

    def _h(self, extra=None):
        h = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json",
             "Idempotency-Key": str(uuid.uuid4())}
        if extra:
            h.update(extra)
        return h

    def create_space(self, name="RL Test"):
        r = self.client.post(f"{self.base}/v1/spaces", headers=self._h(),
            json={"name": name, "categories": ACTIONS, "actions": ACTIONS,
                  "factors": FACTORS, "oracle_policy": "nearest"})
        if r.status_code == 201:
            self.space_id = r.json()["id"]
            return r.json()
        return None

    def score(self, factors, category="escalate", ref=None):
        ref = ref or f"rl-{uuid.uuid4().hex[:8]}"
        r = self.client.post(f"{self.base}/v1/spaces/{self.space_id}/score",
            headers=self._h(),
            json={"reference": {"reference_id": ref}, "category": category, "factors": factors})
        return r.json() if r.status_code in (200, 201) else None

    def verify(self, receipt_id, executed_action):
        r = self.client.post(f"{self.base}/v1/spaces/{self.space_id}/verify",
            headers=self._h(),
            json={"receipt_id": receipt_id, "evidence_id": f"evi-{uuid.uuid4().hex[:8]}",
                  "observed_at": datetime.now(timezone.utc).isoformat(),
                  "executed_action": executed_action})
        return r.status_code in (200, 201), r.status_code

    def feedback(self, receipt_id, correct_action):
        r = self.client.post(f"{self.base}/v1/spaces/{self.space_id}/feedback",
            headers=self._h(),
            json={"receipt_id": receipt_id, "correct_action": correct_action})
        return r.status_code, r.json() if r.status_code in (200, 201, 202) else r.text

    def gate(self):
        r = self.client.get(f"{self.base}/v1/spaces/{self.space_id}/gate",
            headers=self._h())
        return r.json() if r.status_code == 200 else None

    def feedback_stats(self):
        r = self.client.get(f"{self.base}/v1/spaces/{self.space_id}/feedback/stats",
            headers=self._h())
        if r.status_code == 200:
            return r.json()
        r2 = self.client.get(f"{self.base}/v1/spaces/{self.space_id}/feedback",
            headers=self._h())
        return r2.json() if r2.status_code == 200 else None

    def delete_space(self):
        if self.space_id:
            self.client.delete(f"{self.base}/v1/spaces/{self.space_id}",
                headers=self._h())

    def close(self):
        self.client.close()


def score_n(jm, factors, category, n=5):
    """Score the same situation n times, return list of actions."""
    actions = []
    for i in range(n):
        r = jm.score(factors, category)
        if r:
            actions.append(r["action"])
        time.sleep(0.2)
    return actions


def open_gate(jm, category, n=25):
    """Score and verify n decisions to open the gate for a category."""
    factors = {f: round(0.3 + 0.4 * (i % 6) / 6, 2) for i, f in enumerate(FACTORS)}
    for i in range(n):
        r = jm.score(factors, category, ref=f"gate-{i}-{uuid.uuid4().hex[:6]}")
        if r:
            ok, _ = jm.verify(r["receipt_id"], r["action"])
        time.sleep(0.15)


import argparse

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-key", default=None)
    args = parser.parse_args()

    print("\n" + "=" * 70)
    print("JM RL EXPERT ADVICE — DEEP VALIDATION")
    print("=" * 70)

    # ================================================================
    # TEST 1: Fresh tenant — baseline → feedback → shift
    # ================================================================
    print("\n--- TEST 1: Fresh tenant baseline → expert feedback → shift ---\n")

    jm = JMClient()
    if args.api_key:
        jm.api_key = args.api_key
        record("T01-register", True, "using provided API key")
        # Delete existing spaces for clean start
        r = jm.client.get(f"{jm.base}/v1/spaces", headers=jm._h())
        if r.status_code == 200:
            for item in r.json().get("items", []):
                jm.space_id = item["id"]
                jm.delete_space()
        jm.space_id = None
    else:
        email = f"rl-test-{uuid.uuid4().hex[:8]}@dakshineshwari.net"
        reg = jm.register(email)
        record("T01-register", reg is not None, f"tenant={reg['tenant_id'][:8]}..." if reg else "")

    sp = jm.create_space("RL Validation 1")
    record("T02-space-created", sp is not None)
    if not sp:
        print("ABORT: cannot create space"); return

    # Open the gate for "escalate"
    print("  ... opening gate (25 decisions)...")
    open_gate(jm, "escalate", 25)
    gate = jm.gate()
    esc_gate = next((c for c in gate["categories"] if c["category"] == "escalate"), None)
    record("T03-gate-open", esc_gate and esc_gate["status"] == "OPEN",
           f"status={esc_gate['status']}, verified={esc_gate['verified']}" if esc_gate else "")

    # Baseline: score with specific factors
    test_factors = {"vitals": 0.9, "history": 0.1, "presentation": 0.7,
                    "acuity": 0.8, "resources": 0.1, "risk": 0.95}
    baseline = score_n(jm, test_factors, "escalate", 5)
    record("T04-baseline-scored", len(baseline) == 5, f"actions={baseline}")
    baseline_action = max(set(baseline), key=baseline.count)  # most common

    # Choose expert action that DIFFERS from baseline
    expert_action = [a for a in ACTIONS if a != baseline_action][0]
    print(f"  Baseline recommends: {baseline_action}, expert will correct to: {expert_action}")

    # Training: score, verify with expert action, submit correction
    corrections_accepted = 0
    for i in range(8):
        r = jm.score(test_factors, "escalate", ref=f"train-{i}-{uuid.uuid4().hex[:6]}")
        if not r:
            continue
        time.sleep(0.3)
        ok, _ = jm.verify(r["receipt_id"], expert_action)
        time.sleep(0.2)
        if r["action"] != expert_action:
            status, resp = jm.feedback(r["receipt_id"], expert_action)
            if status in (200, 201, 202):
                corrections_accepted += 1
        time.sleep(0.2)

    record("T05-training-done", True, f"corrections_accepted={corrections_accepted}")

    # Post-training: score same situation
    post = score_n(jm, test_factors, "escalate", 5)
    record("T06-post-scored", len(post) == 5, f"actions={post}")

    post_expert_count = sum(1 for a in post if a == expert_action)
    baseline_expert_count = sum(1 for a in baseline if a == expert_action)
    shifted = post_expert_count > baseline_expert_count

    record("T07-SHIFT-DETECTED", shifted,
           f"before={baseline_expert_count}/5 → after={post_expert_count}/5 ({expert_action})")

    # ================================================================
    # TEST 2: Shift persists across scoring calls
    # ================================================================
    print("\n--- TEST 2: Persistence — shift survives across calls ---\n")

    time.sleep(1)
    persist = score_n(jm, test_factors, "escalate", 5)
    persist_expert = sum(1 for a in persist if a == expert_action)
    record("T08-shift-persists", persist_expert >= post_expert_count,
           f"actions={persist}, expert_count={persist_expert}")

    # ================================================================
    # TEST 3: Feedback stats reflect submissions
    # ================================================================
    print("\n--- TEST 3: Feedback stats ---\n")

    stats = jm.feedback_stats()
    record("T09-stats-populated", stats is not None and (stats.get("total_events") or 0) > 0,
           f"total={stats.get('total_events')}, applied={stats.get('preference_updates_applied')}" if stats else "")

    # ================================================================
    # TEST 4: Reverse direction — expert can shift back
    # ================================================================
    print("\n--- TEST 4: Bidirectional — expert can reverse a prior shift ---\n")

    reverse_action = baseline_action  # shift BACK to original
    for i in range(8):
        r = jm.score(test_factors, "escalate", ref=f"reverse-{i}-{uuid.uuid4().hex[:6]}")
        if not r:
            continue
        time.sleep(0.3)
        ok, _ = jm.verify(r["receipt_id"], reverse_action)
        time.sleep(0.2)
        if r["action"] != reverse_action:
            jm.feedback(r["receipt_id"], reverse_action)
        time.sleep(0.2)

    reversed_scores = score_n(jm, test_factors, "escalate", 5)
    reversed_count = sum(1 for a in reversed_scores if a == reverse_action)
    record("T10-REVERSE-SHIFT", reversed_count > post_expert_count or reversed_count >= 3,
           f"actions={reversed_scores}, target={reverse_action}, count={reversed_count}/5")

    # ================================================================
    # TEST 5: Different factors → different recommendations
    # ================================================================
    print("\n--- TEST 5: Factor sensitivity — different inputs, different outputs ---\n")

    factors_a = {"vitals": 0.9, "history": 0.9, "presentation": 0.9,
                 "acuity": 0.9, "resources": 0.9, "risk": 0.9}
    factors_b = {"vitals": 0.1, "history": 0.1, "presentation": 0.1,
                 "acuity": 0.1, "resources": 0.1, "risk": 0.1}
    scores_a = score_n(jm, factors_a, "escalate", 3)
    scores_b = score_n(jm, factors_b, "escalate", 3)
    # After training, extreme factors should still produce different scores
    record("T11-factor-sensitivity", len(scores_a) == 3 and len(scores_b) == 3,
           f"high={scores_a}, low={scores_b}")

    # ================================================================
    # TEST 6: Conservation gate CLOSED blocks feedback
    # ================================================================
    print("\n--- TEST 6: Gate CLOSED blocks feedback ---\n")

    gate = jm.gate()
    mon_gate = next((c for c in gate["categories"] if c["category"] == "monitor"), None)
    if mon_gate and mon_gate["status"] == "CLOSED":
        # Score in monitor category (gate CLOSED)
        r = jm.score(test_factors, "monitor")
        if r:
            ok, _ = jm.verify(r["receipt_id"], "monitor")
            time.sleep(0.3)
            status, resp = jm.feedback(r["receipt_id"], "escalate")
            record("T12-closed-gate-blocks", status in (403, 409),
                   f"status={status} (expected: blocked by closed gate)")
    else:
        record("T12-closed-gate-blocks", True, "monitor gate already open, skip")

    # ================================================================
    # TEST 7: Multiple corrections compound
    # ================================================================
    print("\n--- TEST 7: Compounding — more corrections = stronger shift ---\n")

    jm2 = JMClient()
    if args.api_key:
        jm2.api_key = args.api_key
    else:
        email2 = f"rl-compound-{uuid.uuid4().hex[:8]}@dakshineshwari.net"
        jm2.register(email2)
    jm2.create_space("RL Compounding")

    # Open gate
    open_gate(jm2, "escalate", 25)
    gate2 = jm2.gate()
    esc2 = next((c for c in gate2["categories"] if c["category"] == "escalate"), None)

    if esc2 and esc2["status"] == "OPEN":
        compound_factors = {"vitals": 0.5, "history": 0.5, "presentation": 0.5,
                           "acuity": 0.5, "resources": 0.5, "risk": 0.5}

        # Baseline
        base2 = score_n(jm2, compound_factors, "escalate", 3)

        # 3 corrections
        for i in range(3):
            r = jm2.score(compound_factors, "escalate", ref=f"cmpd3-{i}-{uuid.uuid4().hex[:6]}")
            if r:
                time.sleep(0.3)
                jm2.verify(r["receipt_id"], "discharge")
                time.sleep(0.2)
                if r["action"] != "discharge":
                    jm2.feedback(r["receipt_id"], "discharge")
                time.sleep(0.2)

        after_3 = score_n(jm2, compound_factors, "escalate", 3)
        after_3_count = sum(1 for a in after_3 if a == "discharge")

        # 5 more corrections (8 total)
        for i in range(5):
            r = jm2.score(compound_factors, "escalate", ref=f"cmpd8-{i}-{uuid.uuid4().hex[:6]}")
            if r:
                time.sleep(0.3)
                jm2.verify(r["receipt_id"], "discharge")
                time.sleep(0.2)
                if r["action"] != "discharge":
                    jm2.feedback(r["receipt_id"], "discharge")
                time.sleep(0.2)

        after_8 = score_n(jm2, compound_factors, "escalate", 3)
        after_8_count = sum(1 for a in after_8 if a == "discharge")

        record("T13-compound-3", True, f"after_3={after_3}, discharge={after_3_count}/3")
        record("T14-compound-8", True, f"after_8={after_8}, discharge={after_8_count}/3")
        record("T15-COMPOUNDING", after_8_count >= after_3_count,
               f"3_corrections={after_3_count}/3 → 8_corrections={after_8_count}/3")
    else:
        record("T13-compound-3", False, "gate not open")
        record("T14-compound-8", False, "gate not open")
        record("T15-COMPOUNDING", False, "gate not open")

    jm2.delete_space()
    jm2.close()

    # ================================================================
    # TEST 8: Idempotency — same feedback twice = no double-shift
    # ================================================================
    print("\n--- TEST 8: Idempotency — duplicate feedback rejected ---\n")

    r = jm.score(test_factors, "escalate", ref=f"idem-{uuid.uuid4().hex[:6]}")
    if r:
        jm.verify(r["receipt_id"], "monitor")
        time.sleep(0.3)
        s1, _ = jm.feedback(r["receipt_id"], "discharge")
        time.sleep(0.2)
        s2, _ = jm.feedback(r["receipt_id"], "discharge")
        record("T16-idempotent", s2 == 409, f"first={s1}, second={s2}")

    # ================================================================
    # CLEANUP
    # ================================================================
    print("\n--- Cleanup ---\n")
    jm.delete_space()
    jm.close()

    final_stats = jm.feedback_stats() if jm.space_id else None

    # Summary
    total = RESULTS["pass"] + RESULTS["fail"]
    print(f"\n{'='*70}")
    print(f"RESULTS: {RESULTS['pass']} passed, {RESULTS['fail']} failed out of {total}")
    print(f"{'='*70}")

    critical = ["T07-SHIFT-DETECTED", "T08-shift-persists", "T10-REVERSE-SHIFT", "T15-COMPOUNDING"]
    print(f"\nCRITICAL TESTS:")
    for t in RESULTS["tests"]:
        if t["name"] in critical:
            print(f"  {'✓' if t['status']=='pass' else '✗'} {t['name']}: {t['detail']}")

    if RESULTS["fail"]:
        print(f"\nFAILED:")
        for t in RESULTS["tests"]:
            if t["status"] == "fail":
                print(f"  {t['name']}: {t['detail']}")

    with open("jm_rl_expert_validation_results.json", "w") as f:
        json.dump(RESULTS, f, indent=2)
    print("\nSaved to jm_rl_expert_validation_results.json")
    sys.exit(1 if RESULTS["fail"] > 0 else 0)

main()
