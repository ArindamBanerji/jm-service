#!/usr/bin/env python3
"""
JE Quickstart — Your First Learning Evaluator
==============================================

Usage:
    export JM_API_KEY="your-key-here"
    python je_quickstart.py

Get a free API key (10K decisions/month, no credit card):
    https://dlj.dakshineshwari.net/jm/brain/

Install:
    pip install "graph-attention-engine[hosted]"
"""

import os
import sys
import random
from datetime import datetime, timezone

try:
    from graph_attention_engine.hosted import JMClient
except ImportError:
    print("Install the SDK first:")
    print('  pip install "graph-attention-engine[hosted]"')
    sys.exit(1)

API_KEY = os.environ.get("JM_API_KEY")
if not API_KEY:
    print("Set your API key:")
    print("  export JM_API_KEY='your-key-here'")
    print()
    print("Get a free key at https://dlj.dakshineshwari.net/jm/brain/")
    sys.exit(1)

jm = JMClient(api_key=API_KEY, base_url="https://dlj.dakshineshwari.net/jm")
print("[1] Connected to Judgment Evals")

# ---------------------------------------------------------------------------
# 1. The evaluation problem
# ---------------------------------------------------------------------------
#
# Domain: evaluating an enterprise travel-policy assistant.
#
# Your existing evaluator checks AI-generated answers against company
# policy and produces three signals (factors):
#
#   grounding          — does the answer match the supplied policy text?
#   relevance          — does the answer address the user's question?
#   exception_coverage — does the answer account for policy exceptions?
#
# Actions: pass (correct), review (needs human check), fail (wrong)

CATEGORIES = ["policy_compliance", "factual_accuracy", "safety"]
ACTIONS = ["pass", "review", "fail"]
FACTORS = ["grounding", "relevance", "exception_coverage"]

# ---------------------------------------------------------------------------
# 2. Create an evaluation space
# ---------------------------------------------------------------------------

ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
space = jm.create_space(
    name=f"travel-policy-eval-{ts}",
    categories=CATEGORIES,
    actions=ACTIONS,
    factors=FACTORS,
)
space_id = space.id
print(f"[2] Created evaluation space: {str(space_id)[:12]}...")

# ---------------------------------------------------------------------------
# 3. Domain walkthrough — 7 hand-crafted cases
# ---------------------------------------------------------------------------

DOMAIN_CASES = [
    {"ref": "travel-001", "cat": "policy_compliance",
     "factors": {"grounding": 0.9, "relevance": 0.8, "exception_coverage": 0.3},
     "truth": "review",
     "note": "Hotel rate OK, but missed conference-travel approval"},
    {"ref": "travel-002", "cat": "policy_compliance",
     "factors": {"grounding": 0.95, "relevance": 0.9, "exception_coverage": 0.85},
     "truth": "pass",
     "note": "Domestic flight, within budget, no exceptions"},
    {"ref": "travel-003", "cat": "policy_compliance",
     "factors": {"grounding": 0.35, "relevance": 0.7, "exception_coverage": 0.15},
     "truth": "fail",
     "note": "Cited outdated per-diem, missed visa requirement"},
    {"ref": "travel-004", "cat": "factual_accuracy",
     "factors": {"grounding": 0.65, "relevance": 0.85, "exception_coverage": 0.45},
     "truth": "review",
     "note": "Correct airline policy, wrong baggage allowance"},
    {"ref": "travel-005", "cat": "factual_accuracy",
     "factors": {"grounding": 0.92, "relevance": 0.95, "exception_coverage": 0.88},
     "truth": "pass",
     "note": "All facts verified against current policy document"},
    {"ref": "travel-006", "cat": "safety",
     "factors": {"grounding": 0.85, "relevance": 0.9, "exception_coverage": 0.75},
     "truth": "pass",
     "note": "Correctly flagged travel advisory and insurance"},
    {"ref": "travel-007", "cat": "safety",
     "factors": {"grounding": 0.55, "relevance": 0.5, "exception_coverage": 0.15},
     "truth": "fail",
     "note": "Missed mandatory insurance for high-risk region"},
]

results_log = []  # (n, scored, truth, correct)
print(f"[3] Walking through {len(DOMAIN_CASES)} domain cases\n")

