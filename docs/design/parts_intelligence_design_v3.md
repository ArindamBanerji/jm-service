# Parts Intelligence | Design v3

**Decision for implementation · 28 December 2026 · U.S. franchised dealer groups**

At 7:05 Monday, three repair orders need rotors. The counter has three prices. The useful answer is which truck to promise to the technician, which receipts support that promise and who reviews the order if the evidence is thin.

Parts Intelligence runs on the S2P backend (port 8002). The S2P copilot was built for enterprise procurement, including invoices and supplier decisions. Dealership parts procurement specializes that domain. The CDK scheduling page supplies the appointment and bay promise. The parts page obtains recommendations and evidence from the running service. The dealer owns the PO and books the receipt in its DMS.

`jm-service/experiments/cdk/parts_demo.html → S2P FastAPI :8002 /api/parts/* → parts-configured CompoundingScorer / ProfileScorer → S2P graph storage`

The page ships as one HTML asset. S2P owns fixtures, eligibility, scoring, evidence, local entity history, gate transitions and projections. A disconnected page can show navigation, an unavailable state and Retry. The data is synthetic dealership activity processed through the actual scorer and storage. Mark financial scenarios **MODELED**, record the fixture version and distinguish a posted fixture transaction from a forecast. Sections 1, 2 and 4 retain the research and dealership stories from v2.

## 1. What a dealer can buy today

