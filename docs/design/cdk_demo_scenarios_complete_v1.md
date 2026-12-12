# CDK Demo Scenario Catalog — Complete Package

**Date:** December 11, 2026
**Version:** v1 (3 rounds Fable review, cross-catalog verified)
**5 scenarios · 5 personas · 5 distinct value gaps**

| # | Title | Gap | Persona | Aha |
|---|---|---|---|---|
| CDK-06 | The Store You Bought on Friday | Transfer across rooftops | CDK Enterprise Sales | Seeded vs cold-start curve |
| CDK-08 | Reminders Stopped at 14% | Per-rooftop diagnosis of WHY | VP Fixed Ops | Same rate, different factor profiles |
| CDK-09 | The Week the Recall Hit | Self-bounding automation | CDK Product Exec | Gate closes one category, others stay |
| CDK-10 | What the Month Owes You | Dollar accountability per decision | Dealer Principal | Decision-level ledger with RO traceability |
| CDK-11 | The Cabin Filter She Always Declines | Predictive Service acceptance learning | CDK Predictive Service PM | Same flag, different preparation |

**Suggested running order:** CDK-06 → CDK-09 → CDK-08 → CDK-10 → CDK-11 (roadmap)

**Catalog-wide constants:**
- 6 categories/gates per store: maintenance, repair, recall, warranty, diagnostic, tire_service
- Attendance (CDK-06/08/09/10) uses five actions in order: leave_alone, extra_confirm, offer_better_slot, hold_backfill, flag_advisor. Its six factors in order are prior_show_rate, confirmation_status, days_since_last_visit, appointment_lead_time, time_slot_risk, service_value. The prior contains 6 × 5 × 6 = 180 coordinates.
- Acceptance (CDK-11) uses four actions in order: present_first, present_with_context, stage_parts_now, hold_parts_until_confirmed. Its six factors in order are prior_approval_rate, came_in_for_match, estimate_vs_history, days_since_last_decline, service_urgency, customer_tenure. The prior contains 6 × 4 × 6 = 144 coordinates.
- Gate vocabulary: OPEN / CLOSED only
- Evidence tags: SOURCED, SIMULATED, MODELED, DESIGN PROPERTY, NEEDS NEW RUN
- Integration model: co-development pilot (technology license to CDK, not ISV registration)
- Build vs partner: 18 months of experimentation CDK skips; 90-day shadow pilot vs roadmap slot

---
---


# SCENARIO 1

# CDK-06 · "The Store You Bought on Friday"

**Class:** SIMULATED · **Duration:** ~2:00 · **Rooms:** VP Fixed Ops, Regional Ops, GM, CDK Product, Enterprise Sales

---

## 1. Stakes

**Karen Whitfield, VP Fixed Operations, Prestige Automotive Group (24 rooftops on CDK Dealership Xperience).** Karen pulls her Monday rollup from the CDK Intelligence Suite — Comparative Analysis across 24 stores, benchmarked against 20 Group Composites. Group customer-pay show rate: 81%. Her best store (Honda Dallas): 88%. Her worst (Rural Chevy, a domestic-volume store in a college town): 69%. Same AIVA for Fixed Operations. Same DXP platform. The Intelligence Suite shows her the spread every Monday — the same platform investment that tracks hours-per-RO, effective labor rate, and technician utilization across every store. The DXP excels at booking and reporting. The natural next step is a feedback loop from repair-order outcomes back to scheduling — outcome-based learning that tells each store which appointments need which intervention. That loop doesn't exist yet. Last Friday, Prestige closed on rooftop 25 — a Toyota store whose service manager left with the seller. Karen's regional ops director asked: "How long until its hours-per-RO and show rate match our other stores?" CDK's AI Projections can forecast customer-pay revenue. The next step is forecasting which customers will show up to generate it.

---

## 2. Technology Gap (BEFORE)

| DXP Workflow Step | CDK Product Today | The Specific Gap |
|---|---|---|
| **Book** | **AIVA for Fixed Operations** books 24/7 by phone, chat, text. Capacity-aware scheduling with appointment alerts. | AIVA schedules optimally. The next step: differentiating a 95%-likely-show from a 30%-likely-no-show so the right intervention reaches the right appointment. |
| **Confirm** | **AIVA** sends automated confirmation and reminders. | Same cadence for all appointments. The 9 that need a personal advisor call get the same automated text as the 38 that will show regardless. Industry data shows automated reminders plateau at 8–14% no-show reduction (Numa) — the remaining gap needs per-appointment intelligence. |
| **Inspect + Estimate** | **ServiceView** multipoint inspection with technician photos/videos. **ServicePricing** automated estimates. | Advisor has no customer-specific context at intake — approval patterns, prior show history, service preferences. These exist in the DMS but aren't surfaced at the moment of the conversation. |
| **Day-of** | **Predictive Service** flags component failure by make/model/year/mileage. Scheduling shows technician capacity and bay utilization. | Without per-appointment risk signals, advisors compensate for no-shows by overbooking — leading to schedule collisions and walk-ins turned away from open bays. |
| **Close** | DMS records RO opened/closed. **CDK Intelligence Suite** tracks hours-per-RO, effective labor rate, technician utilization, parts fill rate. Comparative Analysis benchmarks against 20 Group Composites. | RO outcome is recorded and reported — the natural next step is feeding it back to scheduling intelligence. The Intelligence Suite shows Karen the 19-point spread. Closing it requires the outcome loop. |
| **New store** | Acquisition closes. DXP activates. AIVA online day one. **Customer Data Platform** merges CRM + DMS + service into unified customer profiles. | CDP unifies customer identity brilliantly. What it doesn't transfer is scheduling judgment — which appointments at this kind of store, in this market, need which intervention. New advisors start from zero. |

**The gap in one line:** CDK built the best booking engine in the industry and the best reporting suite. The outcome-based learning loop that connects them — that's the piece JM adds.

---

## 3. Technology Solution Flow (AFTER)

### Integration model: co-development pilot, not ISV registration

JM is positioned as a **technology license to CDK**, not a standalone Fortellis ISV. CDK sets the commercial terms, controls the data scope, and decides where it surfaces. The $0.02/decision is the engine cost to Dakshineshwari; CDK prices to dealers as part of the Fixed Ops Suite.

The pilot uses Fortellis APIs for data access (Appointment API + CDK Drive Repair Order API), which provides a proven, auditable integration path CDK already governs.

```
AIVA for Fixed Operations books appointment (unchanged)
         |
DXP creates Service Appointment record in DMS
         |
Factor Extraction [CDK-governed data scope]
  Reads via Fortellis APIs (CDK controls access + kill switch):
    - Appointment API          -> booking details, services, lead time
    - CDK Drive Repair Order API -> customer's prior RO history
    - Service Pricing API      -> estimated RO value for this service mix
  Computes 6 numeric factors:
    1. prior_show_rate       (from RO history: completed ROs / booked appointments)
    2. confirmation_status   (from AIVA: confirmed / no response / declined)
    3. days_since_last_visit (from last closed RO date)
    4. appointment_lead_time (booking date to appointment date)
    5. time_slot_risk        (store's own historical no-show rate by day/time)
    6. service_value         (estimated RO value, normalized by store average)
  X No PII leaves the DXP. Only 6 numbers reach the scoring engine.
  X No DMS write access. Read-only, Fortellis-scoped.
         |
JM scores ($0.02 engine cost per decision, no LLM, no GPU)
  -> Ranked action: leave_alone | extra_confirm | offer_better_slot
                    | hold_backfill | flag_advisor
  -> Confidence score + top contributing factor
  -> Conservation gate status per category (OPEN / CLOSED)
         |
Show-rate KPI delivered via Intelligence Suite Pro external-data import
  -> Or: CDK-built overlay in DXP schedule view (co-development outcome)
  -> Risk badge per appointment + "WHY" (top factor)
  -> Gate-CLOSED categories labeled "unverified - not enough data yet"
         |
Customer shows (or doesn't)
         |
DMS: RO opened = SHOWED / End-of-day cutoff = NO-SHOW
  [Verified via CDK Drive Repair Order API]
         |
JM verifies -> centroids update -> conservation gate re-checks
         |
Intelligence Suite shows the spread narrowing — and traces it to
the specific verified outcomes that caused the change
```

### Security posture

- **No DMS write access.** Fortellis-scoped reads only. CDK controls the API approval, data scope, and termination.
- **No PII in the scoring engine.** Only 6 numeric factor values cross the wire. Customer identity stays in the DXP.
- **No model weights, no LLM, no external inference.** The attendance prior has 180 centroid coordinates. Fully auditable. CDK can inspect the entire state at any time.
- **CDK holds the kill switch.** Fortellis API access is revocable. The integration adds no attack surface to the DMS.

### What crosses between rooftops (transfer priors)

180 centroid coordinates per attendance prior. No customer records. No RO line items. No PII. No appointment details. Just the learned geometry of "what a show looks like vs a no-show, in this category, at this kind of store."

**Data ownership — proposed terms for the pilot agreement:**
- **Centroid ownership:** CDK or the dealer owns centroids derived from their data. JM retains the method (the scoring engine and conservation gate design). Clear separation of data asset and technology asset.
- **Dealer consent:** CDK's API terms require consent from each data owner. The pilot agreement names each participating rooftop and obtains dealer authorization.
- **Cross-rooftop transfer within a group:** Requires per-rooftop enrollment. Centroids from Store A may seed Store B only within the same dealer group, under the group's own authorization.
- **Destruction on termination:** All centroid data derived from CDK API access is deleted on pilot termination. JM retains no CDK- or dealer-derived parameters after exit. JM retains only the engine and general method (the scoring algorithm and conservation gate design).
- **Derivative works clause:** CDK's API licensing terms bar derivative works without written approval. The pilot agreement provides that written approval for centroid computation, scoped to the pilot group and duration.

---

## 4. Demo Beat

### Setup (0:00–0:25): The Monday rollup Karen already looks at

On screen: a group dashboard styled as CDK Intelligence Suite. 24 rooftop cards.
- Group customer-pay show rate: 81%
- Best: Honda Dallas, 88%
- Worst: Rural Chevy, 69%
- 9 of 24 below the 80% target line
- No-show exposure: ~$1M per rooftop per year (Solera)

Narration: "Twenty-four stores on CDK Dealership Xperience. Same AIVA. Karen pulls this from the Intelligence Suite every Monday — Comparative Analysis says her group averages 81%. But the spread is 19 points. The Intelligence Suite shows her the gap. CDK built the best reporting in the industry. What's missing is the feedback loop that closes it."

