# MCDM That Learns

Every enterprise AI decision is a multi-criteria decision. The scorer that powers RGI is a learned MCDM engine — with conservation bounding, verified outcomes, and a judgment memory that compounds. Here's how it works, and what it looks like as a service.

## Three generations of enterprise decision-making

Generation 1

Static MCDM

· AHP, TOPSIS, ELECTRE, PROMETHEE

· Expert-defined weights

· No learning — calibrated once

· Maria Chen's judgment was an informal MCDM

· When she left, the weights left

Generation 2

ML-based decisions

· Random forests, gradient boosting, neural nets

· Learned from labeled data

· No conservation — bad batch corrupts silently

· No per-category trust

· No receipts, no audit trail

Generation 3

RGI — MCDM that learns

· Starts from designed priors (not cold start)

· Learns per category from verified outcomes

· Conservation gate: α·q·V ≥ θ_min

· Earned autonomy: SHADOW → PROPOSE → ACT

· Full audit trail, every decision

The difference between a $120 PO mismatch and a $48,000 schema cascade is seven factors, three categories, and fifteen years of verified outcomes. Maria Chen carried that tensor in her head. The RGI scorer makes it explicit, learnable, and durable.

## Experiment evidence — public replay and labeled scenario

The BPI Challenge 2019 replay processed **5,000** public P2P cases. Event-log rules automatically produced a confirm or override on **3,279 (65.58%)**. The replay used a placeholder recommendation and lacks adjudicated strategy labels for measuring predictive accuracy. [Replay results](../../../copilot-sdk/integrations/gae-celonis/tools/bpi_replay_results.json)

The separate P2P price-variance scenario retained **177 of 450** cases after oracle filtering (**39.3% coverage**). For display seed 12, the best checkpoint reached **76.7%** on 150 holdouts at 160 labels. Final accuracy was **72.7%**. The best checkpoint was selected using the holdout and is descriptive. The frozen and random-forest baselines for this seed were 14.0% and 84.3%. [Checkpoint and baseline results](../../../copilot-sdk/integrations/gae-celonis/tools/numbers.json)

Coverage answers how often an oracle can issue a judgment. Accuracy answers how often a recommendation agrees with an adjudicated strategy. A partner pilot needs both measurements on its own case mix.

## With and without — the same invoice, two paths

Illustrative workflow. Aster Industrial, invoice AST-005, has a price variance on a $48,000 PO and three recent escalations. Costs and timings below are scenario assumptions.


Without RGI

1

Exception fires. Analyst sees "price variance, $48K." Routes to buyer team — standard workflow.

2

Buyer escalates to supplier. Invoice clears. Marked "resolved" in Celonis.

3

Same exception, same supplier, 8 days later. New analyst — doesn't know the history. Escalates again.

4

Third recurrence. 22 days. Same routing, same fix, same label. ML model trains on all three as "good resolutions."

5

Root cause (SAP schema change, 9× join fanout in invoice matching) stays unfixed. Pattern continues indefinitely.

→ 3 wasted escalations · $14K analyst time · root cause never found · model learns from noise

With RGI

1

Exception fires. Scorer reads 7 factors: recurrence = 0.99, route conformance = 0.01. Recommends "investigate root cause" — not "escalate."

2

Oracle checks the first two resolutions. Same supplier + exception type, within 30 days. Both voided — RECURRED·VOIDED. Model does not learn from them.

3

Analyst investigates root cause. Finds the SAP schema change (MATKL_V2 field, 340K new codes → 9× join fanout). Applies pre-join filter.

4

Oracle checks 30 days later: resolution held, no recurrence. The oracle can issue CONFIRM. If the category gate opens, the scorer updates.

5

Next Aster price variance: the scorer proposes root cause investigation for human approval. 42-min bottleneck → 4 min.

→ 1 root-cause fix · 2 symptom fixes voided · model learns from the fix that stuck · pattern doesn't recur

### Second scenario: cross-process transfer

