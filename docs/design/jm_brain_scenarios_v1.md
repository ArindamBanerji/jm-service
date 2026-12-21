# JM Enterprise Brain — Scenario Catalog
**Version:** v1 · **December 20, 2026**
**4 scenarios · 4 personas · 4 domains where expert judgment compounds**

| # | Title | Domain | Persona | The moment it lands |
|---|---|---|---|---|
| EB-01 | The Adjuster Who Retired on Tuesday | Insurance | Linda Marsh, Sr Claims Adjuster | Junior's accuracy curve closes in weeks, not months |
| EB-02 | Sarah's Week Off | Cybersecurity | Marcus Cole, SOC Team Lead | Escalation rate stays flat while the expert is on PTO |
| EB-03 | Two Processors, One Supplier | Procurement | Raj Patel, AP Manager | The system learns which supplier variances are rounding errors |
| EB-04 | The Chest Pain That Looked Routine | Clinical Triage | Dr. Amara Okafor, ED Attending | 47 prior cases with similar profiles ended in cardiac events |

---
---

# SCENARIO 1

# EB-01 · "The Adjuster Who Retired on Tuesday"

**Domain:** Insurance Claims Triage · **Duration:** ~2:00 · **Audience:** COO, VP Claims, Head of Underwriting

---

## Stakes

**Linda Marsh, senior claims adjuster, 23 years at Ridgeline Mutual (mid-size P&C, 180 adjusters across 6 regional offices).** Linda processes 40 claims a day. She knows — from two decades of verified outcomes — which water-damage claims need a field inspector and which ones resolve with a desk review. Which auto-theft filings are patterned fraud and which are genuine first-time claimants. She escalates 11% of her caseload to Special Investigations. The office average is 19%. Her loss ratio on escalated claims is 8 points better than the team's.

Linda retires on Tuesday. Three junior adjusters split her caseload on Wednesday. By Friday, the escalation rate is 26%. SIU is overwhelmed. Two legitimate high-severity claims sit in the wrong queue for 48 hours because the juniors couldn't tell the difference. The claims system flags severity — but it doesn't learn from what happened after the decision was made.

**Cost of the gap:** Industry benchmarks put improper triage at $4,200 per misrouted claim (Deloitte, 2024) in rework, delayed resolution, and customer churn. Linda's caseload is roughly 10,000 claims a year. At a 15-point accuracy gap between her and the juniors who replace her, that's 1,500 misrouted claims — roughly $6.3M in annual exposure from one retirement (MODELED).

---

## Technology Gap (BEFORE)

| Claims Workflow Step | What exists today | What's missing |
|---|---|---|
| **Intake** | Claims management system assigns severity from structured fields (damage amount, policy type, prior claims). | Severity is a static score. It doesn't reflect what happened to similar claims after they were triaged. |
| **Triage** | Adjuster reviews and assigns: escalate, monitor, or fast-track. | The decision relies on the adjuster's experience. When the adjuster changes, the judgment resets to zero. |
| **Investigate** | SIU handles escalated claims. Desk review handles fast-tracked ones. | The investigation outcome is recorded — but never fed back to inform future triage. |
| **Close** | Claim resolves. Final disposition and loss amount recorded in the CMS. | The outcome exists. The system that triaged the claim never sees it. Next similar claim starts from scratch. |
| **Onboard** | New adjuster gets training materials and a mentor for 90 days. | The mentor teaches process, not pattern recognition. The 10,000 decisions Linda made are not transferable. |

**The gap in one line:** The claims system records every outcome. It never feeds those outcomes back to the person making the next triage decision.

---

## Solution Flow (AFTER)

