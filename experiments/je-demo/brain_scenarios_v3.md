# Enterprise Brain · Six decisions worth testing

Six pilot designs for a COO choosing a queue and a CTO deciding what to buy or build. All people, case records, volumes and costs below are illustrative. Each MODELED comparison uses the same workload and period on both sides. Dollar differences are conditional estimates of operating cost. None is a customer result.

## What the buyer should ask to see

Give two desks the same input and the same recommended action. Give only one desk enough independently verified outcomes. Inspect the receipts, correct a preference, check the returned gates, then give the next operator a comparable case. A dashboard can display the disagreement; the acceptance test is whether the next score changes and whether the poorly evidenced desk still stays in shadow.

**The boundary.** In the hosted category gate, α is verified coverage, q is the confirmed fraction of verified decisions, and V is the count of final verifications among the most recent 100 issued decisions in that category. The condition α × q × V ≥ θ uses the computed threshold. Opening also requires at least 20 verified decisions and no forced closure. An OPEN gate alone does not authorize execution. The autonomy tier adds a Wilson lower bound; ACT requires explicit enablement, at least 80 verified decisions and a lower bound of at least 0.90. The source application still owns its hard holds and approval rights. An expert correction is a preference event; verification requires a separate outcome. [Gate and autonomy implementation](../../hosted/jm_hosted/scoring/gate.py)

**A gate example to replay.** Give one category 100 receipts and confirm all 20 that were independently reviewed. Coverage is 0.20 and q is 1.00, so the signal is 4. The threshold is approximately 5.88 and the gate stays CLOSED. In a separate category with all 100 receipts verified and confirmed, signal 100 exceeds a threshold of approximately 0.24. Its gate can open if there is no forced closure. Both categories have perfect agreement among reviewed cases. Coverage changes the result.

**The competitive test.** For each scenario, ask the vendor to reproduce the named handoff using its shipped workflow and show the specific state change in the receipt and gate. The comparisons below identify the part its documentation leaves for the buyer to implement. These platforms support custom code; the published evidence cannot establish that a competitor is incapable of building an equivalent.

**Economics and portability.** The same score, verify and gate contract accepts structured factors in each domain; the schema, reviewer and evidence source change. The core scorer runs on CPU without an LLM. One 30-request local diagnostic measured 0.75 ms median and 1.79 ms P95 inside the scorer, and 186.40 ms P95 end to end. MODELED · A $5 monthly compute budget divided by 250,000 decisions is $0.00002 per decision before storage, operations and review. Capacity at that budget needs a deployment benchmark. [Timing diagnostic](../../jm_latency_diagnostic_v1.md)

## Landing-page selection

| Tab | Why it earns the space |
| --- | --- |
| Claims succession | A successor can see the benefit on the very first local claim while inspecting why the new office’s gate is closed. It pays off the hero story. |
| Financial controls | A policy change creates a clean break in which historical evidence applies. The controller can prove who signed each packet. |
| Supplier to treasury | One corrected unit of measure crosses three desks, yet each desk owes its own outcome. Both the data lineage and the cost calculation fit on one screen. |
| Parts quarantine | Six verified exceptions beside a qualified routine queue make the cost of pooling evidence visible at shift handoff. |

Payroll and field dispatch are in **More use cases**. Payroll isolates the boundary between text interpretation and routing authority. Dispatch adds the volume and cohort tests needed to substantiate a scale claim.

Endpoint suffixes below are relative to `/jm/v1/spaces/{space_id}` on the combined service unless stated otherwise. Partner system names identify integration surfaces; the demos use fixtures unless an actual connector is specified.


<a id="insurance"></a>

## Carry Linda’s Roof Judgment Across Offices

*A · Expertise preservation*

**Industry and role.** Commercial insurance · Priya Shah, senior property adjuster, Guidewire ClaimCenter

**Decision moment.** On her first morning covering Linda’s territory, Priya opens a storm claim the acquired office would send straight to desk review. The roof estimate is above the regional band. The field report lists two roof assemblies, but the estimate prices one. Priya opens a comparable file: Linda ordered an inspection, and a supervisor confirmed that a second assembly changed the repair scope.

**Without JM.** MODELED · In a month of 600 comparable claims, 120 late reopens at $180 each cost $21,600 in rework.