The O2C transfer fixture compares compatible P2P-seeded priors with a fresh O2C space. Across ten seeds, median initial O2C accuracy was 62.3% with transfer and 17.0% cold. Transfer needs matching factor and action semantics, a same-tenant authorization, and validation on the target process. It is a separate pilot from the hosted launch. [Transfer measurements](../../../copilot-sdk/integrations/gae-celonis/tools/numbers.json)

## What you can do now that you couldn't before

Verified outcomes without a labeling queue

The event-log oracle reads Celonis activity tables after each resolution. No manual annotation. Three automated checks: resolution held, rework detected, recurrence within 30 days.

Before: manual labeling queues, 3-4 month ramp, label quality degrades over time

Per-category trust levels

Each exception category earns its own autonomy tier — SHADOW, PROPOSE, ACT — from Wilson lower-bound on verified agreement. The hosted policy sets minimum support and agreement thresholds. ACT also requires operator authorization.

Before: global confidence thresholds, one setting for all categories, admin-configured

Recurrence detection across resolution history

Same supplier + same exception type within 30 days → resolution voided. The model never trains on symptom fixes that came back. Measure coverage and accuracy separately.

Before: every "resolved" label treated equally, model learns from noise

Conservation-bounded learning

α·q·V ≥ θ_min — the gate refuses to update centroids on thin evidence. Systematic oracle errors still require independent validation. Categories with few decisions stay protected.

Before: no learning gate, bad training data corrupts silently, no per-category protection

Durable receipts for every decision

Every score, every verification, every centroid update, every gate check — logged in an append-only ledger. Replayable. Auditable. The system can prove why it recommended what it did.

Before: model outputs probabilities, no audit trail, no provenance for recommendations

Cross-process knowledge transfer

A compatible P2P prior can seed an O2C pilot. Measure target outcomes before promoting it.

Before: each process starts from zero, no transfer between P2P, O2C, MRO

## The scorer: a learned decision matrix

The ProfileScorer stores one factor vector per category and action. The hosted launch uses its default L2 distance kernel and ranks actions within the supplied category.


### Define the decision space

A launch space registers ordered category, action and factor names. A 5 × 5 × 7 space has 175 cells. The immutable prior supports replay and the cold comparison. The [hosted plan](jm-service-Plan.md) defines the exact constructor and validation.


### Score a decision

score.py

```
# The factor vector is the evidence at decision time
# Seven measured signals — not opinions, not estimates
factors = {
    "waiting_time_ratio":      0.69,  # 1.49× slower than cohort
    "rework_count":            0.67,  # 3 prior escalations
    "touchpoint_count":        0.50,  # moderate handling steps
    "route_conformance":       0.01,  # routed to buyer, not root cause
    "exception_recurrence":    0.99,  # same supplier, 3× in 10 days
    "cycle_time_ratio":        0.49,  # slightly above median
    "variant_frequency":       0.01,  # rare variant path
}
```

With ordered names from the space configuration, call `scorer.score(x, category_index=c)`. The native GAE result exposes `action_name`, `distances`, `probabilities` and `confidence`. The service adds the receipt, category and autonomy tier.


This is the MCDM call. Seven factors measured from SAP, Celonis, and pipeline telemetry. Five possible strategies ranked by centroid distance. The highest-ranked strategy is "investigate root cause" — not "escalate to buyer." The scenario supplied 177 verified labels across the training sample.

### Verify and learn

The Celonis connector calls `EventLogOracle(source, policy).observe(case_id, decision_time, recommended_strategy, now)`. It returns an observation with status, realized strategy, evidence ID and reasons. The hosted adapter checks provenance and the action taken, then records a final label or an abstention. An admitted correction updates the successful action as well as recording the original prediction. [Oracle implementation](../../../copilot-sdk/integrations/gae-celonis/gae_celonis/oracle.py)

## Judgment Expected Value (JEV)

For the hosted launch, JEV is the difference in paired agreement between the live and frozen-prior recommendations recorded before each outcome. Report the sample size and coverage alongside the delta. It can be positive, zero or negative. Estimating a dollar value needs a customer-specific loss model; estimating catch-up distance needs a separate learning curve.


## jm-service — Judgment Memory as a Service

The scoring service is shared across domains. Each domain needs its own factor contract and trusted oracle. The [execution plan](jm-service-Plan.md) defines the six core operations and the additional management routes.