### Turn 1 (0:25–0:55): One appointment, three stores, three different answers

On screen: a split view — the same appointment card at three stores. First-time customer, Monday 7:30 AM, booked 9 days out, oil change plus an open recall.

- **Honda Dallas** (high volume, 5 of 6 gates open): Action = **standard confirm, automated**. 340 similar verified. Confidence 87%.
- **BMW Scottsdale** (luxury, loaner program): Action = **offer valet pickup**. That's the action this store's own ROs proved works for first-timers who booked far out. Confidence 79%.
- **Rural Chevy** (30 appointments/week, 1 of 6 gates open): Action = **advisor call, human review**. Gate still closed on this category — only 14 verified outcomes. The system advises but the advisor decides.

Caption on screen: "Not a group policy. Each store's own closed repair orders."

Narration: "Same customer profile. Same AIVA booking. Three different actions — because each store learned from its own verified ROs. Dallas has seen 340 of these. Rural Chevy has seen 14. The system knows the difference. AIVA still books. ServicePricing still estimates. This adds the one thing the DXP doesn't have: outcome-based learning that's specific to each store."

### Turn 2 (0:55–1:30): The acquisition

On screen: a timeline. Friday: "Acquisition closes. Toyota store." Monday: "Day 1 under Prestige."

The new store's card appears — rooftop 25. Zero verified decisions. Zero gates open. The service manager left with the seller. Two new advisors start Monday.

Two learning curves appear:
- **Grey line (cold start):** starts at baseline, slow climb
- **Blue line (seeded from group):** starts 10+ percentage points ahead at decision 10 (MODELED)

Every gate still starts CLOSED. The priors accelerate learning — they don't skip verification.

Side annotation: "Advisors turn over. The learned judgment stays with the rooftop."

Narration: "The store Karen bought on Friday doesn't start from zero on Monday. It starts from what her other 24 stores already know. Every gate is closed — it has to earn its own proof. But it learns faster (MODELED). That's the acquisition story CDK can tell — stay on CDK and your new store is productive sooner."

### Reveal (1:30–1:50): The footprint advantage

On screen: two positions (not a slider):
- **Single store** -> learning from own history only
- **Dealer group** -> seeded from Prestige's 24 rooftops (same brand, same market)

Metric on screen: "Decisions to first gate open" is smaller for the group-seeded store.

Below, a note: "CDK-governed network priors (across consenting dealer groups, same brand/market) — roadmap, opt-in, CDK sets the data terms."

Narration: "One store learns alone. A group learns from its fleet. And because CDK's Fixed Ops Suite already serves non-CDK DMS customers, this footprint extends beyond CDK's own install base. The group advantage is live. The network advantage is on the roadmap — opt-in, CDK-governed, CDK sets every term."

### Gut-punch (1:50–2:00)

"Every group that buys a store spends a year teaching it what its other stores already know. Here, the store knows on Monday. AIVA books the appointment. The DMS closes the repair order. JM is the outcome loop that connects them. CDK's install base becomes the thing no competitor can copy."

---

## 5. Two-Beat Turn

*(Setup silence)* The Monday rollup from the Intelligence Suite: 24 cards, 19-point spread, same AIVA everywhere. The audience recognizes their own dashboard. Hold 5 seconds.

*(Reveal)* The same appointment scored three ways — not by policy, by each store's own verified ROs. Then the acquisition store that doesn't start from zero. The flash: **CDK built both ends. JM is the outcome loop that makes them compound. The spread Karen watches every Monday starts to narrow — and the Intelligence Suite shows her why.**

---

## 6. What Competitors Cannot Do

| Competitor | What they have | CDK's advantage with JM |
|---|---|---|
| **Numa / Kimoby** | Voice agent + reminders + dealer analytics | Never see the closed RO. No verified outcome, so nothing to learn from. Reminders plateau at 8–14% (Numa). JM starts where reminders stop. |
| **Tekion** | Single-platform DMS + Scheduler AI. Asbury's longest-tenured Tekion stores showing fixed ops gross improvement. | Asbury Q3 2026: 47 stores converted in the quarter, "six months for the muscle memory to kick in" (Dan Clara, earnings call). A group already on CDK doesn't need a platform migration to get the learning loop. |
| **Xtime (Cox)** | Scheduling + service workflow | Separate from DMS. RO data requires integration. No cross-rooftop learning. |
| **Any standalone AI vendor** | Point solution, one store at a time | Sees one end or the other — booking or outcome — never both. Can't learn from the gap. Can't transfer across a fleet. |

**CDK's position:** CDK already owns the booking (AIVA), the outcome (DMS/RO), the identity (CDP), and the reporting (Intelligence Suite). JM is the feedback loop that connects them. It's the piece that turns CDK's existing investment into outcome-based intelligence — not a replacement, a completion.

---

## 7. Evidence Per Claim

| Claim | Source | Status |
|---|---|---|
| 20–24% no-show rate | Solera 2026 | SOURCED |
| $350–$450 per missed appointment | Kimoby 2025, Cox 2023, AutoAlert 2026 | SOURCED |
| $12K lifetime value per lost service customer | Cox 2026 Ownership Study | SOURCED |
| Reminders plateau at 8–14% | Numa 2026 | SOURCED (vendor estimate) |
| 458 buy-sell transactions in 2025 (record, up 5% on 2024) | Kerrigan Advisors / CBT News | SOURCED |
| Asbury CDK->Tekion: 47 stores converted Q3, "6 months for muscle memory to kick in" (Dan Clara) | Asbury Q3 2026 earnings call | SOURCED |
| CDK Fixed Ops Suite sold to non-CDK DMS customers since June 2025 | CDK press release | SOURCED |
| No CDK announcement on outcome-based learning for scheduling | CDK product docs, NADA 2026 | VERIFIED (white space) |
| Fortellis Appointment API + CDK Drive Repair Order API exist | Fortellis API reference, CDK 2020 announcement | VERIFIED |
| CDK API licensing bars derivative works without written approval | CDK API Licensing Terms | VERIFIED |
| CDK market share 36.4% of US franchise DMS locations (March 2026) | CDK court filing | SOURCED |
| Recommendation improves with verified outcomes | EX-1 learning curve | SIMULATED |
| Gate holds thin categories, reopens after regime shift | EX-3 conservation gate | SIMULATED |
| New store starts 10+ pp ahead with group priors | EX-6 transfer | SIMULATED, labeled MODELED |
| Decisions to first gate open shrinks with group seeding | Footprint comparison | NEEDS NEW RUN (EX-6 covers 4 stores) |
| Dollar recovery per store | Published no-show cost x modeled reduction | MODELED, labeled |

---

## 8. Flags

- **Footprint comparison (single store vs group)** needs a simulated run with group-scale seeding. EX-6 covers 4 stores seeding 1; a 24-store run would strengthen the claim.
- **81/88/69 show rates** are illustrative. Need EX-1 per-dealer results to back them, or label MODELED throughout.
- **Data ownership / derivative works:** CDK's API license bars derivative works without written approval. Centroids from RO data may qualify. The co-development model addresses this, but the pilot agreement must specify centroid ownership, portability, and destruction-on-termination. This is a legal discussion, not a demo discussion.
- **No accuracy percentage shown.** JM trailed k-NN by 27 pp on NHAMCS data. Do not lead with accuracy-vs-ML claims. The story is the learning loop + conservation gate, not raw accuracy.
- **Karen Whitfield and Prestige Automotive Group** are fictional. Verify no real entity uses these names.
- **Fortellis API availability:** CDK Drive Repair Order API was announced in 2020. Verify current availability and terms before the pilot conversation. Fortellis pricing is consumption-based and set per Order — verify current rates.
- **Intelligence Suite Pro external-data import** is the realistic entry point for surfacing JM's show-rate KPI. A native KPI beside hours-per-RO requires CDK product integration — a co-development outcome, not an ISV entitlement.
- **Network-level transfer (across dealer groups)** is roadmap only. Do not present as available. The $630M dealer-data settlement and CDK-Asbury dispute make cross-group data pooling a sensitive topic. Present as: opt-in, CDK-governed, with explicit data rights.
- **Asbury's mature Tekion stores are outperforming** (fixed ops gross up 5% at longest-tenured stores). A CDK exec knows this. Don't pretend the Tekion story is only negative.

---

## 9. PW-Claim

- Group dashboard renders 24+ rooftop cards with differentiated show rates
- The same appointment fixture scored at 3 stores returns 3 different ranked actions
- Transfer curve renders two series (cold vs seeded) with seeded > cold at checkpoint 10
- Conservation gate panel renders per-category OPEN/CLOSED status with verified counts
- Footprint comparison renders single-store vs group-seeded with different "decisions to first gate open"
- No customer PII appears in any API response payload
- Week 1/4/8 ramp panel renders gate-opening milestones with verified-outcome counts

---

## 10. Honesty Riders

- All dealer names, group names, and appointment data are fictional/synthetic (seed 42)
- CDK product names (AIVA, DXP, Intelligence Suite, ServiceView, ServicePricing, Predictive Service, CDP, Fortellis) are used per CDK's public documentation. Claims about CDK products are limited to what CDK's published pages confirm.
- Dollar figures from industry sources are tagged SOURCED with citation
- Dollar recovery projections are tagged MODELED
- No production deployment is claimed or implied
- Learning curves and gate behavior are SIMULATED on synthetic fixtures
- The 10+ pp transfer advantage is labeled MODELED
- Network-level transfer is ROADMAP, opt-in, CDK-governed
- AIVA is positioned as the front end throughout — JM is the outcome loop underneath, not a replacement
- The conservation gate is presented as a safety feature: "it only acts where this store has proven it"
- Experiment results that characterize boundaries are framed as "boundary defined," not "failure"
- CDK's existing investment (CDP, AIVA, Intelligence Suite) is acknowledged and respected throughout — JM completes the loop, it doesn't replace what's there

---

## 11. CDK Business Case

### Why This Is a DXP Capability, Not a Point Solution

**For CDK Product:**
- JM is the outcome-based learning loop between AIVA (booking) and the Intelligence Suite (reporting). CDK built both ends; JM connects them. The show-rate KPI surfaces through Intelligence Suite Pro's external-data import initially, and natively if CDK integrates it into the suite.
- The Customer Data Platform unifies identity. JM adds judgment — which customers, at which times, for which service types, need which intervention. CDP + JM = the first unified customer profile that learns from verified outcomes.
- CDK's stated direction is moving from "system of record" to "system of intelligence and engagement." JM is a concrete instance of that: intelligence derived from CDK's own data assets, governed by CDK's own terms.

