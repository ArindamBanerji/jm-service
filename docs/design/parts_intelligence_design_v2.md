# Parts Intelligence | Design v2

**Executive walkthrough · 28 December 2026 · U.S. franchised light-vehicle dealerships**

At 7:05 Monday, three repair orders need rotors. The parts manager can already find three quotes. The decision is whether the extra freight buys enough certainty to promise those bays back to service. Parts Intelligence shows the promise, the evidence behind it, who accepted it, and whether the truck actually arrived.

Build one standalone `experiments/cdk/parts_demo.html` beside `cdk_demo.html`. Scheduling supplies the appointment and bay promise. Procurement supplies the part, source and receipt that let service keep it. The DMS remains the inventory and accounting record. The demo delivers a recommendation to a person. Financial results below are **MODELED**, in USD. Published benchmarks and public listings have links. Names, transactions, quotes and supplier performance in the walkthrough are synthetic.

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

## 3. Decision contract

One profile space per demo rooftop and fixture version. Six categories (brakes, filters, electrical, body, fluids, tires), four actions (`order`, `review`, `alternate`, `hold`), five unit-interval factors, 120 category/action/factor cells. The fixed-ops 4:1 error-cost assumption is a scenario design input. The live gate comes from the API.

| Factor | Comparison shown to the buyer | Input orientation (1 means greater concern) |
|---|---|---|
| `price_variance` | Landed quote against a like-for-like group reference | Clip positive premium / 50% premium to [0,1] |
| `lead_time` | Promised receipt against hours remaining to required-by | Clip promised lead hours / max(1, hours available) to [0,1] |
| `fill_rate` | Received-in-full lines with denominator and freshness | 1 − supplier first-shipment fill |
| `quality_return_rate` | Mature, attributable quality returns / comparable units received | Clip return rate / 10% to [0,1] |
| `margin_impact` | Shortfall versus the selected channel's gross floor | Clip positive shortfall / 20 percentage points to [0,1] |

Keep raw units beside normalized inputs. An unobserved supplier gets a labeled reference estimate with sample size zero. Missing fitment, authorization or a usable quote sends the order to review. Policy removes ineligible choices before scoring. Customer type changes contract price, required-by time and allowable rework cost, hence the comparison and inputs. The two leading factors below are expected decision drivers, not fabricated server feature weights.

Rank eligible quotes in the demo adapter by expected landed cost plus modeled late/return cost, using displayed assumptions and a stable supplier-ID tiebreak. Score the **one proposed choice** versus the incumbent. `order` approves the proposed incumbent, `alternate` proposes the named eligible alternative, `review` sends it to the buyer, `hold` defers. Candidate previews do not create issued decisions. For dispositions, core calls and pricing, show the deterministic business proposal (e.g. return to vendor, chase core, quote fleet tier) separately from the four-action response. Preserve the exact proposal and action mapping on the receipt. Missing signals use a labeled cohort fallback or manual review; do not silently encode unknown as zero risk.

**Evidence rule.** In hosted `scoring/gate.py`, a category considers its last 100 issuances, requires at least 20 final verifications, a passing conservation check and no forced closure. Read the returned status, counts, signal and threshold. Supplier quality memory uses shrinkage with default κ=5. The category gate governs learning; this demo separately requires an open local gate, eligible option and human approval to promote a score to a recommendation. Closed still permits scoring, observation and review. A purchasing click is not proof of a successful delivery. Never issue a PO or change the books from the demo.

For example, score a brake quote with a stable UUID in the `Idempotency-Key` header. A valid body has `reference: {"reference_id":"demo-ro-031-line-1"}`, `category: "brakes"`, `entity_id: "supplier-value-brake"` and `factors: {"price_variance":0,"lead_time":0.5,"fill_rate":0.06,"quality_return_rate":0.8,"margin_impact":0}`. Preserve the raw server result. If it returns `alternate` when no eligible alternate survives the policy filter, the display says “Buyer review — no eligible alternate” and records the policy reason beside that result.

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

`RO demand + inventory + candidate quotes → dealer-authorized adapter → JM score receipt → suggestion on draft PO → buyer submits in DMS/OEM channel → receiving/AP/RO outcomes → JM verification → next decision`