### Score, verify and measure

On a named space under `/v1/spaces/{space_id}`, POST `/score` with a category, case reference, measured factors and an idempotency key. Keep the returned receipt alongside the action taken. The verifier later POSTs `/verify` with that receipt, executed action, observation time and evidence ID. A qualified label may update the scorer. GET `/jev/report` returns the paired comparison on every tier.

For a provisioned space, this Python example scores a decision and retrieves its verification receipt. The trusted connector calls the second function only after a real execution and a mature evidence snapshot.

```python
from datetime import datetime
from uuid import UUID
import httpx

def score(client: httpx.Client, space: UUID, request_key: UUID, case_ref: str,
          category: str, factors: dict[str, float]) -> dict:
    response = client.post(f"/v1/spaces/{space}/score",
                           headers={"Idempotency-Key": str(request_key)},
                           json={"case_ref": case_ref, "category": category, "factors": factors})
    response.raise_for_status()
    return response.json()

def verify(verifier: httpx.Client, space: UUID, receipt: UUID, executed: str,
           evidence: str, observed: datetime) -> dict:
    response = verifier.post(f"/v1/spaces/{space}/verify",
                             json={"receipt_id": str(receipt), "executed_action": executed,
                                   "evidence_id": evidence, "observed_at": observed.isoformat()})
    response.raise_for_status()
    return response.json()
```

Configure each client with the deployment base URL, its role-scoped Bearer key and a timeout. Reuse the original request key on retry. GET the space’s `/jev/report` with the same authentication to compare the paired outcomes.

### Domain-agnostic: same service, different decision spaces

Procurement can use 5 categories × 5 actions × 7 factors (175 cells). Search routing can use 3 categories × 5 hybrid weights × 6 retrieval features (90 cells). Both spaces use the same HTTP contract. Their verified outcomes and stored history belong to their respective tenant and space.


The jm-service is domain-agnostic. The domain knowledge is in the decision space definition — the categories, actions, and factors. The scoring geometry, conservation bounding, verification protocol, and audit trail are the same for every domain. This is what makes it a service, not a one-off integration.

## The decision-model landscape