```
Claim arrives in the CMS (unchanged)
         |
Factor extraction [from existing CMS fields]:
  1. damage_severity      (normalized claim amount vs category average)
  2. claimant_history     (prior claims count, prior fraud flags)
  3. policy_tenure        (months since policy inception)
  4. documentation_quality (completeness score from intake checklist)
  5. geographic_risk      (region loss ratio for this claim type)
  6. pattern_match        (similarity to known fraud patterns)
  X No PII leaves the claims system. Only 6 numbers reach JM.
         |
JM scores ($0.00002 per decision)
  -> Ranked action: escalate | monitor | fast-track
  -> Confidence score + top contributing factor
  -> Conservation gate status per claim category
         |
Adjuster sees the ranked recommendation + "WHY" (top factor)
  Gate CLOSED categories: "Not enough verified outcomes yet — adjuster decides"
  Gate OPEN categories: "Based on 340 verified similar claims"
         |
Claim resolves (weeks/months later)
         |
Outcome verified: Was the triage correct?
  Escalated claim was fraud → CONFIRMED
  Fast-tracked claim needed investigation → OVERRIDE
         |
Model updates. Next similar claim gets a sharper recommendation.
         |
Expert feedback: Linda corrects a recommendation before she retires
  → The system shifts immediately. Her correction persists after she leaves.
```

---

## Demo Beat

### Setup (0:00–0:25): The Monday after Linda retired

On screen: a team dashboard. Six adjusters. Accuracy by adjuster (last 90 days, verified against claim outcomes).

- **Linda Marsh:** 91% triage accuracy. Escalation rate: 11%. Loss ratio on escalated: 22%. *(Her last 90 days, before retirement.)*
- **Junior 1 (Alex):** 76% accuracy. Escalation rate: 24%.
- **Junior 2 (Priya):** 73% accuracy. Escalation rate: 27%.

Narration: "Linda retired on Tuesday. Alex and Priya split her caseload on Wednesday. By Friday, the escalation rate doubled. SIU is backed up. Two high-severity claims sat in the wrong queue for 48 hours. The claims system shows severity — it doesn't show what Linda knew."

### Turn 1 (0:25–0:55): The same claim, two different recommendations

On screen: a split view. The same claim — residential water damage, $14,000, second claim in 18 months.

