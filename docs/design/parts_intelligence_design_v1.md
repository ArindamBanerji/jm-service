# RGI Parts Intelligence — Design Document
## December 28, 2026 (v1)

**What:** A standalone interactive demo (`parts_demo.html`) showing 
RGI applied to auto dealership parts procurement — the other half 
of fixed operations.

**Why:** The FixedOps scheduling demo covers advisor workflow 
(appointments, show rates, recall campaigns). Parts procurement is 
the second major cost center in fixed ops. Adding it widens the 
pitch from "scheduling tool" to "fixed-ops intelligence platform."
A CDK exec seeing both sides in one conversation is harder to 
dismiss as single-feature.

**Architecture:** Reuses the JM hosted API (same as JE quickstart). 
No new backend. The demo scores parts orders against the live API, 
verifies outcomes, and shows the learning curve. Conservation gate 
per parts category. Entity memory per supplier.

---

## 1. Domain Research

### Parts Department KPIs (industry standard)

| KPI | What it measures | Typical target |
|---|---|---|
| **Fill rate** | % of parts orders filled from stock on first request | 85-92% |
| **Gross profit margin** | Revenue minus cost of goods, before overhead | 40-48% on customer pay |
| **Inventory turns** | Annual stock sell-through rate | 6-8x for active stock |
| **Days supply** | Inventory coverage at current demand rate | 30-60-90 day bands |
| **Obsolescence rate** | % of inventory aged beyond 12 months | Target under 5% |
| **Sales mix** | Balance of OEM vs aftermarket vs wholesale | Varies by strategy |
| **Special-order cycle time** | Days from customer request to part arrival | 1-3 days target |