| Boundary | Required data or behavior |
|---|---|
| DMS → adapter | Tenant, rooftop, RO and line, pay type, need-by, appointment/bay promise, part number/supersession, fitment approval, requested quantity and unit of measure, on-hand/committed/on-order, bin, cost and price. Join PO/line and supplier master ID, delivered quote, freight, ETA, core amount and return deadline. Store local timestamps with time zone and convert to UTC. |
| Adapter → JM | Category, five normalized factors, opaque reference ID, one scoped entity ID for the decision and an idempotency header. Keep quote alternatives, customer context, factor provenance and policy mask in the adapter's decision record. Procurement uses supplier ID, fleet pricing uses account ID, disposition/core uses part or part/vendor ID. Only one entity updates per issued receipt. |
| JM → buyer | Receipt ID, returned action, ranked probabilities, confidence, uncertainty, revision, entity count and offset. Join submitted raw factors and linked documents in the UI. Render expected-cost explanations from the adapter separately from model outputs. Display gate/tier, score time, eligible alternative and review reason. |
| DMS/OEM → verification | Match part receipt, quantity, first-shipment fill, arrival versus promise, RO close, return/rework after maturity, vendor credit or net invoice. Define maturity per proposal: delivery on receipt, quality after a labeled observation window, pricing after a full billing month, cores on credit memo. The recorded executed action, independent evidence ID, observed time and optional outcome quality go to verify. Keep a partial shipment or unresolved credit pending until an applicable final exists. |
| Return path | Demo emulates a draft-PO side panel. Pilot may attach an approved note or suggestion ID through a contracted write scope. Buyer retains the submit button. Stock book, carrier, AP and GL retain ownership of their records. |

**Two deployment paths.** A partner-authorized draft/creation webhook can score in time for approval if the DMS exposes that event. An after-submit event supports reconciliation only. For scheduled imports, ingest nightly incremental PO/RO/receipt files, keep a high-water mark with overlap, deduplicate on tenant + store + transaction type + line + revision, and rescore material changes under a new decision reference. Monday's comparison carries an “as of” time. An updated quote or new inbound PO invalidates the old advice. Backfill late credits using their original line IDs. Fortellis documents sales history and open/closed parts-sales events. Confirm subscriptions, PO event timing, write-back rights and OEM permissions per pilot store before enabling them. The public demo uses synthetic DMS events and a real JM API option. [Fortellis parts interface inventory](https://www2.cdkglobal.com/api-solutions-parts)

