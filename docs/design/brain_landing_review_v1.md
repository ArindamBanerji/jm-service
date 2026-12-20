# JM Enterprise Brain launch review

**20 December 2026 · Decision for v4**
Review of the [landing page](../../experiments/je-demo/brain_landing_v3.html) and [scenario catalog](jm_brain_scenarios_v1.md), using the [CDK catalog](cdk_demo_scenarios_complete_v1.md) as the editorial standard. All four stories should be introduced as fictional operating examples.

## 1. Executive summary

- Lead with Linda’s last correction and the next adjuster’s decision. A COO can repeat that story to a colleague. “Your firm’s expertise should accumulate” asks the buyer to supply the example.
- Use procurement to demonstrate the economics. A $15 variance on an invoice is easy to inspect, and 320 fewer modeled escalations is an auditable numerator. Let the buyer enter their cost per escalation.
- Of eight SOURCED rows, seven lack support for the specific claim. The eighth supports a narrower description of ESI. Remove the industry attributions before outreach. The SOC’s $28,000 headline also conflicts with its own dashboard.
- The gate, an expert correction and an outcome linked to a receipt give JM a concrete category story. “Cannot make your operations worse” promises a business result that none of those mechanisms establishes.
- Keep all four domains accessible, shorten the tabs and put one real demo screen near the top. Lead partner conversations with the workflow the partner already owns. Present clinical triage as a retrospective research example until there is clinical validation.

## 2. Per-scenario review

CDK gives a buyer a named product at each handoff, an observable outcome, a visible change on screen and an evidence class. Use its discipline across the EB stories. The suggested systems below are illustrative deployment contexts. Confirm the prospect’s actual configuration before naming a connector or customer. Impact scores judge the current closing line, from 1 (abstract) to 5 (memorable and defensible).

### EB-01 · The Adjuster Who Retired on Tuesday

**A1 · Persona.** Linda Marsh at Ridgeline Mutual is credible as a senior P&C adjuster making routing decisions. Give the VP of Claims the business question. Use three juniors consistently or name the two whose cases the demo follows. Define the 40/day as intake decisions. Explain whether a suspicious estimate goes to a field inspector or Special Investigations. Those are distinct destinations.

**A2 · BEFORE.** Intake and close say “CMS,” and the intervening rows describe people. Use “Guidewire ClaimCenter records the initial assignment and final disposition. In this example, Alex can see the claim file. To see how comparable claims closed, he asks Linda.” Identify who links a routing receipt to a reviewed disposition.

**A3 · Sources.** Neither the $4,200 misroute nor the six-month junior ramp was verified. Remove both attributions. D1 and D5 give the disposition.

**A4 · Math.** 40 × 250 assumed workdays = 10,000 decisions/year. At 91% versus 76% verified routing accuracy on comparable work, 10,000 × 0.15 = 1,500 additional errors. At an assumed $4,200 incremental cost each, exposure is $6.3M/year. The numerically identical 26% − 11% escalation gap does not measure routing errors. A short staffing disruption cannot establish a full year at that gap. The curves take 73% to 85% (+12 points), still six points below Linda’s 91%. An 82% six-month comparator does not establish a six-month ramp to proficiency.

**A5 · Buildability.** Setup has names and metrics but shows six people and describes only three. Turn 1 can be drawn as two views of one claim. Distinguish the 340 category records from the selected 47 and specify whether the two escalations belong to those 47. Turn 2 has a compelling before/after, but free text introduces an undeclared seventh factor. Put the regional comparison in a defined factor, show the original receipt, corrected action and score on a second case. Label the reveal’s axes, cohort and modeled status.

**A6 · Evidence gaps.** Tag the persona, tenure, offices, staffing, caseload, individual and office rates, eight-point loss-ratio spread, mentor period, queue delays, claim amounts, factor values, neighbor counts, scores, gate snapshot and 18-month history as scenario assumptions. The 10,000 annual decisions lack a verified-count basis. Tag the ramp chart and exposure as MODELED. Distinguish an accepted correction’s persistence (design) from any measured improvement. Verify product pricing separately. Six numeric inputs alone do not establish the privacy claim.