**For CDK Enterprise Sales:**
- Acquisition onboarding is the killer use case for dealer groups. 458 transactions in 2025, a record (Kerrigan). Every acquisition is a productivity ramp. JM shortens it — that's a conversation every enterprise account exec is already having with consolidators.
- Cross-rooftop transfer is a CDK-scale capability. It requires both ends (booking + RO) across a large footprint. Standalone vendors never see the RO. The Fixed Ops Suite's availability to non-CDK DMS customers (since June 2025) widens the addressable footprint further.
- Pricing: $0.02/decision is the engine cost. CDK sets the dealer price — bundled into the Fixed Ops Suite, or as a premium tier. CDK captures the margin.

**Alignment with CDK leadership priorities:**
- CDK's stated direction: "disciplined execution and reliable delivery" and "earning the industry's trust every day" (Ramakrishna). JM is bounded (conservation gate), auditable (180 attendance prior coordinates, no LLM), and CDK-governed (Fortellis-scoped reads, no DMS writes, revocable access). It earns scope through verified outcomes, not assertions.
- 40% of dealers want AI embedded in the product (CDK NADA 2026). JM embeds inside the existing DXP workflow — no new dashboard, no new login, no new vendor relationship for the dealer.

**Why partner, not build:**
- **What's hard:** The conservation gate — bounded learning that earns automation scope per category, per rooftop, and revokes itself when accuracy degrades — represents 18 months of controlled experimentation characterizing where it works, where it doesn't, and where the boundaries are. That's the time CDK skips, and the gate is what makes it safe to turn on.
- **Time-to-evidence:** A 90-day shadow pilot produces a measured result on one dealer group's own data. Building internally is a roadmap slot — 6–12 months before the first dealer sees it.
- **CDK loses nothing:** If the pilot works, CDK has the data to decide build, license, or acquire. If it doesn't, the cost was an API integration review and 90 days of observation.

**The co-development ask:** One CDK-nominated dealer group. CDK-approved data scope. 90-day shadow mode. KPI delivered through Intelligence Suite Pro import (the pilot group must have Pro; the dealer does the import — no CDK roadmap engineering). CDK owns the commercial relationship and sets every term.

---

## 12. Acquisition Ramp Panel