| OEM route | What the operator actually does | Boundary in the demo |
|---|---|---|
| GM | GMPartsDirect is a Flow Automotive storefront useful for a public quote. GM Parts Workbench integrations handle dealer orders, packing slips and invoices. [Storefront owner](https://www.gmpartsdirect.com/about) · [Workbench guide](https://download.autosoft-asi.com/instructions/GM/ASIPWB.pdf) | Quote → comparison → approved dealer submission → receipt. |
| Ford | The documented Autosoft Ford Parts Interface generates order files and receives orders. Ford also posted a Jan 2026 closure notice on its earlier B2B ordering site. [Ford interface](https://autosoftdms.com/wp-content/uploads/2022/03/q4_2019_ford_integration_one_sheet_v1-2.pdf) · [Ford notice](https://b2bparts.ford.com/) | Label the handoff “Ford dealer order interface.” Public documentation located does not substantiate “WDQC” as a purchase-order endpoint. Confirm the dealer's system of record during onboarding. |
| Toyota | TIS supplies service information. The historical Dealer Daily DMS interface documents parts-master updates, daily inventory and shipper posting, with regional applicability limits. [Toyota TIS](https://techinfo.toyota.com/) · [DDI interface description](https://www.globenewswire.com/news-release/2003/10/20/301891/1626/en/Universal-Computer-Systems-is-First-DSP-with-Toyota-Dealer-Daily-Interface-Release-4-Functionality.html) | Use TIS for a technical lookup if needed. Show authorized dealer/distributor ordering separately and reconcile the shipper. Confirm current region and ordering channel with the store. |
| Stellantis / Mopar | The Chrysler DealerCONNECT parts interface documents selecting an existing DMS PO and transmitting it; Mopar Parts Support handles restricted inquiries. [PO interface](https://download.autosoft-asi.com/instructions/Chr/DealerConnectPartsInterface.pdf) · [Parts Support bulletin](https://static.nhtsa.gov/odi/tsbs/2024/MC-11008292-0001.pdf) | Stage recommendation before transmission. Restricted items stay with the authorized counter operator. |

## 6. What to build

**Proof semantics.** For a reported receipt, CONFIRM/OVERRIDE compares the evidenced executed action with the issued action. Quality is a separate numeric observation. A late delivery following the buyer's accepted choice can yield low quality even when the actions agree. Show the action verdict, outcome quality and financial result on separate lines. In replay keep the script's outcome hidden until verification. For portal alternates the demo requires documented fitment approval, at least 100 mature comparable installations per supplier, an alternate return rate no higher than the OE sample and an open local gate. These are conservative demo policy settings, not a statistical certification of equivalence.

Single self-contained HTML, under **45,000 uncompressed UTF-8 bytes**, inline CSS/JS and accessible SVG or native charts, steel-blue accent, OS dark preference plus manual toggle. No CDN dependency. At 375px tab strip may scroll inside its container. Keep visible focus, text labels beside status colors, usable touch targets and a table alternative to charts.

| Tab | First useful action | Evidence and failure state |
|---|---|---|
| Dashboard | Open “3 bays waiting for rotors.” Show six category gates, flagged count, inventory at cost, snapshot date and RO links. | Badge each tile Live JM, Demo fixture or Modeled. Unavailable API data shows retry. |
| Order Triage | Select part, quantity, source and pay type. Inspect eligible quotes, score once, review, then record a matured outcome. | Quote costs, raw inputs and receipt persist across tabs. No live PO submission. |
| Supplier Intel | Compare two vendors on the same eligible SKU and delivery route. Open Store #7 or the supplier deterioration card. | Show local n, offset, group donor n, date/window and comparable contract terms. New suppliers show “No local outcomes.” |
| Evidence | Inspect gate status and drill into a score, final label, learned flag and revision. | Show why learning was held when available. Indicate reported or attested basis. Link the filter-surge example. |
| Inventory | Filter excess, 12-month no-sale and core-credit exceptions separately. Select a row to review a disposition. | Reconcile 340 numbers to $47,000 and 23 physical cores to $2,760. Include inventory dollars, posted credits and remaining exposure as separate columns. |
| Performance | Toggle cumulative versus rolling last-50 verification accuracy; inspect paired JEV and edit five-store assumptions. | Show verified denominators and paired coverage. Empty history and null delta read “insufficient paired evidence.” Keep projected value separate from the outcome ledger. |

**JM host contract.** Use the configured JM base, normally `https://dlj.dakshineshwari.net/jm`. With an operator-supplied key, create the demo-owned space using `POST /v1/spaces`, the tensor above, a machine ID for `oracle_policy` and `evidence_policy="reported"`. Score with `POST /v1/spaces/{id}/score`, `Idempotency-Key` header, `reference.reference_id`, category, factor map and entity ID. Verify via `POST /v1/spaces/{id}/verify` with original receipt ID, stable evidence ID, executed action, UTC observed time after issue and optional `outcome_quality` in [0,1]. A final label reflects the evidence policy. Display the actual verdict and learned flag. A quality-bearing verification is what gives Entity Memory observations.

Read `GET /v1/spaces/{id}/gate` for categories, `/entity-memory/{entity_id}` for an authorized local entity, `/accuracy-history` for verification-count history and `/jev` for paired aggregate metrics (suffixes relative to the space). Convert fractional JEV delta to percentage points. An entity 404 means no local profile; a 403 means unavailable for this key. Use a demo-only replay for cross-store donor context and retrospective scenario examples. The local entity endpoint does not transfer knowledge between spaces. Factor explanations and ROI are client-derived. [Hosted contract sources](../../hosted/jm_hosted/models/__init__.py)

**First visit and retry.** Immediate keyless walkthrough loads a deterministic 30-order rehearsal. An explicit “Connect demo space” enrolls one key-authorized sandbox space and issues/verifies the same 30 decisions. Use 20 brakes, 2 filters, 2 electrical, 2 body, 2 fluids and 2 tires. Brakes can reach the floor; qualification depends on its actual finals. Read the result even if closed. Distribute at least one known supplier across repeat quality observations and reserve one supplier with zero local history. Use predefined RO outcomes independent of the returned action. No manufactured JEV lift. The scenario replay timeline supplies richer snapshots, including the 15-PO decline and locally qualified filters, with their own provenance and totals. Never silently mix replay and live receipts.

Store only scoped space identity, nonsecret seed manifest and progress in browser storage. Keep the key in session memory. Reconnect verifies space ownership/configuration. Use stable per-line score keys, persist each receipt before verify and reuse the exact verification body on retry. Resume after refresh, 429 (respect Retry-After) or partial transport failure. Prevent concurrent seeders across tabs; surface ambiguous space creation for read-back by unique instance name. Reset only the selected local demo instance after confirmation.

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