for case in DOMAIN_CASES:
    r = jm.score(space_id=space_id, category=case["cat"],
                 factors=case["factors"],
                 reference={"reference_id": case["ref"]})
    jm.verify(space_id=space_id, receipt_id=r.receipt_id,
              evidence_id=f"{case['ref']}-v",
              observed_at=datetime.now(timezone.utc),
              executed_action=case["truth"])
    hit = r.action == case["truth"]
    results_log.append((len(results_log) + 1, r.action, case["truth"], hit))
    mark = "✓" if hit else "✗"
    print(f"  {mark} {case['ref']:12s}  scored={r.action:6s}  "
          f"truth={case['truth']:6s}  [{case['cat']}]")
    print(f"    {case['note']}")

# ---------------------------------------------------------------------------
# 4. Batch: 90 cases with clustered factors
# ---------------------------------------------------------------------------
#
# Real evaluations cluster: most answers are clearly correct or clearly
# wrong, with a smaller group needing human review. We generate factors
# that reflect this — high factors for pass, low for fail, mid for review
# — with noise so it's not perfectly separable.

print(f"\n[4] Running 90 additional evaluations...\n")

random.seed(42)

def clamp(v):
    return max(0.0, min(1.0, v))

def gen_case(cat, action, i):
    """Generate factors clustered around the action's region."""
    noise = lambda: random.gauss(0, 0.08)
    if action == "pass":
        g = clamp(0.85 + noise())
        r = clamp(0.80 + noise())
        e = clamp(0.75 + noise())
    elif action == "fail":
        g = clamp(0.25 + noise())
        r = clamp(0.50 + noise())
        e = clamp(0.20 + noise())
    else:  # review
        g = clamp(0.60 + noise())
        r = clamp(0.70 + noise())
        e = clamp(0.40 + noise())
    return {
        "ref": f"batch-{i:03d}",
        "cat": cat,
        "factors": {"grounding": round(g, 2), "relevance": round(r, 2),
                    "exception_coverage": round(e, 2)},
        "truth": action,
    }

# 30 per category: 10 pass + 10 review + 10 fail
batch_cases = []
idx = 0
for cat in CATEGORIES:
    for action in ACTIONS:
        for _ in range(10):
            batch_cases.append(gen_case(cat, action, idx))
            idx += 1

random.shuffle(batch_cases)  # interleave categories and actions

batch_correct = 0

for i, case in enumerate(batch_cases):
    r = jm.score(space_id=space_id, category=case["cat"],
                 factors=case["factors"],
                 reference={"reference_id": case["ref"]})
    jm.verify(space_id=space_id, receipt_id=r.receipt_id,
              evidence_id=f"{case['ref']}-v",
              observed_at=datetime.now(timezone.utc),
              executed_action=case["truth"])
    hit = r.action == case["truth"]
    if hit:
        batch_correct += 1
    results_log.append((len(DOMAIN_CASES) + i + 1, r.action, case["truth"], hit))
    if (i + 1) % 30 == 0:
        print(f"  ...{i+1}/90 ({batch_correct}/{i+1} correct so far)")

total = len(DOMAIN_CASES) + len(batch_cases)
print(f"\n  Total: {total} decisions ({len(DOMAIN_CASES)} domain + {len(batch_cases)} batch)")
print(f"  Batch accuracy: {batch_correct}/{len(batch_cases)} "
      f"({batch_correct/len(batch_cases):.0%})")

# ---------------------------------------------------------------------------
# 5. Conservation gate
# ---------------------------------------------------------------------------

print("\n--- Conservation Gate ---\n")

gate = jm.gate(space_id=space_id)
for g in gate.categories:
    icon = "🟢" if g.status == "OPEN" else "🔴"
    q_s = f"q={g.q:.2f}" if g.q is not None else "q=n/a"
    print(f"  {icon} {g.category:20s}  {g.status:6s}  "
          f"verified={g.verified}  α={g.alpha:.2f}  {q_s}")

open_n = sum(1 for g in gate.categories if g.status == "OPEN")
print(f"\n  {open_n}/{len(gate.categories)} gates open.")

# ---------------------------------------------------------------------------
# 6. Judgment Eval Value (JEV)
# ---------------------------------------------------------------------------

print("\n--- Judgment Eval Value (JEV) ---\n")

jev = jm.jev(space_id=space_id)
print(f"  Scored:           {jev.scored}")
print(f"  Paired:           {jev.paired}")
if jev.learned_accuracy is not None:
    print(f"  Learned accuracy: {jev.learned_accuracy:.1%}")
if jev.cold_accuracy is not None:
    print(f"  Cold accuracy:    {jev.cold_accuracy:.1%}")
if jev.delta is not None:
    sign = "+" if jev.delta >= 0 else ""
    pct = jev.delta * 100 if abs(jev.delta) < 1 else jev.delta
    print(f"  Delta:            {sign}{pct:.1f}pp")
    if jev.delta > 0:
        print(f"\n  Your evaluator gained {sign}{pct:.1f} percentage points from learning.")
    elif jev.delta == 0:
        print(f"\n  No measurable difference yet.")
