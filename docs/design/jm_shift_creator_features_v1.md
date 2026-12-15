# JM Enterprise Brain — Shift-Creator Features
## December 15, 2026
## Consolidated: Opus buyer-hat analysis + Fable competitive research

**Premise:** RGI is the enterprise brain. JM is the hosted API surface.
The 7 copilots, GAE substrate, conservation law, and cross-graph attention
are the brain's architecture. These features make it the platform that
DEFINES the category, not one that competes in it.

---

## The 8 Features That Create the Shift

### Tier 1 — "I've never seen this before" (category-defining)

**1. Decision Metabolism — the brain that knows what it doesn't know**
(Fable #1)

Per-category competence maps: "I'm strong on escalation triage (89%,
400 verified), weak on specialist referrals (58%, 30 verified), I've
never seen a category-5 incident."

- Conservation gate has the data. Missing: a first-class uncertainty
  surface that agents, dashboards, and humans can query.
- No competitor ships this. Every other system says "here's my answer"
  without saying "and here's how much you should trust it, by category."
- Buyer: the CTO who asks "how do I know when to trust the AI?" gets
  a concrete, evidence-backed answer.
- Effort: S (data exists, need API + visualization)

**2. Cross-Workflow Learning Transfer — judgment that leaks across silos**
(Both analyses, Fable #2)

A correction in procurement improves triage in support IF the same
factors and entity types are involved. This isn't memory sharing (Glean).
It's judgment transfer — a learned decision boundary in one domain
seeding a cold-start domain.

- CDK experiment proves it: 36.7pp transfer advantage.
- Forbes enterprise brain definition: "what each loop learns carries
  across workflows" — literally this.
- Feature: a transfer marketplace where verified learning in one space
  is offered (with provenance and conservation checks) to related spaces.
- Buyer: "One support team's learning made every other team 37% better
  on day one."
- Effort: L (cross-space scoring, transfer protocol, safety bounds)

**3. Autonomous Graduation with Public Evidence**
(Both analyses, Fable #4)

A mathematically governed path from shadow → assisted → autonomous with
an immutable, exportable evidence trail the board can read.

- Feature: graduation ledger — when each category earned autonomous
  authority, what evidence justified it, what would trigger revocation.
- Gartner's "decision governance" made concrete.
- For regulated industries: "we can prove to the regulator exactly WHY
  the AI was trusted."
- No competitor connects human-driven and automated execution with a
  provable safety bound.
- Effort: M (conservation gate exists, need ledger + dashboard + export)

### Tier 2 — "This changes how I run the business" (strategic value)

**4. Decision Economics Calculator — "how much is learning worth?"**
(Opus #3)

Live value-of-learning: $/decision saved, projected savings at current
learning rate, cost of reversing a bad decision. The board slide.

- Compounding experiment (16.2pp) proves the mechanism.
- Feature: live calculator showing "JM saved $X this quarter" with
  projection curves.
- Buyer: the renewal conversation AND the CFO presentation.
- Effort: S (decision data exists, need cost model + visualization)

**5. Organizational Judgment Capture — readable decision policies**
(Fable #3, Opus #4)

Auto-generate human-readable decision policies from verified history:
"When no-show risk > 0.7 and CLV > $5K, experienced operators escalate
83% of the time."

- Bain's "encoded workflows from experienced employees" — extracted
  automatically, not manually documented.
- Versioned: policy v3 differs from v2 because of these 12 corrections.
- Buyer: institutional knowledge becomes a readable, transferable asset.
  "Linda's judgment stays in the graph."
- Effort: M (centroids → readable rules extraction, versioning)

**6. Decision Counterfactuals — "what if we changed the rules?"**
(Both analyses, Fable #5)

Replay the last N decisions under an alternate policy: "if we'd used
5:1 penalty instead of 3:1, we'd have caught 12 more escalations."

- Gartner lists simulation as a Decision Intelligence capability.
- Turns JM from a learning system into a strategy tool.
- Scoring engine and history exist; need alternate-centroid replay.
- Buyer: operations VP designs policy before deploying it.
- Effort: M

### Tier 3 — "This is how a brain actually works" (deep differentiation)

**7. Strategic Forgetting — governed knowledge decay**
(Fable #6)

Decisions older than the regime window are down-weighted, not equally
weighted. When a market shifts, the brain doesn't drag 2-year-old
patterns into today's scoring.

- Regime detector knows WHEN to forget. Scorer doesn't know HOW MUCH.
- YC's RFS asks for staleness tracking. Nobody implements it at the
  decision level.
- Buyer: "The system naturally adapts to market changes without
  manual retraining."
- Effort: M (regime detection exists, need decay weighting)

**8. Decision Provenance Graph — "why did the brain think that?"**
(Fable #7)

Queryable provenance DAG per recommendation: which verified outcomes
shaped this centroid → which expert corrections shifted it → which
cross-domain transfer seeded it → which regime boundary scoped it.

- Explainability for regulated industries.
- Ability to surgically retract one bad correction's downstream effects.
- No competitor traces a recommendation through its full learning history.
- Buyer: "Show the auditor exactly which 47 verified decisions led to
  this recommendation."
- Effort: L (need provenance tracking through the learning pipeline)

---

## Why This Wins: The Category-Defining Narrative

**What competitors do:** Store and retrieve (Mem0, Zep, Glean).
**What JM does:** Score, verify, learn, graduate, transfer, explain, forget.

The pitch:
> "Every enterprise brain remembers. Ours learns, proves it learned,
> knows when to trust itself, transfers judgment across teams, and
> can tell you exactly why it thinks what it thinks. And when the
> world changes, it knows when to forget."

That's not a memory layer. That's a brain.

---

## Recommended Build Order

| Phase | Features | Prompts | Why this order |
|---|---|---|---|
| **Phase A** (now) | #1 Decision Metabolism + #4 Economics Calculator | 2 (S each) | Small, demo-able, answers "why buy?" at CTO and CFO level |
| **Phase B** (next) | #3 Graduation Dashboard + #5 Judgment Capture | 2-3 (M each) | The "enterprise brain" demo — shadow → autonomous + readable policies |
| **Phase C** (after pilot) | #6 Counterfactuals + #7 Strategic Forgetting | 2 (M each) | Strategy tool + adaptive brain — deepens the moat |
| **Phase D** (platform) | #2 Cross-Workflow Transfer + #8 Provenance Graph | 3-4 (L) | The full enterprise brain — learning crosses silos, every recommendation is traceable |

Phase A is 2 small prompts. It makes the next demo fundamentally different
from anything a competitor can show.

---

Sources:
- [Forbes: Enterprise Brain Replaces AI Agents](https://www.forbes.com/sites/sandycarter/2026/08/11/enterprise-brain-replaces-ai-agents-and-loops-as-microsoft-and-glean-race/)
- [Gartner: Decision Intelligence Platforms](https://www.gartner.com/reviews/market/decision-intelligence-platforms)
- [Colrows: Company Brain for Enterprise AI](https://colrows.com/blogs/company-brain-for-enterprise-ai/)
- [Bain: Proprietary Intelligence](https://www.bain.com/zh/how-we-help/whats-still-missing-from-your-ai-strategy-proprietary-intelligence/)
- [YC Company Brain RFS](https://colrows.com/blogs/yc-company-brain-rfs/)
- [DevRev: Enterprise AI Memory Evaluation](https://devrev.ai/blog/enterprise-ai-memory-platforms-what-to-evaluate)
- [Coworker: Enterprise AI Buyer Guide 2026](https://coworker.ai/blog/enterprise-ai-platform-buyers-guide-2026)

*Shift-Creator Features v1 · December 15, 2026*
*Consolidated: Opus + Fable · 8 features, 4 phases*