**A7 · Closing line 4/5.** “Every insurer has a Linda” earns attention. Calling all ten thousand decisions verified costs credibility. End on Wednesday’s claim and show what Alex can now use.

### EB-02 · Sarah’s Week Off

**A1 · Persona.** Marcus Cole owns the SOC queue at Lakeview Health. Sarah’s absence is a plausible shift-planning problem. Distinguish machine alerts from analyst investigations. At 60% of 2,000 alerts/day Sarah would personally handle 1,200/day. Use the dashboard’s 2,000/week and 180 investigated/week consistently. Call 12% confirmed among investigations “investigation yield.” It measures neither detection sensitivity nor individual skill without case-mix controls.

**A2 · BEFORE.** Replace “SIEM” and “case management system” with “Splunk Enterprise Security surfaces the detection. In this example, the analyst opens a ServiceNow Security Incident Response case. The case owner records the disposition and links it to the triage receipt.” Show the current handoff as a local configuration.

**A3 · Sources.** The $340 Tier 2 unit cost and 94% all-alert false-positive rate are unsupported. See D2–D3. A selected source’s reviewed alerts cannot establish the organization-wide rate.

**A4 · Math.** At $340 assumed per escalation, 14, 47 and 16 escalations cost $4,760, $15,980 and $5,440. PTO versus staffed baseline adds 33 × $340 = $11,220. Comparing the two PTO weeks gives 31 × $340 = $10,540 lower modeled cost. Neither comparison produces $28,000. 47/14 = 3.36× and 16/14 = 1.14×, so “stays flat” overstates the return. 303/312 = 97.1%, 8/9 = 88.9% and 4/0.3 ≈ 13.3×. Weekly confirmed yields are 22/180, 19/180 and 21/180 (12.2%, 10.6%, 11.7%). Those are team figures.

**A5 · Buildability.** Setup and reveal specify the same dashboard. Turns 1 and 2 specify two comparable alert cards and one changed input. Put the review window and reviewed denominator on each. Add a “record disposition” action, an unknown-outcome state for suppressed alerts and a sampled-review count. “Zero missed threats” requires independent follow-up. Three different weeks cannot isolate a staffing or JM effect. Use the same adjudicated replay for both policies.

**A6 · Evidence gaps.** Tag facilities, staff/tenure, source count, volumes, source frequency, annual reviews, analyst share/yield, 10 seconds/25 minutes, 36-hour delay, weekly counts, confidence, subgroup counts, baseline correlations and claimed missed threats as fictional inputs or outputs. Split the 312-record illustration from the category gate rule. Mark the staffing effect and detection benefit NEEDS NEW RUN. Identify who reviewed suppressed alerts.

**A7 · Closing line 3/5.** PTO gives the story urgency. “Starts where Sarah is today” promises total skill transfer. The same source producing two different recommendations is the stronger ending.

### EB-03 · Two Processors, One Supplier

**A1 · Persona.** Raj Patel at Meridian Manufacturing has a recognizable AP problem and a buyer who can supply the unit cost. Two suppliers appear, and the story changes supplier and variance size together. Rename it “Maria’s supplier queue” and hold variance size constant in a second comparison if the claim is supplier-specific learning. Specify that Tom covers Maria’s queue within an eight-person team.

**A2 · BEFORE.** Use “SAP Ariba Invoice Management flags a PO, receipt or invoice mismatch. In this example, the AP processor checks the reconciliation record and the buyer records the approved adjustment.” Establish why existing tolerances and supplier-specific rules leave these cases for review.

**A3 · Sources.** Ardent publishes comparable invoice metrics, but neither the $47 escalation nor the attributed 8% is verified. Use 8% as Meridian’s assumed input. See D4 and D6.