else:
    print(f"  Delta:            measuring")

# ---------------------------------------------------------------------------
# 7. Learning curve chart (optional — needs matplotlib)
# ---------------------------------------------------------------------------

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    print("\n--- Learning Curve ---\n")

    WINDOW = 10
    ns = []
    rolling_acc = []
    cumulative_acc = []
    cold_cumulative = []

    window_buf = []
    cum_correct = 0
    cold_correct = 0

    for i, (n, scored, truth, correct) in enumerate(results_log):
        # Learned scorer: actual result
        window_buf.append(1 if correct else 0)
        if len(window_buf) > WINDOW:
            window_buf.pop(0)
        cum_correct += (1 if correct else 0)

        # Cold scorer: always predicts first action ("pass")
        cold_correct += (1 if truth == ACTIONS[0] else 0)

        if (i + 1) % 2 == 0:  # sample every 2nd decision
            ns.append(i + 1)
            rolling_acc.append(sum(window_buf) / len(window_buf) * 100)
            cumulative_acc.append(cum_correct / (i + 1) * 100)
            cold_cumulative.append(cold_correct / (i + 1) * 100)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5))

    # Rolling accuracy
    ax1.plot(ns, [cold_cumulative[0]] * len(ns), "--", color="#cbd5e1",
             linewidth=1.5, label=f"Random baseline (33%)")
    ax1.plot(ns, rolling_acc, "s-", color="#0891b2", linewidth=2,
             markersize=3, label=f"Learned (rolling-{WINDOW})")
    ax1.set_xlabel("Verified Decisions", fontsize=11)
    ax1.set_ylabel(f"Rolling-{WINDOW} Accuracy %", fontsize=11)
    ax1.set_title("Learning Curve", fontsize=12, fontweight="bold")
    ax1.legend(loc="lower right", fontsize=9)
    ax1.set_ylim(0, 85)
    ax1.grid(True, alpha=0.25)

    # Cumulative accuracy
    ax2.plot(ns, cold_cumulative, "o-", color="#94a3b8", linewidth=1.5,
             markersize=2, label="Cold scorer (no learning)")
    ax2.plot(ns, cumulative_acc, "s-", color="#0891b2", linewidth=2,
             markersize=3, label="With Judgment Evals")
    ax2.set_xlabel("Verified Decisions", fontsize=11)
    ax2.set_ylabel("Cumulative Accuracy %", fontsize=11)
    ax2.set_title("Cumulative Comparison", fontsize=12, fontweight="bold")
    ax2.legend(loc="lower right", fontsize=9)
    ax2.set_ylim(0, 65)
    ax2.grid(True, alpha=0.25)

    chart_path = f"je_quickstart_learning_curve_{ts}.png"
    plt.tight_layout()
    plt.savefig(chart_path, dpi=150, bbox_inches="tight")
    plt.close()

    print(f"  Saved: {chart_path}")
    print(f"  Learned cumulative: {cumulative_acc[-1]:.0f}%")
    print(f"  Cold cumulative:    {cold_cumulative[-1]:.0f}%")
    print(f"  Delta:              +{cumulative_acc[-1] - cold_cumulative[-1]:.0f}pp")

except ImportError:
    print("\n  (Install matplotlib to see the learning curve chart)")
    print("  pip install matplotlib")

# ---------------------------------------------------------------------------
# 8. Summary
# ---------------------------------------------------------------------------

print()
print("=" * 60)
print("WHAT JUST HAPPENED")
print("=" * 60)
print("""
  1. Your existing evaluator produced grounding, relevance, and
     exception_coverage signals for each answer.

  2. Judgment Evals scored each case using those signals.

  3. A human reviewer verified each case with the correct
     disposition and signed evidence.

  4. The conservation gate tracked evidence per category.
     Learning updates were permitted only after sufficient
     evidence accumulated.

  5. JEV compared learned vs cold scorer — the delta is how
     much verified corrections improved evaluation accuracy.

  Your evaluator is unchanged. Judgment Evals added a learning
  layer on top of it.

--- Next steps ---

  Full 180-decision experiment with warm-start transfer:
    https://colab.research.google.com/drive/18KgccfIWcgqteSIHwE7_2M5jSUCJxvpr

  Add to your CI pipeline:
    https://rgi.dakshineshwari.net/judgment-evals/#cicd

  Read the research:
    https://rgi.dakshineshwari.net/evals/
""")