**With JM.** An owner maps the two offices’ routing actions and transfers the donor centroids into a fresh recipient space. JM ranks inspection on the first local score. Priya makes the call in shadow mode. The supervisor later links the scope finding to the receipt; that local evidence counts toward the new office’s gate. MODELED · If early inspections reduce reopens to 72, rework is $12,960. Twelve additional inspections at $120 add $1,440. Combined cost is $14,400, a $7,200 monthly difference.

**Transfer to the next person.** The next adjuster inherits the ranking and can inspect the reviewed reason in ClaimCenter. The acquiring office still has to earn its own authority to automate.

**Why choose JM.** A Databricks team can serve the donor model. Its documented promotion and retraining workflow leaves the recipient’s receipt ledger, mapped transfer and automatic reset to local shadow for the team to implement. [Databricks ML lifecycle](https://docs.databricks.com/aws/en/machine-learning/concepts/ml-lifecycle)

**Technical hook.** POST /transfer/validate and POST /transfer/apply on the empty recipient space, then POST /score, POST /verify and GET /gate. The supervisor’s evidence is distinct from the adjuster’s action.

**Demo today.** Yes with current code for the API sequence. Use two synthetic spaces and the existing transfer test pattern. A live ClaimCenter history drawer requires an adapter.

**Acceptance test.** Score the same fixture before and after transfer. Inspect the changed ranking and the recipient’s CLOSED gate side by side. Compare reopened scopes and inspection spend on the same case mix.

<a id="close-control"></a>

## Requalify Journal Routing After Policy Changes

*B · Regulatory compliance that learns*

**Industry and role.** Public-company finance · Elena Ruiz, assistant controller, SAP S/4HANA and BlackLine

**Decision moment.** At the first close after an acquisition, Elena sees yesterday’s preferred journal reviewer beside today’s revised approval matrix. A consolidation adjustment crosses two legal entities. In this pilot, the controls team has translated a revised reporting requirement into a new SOX control procedure. The parent controller now owns sign-off. The screen shows the old route, the effective policy version and a still-empty review history for the new version.

**Without JM.** MODELED · Of 80 packets per close, 24 are returned for routing rework. At $150 per return, that costs $3,600.

**With JM.** The finance team opens a separate decision space for the revised policy. Elena records a reviewer correction; a controls tester later verifies whether the signed packet reached the required reviewer before close. JM scores future packets in that space. BlackLine retains the approval matrix and final signature. MODELED · At eight returns on the same 80 packets, rework costs $1,200 per close. The $2,400 difference covers routing labor only.

**Transfer to the next person.** The night controller inherits the correction and sees the new gate’s evidence count. A long run of clean packets under the retired policy cannot open that gate.

**Why choose JM.** AIP Evals can test whether a function returns the right reviewer. Its evaluation suite does not document a live receipt-to-sign-off join or a separate conservation gate that must qualify on the new policy’s packets. A builder must add both. [Palantir AIP Evals](https://www.palantir.com/docs/foundry/aip-evals/overview)

**Technical hook.** POST /score, POST /feedback with explicit feedback enabled, POST /verify, GET /gate. An effective-date rule in the host selects the policy-specific space and enforces mandatory approvers.

**Demo today.** Yes with minor additions. Seed two policy versions, add an effective-date selector and a fixture for an independently reviewed sign-off. Scoring, correction, verification and gates exist.

**Acceptance test.** Replay identical journal factors on opposite sides of the effective date. Show the new version remaining in shadow even if the old version qualified. Count returned packets and separately audit required signatures.

<a id="procurement"></a>

## Trace One Carton Through Three Ledgers

*D · Compound expertise*

**Industry and role.** Industrial distribution · Tom Reyes, AP exception lead, SAP Ariba and SAP Treasury

**Decision moment.** A buyer resolves a twelve-to-one carton mismatch just before Tom’s invoice run and treasury’s cash forecast. The receiving record counts cartons; the purchase order counts pieces. Tom sees an invoice on hold, its supplier-item link and the revision of the pack factor used when the hold was first scored.

**Without JM.** MODELED · In one monthly invoice batch, 100 repeated disputes at $40 handling cost consume $4,000.

**With JM.** The buyer corrects the suggested dispute route. Receiving verifies the packing slip, and an adapter writes the confirmed conversion to the supplier-item entity. A new invoice score reads the linked revision. AP verifies its own match. Treasury then scores this week versus next week using the approved due date and verifies its bucket against settlement. Each queue learns from its own result. MODELED · Thirty residual disputes at $40 plus ten conversion reviews at $20 cost $1,400. The $2,600 difference excludes financing benefits; forecast accuracy is measured separately.

**Transfer to the next person.** Tomorrow’s buyer can explain why this SKU routes to matching while an unreviewed SKU from the same supplier still goes to inspection. Treasury can trace the due date back to that invoice without counting a packing slip as payment evidence.

**Why choose JM.** C3 Model Ops manages model versions and prediction routes. The documented route does not carry a packing-slip verdict into a versioned invoice factor while requiring fresh evidence for the invoice and treasury decisions. That linkage and its gates are application work. [C3 AI Studio Model Ops](https://docs.c3.ai/docs/platform/8.11/topic/studio-model-ops)

**Technical hook.** Entity links and a configured factor map feed POST /score by entity ID. POST /feedback records the buyer’s preference; POST /verify records the reviewed result for each decision. The source adapter owns the fact update.

**Demo today.** Yes with minor additions for the scored three-stage replay. Seed the supplier, SKU and invoice links; add a fixture adapter for the pack fact and due date. Live Ariba and treasury writes are separate integration work.

**Acceptance test.** Replay a corrected pack factor and an unchanged sibling SKU. Compare receipt revisions, match routes and independent labels. At treasury, measure due-date error against settlement on the same invoices.

<a id="parts-hold"></a>

## Keep Untraced Parts Off the Release Queue

*C · High-stakes decisions*

**Industry and role.** Aviation maintenance supply · Noor Malik, receiving quality manager, SAP Extended Warehouse Management

**Decision moment.** A replacement assembly reaches Noor’s receiving desk before the overnight maintenance slot, but its certificate and shipment disagree. The part number matches. The serial number on the certificate belongs to a different assembly. Routine receipts have a long history; the serial-conflict category has only six verified cases. The dock screen shows a shadow recommendation and the named quality owner.

**Without JM.** MODELED · Twenty misrouted exceptions per month each consume $300 in extra document searches and expedited handling, or $6,000.

**With JM.** The host keeps the part quarantined. Noor corrects the routing choice to certificate reconciliation. A different quality inspector verifies the disposition after the issuer returns the trace record. The case can inform the next routing score; trained staff retain physical release authority. MODELED · Eight misroutes at $300 plus 12 targeted document checks at $50 cost $3,000. The $3,000 difference excludes aircraft downtime and safety outcomes.

**Transfer to the next person.** At the next shift change, the incoming inspector sees the reviewed route for this mismatch and its limited coverage. Thousands of routine deliveries do not qualify the serial-conflict category.

**Why choose JM.** ServiceNow’s classification solution can route a ticket from historical records. Its documented training workflow does not supply a per-category receipt gate that stays closed at six verified dispositions, irrespective of the routine ticket count. [ServiceNow Predictive Intelligence](https://www.servicenow.com/docs/r/zurich/intelligent-experiences/predictive-intelligence/training-ml-solutions.html)

**Technical hook.** POST /score returns a tier; GET /gate exposes coverage and verification counts by category. POST /feedback records the corrected route; POST /verify receives the inspector’s reviewed outcome. Quarantine and release controls belong to the warehouse.

**Demo today.** Yes with minor additions. Seed six verified conflict receipts beside a qualified routine category and add a synthetic certificate panel. No live aircraft data or release integration is needed for the replay.

**Acceptance test.** Give routine and serial-conflict fixtures the same preferred action. Show their different tiers, the six verified cases and the host hold. Test missing outcomes as well as confirmed ones.

<a id="payroll"></a>

## Separate Shift Corrections From Pay Disputes

*E · Human–AI boundary*

**Industry and role.** Manufacturing payroll · Maya Ortiz, payroll operations manager, Workday and ServiceNow HR Service Delivery

**Decision moment.** Two employees write “wrong shift pay”; only one has an approved correction to the underlying timecard. The intake assistant summarizes both requests alike. The payroll desk can see the signed timecard amendment on one record; the other contains a disputed premium with no adjudication. Maya chooses ordinary reconciliation or specialist review.

**Without JM.** MODELED · In a fortnight, 40 bounced tickets at $45 per extra handoff cost $1,800.

**With JM.** The host sends structured factors for the two categories. JM may propose the ordinary queue when its gate permits. The disputed category stays in shadow; the host requires a specialist. Payroll QA verifies the resolved cause against each receipt before that outcome can support later routing. MODELED · Sixteen bounced tickets at $45 plus eight extra reviews at $15 cost $840. The $960 difference covers operations labor only.

**Transfer to the next person.** The next payroll clerk gets the reviewed distinction. A fluent ticket summary or an expert’s preference cannot supply the missing adjudication.

**Why choose JM.** ServiceNow can classify HR tickets. Its documented classifier uses historical field values; the evidence-coverage gate and independent payroll disposition join needed to qualify routing for each cause are additional work. [ServiceNow Predictive Intelligence](https://www.servicenow.com/docs/r/zurich/intelligent-experiences/predictive-intelligence/training-ml-solutions.html)

**Technical hook.** POST /score for structured factors, GET /gate for the two categories and POST /verify per reviewed receipt. Host approval policy controls payroll changes. An LLM can summarize intake, but scoring needs only the structured inputs.

**Demo today.** Yes with current code for the two-category API replay. Use fixed timecard factors and synthetic outcomes. A live Workday connector would be additional work.

**Acceptance test.** Replay the same request text against different adjudication histories. Show only the ordinary category qualifying; count extra handoffs and audit specialist routing.

<a id="dispatch"></a>

## Stop Repeat Dispatches Across Two Hundred Reps

*F · Scale without degradation*

**Industry and role.** Telecom field service · Darren Cole, national dispatch director, Salesforce Service Cloud and Field Service

**Decision moment.** Two hundred reps face 10,000 service decisions today; a technician has just marked yesterday’s visit “no field work required.” A modem replacement and an activation delay share the same customer complaint. The floor supervisor sees an activation receipt, a separately reviewed technician closeout and an unfamiliar equipment family with little follow-up.

**Without JM.** MODELED · Among 10,000 decisions/day, 90 avoidable repeat visits at $110 each cost $9,900/day.

**With JM.** JM scores dispatch versus remote activation in the relevant category. QA samples both dispatched and remote cases, links seven-day recurrence or verified resolution to the original receipt, and keeps the unfamiliar family in shadow. The same CPU scorer serves each rep. MODELED · Sixty repeats at $110 and 20 extra remote checks at $10 total $6,800/day. The $3,100 difference is a pilot target. Quality moves from 9 to 6 avoidable repeats per thousand only if independent follow-up confirms both counts.

**Transfer to the next person.** One district’s verified closeouts can guide another rep using the same workflow. Report first-time resolution and follow-up coverage by district, equipment family and shift so gains at the busiest desk cannot hide a local regression.

**Why choose JM.** Databricks supports feedback joins, monitoring and retraining. A team must additionally build category-by-category admission on verified receipts and keep low-coverage shifts from borrowing the dominant queue’s authority. [Databricks ML lifecycle](https://docs.databricks.com/aws/en/machine-learning/concepts/ml-lifecycle)

**Technical hook.** POST /score for each disposition, POST /verify for sampled follow-up and GET /gate. Use separate categories or spaces for protected cohorts and an external stratified evaluation for the scale claim.

**Demo today.** Yes with minor additions for a simulated multi-shift replay. Add a 200-rep event generator and a cohort report. Sustained throughput, review coverage and the reduction in repeats require a load test and field pilot.

**Acceptance test.** Compare learning and frozen routes on matched shifts. Predefine follow-up coverage and require each district to meet its own quality floor. Load-test the full endpoint independently of scorer latency.

## Implementation references

- [Score receipt and tier](../../hosted/jm_hosted/routers/score.py), [outcome verification](../../hosted/jm_hosted/routers/verify.py), [expert feedback policy](../../hosted/jm_hosted/routers/feedback.py) and [per-category gate response](../../hosted/jm_hosted/routers/gate.py).
- [Transfer validation and application](../../hosted/jm_hosted/routers/spaces.py) and [recipient shadow and gate regression tests](../../hosted/tests/test_transfer.py).
- [Linked entity snapshot at score time](../../hosted/jm_hosted/storage/entity_snapshot.py) and [entity links and factor-map configuration](../../hosted/jm_hosted/routers/entities.py).