**A4 · Math.** 15,000 × 8% = 1,200 exceptions/month. Each approved/escalated/rejected row sums to 1,200. 440/780/460 escalations × $47 = $20,680/$36,660/$21,620. Absence versus normal adds 340 × $47 = $15,980 (about $16,000). During absence, 780 − 460 = 320 fewer escalations, worth $15,040 at the assumed rate. This measures escalation expense only. The $8,400 discount loss needs two invoice amounts, terms and payment dates before being counted. $0.03 × 500 = $15 and $14.20 × 200 = $2,840. 47/50 = 94% and 18/30 = 60%. An approval by itself does not establish a rounding error.

**A5 · Buildability.** Setup, two exception cards and monthly reveal all have drawable states. Show the PO, unit difference, extended difference, prior resolved reason and processor’s actual decision together. Compare with the existing tolerance rule. Show the fresh-supplier “review” state. A 5:1 loss setting alone establishes neither a fivefold confidence requirement nor permission to release payment.

**A6 · Evidence gaps.** Tag turnover, staffing/tenure, supplier ages, volume/mix, 340 extra escalations, 12 delayed payments, two lost discounts, absence length, clearance times, unit prices, resolution counts, confidence and dashboard totals. Source reason codes for genuine discrepancies. Label the 5:1 setting a proposed pilot assumption until the specific policy path is demonstrated. Supplier-specific gains need a replay against vendor rules.

**A7 · Closing line 4/5.** Maria is identifiable and her absence makes the expense tangible. End with the $15 invoice on Tom’s desk. The page’s 3,000 verified exceptions have no corresponding catalog evidence.

### EB-04 · The Chest Pain That Looked Routine