Sources: [NADA](https://www.nada.org/media/2403), 
[RevolutionParts](https://revolutionparts.com/blog/top-kpis-every-parts-manager-should-be-measuring),
[DealerRefresh](https://forum.dealerrefresh.com/threads/what-are-the-most-important-kpis-for-a-parts-manager.7426/),
[McKinsey Fixed Ops](https://www.mckinsey.com/industries/automotive-and-assembly/our-insights/optimizing-dealer-profitability-with-a-service-center-tune-up)

### Key Pain Points

1. **Dead stock accumulates silently.** Custom orders never picked up, 
   superseded part numbers, seasonal items. Thousands tied up in 
   obsolete inventory with no systematic scoring of which parts to 
   discount, return, or write off.

2. **Supplier performance is tracked manually.** Fill rates, lead times, 
   and quality return rates live in spreadsheets or not at all. No 
   systematic comparison of aftermarket vs OEM for the same part 
   across a dealer group.

3. **New suppliers get no history.** When a dealer group acquires a 
   store or onboards a new aftermarket supplier, there's no transfer 
   of procurement judgment. Each store starts from scratch.

4. **Parts-to-service disconnect.** The parts department orders based 
   on what it thinks service will need. Service schedules based on 
   what it thinks parts has. No feedback loop connects actual repair 
   order outcomes to parts procurement decisions.

5. **Pricing decisions are gut-based.** Competitive matrix pricing, 
   wholesale discounting, and core charge decisions rely on experience 
   that walks out the door when a parts manager leaves.

### Decision Types (what the scorer evaluates)

| Decision | Actions | When |
|---|---|---|
| **Stock order** | order / reduce / hold | Daily replenishment cycle |
| **Special order** | expedite / standard / decline | Customer request |
| **Supplier select** | supplier-A / supplier-B / OEM | Multi-source available |
| **Obsolescence** | discount / return / write-off / hold | Monthly review |
| **Pricing** | list / competitive / wholesale / fleet | Quote generation |

---

## 2. Domain Vocabulary Mapping (S2P → Parts)

| S2P concept | Parts equivalent |
|---|---|
| Invoice | Parts order / purchase order line |
| Supplier | Parts supplier (OEM, aftermarket, wholesale distributor) |
| Exception | Flagged order (price variance, backorder, quality issue) |
| Category | Parts category (brakes, filters, electrical, body, fluids, tires) |
| Factor | Procurement signal (price variance, lead time, fill rate, quality return rate, margin impact) |
| Action | Order decision (order, review, alternate, hold) |
| Entity | Supplier entity (entity memory per supplier across dealer group) |

### Tensor Design

**Parts tensor: (6, 4, 5) = 120 cells**

- 6 categories: brakes, filters, electrical, body, fluids, tires
- 4 actions: order, review, alternate-source, hold
- 5 factors: price_variance, lead_time, fill_rate, quality_return_rate, margin_impact

Conservation penalty ratio: 4:1 (parts errors are costly — 
wrong part delays a repair, customer waits, bay sits empty)

---

## 3. Demo Architecture (parts_demo.html)

### Design Principles

- **Single HTML file** — self-contained, under 45KB, deploys to HF
- **Live API calls** — scores against the real JM hosted API
- **6 tabs** — mirrors the CDK demo structure
- **Guided tour** — 7 stops, same pattern as cdk_demo.html
- **Entity memory** — shows supplier entity with fleet prior transfer

### Tabs

| Tab | Content | Data source |
|---|---|---|
| **Dashboard** | 6-category parts overview, top flagged orders, conservation status, inventory health | API: gate, mock inventory |
| **Order Triage** | Score a parts order: select part + supplier + quantity → factors → score → confirm | API: score, verify |
| **Supplier Intel** | Supplier comparison view: 2 suppliers side-by-side on same part, entity stats | API: gate (per entity) |
| **Evidence** | Conservation gate per category, decision history, factor contribution | API: gate, jev |
| **Inventory** | Obsolescence candidates, days-supply bands, dead stock flagged for review | Mock data |
| **Performance** | Learning curve (rolling accuracy), JEV delta, monthly procurement value attribution | API: jev |

### Key Demo Scenarios

**Scenario 1: "The Brake Pad Decision" (Order Triage)**
Two suppliers offer the same brake pad. OEM at $42, aftermarket at 
$28. The aftermarket supplier has 94% fill rate but 8% quality 
return rate. The OEM has 99% fill rate and 1% return rate. The 
scorer factors in price variance, fill rate, quality returns, lead 
time, and margin impact. For a customer-pay repair: recommend OEM. 
For fleet maintenance: recommend aftermarket (lower margin 
sensitivity, higher volume).

**Scenario 2: "The New Supplier" (Entity Memory)**
A dealer group acquires Store #7. Store #7 uses a regional 
aftermarket supplier the other 6 stores have never ordered from. 
Entity memory: the new supplier starts from fleet-wide priors 
(average fill rate, average lead time). Within 30 orders, the 
supplier earns its own profile. The demo shows the entity_offset 
climbing from 0 as local evidence accumulates.

**Scenario 3: "Dead Stock Review" (Obsolescence)**
Monthly review: 47 parts flagged with 180+ days supply. The scorer 
evaluates each: discount (high demand elsewhere in group), return 
to supplier (return policy eligible), write off (superseded part 
number), or hold (seasonal — snow tires in September). Conservation 
gate: the "write-off" category gate is closed until 15+ verified 
write-off decisions confirm the scorer's judgment.

**Scenario 4: "The Filter Surge" (Conservation Gate)**
Oil change promotion drives 3x filter demand. The scorer was trained 
on normal demand patterns. Conservation gate closes the "filters" 
category — the population changed. The gate shows: "filters: 
COLLECTING EVIDENCE. 8 verified, need 15 for gate to reopen." 
Other categories stay open. No manual override needed.

**Scenario 5: "Fleet vs Retail Pricing" (Pricing)**
Same part, different customer. Fleet customer gets wholesale minus 
10%. Walk-in gets competitive matrix. The scorer learns which 
pricing tier produces the best margin-adjusted outcome per customer 
type. Entity memory per customer type (fleet, wholesale, retail, 
internal).

### Guided Tour (7 stops)

1. **Welcome** — "Parts Intelligence: every procurement decision 
   scored, verified, compounding"
2. **Dashboard** — 6 category overview, flagged orders count
3. **Score a brake pad order** — live scoring with factor breakdown
4. **Supplier comparison** — OEM vs aftermarket side-by-side
5. **New supplier entity** — fleet prior → local profile
6. **Conservation gate** — filter surge, gate closed, evidence collecting
7. **Performance** — learning curve, JEV delta, procurement value

### Mock Data Fixtures

**12 suppliers:**

| Supplier | Type | Fill rate | Lead time | Quality return | Margin |
|---|---|---|---|---|---|
| OEM-National | OEM | 99% | 2d | 0.8% | 42% |
| OEM-Regional | OEM | 96% | 1d | 1.2% | 40% |
| AutoZone Pro | Aftermarket | 94% | 1d | 3.1% | 52% |
| NAPA Fleet | Aftermarket | 91% | 2d | 2.8% | 48% |
| Dorman Direct | Aftermarket | 88% | 3d | 4.2% | 55% |
| BorgWarner | Specialty | 85% | 5d | 1.5% | 38% |
| LKQ Wholesale | Remanufactured | 82% | 3d | 6.1% | 62% |
| WorldPac | Aftermarket | 93% | 1d | 2.4% | 50% |
| Alliance Parts | Aftermarket | 87% | 2d | 3.8% | 54% |
| Genuine Parts Co | OEM+ | 97% | 2d | 1.0% | 44% |
| Regional Auto | Regional | 78% | 4d | 7.2% | 58% |
| New-Supplier-7 | Unknown | — | — | — | — |

**30 parts orders** (pre-seeded for the demo):
Brake pads, oil filters, alternators, headlight assemblies, 
serpentine belts, cabin filters, spark plugs, CV axles, 
radiator hoses, body panels — spread across 6 categories.

---

## 4. Live API Integration

The demo uses the JM hosted API (same as JE quickstart):

```
Base: https://dlj.dakshineshwari.net/jm
Auth: API key in localStorage (user enters once)

Create space:
  POST /v1/spaces
  categories: [brakes, filters, electrical, body, fluids, tires]
  actions: [order, review, alternate, hold]
  factors: [price_variance, lead_time, fill_rate, quality_return, margin_impact]

Score:
  POST /v1/spaces/{id}/score
  category: "brakes"
  factors: {price_variance: 0.3, lead_time: 0.1, fill_rate: 0.94, ...}

Verify:
  POST /v1/spaces/{id}/verify
  receipt_id, evidence_id, observed_at, executed_action

Gate:
  GET /v1/spaces/{id}/gate

JEV:
  GET /v1/spaces/{id}/jev
```

**Pre-seeding:** On first load, the demo creates a space and runs 
30 score+verify pairs to populate the learning state. Subsequent 
visits reuse the space (ID in localStorage).

---

## 5. Visual Design

- **Accent color:** Steel blue (#4682B4) — parts/industrial feel, 
  distinct from scheduling amber and EB teal
- **Layout:** Same CopilotShell pattern as cdk_demo.html — tabs at 
  top, content below, guided tour overlay
- **Icons:** Wrench, gear, truck, barcode — parts-specific
- **Mobile:** Responsive, same breakpoints as other demos
- **Dark mode:** Supported via CSS tokens (same pattern)

---

## 6. What This Proves to a CDK Exec

| Without Parts Intelligence | With Parts Intelligence |
|---|---|
| "RGI does scheduling" | "RGI does fixed ops" |
| Single cost center | Both cost centers |
| Advisor workflow only | Advisor + parts manager workflow |
| No supplier intelligence | Supplier scoring + entity memory |
| No parts-service connection | Repair order → parts order feedback |

The pitch becomes: "We cover both sides of your fixed operations 
department. Scheduling intelligence for advisors. Parts intelligence 
for procurement. Same conservation law. Same entity memory. 
One platform."

---

## 7. Build Plan

| Step | What | Effort |
|---|---|---|
| 1 | Mock data fixtures (12 suppliers, 30 orders) | 1h |
| 2 | HTML structure — 6 tabs, shell, styling | 2h |
| 3 | API integration — score, verify, gate, JEV | 2h |
| 4 | Supplier comparison view (side-by-side) | 1h |
| 5 | Entity memory panel (new supplier) | 1h |
| 6 | Conservation gate visualization | 1h |
| 7 | Learning curve chart | 30m |
| 8 | Guided tour (7 stops) | 1h |
| 9 | Pre-seed script (30 orders on first load) | 30m |
| 10 | Mobile + dark mode | 30m |
| 11 | PW tests (spot + flow) | 1h |
| **Total** | | **~12h** |

---

## 8. Landing Page & Video Updates

**Landing page (fixedops_landing_v5.html):**
- Add FO-06 scenario: "The Brake Pad Decision"
- Add FO-07 scenario: "The Parts Manager Who Left"
- Add "Parts Intelligence" link to demo
- Update architecture section to show parts flow

**Video brief (fixedops_video_brief_v3.md):**
- Add Scene 6B (45s): Parts procurement scored same way
- Show brake pad decision briefly
- Show supplier comparison briefly
- "Same intelligence, other side of fixed ops"

**CDK landing page (cdk_landing_v16.html):**
- Add CDK-12 scenario referencing parts
- Link to parts_demo.html

---

*Design v1 · Dec 28, 2026*
*Based on S2P tensor (5,5,7)=175, adapted to parts (6,4,5)=120*
*Industry research: NADA, McKinsey, RevolutionParts, DealerRefresh*