TypeSafe announced an $870M Series A at a $7.5B valuation. Teams using a typed classifier can keep it for initial decisions and separately instrument outcomes. [Company announcement](https://typesafe.ai/blog/series-ai)

### Upstream classifier example

Illustrative upstream use of typed Choice, Noul and Score questions. Consult the provider’s current SDK for its wire contract. [TypeSafe documentation](https://docs.typesafe.ai/)

```
from typesafe_sdk import Choice, Noul, Score, TypeSafeClient

client = TypeSafeClient()  # reads TYPESAFE_API_KEY

response = client.system_one(
    state="Invoice P2P-PV-AST-005, price variance $48K, Aster Industrial, 3 prior escalations",
    questions={
        "department": Choice(
            instructions="Which team should handle this exception?",
            criteria={
                "buyer": "Escalate to purchasing buyer for supplier negotiation",
                "master_data": "Route to master data team for schema investigation",
                "auto_approve": "Auto-approve within tolerance",
                "hold": None,
            },
        ),
        "is_recurring": Noul(instructions="Is this a recurring issue from the same supplier?"),
        "severity": Score(
            instructions="Rate the financial impact severity",
            criteria=["low (<$1K)", "medium ($1K-$10K)", "high ($10K-$50K)", "critical (>$50K)"],
        ),
    },
)

print(response.answers["department"].choice)      # → "buyer"
print(response.answers["department"].confidence)  # → 0.41
print(response.answers["is_recurring"].noul)      # → 0.72
print(response.answers["severity"].score)          # → 2 (high)
print(response.usage.input_tokens)                  # → ~300 tokens, $0.0000126

# Example answers above illustrate the upstream response.
# Link a separately scored recommendation to later business evidence.
```

### Same decision — jm-service

On the high-consequence branch the application submits measured factors. The receipt records the recommendation issued, and the event log can later supply evidence of the action that worked. Each provider’s surrounding platform capabilities require separate diligence.

### Competitive landscape

| Vendor | Candidate product from shortlist | Evidence status |
| --- | --- | --- |
| TypeSafe | Jev | [Vendor](https://typesafe.ai/blog/series-ai) |
| Cloudflare | Clef / Clef Flash | [Vendor](https://developers.cloudflare.com/workers-ai/models/clef-flash/) |
| Perplexity | pplx-decider v1.2 | Listed for evaluation |
| OpenAI | Decisions API | [Vendor](https://developers.openai.com/api/docs/guides/decisions) |
| Microsoft | Decision-1 | Listed for evaluation |
| Liquid AI | D1 / D1-Omni | Listed for evaluation |
| Together AI | Tev1-4B | Listed for evaluation |
| Jared Palmer | Kev (0.8B–27B) | Listed for evaluation |
| Baseten | Mammoth-1 (27B) | Listed for evaluation |
| H2O | Lightning-4B | Listed for evaluation |
| Convai | Laya (421M) | Listed for evaluation |
| Upstage | Solar Decide | Listed for evaluation |
| Inception | Mercury Decide | Listed for evaluation |
| Respan | Span-01 | Listed for evaluation |

Vercel or LangGraph can carry the initial classification. The JM integration adds a named space, authenticated receipt and outcome linkage in the application.

## How jm-service wins — the layer above

### Sidecar architecture

Keep the existing classifier and add the native score/verify path for eligible business decisions. The demo adapter accepts one Choice and a JSON state with measured factors. Arbitrary prose and multi-question requests need the original classifier or a customer-owned extractor. [Adapter contract](jm-service-Plan.md)

### Keep Jev. Add judgment memory.

Use Jev for initial classification. Measure the cost of wrong decisions with the customer, issue a receipt for the JM recommendation, then verify the action that was taken.


**The strategic stack:**\
Jev / Clef / Kev / any classifier → classification layer (commodity, race to zero)\
jm-service → judgment memory layer (learns, verifies, conserves — moat)\
Both, not either-or. The classification is cheap. The judgment memory is what compounds.

### Domain oracles

| Domain oracle | Outcome signal | Evidence and release status |
| --- | --- | --- |
| P2P Procurement | Resolution held, rework and 30-day recurrence | Public BPI 2019 replay: 5,000 cases, 3,279 automatically classified as confirm/override (65.58%). Separate 450-case P2P scenario: 177 verified (39.3% coverage after filtering). Display seed 12 reached 76.7% best checkpoint accuracy, 72.7% final on 150 holdouts. Holdout-selected peak is descriptive. |
| Search Routing | Adjudicated relevance; clicks, dwell and reformulation are candidate proxies | Designed priors led fixed α=.75 by 9.3 nDCG points on a procurement fixture. This measures retrieval quality; validate any click oracle separately. |
| Label Quality | Reviewer agreement, flips and boundary stability | DLJ workflow exists. Use independently adjudicated labels before enabling automated verification. |
| O2C / Order-to-Cash | Payments, disputes and credit notes | Proposed oracle. Transfer results in a fixture do not validate outcome labels. |
| Trading | Matured thesis outcomes, drawdown and exit evidence | Prototype evidence only. Require a time-separated evaluation before activation. |

### Free JEV report and earned history

Explorer includes 1,000 monthly scores, verification and the aggregate report. Counts and paired accuracy describe the customer's own verified sample. Catch-up distance remains null without comparative longitudinal evidence.

## Where the oracle already exists — the integrations that compound

Celonis can link procurement decisions to process events, Weaviate can link search choices to relevance judgments, and agent routers can record acceptance or retry. The Tier 1 pilots are LangGraph routing, Celonis, Weaviate and MCP hosts. Each needs validated outcome semantics, a maturity window, and a path to human review. The plan sets release gates for each oracle.


## What this changes

Keep the customer's classifier. Apply JM where the team has measurable factors, a durable record of the action and a trustworthy source of outcomes. The JEV report shows whether recommendations improved on the paired sample.


RGI · Recursive Graph Improvement · dakshineshwari.net\
pip install graph-attention-engine · Apache 2.0 · 1,376 tests