- **Without JM (Alex's view):** CMS severity flag: MEDIUM. No historical context. Alex escalates to SIU. Wait time: 12 days.
- **With JM (after 340 verified claims in this category):** JM recommendation: **fast-track desk review**. Confidence: 84% (MODELED). Top factor: documentation_quality (0.92 — complete photos, contractor estimate, no inconsistencies). Gate: OPEN (340 verified, 83% accuracy). Note: "47 similar claims with high documentation quality resolved at desk review. 2 were escalated — both confirmed at desk level."

Narration: "Same claim. Alex would escalate it — that's what junior adjusters do when they're unsure. The system has seen 340 verified claims like this one. High documentation quality, complete photos, contractor estimate. Forty-seven similar ones resolved at desk review. The recommendation isn't a guess — it's what happened the last 47 times."

### Turn 2 (0:55–1:30): Linda's last correction

On screen: a timeline. Three weeks before retirement. Linda reviews a JM recommendation on a commercial property claim. JM says: fast-track. Linda overrides to escalate. She adds a note: "Contractor estimate is 40% above regional average for this damage type. Warrants field inspection."

The system updates. A tag appears: "Expert correction — estimate_vs_regional flagged."

Fast forward to Wednesday (after retirement). A similar claim arrives. JM recommendation: **escalate — estimate exceeds regional benchmark by 35%**. Confidence: 79% (MODELED). The correction Linda made is now in the model. Alex sees it without knowing Linda taught the system.

Narration: "Three weeks before she left, Linda corrected the system on a commercial claim. The contractor estimate was too high — she'd seen that pattern for twenty years. That correction is now in the model. Wednesday, a similar claim arrives. Alex sees the recommendation Linda's judgment produced. She's not in the building. Her expertise is."

### Reveal (1:30–1:50): The accuracy curve

On screen: two learning curves. Time on x-axis (weeks). Accuracy on y-axis.

- **Grey line (without JM):** Junior starts at 73%, climbs slowly. Reaches 82% at month 6.
- **Blue line (with JM):** Junior starts at 73%, but recommendations from 340+ verified claims lift effective accuracy to 85% by week 3 (MODELED). By month 3, the junior's own verification history reinforces the model.

Annotation: "Linda's 23 years of expertise didn't walk out the door. It accumulated in the system she verified against for 18 months."

Narration: "Six months to train a junior adjuster without JM. Three weeks to close the gap with it. Not because the junior got smarter faster — because 340 verified outcomes and Linda's expert corrections are already in the system."

### Gut-punch (1:50–2:00)

"Every insurer has a Linda. Twenty-three years of expertise, ten thousand verified decisions. When she retires, it either walks out the door — or it accumulates. That's what an Enterprise Brain does."

---

## Evidence

| Claim | Source | Tag |
|---|---|---|
| $4,200 per misrouted claim | Deloitte Insurance Operations Benchmark, 2024 | SOURCED |
| 6-month ramp for junior adjusters | Industry standard, McKinsey Insurance Talent Report | SOURCED |
| Escalation rate doubles after senior departure | Common operational pattern — needs insurer data to calibrate | MODELED |
| 340 verified claims open the gate | Conservation gate design — threshold configurable | DESIGN PROPERTY |
| Expert correction persists after departure | Feedback engine architecture — proven bidirectional/persistent | DESIGN PROPERTY |
| Accuracy curve closes in 3 weeks vs 6 months | Synthetic learning curve on simulated claims | MODELED |
| $6.3M annual exposure from one retirement | 1,500 misrouted × $4,200 | MODELED — lead with method |

---
---

# SCENARIO 2

# EB-02 · "Sarah's Week Off"

**Domain:** SOC Alert Triage · **Duration:** ~2:00 · **Audience:** CISO, VP Security Operations, SOC Manager

---

## Stakes

**Marcus Cole, SOC team lead at Lakeview Health (regional healthcare system, 12 facilities, 3 SOC analysts covering 2,000 alerts per day).** Marcus has three analysts. Sarah Chen has five years on the team. She triages 60% of the daily volume. Her true-positive identification rate is 12% — meaning 12 out of every 100 alerts she investigates turn out to be real incidents. The other two analysts average 4%. When Sarah goes on PTO, the team escalates 3x more alerts to Tier 2 — not because there are more threats, but because the junior analysts can't tell real from noise.

Tier 2 investigation costs $340 per escalation (Ponemon, 2024). Sarah's PTO weeks cost Lakeview an extra $28,000 in unnecessary escalations per week (MODELED). But the real cost isn't the investigation hours — it's the genuine threats that get buried under the false-positive flood while Sarah is away.

---

## Technology Gap (BEFORE)

| SOC Workflow Step | What exists today | What's missing |
|---|---|---|
| **Detect** | SIEM aggregates alerts from 9 source systems. Correlation rules fire. | Rules detect. They don't learn from investigation outcomes. The same correlation rule fires for the 94th false positive the same way it fired for the 6 real ones. |
| **Triage** | Analyst reviews alert, checks context, decides: investigate, suppress, or escalate. | The decision depends on the analyst. Sarah's five-year pattern recognition isn't in any playbook. |
| **Investigate** | Tier 2 runs the investigation. Outcome: confirmed threat, false positive, or policy violation. | The outcome is recorded in the case management system. It never feeds back to triage. |
| **Learn** | Quarterly playbook updates. Annual rule tuning. | Manual, slow, aggregate. The 500 investigations Sarah closed last year don't inform the next analyst's triage. |

**The gap in one line:** The SIEM detects. The analyst triages. The investigation proves what was real. That proof never reaches the next triage decision.

---

## Solution Flow (AFTER)

```
SIEM fires alert (unchanged)
         |
Factor extraction [from SIEM + asset inventory]:
  1. severity_score       (SIEM-assigned severity, normalized)
  2. source_reputation    (this source's historical true-positive rate)
  3. time_pattern         (time-of-day anomaly vs this source's baseline)
  4. asset_criticality    (business impact rating of the targeted asset)
  5. false_positive_rate  (this alert type's historical FP rate)
  6. correlated_alerts    (number of related alerts in the last hour)
  X No raw alert content leaves the SOC. Only 6 numbers reach JM.
         |
JM scores
  -> Ranked action: investigate | suppress | escalate_to_tier2
  -> Confidence + top factor
  -> Gate status per alert category
         |
Analyst sees recommendation + "WHY" (top factor)
  "Suppress — this source has a 97% false-positive rate for this alert
   type, and no correlated alerts. 312 similar verified."
         |
Investigation outcome verifies the decision
         |
Model updates. Sarah's patterns accumulate in the system.
```

---

## Demo Beat

### Setup (0:00–0:25): The PTO dashboard

On screen: a weekly SOC metrics view. Two weeks side by side.

- **Week 1 (Sarah on duty):** 2,000 alerts. 180 investigated. 22 confirmed threats. Escalations to Tier 2: 14. Cost: $4,760.
- **Week 2 (Sarah on PTO):** 2,000 alerts. 180 investigated. 19 confirmed threats. Escalations to Tier 2: 47. Cost: $15,980. One confirmed threat missed for 36 hours.

Narration: "Same alert volume. Same threat landscape. Sarah's on PTO. Escalations tripled. Tier 2 is buried. And one real threat sat unnoticed for 36 hours while the junior analysts chased noise."

### Turn 1 (0:25–0:55): The alert Sarah would have suppressed

On screen: a single alert card. Firewall connection anomaly, severity MEDIUM, from a source that fires 200 alerts/week.

- **Without JM:** Junior analyst sees MEDIUM severity. Investigates for 25 minutes. Conclusion: false positive. This source's alerts are almost always false positives — but the junior didn't know that.
- **With JM:** Recommendation: **suppress**. Confidence: 91% (MODELED). Top factor: source false-positive rate (97% for this alert type). Gate: OPEN (312 verified, 88% accuracy). Note: "This source + alert type: 303 of 312 verified outcomes were false positives."

Narration: "The junior spent 25 minutes on an alert Sarah would have suppressed in 10 seconds. Not because Sarah is smarter — because she's seen this source fire 300 times and 97% were false positives. That knowledge is now in the system. The junior sees the same recommendation Sarah would have made."

### Turn 2 (0:55–1:30): The alert nobody should suppress

On screen: another alert card. Same source, same severity — but correlated_alerts is 4 (four related alerts from different sources in the last hour).

JM recommendation: **investigate**. Confidence: 82% (MODELED). Top factor: correlated_alerts (4 related, vs baseline of 0.3 for this source). Gate: OPEN. Note: "Same source, but 4 correlated alerts is 13x the baseline. 8 of 9 prior verified cases with 3+ correlated alerts were confirmed threats."

Narration: "Same source. Same severity. But four correlated alerts in the last hour — that's 13 times the baseline. The system learned from 9 prior verified cases: when this source fires WITH correlated alerts, it's real 89% of the time. The junior sees 'investigate' — with the reason. Sarah taught the system this pattern without writing a playbook."

### Reveal (1:30–1:50): Sarah's next PTO

On screen: the same PTO dashboard — but now with JM active.

- **Week 3 (Sarah on PTO, JM active):** 2,000 alerts. 180 investigated. 21 confirmed. Escalations to Tier 2: 16. Cost: $5,440. Zero missed threats.

Side by side: Week 2 (no JM): 47 escalations, $15,980. Week 3 (with JM): 16 escalations, $5,440.

Narration: "Sarah's on PTO again. Escalations: 16, not 47. Cost: $5,400, not $16,000. Zero missed threats. The team isn't performing at Sarah's level because they suddenly got better. They're performing at her level because her five years of pattern recognition are in the system."

### Gut-punch (1:50–2:00)

"Every SOC depends on its senior analyst. When she's out, the team regresses. An Enterprise Brain means her expertise doesn't leave when she does — it accumulates. Next year's junior analyst starts where Sarah is today."

---

## Evidence

| Claim | Source | Tag |
|---|---|---|
| 94% of alerts are false positives | Ponemon Institute, 2024 SOC Productivity Report | SOURCED |
| $340 per Tier 2 escalation | Ponemon, 2024 | SOURCED |
| Escalation rate increases 2-3x during senior analyst absence | Common SOC operational pattern | MODELED |
| 312 verified outcomes open the gate | Conservation gate design | DESIGN PROPERTY |
| Source false-positive rate is a learnable factor | SIEM historical data | DESIGN PROPERTY |
| PTO cost reduction from $15,980 to $5,440 | Synthetic SOC simulation | MODELED |

---
---

# SCENARIO 3

# EB-03 · "Two Processors, One Supplier"

**Domain:** Procurement / Accounts Payable · **Duration:** ~2:00 · **Audience:** CFO, VP Procurement, AP Director

---

## Stakes

**Raj Patel, AP manager at Meridian Manufacturing ($400M revenue, 15,000 invoices per month, team of 8 processors).** Eight percent of Raj's invoices are exceptions — price variances, quantity mismatches, missing POs. That's 1,200 exceptions a month. Two of his most experienced processors handle them differently. Maria has been there 11 years — she approves borderline variances from suppliers she trusts, because she knows their pricing patterns. Tom has been there 3 years — he escalates everything borderline because he doesn't want to approve a fraudulent invoice.

Both are right, for different suppliers. Maria's approval rate for Precision Tooling (a 15-year supplier) is 94% — their variances are rounding errors. Tom's escalation rate for NovaParts (a 2-year supplier with inconsistent pricing) is 100% — and 60% of those escalations reveal real discrepancies. But neither approach is documented. When Maria was out for surgery, Tom processed her suppliers — and escalated 340 invoices that would have been routine approvals. Processing cost: $47 per exception escalation (Ardent Partners, 2024). That month cost Meridian an extra $16,000 in processing overhead and delayed 12 supplier payments, triggering two early-payment discount losses.

---

## Technology Gap (BEFORE)

| AP Workflow Step | What exists today | What's missing |
|---|---|---|
| **Match** | ERP 3-way match (PO, receipt, invoice). Exceptions auto-flagged. | The match is binary: pass or exception. No context on the supplier's historical exception pattern. |
| **Review** | Processor reviews the exception. Decides: approve, escalate, or reject. | The decision depends on who's processing. Maria and Tom make opposite decisions on the same supplier — both correctly. |
| **Resolve** | Escalated exceptions investigated. Outcome: approved, adjusted, or rejected. | The outcome is recorded. It never informs the next exception from the same supplier. |
| **Pay** | Invoice paid or held. | Payment timing depends on how fast the exception clears — which depends on who processed it. |

**The gap in one line:** The ERP flags exceptions. What happens next depends on which processor sees it — and that knowledge walks out when the processor does.

---

## Solution Flow (AFTER)

```
ERP flags invoice exception (unchanged)
         |
Factor extraction [from ERP + supplier history]:
  1. variance_magnitude    (% deviation from PO price)
  2. supplier_exception_rate (this supplier's historical exception frequency)
  3. supplier_resolution_rate (% of this supplier's exceptions approved vs rejected)
  4. po_age               (days since PO was issued — older POs have more price drift)
  5. category_risk        (commodity vs custom parts — custom has legitimate variance)
  6. processor_agreement  (do Maria and Tom historically agree on this supplier?)
  X Only 6 numbers reach JM. No invoice content, no supplier contracts.
         |
JM scores with 5:1 penalty ratio
  The system must be 5x more certain to auto-approve than to escalate.
  -> Ranked action: auto_approve | review | escalate | reject
  -> Confidence + top factor
  -> Gate status per supplier category
         |
Processor sees recommendation + "WHY"
  Precision Tooling, $0.03 variance: "Auto-approve — 47 of 50 verified
   exceptions from this supplier were rounding errors. Gate: OPEN."
  NovaParts, $14.20 variance: "Escalate — 60% of verified exceptions
   from this supplier had real discrepancies. Gate: OPEN."
         |
Resolution outcome verifies the decision
         |
Expert feedback: Maria flags a new supplier whose variances look
  like rounding errors → the system starts learning that pattern
```

---

## Demo Beat

### Setup (0:00–0:25): Maria's surgery month

On screen: a monthly AP dashboard. Exception processing metrics.

- **Normal month (Maria + Tom):** 1,200 exceptions. 680 approved, 440 escalated, 80 rejected. Processing cost: $20,680. Avg days to clear: 2.1.
- **Maria's surgery month (Tom only):** 1,200 exceptions. 340 approved, 780 escalated, 80 rejected. Processing cost: $36,660. Avg days to clear: 4.7. Two early-payment discounts lost ($8,400).

Narration: "Maria was out for six weeks. Tom processed everything. Escalations nearly doubled. Processing cost jumped $16,000. Two early-payment discounts lost. Tom wasn't wrong — he escalated what he didn't recognize. The problem is that Maria's supplier knowledge isn't in any system."

### Turn 1 (0:25–0:55): Same invoice, two answers

On screen: a single invoice exception. Precision Tooling, PO for 500 units at $12.40, invoice says $12.43. Variance: $0.03/unit, $15 total.

- **Tom's decision (without JM):** Escalate. He doesn't know Precision Tooling's pattern.
- **With JM (after 50 verified exceptions from this supplier):** Auto-approve. Confidence: 92% (MODELED). Top factor: supplier_resolution_rate (94% of Precision Tooling exceptions approved — rounding). Gate: OPEN (50 verified, 94% accuracy). The 5:1 penalty ratio still clears — confidence is well above threshold.

Narration: "Three cents per unit. Fifteen dollars total. Tom escalates it because he doesn't know this supplier. The system has seen 50 verified exceptions from Precision Tooling — 47 were approved. They're rounding errors. Maria knows this. Now the system knows it too."

### Turn 2 (0:55–1:30): The supplier that should ALWAYS escalate

On screen: another exception. NovaParts, PO for 200 units at $45.00, invoice says $59.20. Variance: $14.20/unit, $2,840 total.

JM recommendation: **escalate**. Confidence: 87% (MODELED). Top factor: supplier_exception_rate (this supplier's exceptions are real 60% of the time). Gate: OPEN. Note: "NovaParts: 30 verified exceptions. 18 had genuine discrepancies. This variance exceeds their typical rounding range."

Narration: "NovaParts is different. Their exceptions aren't rounding errors — 60% are real. The system learned this from 30 verified outcomes. Maria knows to escalate NovaParts. Tom escalates everything. The system knows which suppliers deserve which treatment."

### Reveal (1:30–1:50): Maria's next absence

On screen: the same monthly dashboard — but with JM active during Maria's absence.

- **With JM (Maria out):** 1,200 exceptions. 660 approved, 460 escalated, 80 rejected. Processing cost: $21,620. Avg days to clear: 2.3. Zero early-payment discounts lost.

Side by side: Without JM: $36,660, 4.7 days. With JM: $21,620, 2.3 days.

Narration: "Maria's out again. Processing cost: $21,600 — almost identical to a normal month. Because the system carries what Maria knows about every supplier. Tom still escalates when the system says escalate. He auto-approves when the system — which learned from Maria's 11 years of verified outcomes — says it's safe. And the 5:1 penalty ratio means the system is five times more cautious about auto-approving than escalating."

### Gut-punch (1:50–2:00)

"Every AP team has a Maria. Eleven years of supplier judgment, encoded in nothing but her memory. An Enterprise Brain means that judgment accumulates — and the next processor, the next absence, the next hire starts where Maria is today."

---

## Evidence

| Claim | Source | Tag |
|---|---|---|
| $47 per exception escalation | Ardent Partners AP Benchmark, 2024 | SOURCED |
| 8% invoice exception rate | Ardent Partners, 2024 | SOURCED |
| Early-payment discount loss from delays | Standard AP operational risk | MODELED |
| 5:1 penalty ratio prevents premature auto-approval | Conservation gate design — configurable per domain | DESIGN PROPERTY |
| Supplier-specific exception patterns are learnable | ERP historical data | DESIGN PROPERTY |
| Processing cost reduction during absence | Synthetic AP simulation | MODELED |

---
---

# SCENARIO 4

# EB-04 · "The Chest Pain That Looked Routine"

**Domain:** Clinical Decision Support / ED Triage · **Duration:** ~2:00 · **Audience:** CMO, VP Clinical Operations, CNO

---

## Stakes

**Dr. Amara Okafor, emergency department attending at Metro General (400-bed urban hospital, 200 ED visits per day, 14 triage nurses rotating shifts).** The Emergency Severity Index (ESI) gives every patient a level from 1 (resuscitation) to 5 (non-urgent). It's the standard. It works from chief complaint and vital signs. What it doesn't do is learn from what happened after. A 58-year-old male presenting with "chest pain, stable vitals" is ESI-3 (urgent, not emergent). But Dr. Okafor has seen this presentation 400 times. She knows that in patients over 55 with stable vitals but arrival by personal vehicle after 10 PM, the cardiac event rate is 3x the ESI-3 baseline — because the ones who drive themselves at night are minimizing symptoms.

That pattern is in Dr. Okafor's head. It's not in the ESI. It's not in the EHR's decision support. When Dr. Okafor is off shift and Dr. Rivera covers, the same patient waits 90 minutes in the ESI-3 queue. Two of them this year deteriorated to STEMI in the waiting room.

**The clinical stakes:** Undertriage-to-adverse-event rates run 5-7% at most EDs (Yancey et al., Annals of Emergency Medicine, 2023). At 200 visits/day, that's 10-14 patients per day whose initial triage may not reflect their actual acuity. The ones who deteriorate in the waiting room are the highest-cost, highest-liability events in emergency medicine.

---

## Technology Gap (BEFORE)

| ED Workflow Step | What exists today | What's missing |
|---|---|---|
| **Triage** | Nurse assigns ESI level from chief complaint + vitals. | ESI is a decision tree, not a learning system. The same presentation always produces the same level regardless of historical outcomes for similar patients. |
| **Wait** | Patient waits based on ESI level. ESI-3: 30-90 min typical. | Wait time depends on the initial ESI score. If the score is wrong, the wait is wrong. |
| **Treat** | Physician evaluates, orders tests, treats. | The physician may override the triage — but the override doesn't feed back to inform future triage. |
| **Disposition** | Discharged, admitted, ICU, or expired. Recorded in the EHR. | The final outcome — the ground truth — exists. It never reaches the triage system that made the first call. |
| **Learn** | Quarterly M&M reviews. Annual ESI recalibration. | Manual. Retrospective. Aggregate. The 400 similar presentations Dr. Okafor has seen don't inform the next nurse's triage. |

**The gap in one line:** ESI classifies. It doesn't learn from outcomes. The 400 cases where "chest pain, stable vitals" turned out to be a cardiac event don't change the next triage score.

---

## Solution Flow (AFTER)

```
Patient presents at triage (unchanged — nurse still assigns ESI)
         |
Factor extraction [from EHR triage fields]:
  1. complaint_severity    (chief complaint mapped to acuity scale)
  2. vitals_deviation      (how far vitals deviate from age/sex norms)
  3. age_adjusted_risk     (age-specific risk multiplier for this complaint)
  4. arrival_mode          (EMS vs walk-in vs personal vehicle)
  5. time_of_day           (after-hours presentations have different acuity profiles)
  6. ed_census             (current census affects wait time risk)
  X No patient identity leaves the ED. Only 6 numbers reach JM.
  X JM is ADVISORY ONLY — the nurse assigns ESI. JM flags discrepancies.
         |
JM scores with 20:1 penalty ratio
  The system must be 20x more confident to suggest LOWER acuity
  than the nurse chose. It can freely suggest HIGHER acuity.
  -> Advisory flag: "Consider ESI-2" or "ESI-3 consistent with outcomes"
  -> Confidence + top factor
  -> Gate status per complaint category
         |
Nurse sees the advisory alongside their ESI assignment
  "Your ESI-3 is consistent with verified outcomes" → no action needed
  "47 prior patients with this profile were dispositioned to ICU or higher
   — consider ESI-2" → nurse reviews
         |
Disposition outcome verifies the triage decision
  Discharged from ED → triage was appropriate
  Admitted to ICU within 4 hours → potential undertriage
         |
Model updates per complaint category
         |
Expert feedback: Dr. Okafor flags cases where the nurse's ESI
  was overridden → the system learns the override pattern
```

**Critical guardrails:**
- JM is advisory only — the nurse always assigns the ESI score
- 20:1 penalty ratio — the system almost never suggests lower acuity
- The system suggests *reconsidering* a higher level, never a lower one, unless confidence is extreme
- All flagged cases go to physician review, not automated reassignment
- HIPAA: only 6 derived numeric factors leave the triage system, never PHI

---

## Demo Beat

### Setup (0:00–0:25): The case Dr. Okafor sees differently

On screen: a triage screen. Patient: 58M, "chest pain," vitals within normal limits, arrived by personal vehicle at 11:40 PM. ESI-3 assigned by the nurse.

Narration: "ESI-3. Urgent, not emergent. Vitals are normal. The nurse followed the algorithm correctly. This patient waits 60-90 minutes. Dr. Okafor would have flagged this one — but she's off shift tonight."

### Turn 1 (0:25–0:55): The pattern nobody wrote down

On screen: a JM advisory flag appears next to the ESI score.

**Advisory:** "Consider ESI-2. 47 prior verified patients with this factor profile (complaint: chest pain, vitals: normal, age: 55+, arrival: personal vehicle, time: after 10 PM) — 14 were dispositioned to ICU within 4 hours (30%). ESI-3 baseline for chest pain: 9% ICU rate."

Top factor: arrival_mode + time_of_day interaction. Confidence: 81% (MODELED). Gate: OPEN (312 verified chest-pain presentations, 86% accuracy).

Narration: "Forty-seven patients who looked exactly like this one. Thirty percent ended up in the ICU within four hours. The ESI-3 baseline for chest pain is 9%. This isn't a rule Dr. Okafor wrote — it's a pattern she recognized from 400 verified cases. The system learned it from outcomes. The 20:1 penalty ratio means the system would never suggest downgrading a nurse's ESI. It only flags when outcomes suggest the patient may be sicker than the score indicates."

### Turn 2 (0:55–1:30): The pattern that holds

On screen: a panel showing 6 months of verified outcomes for this factor profile.

- Patients with this profile triaged ESI-3: 47
- Dispositioned to ICU within 4 hours: 14 (30%)
- Dispositioned to monitored bed: 11 (23%)
- Discharged from ED: 22 (47%)

Below: "Of the 14 ICU dispositions, 9 were STEMI or NSTEMI. 3 were aortic emergencies. 2 were PE."

Narration: "Thirty percent ICU rate for a presentation that ESI calls 'urgent, not emergent.' This isn't a fluke — it's 47 verified cases over 6 months. Dr. Okafor sees this pattern. The ESI algorithm doesn't. The advisory doesn't override the nurse — it asks her to reconsider. And the 20-to-1 penalty ratio means the system will almost never suggest a patient is LESS sick than the nurse thinks. It only flags when verified outcomes suggest they might be sicker."

### Reveal (1:30–1:50): The outcome

On screen: this patient's disposition. Troponin elevated at 45 minutes. NSTEMI confirmed. Cath lab at 2:20 AM. The ESI-3 → ESI-2 reconsideration moved the patient to a monitored bed 50 minutes earlier.

Narration: "NSTEMI. The advisory moved this patient to a monitored bed 50 minutes sooner. Not because an AI overrode the nurse — because 47 verified outcomes said this presentation is higher risk than the ESI score suggests. The nurse made the call. The system gave her what Dr. Okafor would have said."

### Gut-punch (1:50–2:00)

"ESI is the standard. It classifies. An Enterprise Brain doesn't replace it — it feeds verified outcomes back into the next triage decision. The pattern Dr. Okafor sees in 400 cases becomes the pattern every nurse sees on every shift. That's not AI replacing clinical judgment. It's clinical judgment that accumulates."

---

## Evidence

| Claim | Source | Tag |
|---|---|---|
| Undertriage-to-adverse-event rate 5-7% | Yancey et al., Annals of Emergency Medicine, 2023 | SOURCED |
| ESI does not learn from outcomes | ESI Implementation Handbook, AHRQ | SOURCED |
| Arrival mode + time-of-day interaction pattern | Clinical observation — needs prospective validation | MODELED |
| 30% ICU rate for the described factor profile | Synthetic ED simulation | MODELED |
| 20:1 penalty ratio prevents suggesting lower acuity | Conservation gate design — configurable | DESIGN PROPERTY |
| Advisory is non-binding — nurse always assigns ESI | System design constraint | DESIGN PROPERTY |
| 50-minute earlier monitored-bed placement | Synthetic case outcome | MODELED |