**Week 1 → Week 4 → Week 8** for the acquired store (answers Karen's question: "How long?"):

| Week | Verified | Gates open | Accuracy | What the advisor sees |
|---|---|---|---|---|
| 1 | 0 | 0/6 | — | All categories gated. Recommendations labeled "unverified." Advisors decide. |
| 2 | 18 | 0/6 | — | Learning in progress. Advisor starts seeing which recommendations match their own judgment. |
| 4 | 47 | 1/6 | 83% (maintenance) | First gate opens. Maintenance appointments scored automatically. Other categories still advisor-decided. |
| 8 | 112 | 3/6 | 81% avg | Maintenance + repair + warranty open. Recall still gated (14 verified, needs 20+). |
| 12 | 180 | 4/6 | 83% avg | All major categories open. Store approaching group-level performance. |

MODELED from EX-1 learning curve on synthetic fixtures. Actual ramp depends on appointment volume and verification rate.

---
---

# SCENARIO 2

# CDK-08 · "Reminders Stopped at 14%"

**Class:** SIMULATED · **Duration:** ~2:00 · **Rooms:** VP Fixed Ops, Regional Ops, CDK Product

---

## 1. Stakes

**Tom Nguyen, VP Fixed Operations, Pacific Auto Group (12 rooftops on CDK Dealership Xperience).** Tom's group runs AIVA's reminder cadence at every store. His no-show rate dropped from 24% to a plateau — industry data shows automated reminders produce an 8–14% reduction in no-shows (Numa, vendor estimate), and Tom hit that ceiling nine months ago. His two most stubborn stores — Bayshore Chevy (urban, high volume) and Ridgeline Ford (suburban, appointment-heavy) — both sit at the same no-show rate. Same reminders. Same plateau. The Intelligence Suite's Comparative Analysis shows them side by side, identical. Tom's assumption: same problem, same fix, increase the reminder frequency. His budget request for Q1: double the cadence. But the two stores' no-shows are associated with different factor patterns — and more reminders are the lever worth testing at one but may waste money at the other. No per-appointment diagnostic in the DXP surfaces which factors differ between stores.

---

## 2. Technology Gap (BEFORE)

| DXP Workflow Step | CDK Product Today | The Specific Gap |
|---|---|---|
| **Book** | **AIVA for Fixed Operations** books 24/7 by phone, chat, text. Capacity-aware scheduling. | AIVA books well. The next step: understanding why some bookings convert to shows and others don't — per store, per category, per customer pattern. |
| **Confirm** | **AIVA** sends automated confirmation and reminders. | Same cadence for all appointments at all stores. Industry data shows reminders plateau at 8–14% no-show reduction (Numa). The remaining gap has different drivers at different stores — but the cadence is uniform. |
| **Benchmark** | **CDK Intelligence Suite** Comparative Analysis benchmarks stores against 20 Group Composites. | The Intelligence Suite compares outcomes brilliantly. The natural next step: surfacing which factors differ between stores — why Bayshore Chevy's plateau and Ridgeline Ford's plateau have different factor profiles. |
| **Diagnose** | No CDK product fills this role today (no public announcement; inference from published product pages). | No per-appointment factor breakdown. No per-store factor ranking. No way to see that "confirmation is not the lever worth testing at this store." |
| **Act** | Group-wide policies: same reminder cadence, same overbooking rules, same parts-pull timing. | One-size-fits-all intervention. The VP applies the same fix to stores with different factor profiles. |

**The gap in one line:** CDK's Intelligence Suite compares outcomes across stores. The natural next step is comparing the factors behind those outcomes — so the VP knows where to intervene, not just where the number is bad.

**How this connects to group priors:** When a new store joins the group (the acquisition scenario), group priors accelerate its start. These two stores have been learning from their own ROs for months — that's why their factor rankings diverged. Priors start the store; local verified outcomes pull it toward its own patterns.

---

## 3. Technology Solution Flow (AFTER)

### Integration model

Same co-development model as the scheduling pilot — technology license to CDK, not ISV registration. JM scores appointments at each rooftop independently. After verified outcomes accumulate, the per-store centroid geometry reveals which factors associate most strongly with no-shows at each store.

```
Same scoring flow as CDK-06 (AIVA → Factor Extraction → JM → Verify via RO)
         |
After 100+ verified outcomes per store:
         |
Factor Ranking per Rooftop [computed from centroid geometry]
  Bayshore Chevy:
    1. appointment_lead_time  (0.89) — far-out bookers no-show most
    2. time_slot_risk         (0.76) — Monday mornings worst
    3. prior_show_rate        (0.61)
    4. confirmation_status    (0.34) — confirmation barely matters here
    5. service_value          (0.28)
    6. days_since_last_visit  (0.21)

  Ridgeline Ford:
    1. confirmation_status    (0.91) — strongest association with no-shows here
    2. days_since_last_visit  (0.78) — lapsed customers drift
    3. prior_show_rate        (0.65)
    4. appointment_lead_time  (0.29) — lead time barely matters here
    5. time_slot_risk         (0.22)
    6. service_value          (0.18)
         |
Diagnosis:
  Bayshore Chevy: lead time is the factor most worth investigating.
    -> Intervention worth testing: offer closer slots to far-out bookers
  Ridgeline Ford: confirmation IS the lever worth testing.
    -> Intervention worth testing: escalate unconfirmed to advisor call
         |
Surfaced via Intelligence Suite Pro external-data import:
  "Top no-show factor" per rooftop alongside existing KPIs
```

### Security posture

Same as CDK-06: no DMS write access, Fortellis-scoped reads, no PII in the scoring engine, CDK holds the kill switch.

### What the factor ranking is and isn't

- **IS:** an associative signal — which factors co-occur most strongly with no-shows at this store, learned from verified RO outcomes
- **IS NOT:** a causal claim. "Lead time is the top factor" means "appointments with long lead times no-show most at this store." It does not mean "shortening lead time will reduce no-shows." The ranking tells Tom where to look, not what will happen if he acts.

---

## 4. Demo Beat

### Setup (0:00–0:25): The plateau Tom can't break

On screen: a line chart. Two stores — Bayshore Chevy and Ridgeline Ford. Both at the same no-show plateau for 9 months. AIVA's reminder cadence overlaid — identical at both stores.

Narration: "Bayshore Chevy and Ridgeline Ford. Same AIVA. Same reminders. Same plateau. Tom's been staring at this for nine months. The Intelligence Suite shows them side by side, identical. His instinct: more reminders. He's about to double the budget."

### Turn 1 (0:25–0:55): Same number, different factors

On screen: the plateau chart splits. Two ranked slope charts appear — one per store. Each shows 6 factors as a ranked list with weight bars, ordered by association strength.

- **Bayshore Chevy:** lead time dominates (0.89). Confirmation ranks fourth (0.34). (SIMULATED)
- **Ridgeline Ford:** confirmation dominates (0.91). Lead time ranks fourth (0.29). (SIMULATED)

Caption: "Same plateau. Different factor profiles. Learned from each store's own closed repair orders."

Narration: "Same number. Different story. At Bayshore Chevy, far-out bookers are the ones who don't show. Confirmation barely matters — they confirm and still no-show. At Ridgeline Ford, it's the opposite: unconfirmed appointments have the strongest association. More reminders are the lever worth testing at Ridgeline Ford. At Bayshore Chevy, they may not be. When a new store joins the group, priors give it a head start — but these two have been learning from their own ROs for months. That's why their rankings diverged."

### Turn 2 (0:55–1:30): The intervention that follows

On screen: two recommendation cards, one per store.

- **Bayshore Chevy:** "For appointments booked 7+ days out: offer_better_slot (a closer date). For Monday 7:30 AM: hold_backfill." Gate: OPEN (142 verified, 79% accuracy — SIMULATED).
- **Ridgeline Ford:** "For unconfirmed appointments: extra_confirm (escalate to advisor call). For lapsed customers (180+ days): flag_advisor." Gate: OPEN (118 verified, 82% accuracy — SIMULATED).

Narration: "The factor ranking tells Tom where to look. The scored actions tell the advisor what to try. Different stores, different interventions — each earned from that store's own outcomes. Tom doesn't double the reminder budget. He redirects it."

### Reveal (1:30–1:50): The Intelligence Suite gets a WHY column

On screen: the Intelligence Suite Comparative Analysis view — the familiar store-by-store table. But now there's a new column: "Top no-show factor" beside the show rate.

Bayshore Chevy: plateau → appointment_lead_time. Ridgeline Ford: plateau → confirmation_status. (Two more stores with different top factors.)

Narration: "The Intelligence Suite already shows Tom the WHAT. This adds where to look. Same platform. Same reporting. One new column — and Tom knows which lever is worth testing at each store."

### Gut-punch (1:50–2:00)

"Two stores. Same number. Different factor profile. CDK's Intelligence Suite is the best benchmarking in the industry. JM adds the one thing benchmarking can't do: explain why each store is different — learned from that store's own repair orders."

---

## 5. Two-Beat Turn

*(Setup silence)* The plateau chart: two flat lines, identical, nine months long. The audience recognizes this chart from their own Intelligence Suite. Hold 5 seconds.

*(Reveal)* The chart splits. Two factor rankings appear — same stores, different top factors. The flash: **the number is the same. The factors behind it are not. And you can't see that from benchmarking alone.**

---

## 6. What Competitors Cannot Do

| Competitor | What they have | CDK's advantage with JM |
|---|---|---|
| **Numa / Kimoby** | Reminder analytics, conversion tracking | Can report which reminders were sent. Cannot explain why two stores with identical reminders have identical plateau rates from different factors. |
| **Tekion** | Store-level analytics | Could build factor ranking on their platform. Smaller footprint means fewer verified outcomes per factor, wider confidence intervals, slower diagnosis. |
| **Any ML vendor** | Feature importance from a trained model | Requires batch retraining. Static — doesn't update when a store's patterns shift. Not per-store by default. Not bounded by a conservation gate. |

---

## 7. Evidence Per Claim

| Claim | Source | Status |
|---|---|---|
| Reminders plateau at 8–14% no-show reduction | Numa 2026 | SOURCED (vendor estimate) |
| 20–24% no-show rate | Solera 2026 | SOURCED |
| Factor weights differ across stores | EX-1 per-dealer centroid geometry | SIMULATED |
| Factor ranking is associative, not causal | Centroid-distance scoring architecture | DESIGN PROPERTY |
| Intervention changes with factor ranking | EX-1 ranked actions | SIMULATED |
| Intelligence Suite does not show per-appointment factor breakdown | CDK product docs | No public announcement (inference from published product pages) |

---

## 8. Flags

- **Factor ranking visual** must clearly label "associative, not causal." A VP who reads "lead time is the top factor" and acts without testing is acting on a correlation.
- **Bayshore Chevy and Ridgeline Ford** are fictional. Verify no real CDK dealerships use these names.
- **The 0.89/0.34/0.91/0.29 weights** are from synthetic data. Need EX-1 per-dealer centroid output to back them. All labeled SIMULATED.
- **"More reminders are the lever worth testing at Ridgeline Ford"** is directional, not causal. The language is calibrated but must stay calibrated in delivery.
- **Intelligence Suite "WHY column"** is a co-development outcome, not an ISV feature. Present as "what the data would show," not "what we built in CDK's UI."
- **Visual:** ranked slope chart or ranked list — NOT the same two-panel horizontal bar chart as CDK-11.

---

## 9. PW-Claim

- Two-store plateau chart renders with identical no-show rates
- Factor ranking panels render as ranked slope charts with different top factors per store
- Recommendation cards render with different actions per store
- Conservation gate status renders per store with verified counts
- Comparative Analysis mock renders with a "top factor" column
- Factor weights labeled "associative" on screen

---

## 10. Honesty Riders

- All dealer names, factor weights, and no-show rates are fictional/synthetic (seed 42)
- Factor rankings are associative signals from centroid geometry, not causal claims
- "Where to look" and "worth testing" language used throughout, never "do X and Y will happen"
- CDK product names used per CDK's public documentation
- No production deployment claimed or implied
- SIMULATED label on all experiment-derived data including factor weights
- The Intelligence Suite "WHY column" is presented as a co-development outcome

---

## 11. CDK Business Case

### Why This Matters to CDK

**For CDK Product:** The Intelligence Suite is the best benchmarking in automotive. Adding a "why" column — per-store factor ranking derived from verified outcomes — extends it into diagnosis. This isn't a new product. It's the diagnostic layer that emerges from the same scoring engine.

**For CDK Enterprise Sales:** Every VP Fixed Ops with 5+ stores has this conversation: "why are my stores different?" Today the answer is "management quality" — unmeasurable. With JM, the answer is specific, earned from each store's own data, and testable.

**For dealer groups:** Tom redirects his intervention budget. Ridgeline Ford gets more targeted reminder follow-ups (the lever worth testing there). Bayshore Chevy gets a slot-management pilot (the lever worth testing there). Same budget, targeted spend.

**Why partner, not build:** The conservation gate represents 18 months of controlled experimentation CDK skips. A 90-day shadow pilot produces a measured result; building internally is a roadmap slot.

---

## 12. Diagnostic Comparison Panel

**Two stores, same plateau, different factor profiles:**

| Metric | Bayshore Chevy | Ridgeline Ford |
|---|---|---|
| No-show plateau | Same rate | Same rate |
| Factor rank 1 | appointment_lead_time (0.89) | confirmation_status (0.91) |
| Factor rank 2 | time_slot_risk (0.76) | days_since_last_visit (0.78) |
| Factor rank 3 | prior_show_rate (0.61) | prior_show_rate (0.65) |
| Factor rank 4 | confirmation_status (0.34) | appointment_lead_time (0.29) |
| Factor rank 5 | service_value (0.28) | time_slot_risk (0.22) |
| Factor rank 6 | days_since_last_visit (0.21) | service_value (0.18) |
| Lever worth testing | Offer closer slots to far-out bookers | Escalate unconfirmed to advisor call |
| Gate status | OPEN (142 verified, 79% — SIMULATED) | OPEN (118 verified, 82% — SIMULATED) |
| Reminder budget direction | May not be the lever here | The lever worth testing |

SIMULATED from EX-1 centroid geometry on synthetic fixtures. Factor weights are associative signals, not causal predictions.

---
---

# SCENARIO 3

# CDK-09 · "The Week the Recall Hit"

**Class:** SIMULATED · **Duration:** ~2:00 · **Rooms:** CDK Product Exec, CDK Engineering, Risk/Compliance

---

## 1. Stakes

**The Director of Product — Fixed Ops AI, CDK Global** owns the roadmap for AI in CDK's Fixed Operations Suite. The team shipped AIVA, Predictive Service, and the Intelligence Suite's AI Projections. The biggest open question: "If we embed AI deeper — if it starts acting on appointments, not just booking them — how do we know it won't make a bad call at scale?" A Honda recall campaign just hit 300 stores on the DXP. The schedule flooded with customers who behave differently from regulars — different no-show patterns, different time-slot preferences, different confirmation behavior. Any model trained on normal weeks will get these wrong. AIVA still books them. The Intelligence Suite still reports them. But if an AI layer were acting on these appointments — ranking, confirming, releasing slots — how would it know that this week is different from last week? The question isn't "does the AI work?" It's "does the AI know when to stop?"

---

## 2. Technology Gap (BEFORE)

| DXP Workflow Step | CDK Product Today | The Specific Gap |
|---|---|---|
| **Predict** | **Predictive Service** flags component failure from historical patterns. AIVA's AI learns user preferences over time. | ML models trained on historical data. When the input distribution shifts (a recall flood, a holiday week), the model's accuracy on the new population may drop without any mechanism detecting it. |
| **Act** | AIVA books and confirms automatically. Predictive Service alerts automatically. | Automation scope is fixed by configuration, not by measured accuracy. The natural next step: scope that adjusts based on measured per-category accuracy. |
| **Monitor** | Intelligence Suite tracks KPIs. Comparative Analysis flags stores that fall behind. | Retrospective reporting. The natural next step: a real-time, per-category accuracy monitor. |
| **Bound** | No CDK product fills this role today (no public announcement; inference from published product pages). | No conservation gate. No per-category self-bounding mechanism that narrows automation scope in one category while keeping others automated. |

**The gap in one line:** CDK's AI acts at a fixed scope. The natural next step: automation that earns its scope from verified outcomes and narrows it when accuracy drops — per category, per rooftop. That's the trust layer that lets CDK embed AI deeper into the DXP.

---

## 3. Technology Solution Flow (AFTER)

### Integration model

Same co-development model as the scheduling pilot — technology license to CDK, not ISV registration.

### The conservation gate mechanism

```
JM scores appointments across 6 categories:
  maintenance | repair | recall | warranty | diagnostic | tire_service
         |
Each category has its own gate, per rooftop:
  - Gate OPENS when: 20+ verified outcomes AND accuracy >= 75% (configurable threshold)
  - Gate CLOSES when: recent accuracy drops below 75%
  - Gate re-checks: after every batch of verified outcomes
         |
Steady state (days 1-6):
  maintenance:   OPEN  (312 verified, 84% — SIMULATED)
  repair:        OPEN  (189 verified, 79% — SIMULATED)
  recall:        OPEN  (85 verified, 78% — SIMULATED)
  warranty:      OPEN  (45 verified, 76% — SIMULATED)
  diagnostic:    OPEN  (63 verified, 77% — SIMULATED)
  tire_service:  OPEN  (92 verified, 79% — SIMULATED)
  All 6 above 75% threshold. All OPEN.
         |
Day 7: Recall campaign hits (regime break)
  40 recall appointments flood the schedule
  These customers behave differently: first-timers, long-lapsed,
  different no-show patterns than regulars
         |
Days 8-14: Recall accuracy drops as new outcomes verify
  Recall accuracy: 78% -> 71% -> 64% (SIMULATED)
  Gate CLOSES after ~18 verified recall outcomes show accuracy below 75%
  The system made automated recall decisions on days 7-10 before
    enough outcomes verified to detect the drop
  All 5 other gates: UNCHANGED (their accuracy didn't drop)
         |
During closed gate (days ~11-21):
  Recall appointments: JM still scores, but actions labeled "unverified"
  Advisor sees the recommendation but makes the call
  Outcomes still verify — the system is learning the new recall patterns
         |
Recovery (days 15-21):
  Recall centroids update from new verified outcomes
  Recall accuracy climbs: 64% -> 70% -> 76% -> 78% (SIMULATED)
  Day 22: recall gate REOPENS — accuracy above 75% with 20+ new verified
         |
Result: recall was advisor-reviewed for ~12 days
  All 5 other categories: uninterrupted throughout
  The system detected the accuracy drop within ~18 verified outcomes
    and pulled the gate
  Zero human intervention required to trigger the pause or the recovery
```

### Security posture

Same as CDK-06: no DMS write access, Fortellis-scoped reads, CDK holds the kill switch. The gate is an additional safety layer: even with API access active, automation scope is bounded by measured accuracy.

---

## 4. Demo Beat

### Setup (0:00–0:25): The steady-state dashboard

On screen: a gate status timeline — 6 horizontal tracks, one per category. All six OPEN for the past 30 days. Each track shows verified count and accuracy (SIMULATED).

Narration: "Six categories. All six gates open — each above the 75% threshold. Maintenance at 84%, recall at 78%. Each earned its gate from verified outcomes at this store. This is steady state."

### Turn 1 (0:25–0:55): The recall hits

On screen: the timeline advances. Day 7: recall appointments spike (a horizontal bar showing volume). Days 8-10: recall accuracy starts dropping — a descending line on the recall track. 78% → 71% → 64%.

Day ~11: the recall track flips to CLOSED. A caption: "Gate CLOSED — recall accuracy below 75% threshold after 18 verified outcomes. Advisor review required."

The other five tracks: unchanged. OPEN. No movement.

Narration: "Honda recall. Day 7, forty appointments flood in. Different customers — first-timers, long-lapsed. By day 11, eighteen verified outcomes show accuracy dropping below threshold. The gate closes itself. Not the advisor. Not the manager. The system measured its own accuracy and pulled back. Maintenance, repair, warranty, diagnostic, tire service — untouched."

### Turn 2 (0:55–1:30): Recovery

On screen: the timeline continues. Days 11-14: recall accuracy flat as centroids learn new patterns. Days 15-21: accuracy climbing — 70%, 76%, 78% (SIMULATED). Day 22: the recall track flips back to OPEN.

A detail panel: "Recall gate closed: day ~11. Reopened: day 22. During closure: 47 appointments scored, advisor-reviewed. Zero automated recall decisions during the closure."

Narration: "About twelve days of advisor review for recall appointments. Forty-seven scored, advisor-reviewed. Zero automated during the closure. Then the centroids adapted to the new recall patterns — not the old ones — and accuracy recovered above threshold. The gate reopened."

### Reveal (1:30–1:50): The question every product exec asks

On screen: a single line of text: "How many verified outcomes before it detects the shift?"

Below: "~18 verified outcomes on this fixture (EX-3, SIMULATED). Detection speed depends on appointment volume and the magnitude of the accuracy drop. The system made automated recall decisions on days 7-10 before enough outcomes verified to detect the drop."

Narration: "The question was 'does the AI know when to stop?' The answer: eighteen verified outcomes on this fixture. The system did act on recall appointments during those first few days — that's the detection lag, and it's measurable. With higher volume, detection is faster. The key: it detected, it pulled back, and it recovered — without anyone configuring a rule."

### Gut-punch (1:50–2:00)

"Every AI vendor says their model is accurate. None of them say what happens when it isn't. This one closes its own gate — per category, per store — and reopens it only when it re-earns the accuracy. That's the trust layer that lets CDK embed AI deeper — not just in scheduling, but anywhere in the DXP where a scored decision meets a verifiable outcome."

---

## 5. Two-Beat Turn

*(Setup silence)* Six tracks, all OPEN. Steady state. The audience sees a system running smoothly. Hold 5 seconds.

*(Reveal)* One track drops and flips to CLOSED. The other five don't move. The flash: **per-category, per-rooftop self-bounding. The system paused one thing and kept everything else running. No human triggered it.**

---

## 6. What Competitors Cannot Do

| Competitor | What they have | CDK's advantage with JM |
|---|---|---|
| **Any ML scheduling vendor** | A trained model with fixed accuracy | No self-bounding mechanism. When input distribution shifts, the model keeps acting at the same scope until a human notices. |
| **Tekion Scheduler AI** | Scheduling optimization | No published conservation gate. No per-category accuracy tracking. No self-pause mechanism. |
| **LLM-based agents** | Natural language reasoning | No verified-outcome feedback loop. No measured accuracy per category. The LLM can't know its own accuracy is dropping — it has no ground truth. |

---

## 7. Evidence Per Claim

| Claim | Source | Status |
|---|---|---|
| Conservation gate bounds automation per category | JM architecture — gate checks after every verification batch | DESIGN PROPERTY |
| Gate detects regime break and closes in ~7 days | EX-3 conservation gate experiment | SIMULATED |
| Other categories stay automated during closure | Gate independence per category | DESIGN PROPERTY |
| Gate reopens after accuracy recovers | EX-3 recovery phase | SIMULATED |
| 0 automated decisions during closure | Gate definition — CLOSED = advisor reviews | DESIGN PROPERTY |
| Detection lag depends on volume | More outcomes = faster feedback | DESIGN PROPERTY |
| No CDK product has a per-category self-bounding mechanism | CDK product docs | No public announcement (inference from published product pages) |

---

## 8. Flags

- **Detection lag of 7 days** is from EX-3 on synthetic data. Real detection lag depends on appointment volume and the magnitude of the accuracy drop. Label as "EX-3 synthetic, actual lag varies."
- **"Zero automated decisions"** is true by definition when the gate is CLOSED, not an accuracy claim. Make this clear — it's a design property, not a measured result.
- **The recall flood scenario** is illustrative. Any regime break (holiday, new service campaign, advisor turnover) would trigger the same mechanism.
- **Gate threshold** is configurable. The demo shows a specific threshold but CDK would set this in the pilot.
- **CDK-06 overlap:** The gate appears in CDK-06 as a supporting beat (gates start CLOSED for the acquired store). CDK-09 uses a DIFFERENT visual — the TIMELINE (category flips over days), not the PANEL (status at one moment). Do not reuse CDK-06's gate visual.
- **Fictional CDK employees:** The stakes section uses a role title, not a name, to avoid false attribution to a real person. Verify no one at CDK holds exactly this title.
- **All accuracy percentages** in this template are tagged SIMULATED.

---

## 9. PW-Claim

- Gate timeline renders 6 horizontal tracks with OPEN/CLOSED status
- Recall track transitions OPEN → CLOSED at the regime break point
- Other 5 tracks remain OPEN throughout
- Recovery shows CLOSED → OPEN transition with accuracy climbing
- Detail panel shows "0 automated decisions during closure"
- Detection lag figure renders with SIMULATED label

---

## 10. Honesty Riders

- All dealer names, accuracy figures, and timelines are fictional/synthetic
- The conservation gate is a design property (bounded automation), not an accuracy claim
- "Zero automated decisions during closure" is true by definition (gate CLOSED = advisor reviews), not a measured accuracy result
- Detection lag (7 days) is from EX-3 synthetic data, labeled as such
- Gate threshold is configurable; the demo shows an illustrative value
- All accuracy percentages labeled SIMULATED
- CDK product names used per public documentation
- No production deployment claimed or implied

---

## 11. CDK Business Case

### Why This Matters to CDK

**For CDK Product:** Every AI feature CDK ships carries the question "what if it's wrong?" The conservation gate is the answer: bounded automation that earns scope from verified outcomes and narrows it when accuracy drops. It's not a feature of one use case — it's a safety layer that applies to any AI-scored decision in the DXP.

**For CDK's stated direction of "disciplined execution and reliable delivery":** The gate is the mechanism that delivers it. "Reliable" means it doesn't degrade silently. "Disciplined" means it narrows scope before the advisor has to notice. This is the trust infrastructure for embedding AI deeper in the DXP.

**For CDK's competitive positioning:** No scheduling vendor, no AI agent platform, and no LLM-based tool publishes a self-bounding mechanism with per-category granularity.

**For the pilot:** The gate makes the pilot bounded. During the detection lag (before enough outcomes verify to trip the gate), the system does act — that's measurable and disclosed. Once the gate trips, the advisor reviews until accuracy recovers. The pilot demonstrates both: the lag, and the recovery.

**Why partner, not build:** The conservation gate represents 18 months of controlled experimentation CDK skips. A 90-day shadow pilot produces a measured result; building internally is a roadmap slot.

---

## 12. Gate Timeline Panel

**30-day view, one rooftop, 6 category tracks:**

| Day | Maintenance | Repair | Recall | Warranty | Diagnostic | Tire Service | Event |
|---|---|---|---|---|---|---|---|
| 1-6 | OPEN (84%) | OPEN (79%) | OPEN (78%) | OPEN (76%) | OPEN (77%) | OPEN (79%) | Steady state — all above 75% threshold |
| 7 | OPEN | OPEN | OPEN (78%) | OPEN | OPEN | OPEN | Recall campaign hits — 40 appointments flood in |
| 8-10 | OPEN | OPEN | OPEN → 71% | OPEN | OPEN | OPEN | Accuracy dropping as new outcomes verify. System still automated. |
| ~11 | OPEN | OPEN | **CLOSED** (64%) | OPEN | OPEN | OPEN | ~18 verified outcomes below threshold → gate closes |
| 12-14 | OPEN | OPEN | CLOSED (learning) | OPEN | OPEN | OPEN | Centroids adapting. Advisor reviews recall. |
| 15-21 | OPEN | OPEN | CLOSED → 70% → 76% → 78% | OPEN | OPEN | OPEN | Accuracy climbing on new patterns |
| 22 | OPEN | OPEN | **OPEN** (78%) | OPEN | OPEN | OPEN | Gate reopens — new recall patterns learned |

All accuracy figures SIMULATED from EX-3 on synthetic regime-break fixtures. The 75% threshold is configurable — CDK sets it in the pilot. Detection lag (~18 verified outcomes, ~4 days on this fixture's volume) and recovery time depend on appointment volume and the magnitude of the distribution shift.

---
---

# SCENARIO 4

# CDK-10 · "What the Month Owes You"

**Class:** SIMULATED · **Duration:** ~2:00 · **Rooms:** Dealer Principal, GM, CFO, CDK Enterprise Sales

---

## 1. Stakes

**Rich Callahan, Dealer Principal, Callahan Automotive (3 rooftops on CDK Dealership Xperience).** Rich runs a tight shop. He knows his absorption rate (87%), his hours-per-RO (2.4), and his effective labor rate ($165). What he can't tell his CFO is what any AI-scored decision produced. The Intelligence Suite tracks revenue, utilization, and customer-pay ROs — but no line connects a specific scored appointment to its verified outcome to a dollar figure. Everything is aggregate. Nothing is traceable. Rich's CFO at every quarterly review: "Show me what the AI decisions bought us. Not 'improved efficiency.' Dollars in, dollars out, by the line."

---

## 2. Technology Gap (BEFORE)

| DXP Workflow Step | CDK Product Today | The Specific Gap |
|---|---|---|
| **Score** | AIVA books. Predictive Service flags. | Each tool produces recommendations. None attaches a receipt to the recommendation that ties it to an outcome. |
| **Act** | Advisor follows the recommendation (or doesn't). | The action is taken. No record linking which recommendation led to which action. |
| **Verify** | DMS records the RO. Customer showed or didn't. Service approved or declined. | The outcome exists in the DMS. It's never matched back to the recommendation that preceded it. |
| **Attribute** | Intelligence Suite tracks aggregate KPIs: hours-per-RO, effective labor rate, customer-pay revenue. | Aggregate. "Revenue is up 3%." No way to attribute dollars to specific AI-scored decisions. |
| **Defend** | Rich tells his CFO "the tools are working." | Assertion, not proof. Rich's CFO wants: "Decision #4,217 on Tuesday scored 'hold_backfill.' The customer no-showed. The backfill walked in and generated RO #89231 for $387. That's what the AI bought you." |

**The gap in one line:** CDK tracks revenue and costs brilliantly. The natural next step: tracing each AI-scored decision to its verified outcome and its dollar impact — so the dealer principal can defend the spend line by line.

---

## 3. Technology Solution Flow (AFTER)

### Integration model

Same co-development model as the scheduling pilot — technology license to CDK, not ISV registration.

### The decision-level ledger

```
JM scores appointment → receipt_id generated
         |
Advisor sees ranked action + receipt_id (tracked by system)
         |
Customer outcome: RO opened (SHOWED) or end-of-day cutoff (NO-SHOW)
         |
JM verifies outcome against receipt_id
         |
Attribution logic (per verified decision):
  IF action was "hold_backfill" AND customer no-showed
     AND backfill walk-in filled the slot
     → attributed_value = walk-in RO value
     → counterfactual = $0 (slot would have been empty)
  IF action was "extra_confirm" AND customer showed
     → attributed_value = $0 (might have shown anyway — requires baseline)
  IF action was "offer_better_slot" AND customer showed at new slot
     → attributed_value = RO value × (1 - baseline_show_probability)
     → counterfactual from holdout group
         |
Monthly ledger:
  Each row: date, receipt_id, category, action, outcome, RO#, attributed $, method
  Bottom line: gross attributed, minus baseline (from holdout), minus scoring cost = net
         |
Surfaced via Intelligence Suite Pro external-data import:
  "Net AI-attributed recovery" alongside hours-per-RO and effective labor rate
```

### The counterfactual baseline (critical for credibility)

The ledger must answer: "would this customer have shown anyway?" Two methods, both visible on screen:

1. **Holdout baseline (strongest):** 10% of appointments are randomly unscored during the pilot. Their show rate is the control. Net attribution = (scored show rate minus holdout show rate) × avg RO value × scored count.
2. **Pre-period baseline (acceptable):** Compare the same store's show rate in the 90 days before JM to the 90 days after. Adjust for seasonality.

The demo labels which method is used. Both are MODELED on synthetic data. Neither is asserted as measured.

### Security posture

Same as CDK-06. The ledger adds no new data flows — it's a view over the same score + verify data, joined to RO values from the DMS.

---

## 4. Demo Beat

### Setup (0:00–0:25): Rich's quarterly review

On screen: a simple P&L view. Three stores. Monthly AI-related spend. Revenue line: up 3%. The CFO's red annotation: "Prove it."

Narration: "Rich Callahan, three stores. Revenue is up 3%. His CFO's question: 'Is the 3% because of the AI decisions, or would it have happened anyway?' Rich can't answer. Everything is aggregate. Nothing is traceable."

### Turn 1 (0:25–0:55): The ledger

On screen: the monthly ledger for one store. 15 rows visible. Each row:

| Date | Receipt | Category | Action | Outcome | RO # | Attributed $ | Method |
|---|---|---|---|---|---|---|---|
| Dec 3 | R-4217 | maintenance | hold_backfill | no-show → walk-in | #89231 | $387 | Backfill filled |
| Dec 3 | R-4218 | repair | extra_confirm | showed | #89234 | $0 | Might have shown |
| Dec 4 | R-4225 | maintenance | offer_better_slot | showed (moved) | #89247 | $96 | Baseline: 65% show at original slot |
| Dec 4 | R-4226 | recall | flag_advisor | no-show | — | -$0.02 | Scoring cost only |
| ... | | | | | | | |

Caption: "Every row traces to an RO number in your DMS. Every dollar has a method."

Narration: "Fifteen decisions. Each one has a receipt, an outcome, an RO number, and a dollar figure with its method. The $387 on row one: a customer no-showed, the system had flagged hold_backfill, a walk-in filled the slot, and RO #89231 is in the DMS. The $0 on row two: the customer showed, but they might have shown anyway — so the attribution is zero. Rich's CFO can verify every line."

### Turn 2 (0:55–1:30): The month-end summary

On screen: a monthly summary card for the store.

- Total appointments: 1,240
- Holdout group: 124 unscored (10% — standard cadence, no JM)
- Scored by JM: 1,116
- Scoring cost: 1,116 × $0.02 = **$22.32**
- Holdout no-show rate: 19% (baseline — what happens without JM)
- Scored no-show rate: 14%
- Delta: **5 percentage points** (the attribution)
- Recovered appointments: 1,116 × 0.05 = **~56**
- Avg RO value: $275
- Gross attributed recovery: 56 × $275 = **$15,400** (MODELED)
- Scoring cost: $22.32
- **Net attributed recovery: $15,378** (MODELED)
- **Method:** holdout IS the baseline. The 5pp delta between holdout and scored groups IS the attribution. No double subtraction.

Side panel: "Holdout group (124 unscored): 19% no-show rate. Scored group (1,116): 14% no-show rate. Delta: 5pp. The $15,400 is the recovery above what would have happened without scoring."

Narration: "One store. One month. Net $15,378 in recovered revenue, after the scoring cost. The method is on screen: 10% holdout, 19% vs 14% no-show rate, the delta times the average RO value. The holdout IS the baseline — no double counting, no adjustments. Rich doesn't tell his CFO 'the AI is working.' He shows him the ledger."

### Reveal (1:30–1:50): The zero-dollar week

On screen: the same ledger view, but for Week 3 in January. One line highlighted: tire_service gate CLOSED after 12 verified outcomes showed a pattern shift. That category attributed **$0**. The other 5 categories attributed **$3,200** (MODELED).

Narration: "And here's Week 3. Tire service accuracy dropped — the gate closed. That category attributed zero dollars. The other five categories: $3,200. A zero-dollar week in one category doesn't erase the others. And the accountable zeros are what make the rest of the ledger defensible."

### Gut-punch (1:50–2:00)

"Every AI vendor claims ROI. None of them hand you a ledger where every line traces to an RO in your DMS, every dollar has a method, and the accountable zeros are on the same page. That's the accountability layer the DXP hasn't had."

---

## 5. Two-Beat Turn

*(Setup silence)* The quarterly P&L: AI spend, revenue up 3%, "Prove it." The audience recognizes their CFO's question. Hold 5 seconds.

*(Reveal)* The ledger opens. Every row has an RO number and a method. The bottom line is net, not gross. And there's a week that claims $0. The flash: **dollar accountability at the decision level, including the accountable zeros.**

---

## 6. What Competitors Cannot Do

| Competitor | What they have | CDK's advantage with JM |
|---|---|---|
| **Any AI scheduling vendor** | Aggregate metrics: "no-show rate improved 5%" | No decision-level traceability. No RO-linked attribution. No counterfactual baseline. |
| **Numa / Kimoby** | Conversion analytics on reminders | Knows which reminders were sent. Can't trace a reminder to an RO outcome to a dollar. |
| **CRM/marketing tools** | Campaign-level attribution | Campaign aggregates, not decision-level. Can't show "this specific scored appointment led to this specific RO." |

---

## 7. Evidence Per Claim

| Claim | Source | Status |
|---|---|---|
| $350–$450 per missed appointment | Kimoby 2025, Cox 2023, AutoAlert 2026 | SOURCED |
| Dealers can't attribute AI spend to specific outcomes | CDK product docs | No public announcement (inference from published product pages) |
| Holdout baseline produces credible attribution | Standard A/B testing methodology | DESIGN PROPERTY |
| Net attributed recovery per store per month | Synthetic ledger on simulated appointments | MODELED |
| The net figure ($15,378) | Modeled from synthetic data | MODELED — lead with method, not the number |
| Zero-dollar weeks exist | Conservation gate design — CLOSED gate = $0 attributed | DESIGN PROPERTY |

---

## 8. Flags

- **Attribution is the hardest claim in the document.** The counterfactual baseline must be visible, the method must be named, and every figure must be labeled MODELED. A CFO who can't verify the method will dismiss the entire ledger.
- **The net figure** will invite scrutiny. Lead with the method (holdout, 5 pp delta, × RO value). The number is the last thing on screen, not the first.
- **10% holdout** means 10% of appointments are unscored — the dealer may resist this. Alternative: pre-period baseline. Both must be offered.
- **"Might have shown anyway"** is the correct attribution for extra_confirm and offer_better_slot. The $0 rows and the baseline adjustment are what make the ledger credible. Do not inflate by counting every showed appointment as attributed.
- **Rich Callahan and Callahan Automotive** are fictional. Verify no real entity uses these names.
- **The ledger view** is a co-development outcome. It requires joining JM's score/verify data with DMS RO values — a step CDK would build in the co-development, not an ISV feature.
- **Arithmetic traces end to end.** 1,240 total - 124 holdout = 1,116 scored. Holdout no-show rate 19%, scored 14%, delta 5pp. 1,116 × 0.05 = ~56 recovered. 56 × $275 = $15,400 gross. Minus $22.32 scoring cost = $15,378 net. The holdout IS the baseline — no double subtraction. The per-row view DETAILS the 56 recovered appointments (which specific ROs). The holdout aggregate VALIDATES the 5pp delta. Two views of the same number, not two methods.

---

## 9. PW-Claim

- Monthly ledger renders with receipt_id, RO#, action, outcome, attributed $, method per row
- Bottom line renders gross, baseline adjustment, scoring cost, net
- Holdout method description renders with show-rate delta
- Zero-dollar week renders with $0 attributed and CLOSED gate status
- Monthly summary card renders with verification rate and net figure
- No customer PII appears in any ledger row (receipt_id, not customer name)

---

## 10. Accountability Riders

- All dealer names, RO numbers, and dollar figures are fictional/synthetic
- Every dollar figure labeled MODELED with attribution method visible
- Net figure derived from MODELED data — lead with method, not number
- Counterfactual baseline (holdout or pre-period) described on screen
- $0 attribution rows and zero-dollar weeks are featured, not hidden
- "Might have shown anyway" language used for ambiguous attributions
- CDK product names used per public documentation
- No production deployment claimed or implied

---

## 11. CDK Business Case

### Why This Matters to CDK

**For CDK Product:** Every AI feature CDK ships faces "prove the ROI" at renewal. The decision-level ledger is the answer: not "efficiency improved" but "here are the ROs, here are the dollars, here's the method." It applies to any AI-scored decision in the DXP, not just no-shows.

**For CDK Enterprise Sales:** The ledger is the renewal defense. "Here's what your AI spend bought you this quarter — by the line, with RO numbers your service director can verify in the DMS." That's a conversation no competitor can have, because no competitor holds both the AI score and the RO.

**For dealer principals:** Rich's CFO stops asking "is the AI working?" and starts asking "which categories should we expand?" The ledger changes the conversation from defending the spend to directing it.

**For the pilot:** The ledger is the pilot's own success metric. 90-day pilot → 90-day ledger → CDK and the dealer both see the same numbers, same method, same accountable zeros.

**Why partner, not build:** The conservation gate represents 18 months of controlled experimentation CDK skips. A 90-day shadow pilot produces a measured result; building internally is a roadmap slot.

---

## 12. Monthly Ledger Summary Panel

**One store, one month:**

| Metric | Value | Method |
|---|---|---|
| Total appointments | 1,240 | Count |
| Holdout (unscored) | 124 (10%) | Random assignment — standard cadence, no JM |
| Scored by JM | 1,116 | 1,240 - 124 |
| Holdout no-show rate | 19% | Baseline (what happens without JM) |
| Scored no-show rate | 14% | JM-scored group |
| Delta | **5 pp** | The attribution — holdout IS the baseline |
| Recovered appointments | ~56 | 1,116 × 0.05 |
| Avg RO value | $275 | Store average |
| Gross attributed recovery | **$15,400** | 56 × $275 |
| Scoring cost | $22.32 | 1,116 × $0.02 |
| **Net attributed recovery** | **$15,378** | Gross - scoring cost |

All figures MODELED from synthetic appointment fixtures. The holdout IS the baseline — the delta between holdout and scored groups IS the attribution. No double subtraction. Per-row view DETAILS the 56 recovered appointments (specific ROs). Holdout aggregate VALIDATES the 5pp delta. Two views, one number.

Week-level breakdown available: tire_service gate CLOSED in Week 3 → that category attributed $0. Other 5 categories attributed $3,200. Accountable zeros are what make the rest defensible.

---
---

# SCENARIO 5

# CDK-11 · "The Cabin Filter She Always Declines"

**Class:** MODELED · **Duration:** ~2:00 · **Rooms:** CDK Predictive Service PM, CDK Engineering, VP Fixed Ops

---

## 1. Stakes

**The Product Manager for Predictive Service, CDK Global** built ML over millions of repair orders that flags components with a high probability of failure before the customer knows. It's one of CDK's most valued Fixed Ops features. The challenge: Predictive Service treats every customer the same. It flags "cabin filter due for replacement" for two customers arriving the same morning — a 2019 Civic with 65,000 miles. Same car, same mileage, same flag. But Lisa Chen approves cabin filter replacements every time (3 of 3 visits). Meanwhile, Dave Marsh has declined filter and wiper recommendations 3 out of 4 times — he only approves work he came in for. The advisor doesn't know this until the conversation is already going. Parts are pre-pulled for both. The presentation is the same for both. When Dave declines, the parts go back to the shelf and the counter labor is wasted. The natural next step for Predictive Service: knowing HOW each customer responds to recommendations — so the advisor and the parts counter are ready for the conversation that's actually going to happen.

**Important guardrail:** Safety-critical recommendations (brake failure, steering, safety recalls) are ALWAYS presented regardless of customer history. JM ranks presentation order and parts preparation for non-safety items only. The advisor always sees every flag. The difference is preparation, not suppression.

---

## 2. Technology Gap (BEFORE)

| DXP Workflow Step | CDK Product Today | The Specific Gap |
|---|---|---|
| **Predict** | **Predictive Service** flags component failure by make/model/year/mileage. ML trained on millions of historical ROs. | Predicts WHAT will fail. Treats every customer's response the same. Doesn't learn from whether the customer accepted or declined the recommendation. (No public announcement; inference from published product pages.) |
| **Prepare** | Parts counter pre-pulls parts for all flagged items. Bay time allocated. | Parts staged for every Predictive Service flag equally. No differentiation by customer acceptance pattern. When customers decline, parts return to shelf. |
| **Present** | Advisor presents the recommendation during the ServiceView walk-around. ServicePricing provides the estimate. | Same presentation for every customer. The advisor has no context on this customer's approval history for this type of work. |
| **Outcome** | DMS records the RO line items — which services were approved, which declined. | The approval/decline outcome exists in the RO. It's never fed back to inform the next presentation for this customer. |
| **Learn** | Predictive Service updates its component-failure models periodically. | The failure model updates. A customer-response model doesn't exist in the published product set. Next time Lisa and Dave arrive with the same flag, the advisor gets the same presentation. |

**The gap in one line:** Predictive Service knows what will fail. The natural next step: learning how each customer responds — so the advisor presents the right recommendation the right way, and parts are staged only for the work that's likely to be approved.

---

## 3. Technology Solution Flow (AFTER)

### Integration model

Same co-development model as the scheduling pilot — technology license to CDK, not ISV registration. This is the second decision type on the same JM engine: acceptance learning alongside no-show scoring.

### How it works

```
Predictive Service flags component (unchanged — cabin filter, wipers, alignment, etc.)
         |
Customer arrives for scheduled appointment
         |
Factor Extraction [CDK-governed data scope]
  Reads via Fortellis APIs:
    - CDK Drive Repair Order API -> customer's prior RO line items
      (which services approved, which declined, by category)
    - Service Pricing API -> estimate for the flagged work
    - Appointment API -> what the customer came in for today
  Computes 6 acceptance factors:
    1. prior_approval_rate    (this customer's approval rate for this service category)
    2. came_in_for_match      (is the flag related to what they booked for?)
    3. estimate_vs_history    (is this estimate above/below their typical approval threshold?)
    4. days_since_last_decline (recency of last declined recommendation)
    5. service_urgency        (Predictive Service's confidence in the failure prediction)
    6. customer_tenure        (visits in the last 2 years — relationship depth)
  X No PII leaves the DXP. Only 6 numbers reach the scoring engine.
  X Safety-critical flags ALWAYS presented regardless of score.
         |
JM scores ($0.02 engine cost per decision, no LLM, no GPU)
  -> Ranked recommendation: present_first | present_with_context |
                            stage_parts_now | hold_parts_until_confirmed
  -> Confidence score + top contributing factor
  -> Conservation gate status per service category (6 categories, OPEN / CLOSED)
         |
Advisor sees Predictive Service flag + JM preparation guidance:
  Lisa Chen (cabin filter): "High approval likelihood. Stage parts.
    Present confidently — she approves filter work every time."
  Dave Marsh (cabin filter): "Low approval likelihood for add-on work.
    Hold parts until confirmed. Lead with his scheduled oil change.
    Present the filter as information, not the opening pitch."
         |
Outcome: RO line items record approved/declined
  [Verified via CDK Drive Repair Order API — per line item]
         |
JM verifies -> centroids update per service category
  Lisa's approval pattern reinforced
  Dave's pattern reinforced — but if Dave approves filters this time,
  the centroid shifts and next visit's recommendation changes
         |
Parts counter sees: stage for Lisa's filter, hold for Dave's
Advisor sees: lead with filter for Lisa, lead with oil change for Dave
```

A scored flag has one executed preparation action. With `present_first`, the advisor leads with the flag in the standard view. With `present_with_context`, the advisor sees the flag alongside relevant approval or decline history. The two parts actions direct the counter to stage the part now or wait for confirmation. Every choice leaves the flag visible.

### Security posture

Same as CDK-06: no DMS write access, Fortellis-scoped reads, CDK holds the kill switch. Additionally: safety-critical recommendations are never affected — JM ranks presentation order and parts preparation for non-safety items only.

### What this is NOT

- **NOT upsell optimization.** JM does not increase the number of recommendations. It ranks which to present first and whether to pre-stage parts.
- **NOT recommendation suppression.** Every Predictive Service flag is shown to the advisor. JM adds preparation context, not filtering.
- **NOT a replacement for Predictive Service.** Predictive Service predicts failures. JM predicts customer response to the recommendation. Two different models, two different questions.

---

## 4. Demo Beat

### Setup (0:00–0:25): Two customers, same flag

On screen: Predictive Service dashboard. Two appointments arriving this morning — both flagged "cabin filter, replacement recommended."

- **Lisa Chen:** 2019 Civic, 65K miles. Cabin filter flagged.
- **Dave Marsh:** 2019 Civic, 64K miles. Cabin filter flagged.

Same car. Same mileage. Same flag. Same parts pre-pulled. Same presentation.

Narration: "Two customers. Same car. Same mileage. Same Predictive Service flag. Today, the advisor gets the same information for both. Parts are pre-pulled for both. The conversation is the same for both. But Lisa and Dave are not the same customer."

### Turn 1 (0:25–0:55): The customer response layer

On screen: the flag splits into two panels. Each shows a **parts-staging card** — not a bar chart, but a practical advisor view:

- **Lisa Chen:**
  - Approval history: 3/3 filter approvals
  - JM preparation: **stage_parts_now**. Confidence: 88% (MODELED).
  - Parts counter: "Cabin filter — staged on cart, bay 3"
  - Advisor note: "She approves filter work. Lead with it."

- **Dave Marsh:**
  - Approval history: 1/4 add-on recommendations approved (the one he approved was bundled with his scheduled service)
  - JM preparation: **hold_parts_until_confirmed**. Confidence: 76% (MODELED).
  - Parts counter: "Cabin filter — hold. Stage oil change parts instead."
  - Advisor note: "He declines add-ons. Present the filter as information. Lead with his oil change."

Caption: "Same flag. Different customers. Different preparation."

Narration: "Lisa approves filter work every time. Dave approves only what he came in for. The advisor knows this before the walk-around starts. Parts are staged for Lisa, held for Dave. When Dave declines — and the history says he probably will — no parts go back to the shelf."

### Turn 2 (0:55–1:30): The outcome that teaches

On screen: end-of-day verification. Two RO panels.

- **Lisa Chen:** RO #91204. Cabin filter approved. Oil change approved. Total: $247. JM verified: CONFIRMED. Centroid: reinforced.
- **Dave Marsh:** RO #91207. Cabin filter **declined**. Oil change approved. Total: $89. JM verified: CONFIRMED (decline is a valid outcome). Centroid: reinforced.

Then: Dave's next visit, 4 months later. Same Predictive Service flag (now wiper blades). JM preparation: **hold_parts_until_confirmed** — his pattern predicts decline for non-scheduled work. The flag is still shown to the advisor; the parts preparation changes.

Narration: "Dave declined the cabin filter. That's not a failure — it's an outcome. The centroid updates. Next time, the system knows: lead with what Dave came in for. Present the add-on as information, not the opening pitch. The advisor still sees every flag. The difference is preparation."

### Reveal (1:30–1:50): The parts counter impact

On screen: a **parts staging summary** for one store, one month. Visual: a shelf diagram showing staged vs returned parts.

- Predictive Service flags issued: 340
- Scored flags: 340. This modeled shelf example executes `stage_parts_now` for ~250 and `hold_parts_until_confirmed` for ~90. In the broader experiment, `present_first` and `present_with_context` describe advisor actions. Count parts from recorded physical movements for each flag, independently of presentation.
- Parts staged and used: 228 (67%)
- Parts staged (baseline, no JM): 340. Used: 228. Returned to shelf: 112 (33%) — baseline period (MODELED)
- Parts staged (with JM): ~250 (JM held ~90 until confirmed). Used: 228. Returned to shelf: ~22 (9% of staged) — JM-scored period (MODELED)
- **Parts returns avoided: ~90 × ~$18 avg restocking labor = ~$1,620/month (MODELED)**
- **Plus: advisor conversation quality — preparation, not guessing**

Narration: "Three hundred forty flags. Before JM, a third of pre-pulled parts went back to the shelf — 112 returns, $18 of counter labor each. With JM, 90 of those pulls never happened — parts held until the customer confirmed. Twenty-two still came back. Same flags. Same recommendations shown. Different preparation — $1,620 in avoided restocking labor, and the advisor walks into every conversation ready."

### Gut-punch (1:50–2:00)

"Predictive Service is one of CDK's strongest features. It knows what will fail. JM adds what it doesn't have yet: which customer will say yes. Same flag, different preparation. The advisor is ready for the conversation that's actually going to happen — and the parts counter stops staging work that won't be approved. That's the second decision type on the same engine."

---

## 5. Two-Beat Turn

*(Setup silence)* Two Predictive Service flags, side by side. Same car, same mileage, same flag. The audience assumes same handling. Hold 5 seconds.

*(Reveal)* Two parts-staging cards split the screen. One says "stage parts, present first." The other says "hold parts, lead with the scheduled work." The flash: **same flag, different customer. The failure prediction is the same. The customer response is not. And only the DMS that holds the approval history can tell you which.**

---

## 6. What Competitors Cannot Do

| Competitor | What they have | CDK's advantage with JM |
|---|---|---|
| **Any aftermarket AI** | Component failure prediction | Sees the vehicle. Doesn't see the customer's per-category approval history. Can't predict customer response. |
| **CRM-based tools** | Customer segmentation, marketing personas | Segments by demographics. Doesn't track per-customer, per-service-category approval rates from verified ROs. |
| **Tekion** | Single-platform with service data | Could build acceptance learning on their platform. CDK's Predictive Service has the deeper failure-prediction model and the larger training corpus from which to learn. |

---

## 7. Evidence Per Claim

| Claim | Source | Status |
|---|---|---|
| Predictive Service does not learn from customer acceptance/decline | CDK Predictive Service product page | No public announcement (inference from published product pages) |
| Customer approval rates vary by individual | Standard observation from service advisor experience | MODELED — needs dealer data to validate |
| Parts return rate baseline (112/340 = 33%) | Industry observation | MODELED — needs dealer data to calibrate |
| Parts staged with JM (~250 of 340, ~22 returned) | Synthetic customer-acceptance simulation | MODELED |
| ~$1,620/month restocking labor savings (~90 avoided × $18) | MODELED from synthetic parts-pull data | MODELED |
| Safety-critical recommendations always presented | JM design constraint | DESIGN PROPERTY |
| Same engine, different decision type | JM architecture — factor set is configurable | DESIGN PROPERTY |

---

## 8. Flags

- **"Predictive Service doesn't learn from acceptance"** is inference from CDK's published product page, not confirmed internal knowledge. Frame as "the natural next step" and label "no public announcement." If Predictive Service already has an acceptance model internally, this scenario loses its premise.
- **Perception risk:** Any scenario that ranks customer recommendations by approval likelihood can be perceived as upsell optimization. The guardrails must be visible and unambiguous: safety-critical always shown, every flag visible, JM affects preparation not content.
- **Parts waste quantification** is entirely MODELED. The 112/340 baseline returns → ~22/250 with JM and ~$1,620/month are illustrative — label heavily. $18 avg restocking labor is a plausible estimate but needs industry sourcing.
- **New factor set required.** The 6 acceptance factors are different from CDK-06's 6 no-show factors. The new acceptance run ranks all four actions, records one executed action per non-safety flag and verifies the matching RO line. Lisa exercises `stage_parts_now` and Dave exercises `hold_parts_until_confirmed`. Include separate presentation cases in the evaluation panel. No existing experiment covers acceptance learning.
- **Customer names are fictional.** Lisa Chen and Dave Marsh — verify no overlap with real CDK customers.
- **This is a second decision type on the same engine.** That's the catalog-level value: JM isn't just no-show scoring. But the experiment evidence is entirely for no-shows. The acceptance-learning claim needs its own experimental backing.
- **Hero example is non-safety (cabin filter, wipers).** This is deliberate — avoids the safety-critical complication. Do not swap to brakes or steering.
- **Visual:** parts-staging card / shelf diagram — NOT the same ranked factor chart as CDK-08.

---

## 9. PW-Claim

- Two Predictive Service flags render for the same component, different customers
- Customer acceptance profiles render with different approval histories
- Parts-staging cards render `stage_parts_now` for Lisa and `hold_parts_until_confirmed` for Dave
- End-of-day verification renders with approved/declined per line item
- Monthly summary renders parts-staging accuracy improvement as a shelf diagram
- Safety-critical flag renders regardless of customer history
- All confidence and accuracy figures labeled MODELED (no acceptance experiment exists yet)

---

## 10. Accountability Riders

- All customer names, vehicle data, RO numbers, and dollar figures are fictional/synthetic
- "Predictive Service doesn't learn from acceptance" framed as "the natural next step" with "no public announcement" label
- Safety-critical recommendations always shown — JM affects preparation, not content
- Parts waste reduction figures labeled MODELED throughout
- This is a SECOND decision type (acceptance, not attendance) — experiment evidence for acceptance learning does not yet exist. All acceptance figures are MODELED on synthetic data.
- CDK product names used per public documentation
- No production deployment claimed or implied
- Framed as relevance and parts readiness, never upsell optimization

---

## 11. CDK Business Case

### Why This Matters to CDK

**For CDK Predictive Service PM:** This extends CDK's most valued Fixed Ops feature without changing it. Predictive Service still predicts failures. JM adds the customer-response layer that makes each flag actionable for the specific customer arriving today. It's a natural evolution, not a pivot.

**For CDK Engineering:** Same JM engine, different factor set, different decision space. Proves the platform thesis: JM isn't a no-show tool, it's a decision-learning engine that works wherever there's a scored recommendation and a verifiable outcome. Component acceptance is the second proof point after scheduling.

**For CDK Product strategy ("system of record → system of intelligence and engagement"):** The DMS holds the richest customer-response data in automotive: years of per-customer, per-service-category approval and decline patterns, verified by RO line items. No CRM, no marketing tool, no aftermarket AI has this data. JM turns it into intelligence the advisor uses at the moment of the conversation.

**For the pilot:** Measure parts-staging accuracy before and after. The metric is tangible (parts returned to shelf), the baseline is in the DMS, and the advisor's experience validates whether the preparation helped. 90 days, one store, one Predictive Service category (cabin filters / wipers / alignment — non-safety items).

**Why partner, not build:** The conservation gate represents 18 months of experimentation in scheduling, scoring, and self-bounding — CDK skips that and applies the same engine to acceptance learning on day one. A 90-day shadow pilot produces a measured result; building internally is a roadmap slot.

---

## 12. Customer Response Comparison Panel

**Two customers, same Predictive Service flag:**

| Dimension | Lisa Chen | Dave Marsh |
|---|---|---|
| Vehicle | 2019 Civic, 65K mi | 2019 Civic, 64K mi |
| Predictive Service flag | Cabin filter — replacement recommended | Cabin filter — replacement recommended |
| Prior approval rate (add-ons) | 100% (3/3 filter/wiper approvals) | 25% (1/4 — the one approved was bundled with scheduled work) |
| JM preparation | stage_parts_now | hold_parts_until_confirmed |
| Confidence | 88% (MODELED) | 76% (MODELED) |
| Top factor | prior_approval_rate (1.00) | prior_approval_rate (0.25) |
| Parts staged | Yes — cabin filter on the cart | No — stage oil change parts instead |
| Advisor preparation | "She approves filter work. Lead with it." | "He declines add-ons. Lead with his scheduled work." |
| Outcome | Approved ($247 RO) | Declined filter, approved oil change ($89 RO) |
| Learning | Centroid reinforced | Centroid reinforced — next visit adjusts preparation |

MODELED on synthetic customer profiles. All acceptance factors, customer histories, confidence scores, and parts figures are illustrative — no acceptance-learning experiment exists yet. Safety-critical recommendations always presented regardless of customer history.