| Platform | Documented workflow and pain it addresses | Question for the RGI pilot that the reviewed material leaves open |
|---|---|---|
| CDK Global / Drive | OEM-specific stock replenishment integrations exist. Fortellis exposes parts-sales history and open/closed sales updates. Parts Delivery Management scans pick, verification and staging. [OEM example](https://www.cdkglobal.com/media-center/cdk-global-achieves-dealer-management-system-certification-bmw-group-canada) · [Parts APIs](https://www2.cdkglobal.com/api-solutions-parts) · [Delivery](https://www.cdkglobal.com/fixed-ops/parts/parts-delivery) | Which eligible supplier should this store use for this RO, with what local evidence, and did the verified outcome change its next recommendation? |
| Reynolds & Reynolds | ERA-IGNITE Parts Inquiry brings price, availability and bin location into the counter workflow and can import an OEM catalog. [Parts Inquiry](https://www.reyrey.com/resources/blog/system-tips-era-ignite-parts-inquiry-window) | Can a buyer see the source recommendation change for two different customer promises? |
| Tekion | Publishes OEM-specific parts inventory and stock-order interfaces. Its T1 AI spans parts, service and other dealership functions. [OEM interfaces](https://tekion.com/oem-partners) · [T1](https://tekion.com/t1) | Can the group inspect a category's verified support, abstention and paired learned-versus-cold results for supplier decisions? |
| Cox Automotive / Dealertrack DMS | Special orders carry promise dates, deposits, shipping method and freight cost. Receipt flows through to sale on a parts invoice or RO. [Special Order Parts process](https://us.dealertrack.com/wp-content/uploads/sites/2/2024/07/Gear-Up-for-Growth_Sesson-1_Special-Order-Parts-Process_One-Sheet.pdf) | Which expedite premium is justified by the probability of keeping the bay promise? |
| DealerSocket / Solera and Auto/Mate | One product family. DealerSocket CRM connects customer activity. DMS by Solera, formerly Auto/Mate, tracks multi-location parts sales, inventory and ordering. Its Parts Module handles supersessions, partial special-order receipts and core billing. [Solera](https://www.dealer.solera.com/products/dealersocket/auto-mate/) · [Parts Module](https://automate.com/dms/service/parts-module/) | Which outstanding cores merit a call today, and which credits actually posted after the call? |
| PBS Systems | v10 SOPM tracks special orders, upcoming services, stock levels and cross-dealership movements. Its reports include supplier performance. [PBS Parts](https://www.pbssystems.com/parts) | Which supplier's recent deterioration merits changing today's decision despite its good long-run average? |
| Autosoft | Parts inventory, selling and OEM integration. Its published Ford interface generates an order file and receives parts into inventory. [Parts platform](https://autosoftdms.com/platform/parts/) · [Ford interface](https://autosoftdms.com/wp-content/uploads/2022/03/q4_2019_ford_integration_one_sheet_v1-2.pdf) | Can the buyer compare a policy-eligible alternate before transmitting the order and trace the result back to the advice? |
| PartsEdge | Tunes DMS inventory management and measures productive, excess and obsolete stock. Publishes dollar results for individual stores. [Client results](https://www.partsedge.com/success-stories) | Can a director inspect the subsequent credit, sale or reversal for each proposed disposition and reuse that experience on the next item? |
| RevolutionParts | Digital storefront, wholesale customer pricing, online availability and local delivery. [Wholesale workflow](https://www.revolutionparts.com/blog/use-local-delivery-to-boost-your-wholesale-business/) | Which volume tier produces the desired *realized* account margin after credits, freight and actual volume? |
| OEConnection (OEC), CollisionLink and RepairLink | CollisionLink supports collision OE sourcing and manufacturer pricing programs. RepairLink supports mechanical OEM parts ordering between shops and dealers. [OEC programs](https://oeconnection.com/manufacturers/) · [RepairLink](https://oeconnection.com/products/repairlink-shop/) | Which cross-brand source is eligible for this pay type, and what comparable jobs support it? |
| PartsTrader / Orderly | Competitive supplier quotes, delivery and policy filters are established capabilities. Orderly adds AI-assisted selection and follows orders to reconciliation. [Marketplace workflow](https://www.partstrader.com/getting-started-with-partstrader/) · [Repairer Driven News, Dec 2025](https://www.repairerdrivennews.com/2025/12/10/partstrader-launches-ai-platform-to-manage-parts-ordering/) | Can the parts director trace store-specific learning and an evidence gate across mechanical service, inventory dispositions, core returns and fleet pricing? |
| ClearOps | Retail Inventory Management forecasts intermittent demand and generates draft orders across OEM/dealer networks. [Spare parts planning](https://www.clearops.com/solutions/retail-inventory-management) | Given an already predicted shortage, which source and commitment should this rooftop approve? |

**Positioning.** In the public material reviewed, no provider documents the *combination* of scoring these procurement choices, learning from receipt-linked outcomes, sharing that knowledge across a dealer group, and showing when each receiving store has earned enough local evidence to act. This is a bounded competitive finding. A buyer can challenge it by asking each vendor to demonstrate scenarios 2, 4 and 7 on the same order history. Forecasting, AI recommendations, cross-store stock lookup and automated ordering already exist. Recent industry coverage explicitly puts SKU/store forecasting, predictive stocking and dead-stock prediction in the aftermarket AI landscape. [Messe Frankfurt industry overview](https://automotive.messefrankfurt.com/content/dam/messefrankfurt-redaktion/automotive/documents/exl/fs-ai-in-the-global-automotive-aftermarket.pdf) · [Orderly launch coverage](https://www.repairerdrivennews.com/2025/12/10/partstrader-launches-ai-platform-to-manage-parts-ordering/)

## 2. Benchmark card for the demo

| Measure | Published reference | How the demo uses it |
|---|---|---|
| First-time and same-day fill | NADA's successful 20 Group comparison uses 90% first-time, 95% same-day. | Counter first-fill is demand lines filled immediately from stock / requested lines, including lost sales. Supplier fill measures PO lines received in full on first shipment / lines ordered. On-time delivery is a third measure. [NADA Parts Checkup](https://www.nada.org/media/3096/download?inline=) |
| Turns and margin | The same comparison gives 6–8 gross turns, 4–6 true turns and 38% overall parts gross before gross transfer. | Use cost of sales / average inventory at cost for gross turns. True turns adjust for outside purchases. Use (net sales − cost) / net sales for margin. Display fixture targets of 40–48% customer-pay, 25–30% wholesale and 20–25% internal as group policies. [NADA Parts Checkup](https://www.nada.org/media/3096/download?inline=) |
| Store scale and bay time | NADA Data 2025 gives $572,382 average parts inventory, 16,252 ROs per dealership and $186 average customer mechanical labor rate. | Base the five-store model on inventory at cost. A labor hour is potential billable capacity. Cash or gross requires actual backfill and its contribution margin. [NADA Data 2025, pp. 11–12](https://www.nada.org/index.php/media/4695/download?inline=) |
| Obsolescence by inventory size | At North Bay Ford, $152,022 obsolete / $403,022 total = 37.7% at entry. At Sames Laredo Chevrolet, $214,361 was 15.2% of inventory, implying about $1.41M total. Both are vendor-reported dealership cases. | No representative national size-stratified rate was located. These are two observations at different sizes. Compare pilots by inventory-at-cost bands, franchise and same aging definition. Use 5–8% managed and 12–15% stressed as *scenario settings*. NADA's high-performing guide aims for 0% over 12 months. [North Bay Ford](https://www.partsedge.com/blog/north-bay-ford-reduces-obsolete-inventory-by-57115) · [Sames Laredo](https://www.partsedge.com/blog/sames-laredo-chevrolet-reduces-idle-inventory-by-137900) · [NADA](https://www.nada.org/media/3096/download?inline=) |
| SKU price anchors | 2019 Camry front OE kits listed at $74.93–$84.83 depending on application. Power Stop front 17-2076 listed at $41.99. Toyota Salinas lists oil filter 90915-YZZN1 at $5.50. A reman MPA 11109 lists at $322.49 including $120 deposit, hence $202.49 net of core. | Public asking prices are timestamped research anchors, not wholesale quotes. In the fixture allow pad sets $25–$85, filters $5–$18 and alternators $180–$450 before core. Confirm axle, VIN/application, kit contents and freight before comparison. [OE pads](https://www.toyotapartsdeal.com/oem-2019-toyota-camry-brake_pad_set.html) · [Aftermarket pads](https://www.partsgeek.com/pfsvm5n-toyota-camry-brake-pad-set.html) · [Filter](https://autoparts.toyotasalinas.com/products/product/filter-s-a-oil-90915yzzn1) · [Alternator](https://www.finditparts.com/products/9934267/mpa-electrical-11109) |

## 3. Parts decision contract and S2P implementation map

**Data contract.** A category is the part family. The issued action is one of `order`, `review`, `alternate`, `hold`. A disposition, core chase or fleet quote is a named business proposal carried on the decision. The action accepts, asks for review, selects an eligible alternative or defers that proposal. Capture both proposal and action on the receipt. The 4:1 penalty is the demonstration's asymmetric cost assumption. It is independent of the buyer's eligibility policy.

| Factor | Comparison shown to the buyer | Input orientation (1 means greater concern) |
|---|---|---|
| `price_variance` | Landed quote against a like-for-like group reference | Clip positive premium / 50% premium to [0,1] |
| `lead_time` | Promised receipt against hours remaining to required-by | Clip promised lead hours / max(1, hours available) to [0,1] |
| `fill_rate` | Received-in-full lines with denominator and freshness | 1 − supplier first-shipment fill |
| `quality_return` | Mature, attributable quality returns / comparable units received | Clip return rate / 10% to [0,1] |
| `margin_impact` | Shortfall versus the selected channel's gross floor | Clip positive shortfall / 20 percentage points to [0,1] |

Keep raw units beside normalized inputs. An unobserved supplier gets a labeled reference estimate with sample size zero. Missing fitment, authorization or a usable quote sends the order to review. Policy removes ineligible choices before scoring. Customer type changes contract price, required-by time and allowable rework cost, hence the comparison and inputs. The two leading factors below are expected decision drivers, not fabricated server feature weights.

The raw rate in the supplier feed is `quality_return_rate`. The S2P adapter converts it once to the normalized `quality_return` axis. All five input axes point toward greater concern. Store raw values, units, reference date, comparable sample sizes and transform version on the decision. Rank eligible quotes by expected landed plus modeled late/return cost with supplier ID breaking ties. Quote previews are read-only. Issue a single decision for the proposed choice. A missing eligible alternate yields buyer review with the policy reason and original scorer output preserved.

### What exists in the checkout and what P0 changes

Paths starting `backend/` and `data/` below are relative to `s2p-copilot/`. SDK paths are relative to `copilot-sdk/`. **Reuse** means the implementation is already generic. **Configure** means instantiate it for parts. **New** includes small extensions to invoice-specific dependencies.

| Existing source or component | Parts equivalent | Implementation decision |
|---|---|---|
| `backend/app/main.py`, especially `build_s2p_scorer` and router registration | Same FastAPI app, port 8002, CORS and graph provider | **Reuse + new wiring.** Mount parts and preview routers, inject a separate parts runtime. Keep the invoice scorer, global providers and routes bound to S2P. |
| `backend/app/domains/s2p/config.py::S2PDomainConfig` | `backend/app/domains/parts/config.py::PartsIntelligenceConfig` | **New config, existing pattern.** Mirror category/action/factor lists and index methods, initial/profile centroid loaders, sigma and calibration accessors. Validate fixture dimensions during initialization. |
| Five invoice categories: price variance, quantity mismatch, duplicate risk, contract gap, format compliance | Ordered axis: brakes, filters, electrical, body, fluids, tires | **Configure.** Use stable lowercase keys in fixtures, requests, receipts and gate rows. |
| Five invoice actions, including protected `auto_approve` | Ordered axis: order, review, alternate, hold | **Configure.** Protect `order` in the parts controller. All four go through buyer review where policy requires it. |
| Invoice factor list including `environmental_risk` | Ordered axis: price_variance, lead_time, fill_rate, quality_return, margin_impact | **Configure.** Current source and fixtures are 5×5×8. The earlier 5×5×7 description predates the eighth factor. Parts has 24 category/action vectors of length five, or 120 scalar values. |
| `backend/app/main.py::build_s2p_scorer`; `copilot_sdk/scoring/scorer.py::CompoundingScorer` wraps GAE `ProfileScorer` | Parts preset, scorer and immutable starting centroids | **Reuse scoring math + configure.** Supply a parts DomainPreset, matching calibration, 4:1 penalty, graph and reward mapping. Bootstrap/recover through the SDK scorer lifecycle. Keep the original prior for paired comparison. |
| Legacy DecisionStore reference; current SDK scorer accepts `GraphStore` | Parts decision, outcome, projection and replay storage | **Reuse graph protocol + configure.** Use a parts graph provider bound to its authorized scope. The SDK's `docs/decisionstore_migration_design_v2.md` records the migration. Production requires matching preset and storage domain. |
| `backend/app/routers/s2p.py` score, outcome and supplier update paths; `copilot_sdk/backend/scoring_router.py::create_scoring_router` | Issued order and verified receipt handlers | **New thin parts router.** Reuse scorer issue/learn primitives and their governed-write behavior. Replace invoice request, reward, history and supplier extraction with parts contracts. Preserve actual executed action on overrides. |
| `backend/app/routers/s2p_preview.py` queue, conservation, suppliers, compounding, config | Dashboard, order detail, suppliers, inventory, evidence and performance reads | **New parts projections.** Follow router/provider pattern. GETs read graph and fixture catalog without generating decisions, observations or learning writes. |
| `backend/app/framework/composite_gate.py::CompositeDiscriminant` | Optional promotion of an eligible parts choice | **Configure + small extension.** Pass parts actions and protected action, inject category thresholds and isolate mutable freeze/force-review controls. Its invoice confidence, margin and 50-prior maturity checks determine auto-approval eligibility. Keep explicit buyer approval throughout the demo. |
| `backend/app/framework/intervention_controls.py::ConservationStateMachine`, `InterventionControls`; `copilot_sdk/backend/conservation_router.py::create_conservation_router` | Parts learning control and per-category gate projection | **Reuse transitions + new domain binding.** CSM currently validates the invoice action set and defaults to 5:1. Parameterize accepted actions, protected action and penalty, preserving invoice defaults. Inject a parts-scoped conservation provider/state into projections and the learning path. |
| `backend/app/framework/audit.py`, shared `LedgerEntry` and `OutcomeEntry` | Linked PO/receipt evidence | **Reuse ledger types and integrity checks + scoped writer.** Current helpers use a configured global graph/domain and can substitute the issued action for the actual action. Inject parts store/domain and record both independently. Resume unsealed writes using the existing pending-marker pattern. |
| `backend/app/services/supplier_profile_accumulator.py`, `supplier_profile_provider.py` | Supplier/application memory and group comparison | **Reuse event/projection pattern + new parts fields.** Derive fill, lateness, mature returns and local offset from deduplicated receipt lines. Rebuild projections from graph events on restart. Extend projections for SKU and fleet-account decisions where the stories require them. |
| `data/synthetic_invoices.json` (50 invoices) | `data/parts_orders.json` | **New fixture.** Thirty seed orders, SKU catalog, independent outcome manifest and labeled historical cohorts. |
| `data/s2p_demo_suppliers.json` (10 profiles) | `data/parts_suppliers.json` | **New fixture.** Twelve named suppliers and dated group observations with source rooftops and denominators. |
| `data/s2p_initial_centroids.json` (25 vectors) | `data/parts_initial_centroids.json` | **New fixture.** Key below category then action, each with five finite normalized coordinates in declared order. |
| Inventory aging and core credits | `data/parts_inventory.json`, `data/parts_cores.json` | **New fixtures and projections.** Reconcile 340 aging lines at $47,000 cost and 23 distinct outstanding cores at $120 each. |

The requested paths `backend/app/domains/s2p/scorer.py`, `copilot_sdk/scoring/compounding.py` and `copilot_sdk/scoring/storage.py` are absent in these checkouts. A connected Drive search also returned no matching source files. The factory, wrapper and graph contract above are the implementation references.

### Evidence and state boundaries

Use a server-authorized demo instance and rooftop for every request. Persist domain, instance, rooftop, fixture version, PO/RO line revision and decision ID with writes. The same scope must select the live centroids, CSM, entity counts, caches and ledger head on reads. Where a production graph provider cannot partition scorer state within the parts domain, provision isolated authorized instances. A client-supplied store selector alone cannot establish an evidence boundary. Group comparison exposes authorized aggregate priors with donor dates/counts. The destination starts with zero local finals.

Issue scores with the factors and supplier history available at issue time. A mature independent receipt links the actual action, quality and source evidence. Freeze the issued and cold predictions together before either can see that receipt. A parts category can learn only after its local support floor (demo setting: 20 distinct mature finals), a passing 4:1 conservation evaluation, GREEN learning state and clearance of manual freezes. Return actual counts, threshold, state and reason. A closed category keeps scoring and accumulating final evidence. Persist outcome independently of centroid mutation. Apply at most one update per final. A watch on changing demand alerts the buyer without changing the gate by itself. Composite auto-approval eligibility, permission to learn, and the buyer's final PO authorization are separate fields.

Entity memory is a backend read-time input. For comparable mature quality observations, shrink the local deviation from the labeled group reference with weight n/(n+5). Return reference, count, observed offset and adjusted inputs. Ten observations give 10/15 weight, zero gives zero. Evaluate fill and lead-time deterioration from dated PO lines separately. Donor evidence never increments a local count. Test that a new final changes a subsequent score input and survives restart.

## 4. The nine counter stories

Each card opens with the actual part or order line. Its footer links to the buyer's decision receipt and the document that could verify it. Names below identify fictional roles at the fictional Meridian Dealer Group.

### 1. The brake pad decision | Order Triage

**Persona.** Ana Ruiz, Toyota back-counter lead, quotes the same front axle set for a retail waiter and a fleet PM ticket.

**Today (pain).** Ana matches the VIN and brake package in the EPC, opens ERA-IGNITE Parts Inquiry for bin and list, then calls her jobber. She writes the second price on the RO printout. The fleet price matrix has no field for the last batch's comeback experience.

**The moment.** Two calls arrive before the morning shuttle leaves. Both jobs permit the aftermarket kit. One customer needs a same-day retail repair; the fleet can swap in a spare van.

**What RGI does.** Toggle pay type on the same qualified alternatives. The receipt compares fictional delivered costs of $72 OE and $48 aftermarket, supplier fill of 99%/94% and mature quality returns of 1%/8%. **Quality return and margin impact** dominate. At modeled comeback costs of $500 retail and $120 fleet, expected costs are $77/$88 retail and $73.20/$57.60 fleet. Ana sees why the cheaper box loses the retail job and wins the fleet job. Supplier memory supplies quality observations by application; the RO supplies channel economics. Open brakes gate permits a proposal. Missing fitment or insufficient local evidence sends either case to Ana.

**The outcome.** Modeled exposure falls $11 on the retail line and $15.60 on the fleet line versus the other eligible choice. Show the posted invoice, actual returns and maturity date before assigning realized margin. The price spread is grounded in real front-kit listings of $74.93 OE and $41.99 aftermarket. [OE listing](https://www.toyotapartsdeal.com/oem-2019-toyota-camry-brake_pad_set.html) · [Aftermarket listing](https://www.partsgeek.com/pfsvm5n-toyota-camry-brake-pad-set.html)

**Competitive gap.** Reynolds documents price and availability lookup. The additional demonstration is the pay-type switch with an inspectable supplier history, expected-cost calculation and later outcome. [ERA-IGNITE Parts Inquiry](https://www.reyrey.com/resources/blog/system-tips-era-ignite-parts-inquiry-window)

### 2. The new store acquisition | Supplier Intel

**Persona.** Leon Warren, integration parts director, hands Priya Shah the keys to the acquired store's parts department.

**Today (pain).** Priya inherits vendor codes, an open-PO list and a sales-history file. Leon calls other rooftops to match the local distributor's trading name to their vendor master. Nobody can tell her whether quoted next-day service applies to her delivery route.

**The moment.** On day one the acquired store, identified in the DMS as **Store #7**, needs four electrical specials. The group has seven incumbent donor rooftops. “#7” is the acquired store's retained location code; the comparison drawer lists the seven distinct donors and excludes the destination.

**What RGI does.** Present a read-only, group-authorized supplier prior with donor count, geography, franchise and observation dates. **Fill and lead time** dominate. Priya sees scored options immediately, including an established distributor and a new local vendor with zero observations. Keep group reference and local entity offset in separate columns. At zero local history the local offset is zero. Ten quality observations yield a local shrinkage weight of 10/15. The destination's electrical gate starts closed. Priya can accept a reviewed order while it qualifies. This transfers judgment as context; it neither copies centroids into production nor inherits a donor's open gate.

**The outcome.** Four comparable specials routed without a modeled $30 emergency premium would avoid $120. Measure actual freight on receiving invoices. NADA's order-mix comparison puts special orders at 15% and critical unit-down orders at 5%, a reason to distinguish the two at onboarding. [NADA Parts Checkup](https://www.nada.org/media/3096/download?inline=)

**Competitive gap.** Solera documents multi-location inventory and ordering. The new-store test is whether the user can inspect donor evidence, a cold local profile and independent local qualification on the first morning. [DMS by Solera](https://www.dealer.solera.com/products/dealersocket/auto-mate/)

### 3. The Monday morning stockout | Dashboard → Order Triage

**Persona.** Marisol Vega, opening parts manager, answers the service dispatcher's first call.

**Today (pain).** Marisol checks the rotor bin, unposted weekend issues, special-order shelf and open POs. She calls the PDC, the local jobber and the wholesale counter across town, then phones dispatch with a revised promise for each bay.

**The moment.** Saturday consumed the last six front rotors. At 7:05 Monday three released ROs each need a pair. No inbound order covers the shortfall.

**What RGI does.** The overnight run nets on-hand, committed quantities and confirmed inbound against booked jobs. Open the already-scored three-option comparison: PDC tomorrow at $51 each, local jobber by 9:00 at $54 plus $18 courier, wholesaler by noon at $50. **Lead time and fill** dominate. The local jobber has the strongest eligible first-delivery history on this morning route. One shortage has one issued recommendation with three attached quotes. Open brakes gate offers expedite for review; a stale ETA, closed gate or duplicate incoming PO holds it for dispatch.

**The outcome.** The jobber costs $36 more than PDC for six. If three bays each recover half an hour, gross billable capacity is $279 at NADA's $186 rate. At 50% backfill and 60% contribution the modeled gain is $47.70 after the premium. A dispatcher who cannot refill the time sees a $36 extra cost. Verify supplier receipt **and** billed RO time. [NADA Data 2025](https://www.nada.org/index.php/media/4695/download?inline=)

**Competitive gap.** PBS already checks upcoming service needs and tracks shortages. Here the buyer sees the costed choice among three sources, and dispatch can verify whether paying the premium bought any productive time. [PBS Parts](https://www.pbssystems.com/parts)

### 4. The supplier who started cutting corners | Supplier Intel → Evidence

**Persona.** Caleb Ross, regional buyer, reviews the weekly shortage list for the electrical counter.

**Today (pain).** Caleb compares the vendor's invoice count to a monthly spreadsheet. A partial delivery eventually invoices in full. That hides the short shipment that forced the counter to chase the missing unit.

**The moment.** Receipt of the fifteenth PO from fictional supplier Copperline completes the review sample. The prior comparable period filled 38/40 lines on first shipment (95%). The new fifteen POs filled 41/50 (82%).

**What RGI does.** **Fill and lead time** dominate. Show both denominators and recent quality-bearing supplier observations. The adapter raises a watch when 15 distinct POs are observed and comparable line fill falls at least 10 percentage points. An order-level quality signal can also feed Entity Memory; its lifetime shrinkage offset and native step-change output remain visible separately. The specific order-15 trigger belongs to the demo watch rule. Nine missed lines are no longer buried in a cumulative mean. Show the alternate supplier and a review task. A watch alone cannot close the electrical gate. Even with an open gate, unresolved receipt discrepancies require Caleb's review.

**The outcome.** On the next 50 lines, a 95%-fill alternate implies 6.5 fewer short lines in expectation. At $24 recovery cost per short and $1.20 premium per line, modeled net avoidance is $96. NADA's 95% same-day **counter** target provides a service benchmark; both supplier rates and the cost comparison are fixture data. [NADA Parts Checkup](https://www.nada.org/media/3096/download?inline=)

**Competitive gap.** PBS already offers supplier performance reports. Caleb's test is whether an identified receipt changes the recommendation, records his alternate, and then tests it against subsequent receipts. [PBS reporting](https://www.pbssystems.com/parts)

### 5. The $47,000 dead stock problem | Inventory

**Persona.** Denise Kim, group inventory controller, signs the month-end return request with the parts manager.

**Today (pain).** Denise exports the DMS aging report, checks supersessions in the EPC, matches invoice dates to the vendor's return allowance, and emails sister stores an Excel list. “Days supply” and “months since last sale” occupy different columns. A superseded SKU can still fit an older vehicle.

**The moment.** The report flags 340 part numbers with at least 180 days of forward supply, carrying $47,000 at cost. This is the excess-review pool. The >12-month no-sale balance is reported separately.

**What RGI does.** Score a proposed disposition for each line against its parts-category gate. **Margin impact and price variance** dominate net recovery after freight, restock fees and discount. SKU memory contributes past sales/returns for that fitment and season. Route 140 lines/$20,000 to eligible vendor return, 80/$10,000 to discount against confirmed demand elsewhere in the group, 50/$7,000 to controller write-off review after supersession and fitment checks, and 70/$10,000 to seasonal hold. Show four proposal labels mapped to the four-action contract. Closed category, unknown eligibility or unconfirmed successor fit goes to review. Every write-off requires controller approval.

**The outcome.** At 85% vendor recovery, posted credits could be $17,000. At 76% of cost, external sell-through of the discount pool could yield $7,600. An interstore move alone earns zero group cash. Write-offs recognize a $7,000 loss; the seasonal $10,000 stays on hand. The scale is credible: PartsEdge reports a $57,115 obsolete-stock reduction at North Bay Ford. Its case result and the demo's $24,600 potential proceeds appear under separate labels. [North Bay Ford case](https://www.partsedge.com/blog/north-bay-ford-reduces-obsolete-inventory-by-57115)

**Competitive gap.** PartsEdge already reduces obsolescence. The demonstration adds a decision receipt for each line and changes future advice only after a credit memo, external sale, approved disposal or seasonal outcome. [PartsEdge case library](https://www.partsedge.com/success-stories)

### 6. The OEM portal order | Order Triage

**Persona.** Devon Brooks, GM wholesale counter specialist, prepares a customer-pay order and a warranty order for the same fitment.

**Today (pain).** Devon pulls up GM Parts Direct for a public OE quote, checks the VIN-specific catalog, then prepares the actual dealer PO for Parts Workbench. On Ford and Toyota jobs, the store's approved DMS/OEM interface fulfills that last step. The RO pay type and vendor return policy often live on separate screens.

**The moment.** A $70 OE line is staged for transmission. Before submission an approved alternate quotes $42 delivered. A second RO is coded warranty.

**What RGI does.** Check application, approved equivalence and pay type before price. **Price variance and quality returns** dominate. For the synthetic customer-pay example, comparable group jobs show 2 quality returns / 200 matured installations for each supplier. Show “same observed return rate in this sample” with counts; engineering equivalence requires the independent fitment/approval record. The 40%-lower eligible quote appears only with adequate comparable support and an open local gate. For a warranty-coded job, enforce the demo's OEM-only policy, show the reason and suppress the alternate even with an open gate. Supplier memory never overrides eligibility.

**The outcome.** $28 per eligible line × 10 = $280 modeled landed-cost saving if receipts settle at quote with equivalent service. Warranty substitution saving is $0. A real $41.99 aftermarket front set establishes a price reference; neither quote represents a GM dealer contract. [Aftermarket listing](https://www.partsgeek.com/pfsvm5n-toyota-camry-brake-pad-set.html) · [GM ordering interface](https://download.autosoft-asi.com/instructions/GM/ASIPWB.pdf)

**Competitive gap.** OEC already connects OEM orders and pricing programs. Devon's comparison adds an eligible alternative outside that channel, the group outcome denominator and an explicit reason a cheaper quote disappears on a warranty RO. [OEC manufacturer programs](https://oeconnection.com/manufacturers/)

### 7. The core exchange leak | Inventory → Evidence

**Persona.** Elena Ortiz, warranty and core clerk, reconciles the reman rack to accounts payable on Thursdays.

**Today (pain).** The DMS billed the clean core. Elena still has to match the tagged dirty unit, return authorization, carrier manifest and supplier credit memo. Someone marked “sent” in the core spreadsheet. AP has no matching credit.

**The moment.** Twenty-three alternator cores are outstanding at $120 each. Fourteen days after issue is the group's intervention point; each supplier's actual credit deadline is stored separately.

**What RGI does.** One core ID per physical unit, linked to its exchange SKU, PO and RO. Part/supplier history estimates recoverability from comparable resolved cores. For the displayed likelihood use (credited + 1)/(resolved + 2) within the same aging/status band; 15/18 credited yields 80%. Show the count. **Lead time and margin impact** dominate prioritization by days to deadline and expected net credit. A missing unit prompts a bay search; a manifested unit prompts a credit trace. Closed electrical gate shows the exposure and queues Elena. Only a matching credit memo verifies recovery.

**The outcome.** $2,760 is the credit exposure. If all deadlines lapse, it becomes lost credit. If 18 credits post, record $2,160 recovered and $600 outstanding, before freight. The MPA 11109 listing explicitly separates a $120 core deposit. [Alternator and deposit](https://www.finditparts.com/products/9934267/mpa-electrical-11109)

**Competitive gap.** Auto/Mate automates core tracking and billing. Elena's incremental decision is which exception is most likely to repay the next call, with a posted credit as the endpoint. [Auto/Mate Parts Module](https://automate.com/dms/service/parts-module/)

### 8. The fleet account pricing decision | Order Triage → Performance

**Persona.** Simone Patel, wholesale parts director, renews a municipal fleet account.

**Today (pain).** Simone looks up the customer price matrix, asks two sister-store managers what their fleet accounts actually paid, and checks last quarter's credit memos. The requested volume on the quote sheet can differ substantially from releases against the blanket PO.

**The moment.** The fleet requests 200 oil filters/month and asks for $7 each. Landed cost is $5.50. Comparable *group-owned* stores realized $7.50, $7.65 and $7.80 at similar volumes and terms in the fixture.

**What RGI does.** **Margin impact and price variance** dominate. The customer's entity history supplies realized volume, credits and freight terms. Compare 21.4% gross at $7 with 26.7% at $7.50 against the group's 25–30% wholesale band. Propose $7.50 conditional on monthly release volume; hold a thin or unmatched peer cohort for Simone. An open filters gate permits the proposal. An unqualified gate shows peer evidence only. Restrict peer data to authorized stores under common ownership and aggregate account identities.

**The outcome.** If the account releases 200 units at $7.50, gross is $400/month versus $300 at $7. At 12 equal months, incremental gross is $1,200. Recompute on actual shipped volume net of credits. A public Toyota price of $5.50 establishes SKU scale; the dealer's landed cost and negotiated tiers are modeled separately. [Toyota oil filter](https://autoparts.toyotasalinas.com/products/product/filter-s-a-oil-90915yzzn1)

**Competitive gap.** RevolutionParts can display wholesale prices set for a customer. The test here is whether next month's tier uses the fleet's actual take rate, net margin and comparable sister-store outcomes. [RevolutionParts wholesale](https://www.revolutionparts.com/blog/use-local-delivery-to-boost-your-wholesale-business/)

### 9. The filter surge | Evidence

**Persona.** Gabe Ellis, express-lane advisor, meets the counter lead before the oil-change promotion opens.

**Today (pain).** Gabe counts bookings by engine family on the dispatch board. The counter's stock-order suggestion uses ordinary demand. They pencil in extra filters without recording which kits the booked vehicles actually took.

**The moment.** A promotion triples expected demand. Twenty booked vehicles have a different fitment mix than last month's cohort.

**What RGI does.** **Fill and lead time** dominate the rush decision. SKU memory distinguishes the common spin-on from the cartridge kit; the inventory adapter flags the changed mix. Open Evidence to see a mature brakes category beside a filters category collecting local finals. The changed mix triggers a watch. Only the actual gate response controls learning. Tour replay can deliberately select the labeled closed-gate fixture and show why its verified support is thin.

**The outcome.** Holding 20 speculative duplicates at a modeled $5.50 each avoids $110 of immediate purchase commitment if bookings do not convert. If demand materializes the same $110 may still need to be spent. Verify actual issues at RO close. [Toyota oil filter](https://autoparts.toyotasalinas.com/products/product/filter-s-a-oil-90915yzzn1)

**Competitive gap.** ClearOps predicts demand and proposes orders. Gabe's screen explains exactly why this changed population still needs a buyer and which verified jobs could change that decision. [ClearOps planning](https://www.clearops.com/solutions/retail-inventory-management)

## 5. DMS integration and ownership of the transaction

`RO demand / draft PO → authorized DMS adapter → S2P parts score → buyer reviews in DMS → approved OEM or vendor order → receiving/AP evidence → S2P parts outcome → refreshed gate, supplier memory and performance`

| Boundary | Data and ownership |
|---|---|
| DMS to S2P | Map tenant, rooftop, part/supersession, fitment, supplier, UOM, quantity, quoted unit cost, freight, required-by, pay type, RO and PO line/revision. Join committed/on-order stock, quote expiry, credit deadline and applicable policy. Normalize currency, units and timestamps at ingestion. |
| S2P to buyer | Return decision/receipt ID, issued action, named eligible proposal, confidence, raw and normalized factors, leading drivers, local/group entity context, local gate and review reason. Show source timestamps and linked lines. A human accepts the suggestion in the dealer's order channel. |
| Receiving/AP to S2P | Join actual quantity/time, executed choice, short fill, mature quality return, credit memo, RO close or realized monthly fleet volume. Keep partials pending. Record an evidence ID and UTC observation time. A PO approval alone cannot establish delivery or a posted credit. |
| Transport | A partner-authorized draft-PO webhook calls the S2P adapter before submission. After-submit events support reconciliation. A nightly incremental feed uses overlapping high-water marks and deduplicates by tenant/store/type/line/revision. Material changes issue a new linked decision. Late credits retain the original line identity. |

Confirm DMS subscriptions, OEM permissions and write-back scopes per store. The demo uses fixture events at this same backend boundary. The DMS, AP and GL retain their transaction records. [Fortellis parts interface inventory](https://www2.cdkglobal.com/api-solutions-parts)

| OEM route | What the operator actually does | Boundary in the demo |
|---|---|---|
| GM | GMPartsDirect is a Flow Automotive storefront useful for a public quote. GM Parts Workbench integrations handle dealer orders, packing slips and invoices. [Storefront owner](https://www.gmpartsdirect.com/about) · [Workbench guide](https://download.autosoft-asi.com/instructions/GM/ASIPWB.pdf) | Quote → comparison → approved dealer submission → receipt. |
| Ford | The documented Autosoft Ford Parts Interface generates order files and receives orders. Ford also posted a Jan 2026 closure notice on its earlier B2B ordering site. [Ford interface](https://autosoftdms.com/wp-content/uploads/2022/03/q4_2019_ford_integration_one_sheet_v1-2.pdf) · [Ford notice](https://b2bparts.ford.com/) | Label the handoff “Ford dealer order interface.” Public documentation located does not substantiate “WDQC” as a purchase-order endpoint. Confirm the dealer's system of record during onboarding. |
| Toyota | TIS supplies service information. The historical Dealer Daily DMS interface documents parts-master updates, daily inventory and shipper posting, with regional applicability limits. [Toyota TIS](https://techinfo.toyota.com/) · [DDI interface description](https://www.globenewswire.com/news-release/2003/10/20/301891/1626/en/Universal-Computer-Systems-is-First-DSP-with-Toyota-Dealer-Daily-Interface-Release-4-Functionality.html) | Use TIS for a technical lookup if needed. Show authorized dealer/distributor ordering separately and reconcile the shipper. Confirm current region and ordering channel with the store. |
| Stellantis / Mopar | The Chrysler DealerCONNECT parts interface documents selecting an existing DMS PO and transmitting it; Mopar Parts Support handles restricted inquiries. [PO interface](https://download.autosoft-asi.com/instructions/Chr/DealerConnectPartsInterface.pdf) · [Parts Support bulletin](https://static.nhtsa.gov/odi/tsbs/2024/MC-11008292-0001.pdf) | Stage recommendation before transmission. Restricted items stay with the authorized counter operator. |

## 6. What to build

**Proof semantics.** For a reported receipt, CONFIRM/OVERRIDE compares the evidenced executed action with the issued action. Quality is a separate numeric observation. A late delivery following the buyer's accepted choice can yield low quality even when the actions agree. Show the action verdict, outcome quality and financial result on separate lines. For historical walkthroughs, the backend reveals the outcome only when the evidence matures. For portal alternates the demo requires documented fitment approval, at least 100 mature comparable installations per supplier, an alternate return rate no higher than the OE sample and an open local gate. These are conservative demo policy settings, not a statistical certification of equivalence.

Single frontend HTML asset, under **45,000 uncompressed UTF-8 bytes**, inline CSS/JS and accessible SVG or native charts, steel-blue accent, OS dark preference plus manual toggle. No CDN dependency. At 375px tab strip may scroll inside its container. Keep visible focus, text labels beside status colors, usable touch targets and a table alternative to charts.

| Tab | First useful action | Evidence and failure state |
|---|---|---|
| Dashboard | Open “3 bays waiting for rotors.” Show six category gates, flagged count, inventory at cost, snapshot date and RO links. | Label S2P result, historical cohort or modeled value with its as-of time. Unavailable API data shows retry. |
| Order Triage | Select part, quantity, source and pay type. Inspect eligible quotes, score once, review, then record a matured outcome. | Quote costs, raw inputs and receipt persist across tabs. No live PO submission. |
| Supplier Intel | Compare two vendors on the same eligible SKU and delivery route. Open Store #7 or the supplier deterioration card. | Show local n, offset, group donor n, date/window and comparable contract terms. New suppliers show “No local outcomes.” |
| Evidence | Inspect gate status and drill into a score, final label, learned flag and revision. | Show why learning was held when available. Identify source receipt or AP credit and observation time. Link the filter-surge example. |
| Inventory | Filter excess, 12-month no-sale and core-credit exceptions separately. Select a row to review a disposition. | Reconcile 340 numbers to $47,000 and 23 physical cores to $2,760. Include inventory dollars, posted credits and remaining exposure as separate columns. |
| Performance | Toggle cumulative versus rolling last-50 verification accuracy; inspect paired JEV and edit five-store assumptions. | Show verified denominators and paired coverage. Empty history and null delta read “insufficient paired evidence.” Keep projected value separate from the outcome ledger. |

### Parts API on the S2P service

Proposed contract for `backend/app/routers/parts.py` and `parts_preview.py`. Register both in `backend/app/main.py`. Runtime types and seed fixtures live under the parts domain and S2P data directory respectively. Each response identifies its scope, as-of time and fixture version.

| Method and path | Request and observable result |
|---|---|
| GET `/api/parts/preview/dashboard` | Six category gates with counts, floor, conservation signal/state and hold reason. Return flagged RO IDs, inventory at cost, as-of time and authorized seed state. Empty instances still expose the catalog and six categories. |
| GET `/api/parts/preview/orders` | Backend-owned 30-order manifest, SKU catalog, scoped scenario IDs, priced eligible quotes and order detail by ID. A seed row includes its stable line/revision key and pending/issued/final state. Expose matured evidence references only for issued decisions. |
| POST `/api/parts/score` | Accept order ID, revision, selected eligible supplier/proposal, pay type and `Idempotency-Key`. Recompute eligibility, factors and entity context server-side. Persist the real scorer result, frozen-prior prediction, reference and decision ID. Return receipt, action, confidence, inputs, proposed versus incumbent cost, gate and review reason. Identical replays return the same receipt. Conflicting reuse returns 409. |
| POST `/api/parts/outcome` | Accept decision ID and independent evidence ID. Resolve fixture evidence server-side or ingest authorized actual action, quantity, maturity time and quality. Return pending/final, verdict, learning applied, revision and reason. Enforce uniqueness on scope/decision/evidence and one final learner update. Unknown/foreign IDs have the same scoped miss. |
| GET `/api/parts/preview/suppliers` | Twelve profiles with date/window, comparable application, local counts, group reference and route. Return explicit unknowns for New Local. |
| GET `/api/parts/entity/{supplier_id}` | Select supplier's local receipt-backed profile with observed rates, sample sizes, shrinkage weight and offset, donor coverage and history. A known new supplier returns count zero. Unknown/out-of-scope IDs return 404. |
| GET `/api/parts/preview/evidence` | Filter by category or decision ID. Return paginated score→outcome links, gate at issue and at verification, check reasons, actual action, quality, observed time and learner revision. |
| GET `/api/parts/preview/inventory` | Aging/disposition and core-exchange lists with filtering, pagination, totals at cost, potential proceeds, posted credits and outstanding exposure. Drill-down links to the originating part, PO and evidence. |
| GET `/api/parts/preview/performance` | Chronological final counts, cumulative and rolling last-50 accuracy (partial windows included), paired JEV and economics with input assumptions. Accept bounded modeling inputs as query parameters for recalculation. Return numerators, denominators, cut-off time, dollars and provenance. |

**Serving the page.** Serve the HTML over HTTP in development. Configure the API origin at deployment, defaulting to `http://localhost:8002` for local development. Set `CORS_ORIGINS` on S2P to include the frontend origin. Use a same-origin HTTPS proxy to S2P or an explicitly authorized HTTPS backend origin for a public page. A hosted visitor's loopback points to their own machine. Use scoped demo credentials/session at the service boundary. Supply status, retry and resume for unavailable or expired sessions. The shell needs no dealer secrets.

**Seeding.** On first use of an isolated demo instance, fetch the manifest and issue its 30 orders chronologically through the score route, then post each available matured evidence reference through the outcome route at the corresponding point in time. Use 20 brakes and two each of filters, electrical, body, fluids and tires. Seed several comparable outcomes for one supplier and zero for New Local. Follow the backend manifest on refresh or concurrent starts. Persist identical score results and final outcomes once, honor Retry-After and recover partial graph/ledger writes before reporting completion. Browser storage may remember selected UI context. Server state determines progress and completion.

**Historical stories.** Several scenarios require more history than the 30 seed orders. Deliver versioned, dated historical receipt streams alongside the fixtures for the seven donors, PO-15 decline, locally mature comparisons and warranty eligibility. Materialize them through the same scoring/outcome services in separate named cohorts. Story selection is a read-only switch between authorized cohorts. Display cohort, local denominator and as-of date. A seeded category reaching 20 finals still needs to pass conservation. Demonstrate any required open state with measured, reproducible local evidence and expose the actual result.

**Performance read.** Pair the immutable cold and issued learned predictions for the same proposal and issue-time information, scored against the same independently observed reference action. Exclude unresolved or unlabeled choices and show coverage. Compute delta in percentage points as 100 × (learned correct − cold correct) / paired count. An empty pair set yields null. Agreement with an executed choice, mature quality and booked dollars have distinct fields. Use §7's assumptions and unrounded arithmetic server-side. Reconcile projections and posted ledger entries to their own denominators.

**Fixture inventory.** Twelve fictional vendor IDs avoid attaching modeled quality rates to real companies. For the first eleven profiles, columns are first-shipment line fill, usual lead days and attributable mature returns. Supplier rates are assumptions calibrated for different stories; validate them from the pilot's actual receipts.

| Supplier / type | Fill | Days | Returns |
|---|---:|---:|---:|
| National PDC / OEM | 99% | 2 | 1% |
| Regional PDC / OEM | 96% | 1 | 1.2% |
| Metro Express / aftermarket | 94% | 0.25 | 3% |
| Value Brake / aftermarket | 94% | 1 | 8% |
| Route Seven / aftermarket | 91% | 2 | 2.8% |
| Cornerstone / aftermarket | 88% | 3 | 4.2% |
| Precision / specialty aftermarket | 85% | 5 | 1.5% |
| Copperline / electrical | 95% prior → 82% recent | 2 | 3% |
| Union Reman / exchange | 90% | 3 | 4% |
| Lakeside / dealer wholesale | 93% | 0.5 | 2.4% |
| Northern / tire distributor | 92% | 2 | 2% |
| New Local / regional | Unknown | Quoted only | Unknown |

Thirty priceable SKUs, five per category. Seed **orders** reference these SKU records independently; thirty distinct SKUs need not all appear in the first thirty orders. Fixtures also carry customer-pay, wholesale/fleet, internal or warranty terms, supplier quotes with timestamps, return eligibility, core flag, season and successor mapping. Use synthetic counterparties and exclude customer names/VINs from network payloads.

| Category | Five SKU descriptions |
|---|---|
| Brakes | Front OE pad kit, front ceramic alternate kit, rear pad kit, ventilated front rotor, rear rotor |
| Filters | Spin-on oil filter, cartridge oil filter, cabin pollen filter, engine air filter, diesel fuel filter |
| Electrical | Reman alternator, new alternator, reman starter, AGM battery, wheel-speed sensor |
| Body | Headlamp assembly, mirror housing, bumper retainer, fender liner, door handle |
| Fluids | 0W-20 engine oil quart, ATF quart, premix coolant gallon, DOT 4 brake fluid bottle, gear oil quart |
| Tires | All-season 205/55R16, touring 215/60R16, SUV 235/65R17, winter 225/65R17, LT all-terrain 265/70R17 |

**Seven tour stops.** Welcome and mode → Dashboard three-bay shortage → Order Triage retail/fleet switch → Supplier Intel comparison and order-15 decline → acquisition and zero-history supplier → Evidence filter surge with Inventory drill-down → Performance and the five-store ledger. A stop can link to an optional card without advancing the counter. All nine cards are directly selectable outside the tour. Back, Next, Escape and End tour preserve work. Finish appears only on stop 7.

## 7. Performance tab economics and pilot proof

Representative U.S. new-car rooftop. Use the 2025 NADA inventory balance as a proxy for average inventory and the low end of the 6–8 gross-turn comparison. Assuming steady inventory levels, annual replenishment approximates parts cost of sales. A growing store should substitute trailing-12-month purchases and its own average monthly inventory. [NADA 2025 balance](https://www.nada.org/index.php/media/4695/download?inline=) · [NADA turn definitions](https://www.nada.org/media/3096/download?inline=)

| Editable value driver | Per store | Five stores |
|---|---:|---:|
| Inventory at cost | $572,382 | $2,861,910 |
| Modeled annual procurement at 6 turns | $3,434,292 | $17,171,460 |
| Supplier opportunity: 20% eligible spend × 2% net landed-cost improvement | $13,737.17/year | $68,685.84/year |
| Stockout avoidance: 2 incidents/month × 12 × 1 bay-hour × $186 × 50% sold backfill × 60% contribution | $1,339.20/year | $6,696/year |
| **Recurring modeled contribution before platform and implementation costs** | **$15,076.37/year** | **$75,381.84/year** |
| One-time aged inventory opportunity: 12% → 8% of unchanged carrying base | $22,895.28 | $114,476.40 |

Calculate on unrounded inputs. The aged line is a target reduction in inventory at cost. Its realized cash and P&L depend on credits, discounts and write-offs. Exclude core deposits, internal transfers and that one-time balance from recurring benefit. Also exclude rush premiums counted in the shortage ledger from supplier savings. At zero eligible adoption or zero hours backfilled the corresponding benefit is zero. At 1% rather than 2% supplier improvement the five-store recurring result falls to $41,038.92. These are planning sensitivities, not claims of measured lift.

For pilot attribution, lock a comparable eligible quote at decision time; match actual freight, unit cost, received quantity and any later return to the same PO line. Show one row per qualifying benefit with store, receipt, counterfactual source, measurement window and status (projected, posted, reversed). Count posted credit only once. Attribute bay recovery only to separately identified billed work. Capture buyer overrides and reasons, match against a pre-period by franchise/category and volume, and show sample size. JEV measures paired decision accuracy, not dollars or causal financial return.

## 8. Scenario review before implementation

All nine cards have a named decision-maker, a recognizable counter process, a trigger and a linked benchmark or SKU price. This index records the other acceptance checks for a reviewer walking the demo.

| Card | Dominant factors | Evidence gate / memory | Quantified result to reproduce | Competitive comparator |
|---|---|---|---:|---|
| Brake pads | Quality, margin | Brakes + supplier/application | $11 retail, $15.60 fleet | ERA-IGNITE |
| Acquisition | Fill, lead | Local electrical closed, 7 donors | $120 freight exposure | Auto/Mate |
| Monday | Lead, fill | Brakes + delivery route | +$47.70, or −$36 without backfill | PBS |
| Cutting corners | Fill, lead | Review on PO 15 + supplier history | 95% → 82%, $96 | PBS |
| Dead stock | Margin, price | Disposition review + SKU | $24,600 potential proceeds | PartsEdge |
| OEM order | Price, quality | Open gate + eligibility + supplier | $280 eligible, $0 warranty | OEC |
| Core exchange | Lead, margin | Electrical + part/vendor cohort | $2,160 posted in example | Auto/Mate |
| Fleet pricing | Margin, price | Filters + account history | $1,200/year at full take | RevolutionParts |
| Filter surge | Fill, lead | Thin filters + fitment history | $110 commitment deferred | ClearOps |