**A1 · Persona.** Dr. Amara Okafor at Metro General is a plausible ED review lead. A triage nurse makes the initial assessment. Assign the demo to retrospective case review with both roles visible. Remove the explanation that late-night drivers minimize symptoms and the implication that stable vitals dictate ESI-3. ESI includes assessment of high-risk presentations. [ENA handbook](https://d1w2w5dpazlk1u.cloudfront.net/ENA/pdf/729e51c2-2e61-4a39-ba83-441d729c71d1.pdf)

**A2 · BEFORE.** Use “The nurse records the triage assessment in Epic’s ED workflow. The quality team later compares that record with the disposition and chart review.” Describe this hospital’s hypothetical disconnect. The ESI framework and the hospital’s configured decision support are separate things. [ENA triage portfolio](https://www.ena.org/education/emergency-nursing-triage-education-program/triage-portfolio)

**A3 · Sources.** The 5–7% adverse-event claim is unverified. The ESI handbook supports a five-level acuity algorithm. See D6. Remove the highest-cost/highest-liability superlative.

**A4 · Math.** 200 × 5–7% = 10–14 only if the rate applies to all visits. Undertriage, adverse events among undertriaged patients and ICU disposition have different denominators. Drop that extrapolation. 14/47 = 29.8%, 11/47 = 23.4% and 22/47 = 46.8%. Nine cardiac diagnoses, three aortic emergencies and two pulmonary emboli sum to 14 ICU cases. The nine stated MI diagnoses represent 19.1% of 47. The displayed 30%/9% ≈ 3.3× compares ICU proportions only if both use the same endpoint and horizon. No observed counterfactual establishes a 50-minute gain.

**A5 · Buildability.** Setup can show a synthetic chart and recorded ESI. Turn 1 should open a retrospective cohort drawer. Turn 2 should show the 47 dispositions, inclusion criteria and time window. Reveal should show actual timestamps in the fictional case and a reviewer field for “assessment warranted review / insufficient evidence.” ICU admission or discharge alone cannot adjudicate the original decision. Remove the bedside instruction and time-saved overlay.

**A6 · Evidence gaps.** Tag staff, beds, visits, 400 prior presentations, waiting times, two deteriorations, demographic/time interaction, 9% comparator, 312 verified/86% accuracy, 81% confidence, diagnosis split and individual timeline. Treat staffing and quarterly/annual review cadence as fixture data. Mark clinical benefit NEEDS NEW RUN. A 20:1 penalty cannot enforce a direction ban. “Six numbers” cannot certify HIPAA de-identification. Use synthetic records throughout the public demo. [HHS de-identification guidance](https://www.hhs.gov/hipaa/for-professionals/special-topics/de-identification/index.html)

**A7 · Closing line 2/5.** The distinction between an assessment and later outcomes is worth keeping. “Every nurse sees” overreaches. End with the specific question the review team can now investigate.

## 3. Landing page review

**B1 · Ten-second comprehension.** Partial pass by editorial assessment. The first screen communicates expertise retention and offers a demo. A first-time COO still has to scroll to learn who supplies the outcome and what appears on the next claim. Put the definition and one example directly under the headline. Test by asking an unfamiliar buyer to name the decision, the outcome and the person who acts after ten seconds.

**B2 · Category definition.** “Sits beside your existing systems” is the most useful phrase. “Watches,” “every decision,” “permanently,” “zero training data” and “every verified decision sharpens” obscure the integration and retention choices. The customer supplies factors and later evidence. An accepted verification can leave the model unchanged. Use the hero in §6 as the definition a buyer can repeat.

**B3 · Scenario tabs.** Local Edge click test at 1280 and 390 px: each of the four buttons displayed exactly one matching panel. Insurance, SOC, AP and clinical contain 219, 235, 240 and 269 visible words respectively. On mobile the panels measured roughly 1,396–1,512 px tall at an 800 px viewport. They are too long for discovery. Keep one decision, one outcome and one evidence label in each panel, with a link to the full two-minute scenario. Add shareable scenario anchors for outreach. Replace the implicit global event in showScenario with an explicit button reference. Expose selection, associate tabs and panels, and support arrow keys and Home/End. The click test used local assets with remote fonts blocked. External CTA destinations and assistive-technology behavior were outside that test.

**B4 · Missing sections.** The layers and five-step loop already exist in text. Replace their repetition with a single diagram showing the source system, JM, human owner and returning outcome. Use a screenshot of the first decision beside it. Reuse the [60-case demo’s learning/frozen view](../../experiments/je-demo/hf/frontend/src/App.tsx) with run ID, dataset, denominator, scoring rule and live/replay label. Report the result of that run, including ties or regressions. Add a pilot timeline, integration comparison and short FAQ covering missing outcomes, corrections, retention and gate closure. Source the cost/decision, P95, free allowance, registration time, founder credentials and “only” claim individually before publishing the proof strip.

**B5 · Competitive positioning.** V3 compares broad notions of ML, LLMs and automation. A platform buyer already has learning and workflow tools. Use the following buyer questions and propose a same-case shadow comparison.

| Buyer already has | What to acknowledge | JM’s testable contribution |
|---|---|---|
| ServiceNow | Predictive Intelligence already classifies and routes work from past records. [ServiceNow frameworks](https://www.servicenow.com/docs/r/intelligent-experiences/predictive-intelligence/predictive-intelligence-frameworks.html) | Can later case dispositions improve the next recommendation within a single existing queue? Show receipt linkage, verified coverage and the owner’s action. |
| Palantir | Ontology Actions capture governed edits and side effects. [Palantir Actions](https://www.palantir.com/docs/foundry/action-types/overview/index.html) | Keep the Action as the execution boundary. Compare ranking with and without the JM update on the same decisions. |
| Databricks | Model Serving supports model endpoints, monitoring and inference tables. [Databricks monitoring](https://docs.databricks.com/aws/en/machine-learning/model-serving/monitor-diagnose-endpoints) | Keep the current model as baseline. Evaluate the packaged score, receipt, verification and category-gate loop on subsequent cases. |
| Internal ML team | The team can build a scorer, join outcomes and implement update policies. | Compare engineering effort and held-out decision quality. The customer still defines factors, outcome quality, review scope and policy. |

**B6 · Flow.** V3 goes from hero and stats through definition, problem, architecture and loop before a buyer sees a decision. After the scenarios, trust, founder, code and videos compete for the next click. Put the worked decision second, use evidence immediately after the claim it supports, and send platform builders to API detail after the buyer understands the operating case. For cold COO outreach, deep-link to the relevant example. For ServiceNow and Theta-Rho discussions, pair it with the pilot handoff and measurement plan.

## 4. Catalog-to-page cross-check

| Check | What survives the comparison | Correction |
|---|---|---|
| C1 · Personas | All four tab leads and domains match. Sarah and Maria are the experts in Marcus’s and Raj’s stories. | Change hero “insurance underwriting” to “claims triage.” Distinguish Linda’s annual workload from verified history. Resolve two versus three juniors and two suppliers under a one-supplier title. Source or remove Maria’s 3,000. |
| C2 · Dollars | Insurance repeats $4,200 and $6.3M. SOC repeats $15,980/$5,440 and AP repeats $36,660/$21,620. Clinical uses time as its benefit. | Shared figures can still be unsupported. Drop catalog $28,000. Label $10,540 as the PTO scenario difference and $15,040 as the AP scenario difference. Avoid adding unpriced clinical or missed-threat benefits. |
| C3 · Evidence tags | Both artifacts sometimes label modeled outcomes. Every catalog Evidence row has a tag, but many claims outside the tables have none. | A single badge covers mixed paragraphs. SOC “SOURCED” also covers gate behavior. AP’s DESIGN PROPERTY covers a synthetic 47/50. Clinical’s DESIGN PROPERTY covers invented cases and a directional guarantee. Tag each claim at use. The catalog overview, landing card and clinical flow variously turn 47 similar cases into 47 cardiac events or ICU cases. Use 14 ICU dispositions among 47 throughout. |
| C4 · Three layers | All four flows specify factors and ranked actions (Capture), then an outcome (Compound). Claims has a correction, SOC an investigation, AP a resolution and ED a disposition requiring adjudication. | Under Transfer, explicitly show an eligible query for the next reviewer. A modeled cohort annotated by the demo is different from an API response. The opt-in prediction response returns aggregate quality, variance, confidence and counts, or insufficient records. Attribute any individual chart, diagnosis or expert note to its source system. Keep action authority visible in every flow. [Prediction contract](../../hosted/jm_hosted/brain.py) · [Scoped routes](../../hosted/jm_hosted/routers/brain.py) |

The page promises learning at about 200 outcomes, while the examples show OPEN at 340, 312, 50 and 312. Counts illustrate a state. Coverage and verified results matter by category. The code sample also uses action names as categories, omits the separate action vocabulary and equates recording an executed action with updating the model. Replace it with a tested score/verify example that distinguishes category, recommended action, executed action and evidence. Check the actual response before displaying an update.

## 5. Factual verification

Public-web checks on 20 December 2026 used the named publisher, title or author, year, exact amount and metric variants. “Not found” means the specific figure with the claimed unit and population could not be verified publicly. Related publications below identify what was actually measured. They do not validate the scenario inputs.

| ID · catalog claim | Search result | Publication decision and evidence |
|---|---|---|
| D1 · Deloitte 2024, $4,200/misrouted claim | **Not found.** No matching Insurance Operations Benchmark or per-misroute table located. Deloitte’s rate-accuracy publication concerns misrated policies and remediation. | Remove attribution. Ask the carrier for incremental handling time, expense and an adjudicated routing-error count. [Deloitte rate accuracy assessment](https://www2.deloitte.com/content/dam/Deloitte/us/Documents/finance/us-state-rate-accuracy-assessment.pdf) |
| D2 · Ponemon 2024, $340/Tier 2 escalation | **Not found.** No matching table in a 2024 SOC productivity study located. A Ponemon malware-containment study prices wasted staff time at $62/hour and estimates roughly $25,000/week for the study organizations. | Different year, activity and unit. Keep $340 only as a scenario assumption or use local handling hours × loaded hourly cost. [Ponemon malware-containment study, table 1](https://www.ponemon.org/local/upload/file/Damballa%20Malware%20Containment%20FINAL%203.pdf#page=9) |
| D3 · Ponemon 2024, 94% of all alerts are false positives | **Not found.** The named report/figure was not located. The nearby Ponemon study measures hours spent investigating erroneous malware alerts. | Remove the population claim. For the fictional source, 303 of 312 reviewed alerts were false positives. State the selection rule. [Ponemon study](https://www.ponemon.org/local/upload/file/Damballa%20Malware%20Containment%20FINAL%203.pdf) |
| D4 · Ardent 2024, $47/exception escalation | **Not found.** The report exists. Its best-in-class comparison gives all-inclusive cost per invoice of $2.78 versus $12.88 for others. | Neither number is marginal escalation cost. Keep the $47 input editable. [Ardent, State of ePayables 2024, best-in-class comparison](https://go.corcentric.com/rs/787-PWO-482/images/Ardent-Partners-State-of-ePayables-2024.pdf) |
| D5 · McKinsey, six months for a junior adjuster to ramp | **Not found.** McKinsey reports six to nine months for screening, matching and onboarding a qualified life-insurance agent in China. | Different role, market and endpoint. Remove McKinsey from the curve. Define proficiency and measure it in the carrier’s junior cohort. [McKinsey agency-channel study](https://www.mckinsey.com/industries/financial-services/our-insights/life-insurance-in-china-four-priorities-to-transform-the-agency-channel) |
| D6a · Ardent 2024, 8% invoice exception rate | **Not found as cited.** The published comparison is 9.0% best-in-class and 22.0% all others. | Source those cohorts if context is needed. Retain Meridian’s assumed 8% independently to preserve its dashboard. [Ardent 2024 comparison](https://go.corcentric.com/rs/787-PWO-482/images/Ardent-Partners-State-of-ePayables-2024.pdf) |
| D6b · Yancey et al., Annals of Emergency Medicine 2023, 5–7% undertriage-to-adverse-event rate | **Not found.** A relevant study by Sax et al. used 5,315,176 adult encounters across 21 EDs and classified 3.3% as undertriaged with ESI v4. | Different authors, journal and endpoint. Remove the 10–14/day inference. [Sax et al., JAMA Network Open](https://pmc.ncbi.nlm.nih.gov/articles/PMC10024207/) |
| D6c · AHRQ handbook, ESI does not learn from outcomes | **Found for the narrower design description.** The handbook specifies a five-level triage algorithm. It does not document automatic local outcome-based updates. | Say “ESI provides a five-level assessment framework.” Avoid extending that observation to every EHR, hospital review program or ESI-based decision-support product. [AHRQ handbook v4](https://www.govinfo.gov/content/pkg/GOVPUB-HE20_6500-PURL-gpo23161/pdf/GOVPUB-HE20_6500-PURL-gpo23161.pdf) · [ENA current handbook and portfolio](https://www.ena.org/education/emergency-nursing-triage-education-program/triage-portfolio) |

## 6. Prioritized changes and exact replacement text

Use the following copy in both artifacts where the same claim appears. P0 edits precede external circulation. P1 edits make the launch demo and partner conversation easier to follow.

| Priority and placement | Replacement copy |
|---|---|
| P0 · Hero headline and definition | **When your best adjuster retires, what does the next adjuster know?** An Enterprise Brain is a decision-learning API. Your claims system sends JM the details of a routing decision. Your team records how the claim resolved. On the next similar claim, JM ranks the available actions using verified outcomes. The adjuster chooses the route. |
| P0 · Trust heading and gate | **When does JM update a recommendation?** JM checks the evidence for each category. When the gate is closed, the team can still review a recommendation and record the outcome. Learning resumes when the category meets its evidence rule. Your workflow controls who can take action. |
| P0 · Insurance card, dollars and ending | **Linda’s last correction.** Before retiring, Linda flagged a commercial claim for inspection. On Wednesday, Alex sees an inspection recommendation on a similar claim. In this illustration, a 15-point routing-accuracy gap across 10,000 comparable claims means 1,500 additional routing errors a year. Multiply by your measured cost per error. **Linda is gone. Alex can still use what she taught the team.** |
| P0 · SOC card, dollars and ending | **Sarah’s week off.** In the fictional replay, 47 alerts reach Tier 2 under the baseline policy and 16 under the comparison policy. At an assumed $340 per escalation, the difference is $10,540. On the second alert, the analyst sees four related alerts and opens an investigation. **Same source. A different decision. Sarah’s junior can see why.** |
| P0 · AP card, dollars and ending | **Maria’s supplier queue.** Tom sees a $15 invoice variance and opens the supplier history. In this example, 47 of 50 reviewed exceptions were confirmed as rounding differences. Tom chooses whether to approve. The monthly model yields 320 fewer escalations. At $47 each, that is $15,040 in escalation expense. **The next time Maria is away, Tom can check what happened to the last fifty invoices.** |
| P0 · Replace clinical advisory, benefit and ending | **What happened after triage?** In this retrospective illustration, 14 of 47 synthetic encounters ended in ICU disposition within four hours. The quality team opens the records to review the original assessment in context. **Dr. Okafor can bring the next shift a specific group of cases to review together.** |
| P0 · Evidence key, repeated beside figures | **SIMULATED** — fictional people, records and demo observations. **MODELED** — arithmetic or projections from stated assumptions. **SOURCED** — published metric with population, unit and link. **DESIGN PROPERTY** — behavior supported by the named implementation or test. **NEEDS NEW RUN** — result to measure in a defined comparison. |
| P1 · Diagram caption | **Follow one claim.** ClaimCenter sends the category and factors → JM ranks routes and returns a receipt → the adjuster routes the claim → the claims team links the reviewed outcome to the receipt → JM checks whether the category can learn. With outcome retrieval enabled, the next adjuster can also see a summary of comparable outcomes. |
| P1 · Timing and pilot CTA | **Try one queue in shadow mode.** First, score one case and save its receipt. Next, link a reviewed outcome. As cases close, compare recommendations with your current routing policy on the same cases. Review coverage, routing errors and handling cost before changing the workflow. **Discuss a one-queue pilot.** |
| P1 · Partner framing | **Bring a workflow you already run.** Choose a recurring decision, the person accountable for it and the system that records what happened. We’ll map the receipt and outcome together, then compare JM with your current approach. |
| P1 · FAQ on sparse evidence | **What if a claim is still open?** Its receipt can wait for the reviewed outcome. The pilot reports how many decisions have usable evidence. A similar-case query with too few eligible records reports insufficient history. |

## 7. Recommended page structure for v4

1. **Definition and decision.** Hero copy above, one claims screen, “See the decision” primary CTA and “API docs” secondary link.
2. **One worked example.** Linda corrects a route, Alex sees the next case, the buyer opens the receipt. Caption fictional records at point of use.
3. **How it fits.** One diagram with arrows in both directions. Mark the workflow owner, outcome source, category gate and optional retrieval step.
4. **Evidence.** One reproducible chart showing the learning and frozen policies on the same cases. Expose outcome coverage, sample size and run mode. Keep unit economics in a separate modeled example.
5. **Explore by industry.** Four short, addressable tabs. Put the long demo beats behind “Open the scenario.” Label clinical as retrospective research.
6. **Where JM fits in your stack.** Use the integration comparison for platform buyers. Give ServiceNow and Theta-Rho a concrete first conversation about one queue and one outcome owner.
7. **Pilot, FAQ and next step.** Show first score, first verified receipt and shadow comparison as distinct milestones. Answer data ownership and retention questions with the applicable configuration. Close with the pilot CTA and a technical path to the quickstart, demo and founder details.
