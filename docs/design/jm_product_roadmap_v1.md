# JM product roadmap · Enterprise Brain

**Reviewed 15 December 2026 at `f55c93a`. Release decision: hold the live paid pilot.** A PostgreSQL-backed verification can permit learning when the same category would be held closed in memory. First establish that both paths make the same decision after a shift and a restart. Then qualify one consented HubSpot support workflow in shadow. The existing replay can be shown today. [Hosted release audit](../../hosted/docs/jm_sweep_v330.md) · [Execution plan and dispatch cards](jm_v2_execution_plan_v1.md#p0-dispatch)

## 1. What the checkout delivers

The standalone app's generated OpenAPI has **112 HTTP method/path pairs across 97 paths**. The count includes the conservation router factory and excludes static files, docs and the hidden dashboard alias. The combined app exposes JM under `/jm`. The dashboard has Overview, Entities and Connectors. The registry has HubSpot, Google Calendar and Slack. Hosted Alembic has **33 numbered revisions**, 000 through 032, with one head, `032_regime`. The last JM-SWEEP run recorded **800 root passed, 1 deselected** and **778 hosted passed, 1 skipped**. Seven shared tests passed separately. These are recorded runs at the sweep, distinct from the product review's earlier snapshot. [App mounts](../../hosted/jm_hosted/main.py) · [Combined app](../../combined_app.py) · [Migration history](../../hosted/migrations/versions) · [Session record](../session_state.md#jm-sweep-hosted-v330-pre-release-audit)

| Capability | Implemented | Qualification gap |
|---|---|---|
| Verify and conservation | Receipt-bound score/verify, category gate and regime/qualification logic exist. The memory path feeds the detector. | Persistent verify omits forced closure and detector integration. A green infrastructure suite did not qualify learning under drift. [Verify](../../hosted/jm_hosted/routers/verify.py) · [Durable flow](../../hosted/jm_hosted/storage/flows.py) |
| Expert feedback | The engine applies weighted explicit/implicit preferences to a registered scorer. The database stores events, encrypted context, config and stats. | The DB branch of `apply_queued_feedback` returns zero in the **router**. Durable submission does not register a durable scorer. A stored event proves receipt, not a changed ranking. [Engine](../../hosted/jm_hosted/feedback/engine.py) · [Router](../../hosted/jm_hosted/routers/feedback.py) |
| Temporal API | The diff joins source entities to the requested active space and bounds verified accuracy by issuance window. | Validity always emits `valid_to: null`. Ordinary unlink loses the active row. Removals and gate transitions are empty in both paths. Only memory diff supplies regime events. [Temporal queries](../../hosted/jm_hosted/routers/temporal.py) · [Link operations](../../hosted/jm_hosted/routers/entities.py) |
| Connector intake and Dream | HubSpot's adapter contains live CRM and fixture transports. A newly created worker can use `HUBSPOT_API_KEY` only for the authenticated `JM_CONNECTOR_TENANT_ID` with eligible retention. Status reports mode. Public sync is owner-gated. | Credentials alone must never select live data for another tenant. Worker cursor, deduplication and connector-enrichment state need durable ownership. The tenant-wide Dream fallback compares a tenant string with scoped closure tuples. A mocked page cannot qualify a real installation. [Router](../../hosted/jm_hosted/routers/connectors.py) · [Adapter](../../hosted/jm_hosted/connectors/hubspot.py) · [Worker](../../hosted/jm_hosted/connectors/worker.py) |
| Human review | Owners/verifiers can dispose of feedback. Owners can resolve merge candidates. | The queue reads the in-process engine, dispositions live in application dictionaries, and merge effects use the worker store. Durable feedback statistics do not restore those queues on restart. [Dashboard](../../hosted/jm_hosted/routers/dashboard.py) |

## 2. Competitive evidence

USD list prices from the [product review, §3](jm_product_review_v1.md), checked there on 15 December 2026. Procurement units differ. A JM score, retrieval, token, ingestion credit and named seat are not interchangeable.

| Alternative | Price in the source review | Buyer risk and JM response |
|---|---|---|
| Mem0 | Free and Custom by quote. Free allowances change after the first 30 days with the customer's model key. | Background consolidation, history import and enterprise controls already exist elsewhere. Demonstrate one receipt, its later label and the resulting change in permitted action. [Pricing](https://mem0.ai/pricing) |
| Zep | Free 10k credits/month. Flex $125/month for 50k, then $25/10k. Flex Plus $375/month for 200k, then $75/40k. Enterprise quoted. | Its temporal graph visualizer and governance make it credible for investigations. Demonstrate scoped retirement and historical receipts before selling JM's audit story. [Pricing](https://www.getzep.com/pricing) |
| Letta | Free. Pro $20/month. Teams Pro $20/seat/month. Enterprise custom. Sandboxes $0.24/$0.47/$0.70 per running hour. | An agent runtime can own the integration. Show score/verify from the buyer's existing support workflow. [Pricing](https://docs.letta.com/pricing) |
| Graphon | Free $0, Personal $25, Team $100, Business $500/month. Enterprise quoted. | Searchable object storage, cited answers and Team RBAC address a different initial purchase. Qualify whether the buyer has repeated decisions with observable outcomes. [Pricing](https://graphon.ai/pricing) |
| LangMem / LangGraph | Library has no listed per-memory subscription. Optional LangSmith Developer $0/seat/month, Plus $39/seat/month plus usage, Enterprise custom. | Building internally combines checkpoints, memory and tracing. Compare the effort to handle duplicate labels, scoped closure and restart. [SDK](https://langchain-ai.github.io/langmem/) · [Pricing](https://www.langchain.com/pricing) |
| Cognee | Standard $0, Premium $99/month, each with $10 introductory usage. Business $499/month includes $250 monthly usage. Incremental $0.10/million tokens. Enterprise BYOC quoted. | Ontology tooling and enterprise residency can win procurement. Offer measured recovery and regions for the selected installation. [Pricing](https://www.cognee.ai/pricing) |
| AmpUp | Sales application Starter/Pro/Power $450/$1,350/$2,250 per seat/year. Enterprise custom. Standalone memory price unestablished. | Its outcome-learned memory challenges any exclusivity claim. Demonstrate the combination of a scored action, mature evidence, category policy and bounded effects. [Research](https://www.ampup.ai/papers/ampup-memory-outcome-learned-agent-memory.pdf) · [Plans](https://www.ampup.ai/pricing) |

## 3. What the buyer can see in 60 seconds

| Time | Demonstration possible now | What the viewer can verify |
|---|---|---|
| 0–15 s | Open the precomputed Score & Watch page. Identify the fixture, frozen arm and learning arm. | Both recommendations refer to the same case. |
| 15–35 s | Reveal a recorded action. Compare recommendations with the label. | One decision can be inspected independently of aggregate accuracy. |
| 35–60 s | Run the remaining cases and inspect cumulative counts and the decision log. | The sample, denominators and gap are visible. The page replays a recorded sequence. |

The HF variant can call JM when configured and reports replay fallback. Starting that variant with valid credentials does not connect Slack or generate fresh verified labels. Message count alone determines neither entity count, pattern count nor accuracy. Reserve the live demo for a warmed, scoped tenant with consent, a known source change, an explicit score and an independently observed outcome. Time it before advertising a live 60-second journey. [Static demo](../../experiments/je-demo/index.html) · [Live/replay adapter](../../experiments/je-demo/hf/app.py) · [Feedback design](jm_expert_feedback_design_v3.md)

## 4. P0 · Paid shadow pilot release gates

The first buyer is an operations owner evaluating one HubSpot-fed support escalation workflow. Humans retain execution authority. The eight prompts cover the product review's five P0 recommendations plus the later release audit. Workforce federation, deprovisioning, exportable audit and a measured restore move forward from the old P2 list. A private fixture demo can proceed independently.

| Gate | Why a pilot fails without it | Acceptance evidence |
|---|---|---|
| GATE | Durable scoring can adapt during a forced closure. | Same receipt sequence, gate transitions and checkpoint behavior in memory and persistent storage, including restart. |
| FEEDBACK | A reviewer can submit a correction without a durable preference update. | An eligible correction changes the issuing scorer once. Verified coverage is unchanged. |
| INTAKE | A worker can lose its cursor or enrichment state, or apply effects across a closed scope. | One authorized live installation, replay-safe cursor and Dream effects, cross-tenant and closed-scope checks. |
| REVIEW | Two operators can see different queue state after failover. | Audited durable dispositions and one reversible authorized merge visible from a second worker. |
| HISTORY | A buyer investigating a withdrawn relationship cannot tell when it stopped influencing the workflow. | Scoped retirement, real gate and regime history, erasure and explicit historical coverage limits. |
| ACCESS | The proposed enterprise pilot needs revocable workforce access and customer-readable audit history. | One enrolled IdP, role-denial and removal evidence, scoped export. Confirm additional procurement demands before accepting the pilot. |
| RESTORE | The sponsor cannot assess downtime, lost decisions or reappearance of erased data. | Representative restore from backup, measured RTO/RPO, region, support and rollback owners. |
| PILOT | A working connector cannot establish whether the purchased workflow helps. | End-to-end shadow rehearsal, frozen comparator, cost and coverage scorecard, release and billing reconciliation. |

## 5. P1 · v3.4 buyer-impact order

1. **JM-P1-SCORECARD · Workflow value and receipt replay.** Build on PILOT and HISTORY. Productize the paired frozen-control scorecard, export and as-issued explanation with model, epoch and factor provenance. Acceptance: reproduce a disputed receipt under the original revision and reconcile delayed-label denominators with the ledger.
2. **JM-P1-ALERTS · Operating metrics and tested alerts.** Build on GATE and RESTORE. Export bounded-cardinality metrics, route closure/requalification to the enrolled operator, and exercise delivery, retry and acknowledgment. Preserve the manual escalation path until delivery is qualified.
3. **JM-P1-WEBHOOK · Signed generic event intake.** Reuse INTAKE enrollment, deduplication, retention and quotas for an authenticated, signed, size-bounded event inlet with versioned field mapping and replay protection. Test invalid signatures, duplicate keys and cross-space access before enabling a second source.
4. **JM-P1-SANDBOX · Disposable playground and one starter.** After WEBHOOK, seed/reset an isolated revenue-operations example with visible fixture/live mode, delayed labels and an explicit score/verify call. Measure time to the first inspected receipt from a fresh account.
5. **JM-P1-IMPORT · Historical bulk import.** Reuse WEBHOOK mapping and inbox keys. Preview and validate scoped rows, resume partial imports and report rejected rows. Keep imported history identifiable and prevent future labels from entering a historical score.
6. **JM-P1-MCP · Scoped MCP tools.** After SANDBOX, expose least-privilege JM tools over the qualified API. Demonstrate one read and one explicitly authorized decision in the reference workflow, plus tenant denial and auditable receipts.

## 6. P2 · Demand-led extensions

Defer the next named connector (including the design's proposed email connector) until a sponsor supplies authorized data and labels. Defer additional IdPs, BYOC, multi-region operation, additional workflow templates and a broad command-line/tool catalog until a signed requirement justifies them. SCIM, a specified region or contractual service levels become entry conditions if a named buyer requires them. An unavailable mandatory control disqualifies that deployment. Record the gap or choose a different buyer before onboarding.

## 7. Pricing and feature gates

The source identifies Free as the public offer. Code defines **Free $0 / 10k issued decisions / 1 space**, **Pro $19 / 50k / 5**, and **Scale $49 / 250k / 25** per month. Catalog IDs come from the environment. Availability of paid checkout, existing subscribers and realized revenue require separate confirmation. Preserve any existing Scale agreements. [Entitlements](../../hosted/jm_hosted/billing/tiers.py) · [Billing runbook](../../hosted/docs/runbook.md) · [Product review §7](jm_product_review_v1.md)

| Proposed price test | Monthly / annualized per account | Included use and conditions for quoting |
|---|---:|---|
| Free | $0 / $0 | 10k scores, one space, manual shadow workflow and SDK. |
| Builder | $19 / $228 | 50k scores, five spaces, schedules, outbound hooks and self-serve usage after catalog and entitlement checks. Proposed label for the Pro-sized offer. |
| Team Pilot | $249 / $2,988 | 250k scores, 25 spaces, one qualified connector, shared review and an operator-produced workflow scorecard. Use named human escalation in the P0 agreement. Automated alerts and self-service scorecards enter the offer after P1 acceptance. |
| Enterprise pilot | From $2,000 / $24,000 | From 1M scores, accepted workforce federation, audit export, named region, measured recovery and support by agreement. Provision and verify custom quotas before quoting. |

Retain basic receipt access, verification and gate protection across tiers. At the issue cap, allow delayed verification of issued receipts. The $249 test buys operation of a shared workflow at the same volume as Scale. Zep's $125 Flex and Graphon's $100 Team establish adjacent buying budgets, not willingness to pay for JM. Validate price with sponsor interviews, a written quote and measured support, retention and connector costs. Annualized figures assume twelve months at list. [Competitive price sources in §2](#2-competitive-evidence)

## 8. P0 implementation prompts

Dispatch the eight cards in the execution plan using its shared STEP -1, targeted baseline, §3 constraints and §7 exit. The scopes below identify the implementation boundary. Each full card lists existing repo-relative source and test files, changes, dependencies and proof. No P1 feature gates the v3.3.1 release.

- **[JM-P0-GATE](jm_v2_execution_plan_v1.md#ticket-gate) · Make persistent verification honor category closure.** Compare identical receipt sequences in memory and on SQLite/PostgreSQL. A shift closes only the affected scope, a duplicate final produces one observation, a restart mid-closure keeps learning suspended, and authorized resolution/requalification resumes at the same decision. Race two replicas and inspect checkpoint revisions as well as the gate response.
- **[JM-P0-FEEDBACK](jm_v2_execution_plan_v1.md#ticket-feedback) · Apply durable receipt-bound preferences exactly once.** Exercise explicit and implicit weights, closed/open categories, wrong tenant/space, duplicate submission, concurrent drain, crash before commit and restart-and-rescore. Compare the expected preference update with the memory implementation. Feedback alone must never increment verified coverage or open a gate.
- **[JM-P0-INTAKE](jm_v2_execution_plan_v1.md#ticket-intake) · Persist HubSpot intake and scope connector Dream.** Prove replay after crash/429/partial page, revocation, ZDR and another tenant, mixed closures, and two workers consuming once. Verify dashboard and native sync show the same mode. Intake alone issues zero scores and learns zero outcomes. Run a separately consented HubSpot sandbox backfill plus incremental sync; record opaque source IDs and watermarks. Mock transport qualifies CI only.
- **[JM-P0-REVIEW](jm_v2_execution_plan_v1.md#ticket-review) · Make human review decisions survive failover.** Cover all six actions, two replicas resolving one item, role/tenant denial and restart with a new application instance. A deferred candidate can be revisited. Confirm one authorized merge effect, reversal of a mistaken pilot merge and an unchanged historical receipt.
- **[JM-P0-HISTORY](jm_v2_execution_plan_v1.md#ticket-history) · Deliver scoped relationship and decision history.** Create, retire and re-create a link at window boundaries. Compare validity and diffs across restart on both dialects. Exercise another tenant, two spaces for one tenant, erased subjects, and an open then closed category. Assert existing active-link consumers and current response keys remain compatible.
- **[JM-P0-ACCESS](jm_v2_execution_plan_v1.md#ticket-access) · Qualify workforce access and tenant audit export.** Prove login, restricted roles, tenant isolation, removal of an active user within the agreed revocation window, retained machine-key scope and export denial for other tenants. Exercise a controlled IdP in CI and collect a buyer-IdP login/revoke/export trace during onboarding. SCIM is a condition if the buyer mandates it.
- **[JM-P0-RESTORE](jm_v2_execution_plan_v1.md#ticket-restore) · Measure recovery and publish the operating terms.** Produce a redacted dated drill record with measured RTO and RPO, erasure/key checks and who can page or roll back. Rehearse against the final migration head before sign-off. A migration up/down or a passing recovery fixture alone cannot satisfy this ticket.
- **[JM-P0-PILOT](jm_v2_execution_plan_v1.md#ticket-pilot) · Qualify the integrated shadow workflow and release.** Trace a real authorized source change through explicit score, later verify, scoped gate and audit. Show a duplicate, dispute, shift, restart, rollback and the correct tenant export. Record denominators, paired difference and uncertainty, costly misses, label coverage/delay and reviewer time. Repeat RESTORE on the final head and compare with the agreed targets. Validate catalog/entitlements and delayed verify at cap. Record accepted/failed gates, owner and evidence. A simulated rehearsal cannot close customer-dependent gates.

## 9. Execution sequence

| Work that can start | Dependency to finish | Integration boundary |
|---|---|---|
| GATE, ACCESS discovery, RESTORE rehearsal setup | Start at the reviewed head. Obtain IdP, provider sandbox, backup access and buyer consent early. | GATE defines durable closure events. RESTORE owns the runbook. ACCESS owns identity and export. |
| FEEDBACK, INTAKE and HISTORY | GATE's effective-state contract. | Separate domain work. A single integrator lands migrations in order against the merged head and coordinates shared model, routing, readiness and test edits. |
| REVIEW | Both FEEDBACK and INTAKE committed. | Consume durable event/candidate identifiers. Serialize any further writes to connector and feedback routers. |
| PILOT and release decision | All seven other P0 cards and their recorded evidence. | Repeat the restore on the final schema, run the integrated proof and attach a signed result. A release hold stays open if a mandatory live proof is absent. |

The longest dependency chain in engineering steps is GATE → FEEDBACK **or** INTAKE → REVIEW → PILOT. It need not wait for generic events, multi-provider OAuth or a production playground. Calendar time can instead be set by provider access, buyer SSO, a restore window or mature labels. Parallel work uses separate worktrees and disposable databases where needed. Shared files, Alembic revisions and session entries have a serial merge owner. The current queue is **14 remaining prompts (8 P0 + 6 P1)**. Deployment and customer acceptance are operating milestones.

## 10. Decisions for the founder

1. Name the sponsor and one workflow with mature labels. Use a synthetic replay for prospects still seeking a use case.
2. Confirm the evidence policy, retention and reviewer authority with the buyer. Keep automated execution disabled through the pilot.
3. Approve the fail-closed handling of connector Dream effects with unknown scope. Require a reviewable reason whenever work is deferred.
4. Choose the IdP, deployment region, recovery objectives and support window before finalizing the quote. Agree which unmet controls preclude onboarding.
5. Choose Team or negotiated Enterprise pricing after validating the catalog and support burden. Obtain a signed threshold for net benefit and a decision date.

## 11. Post-P0 Pilot Checklist

P0 closes engineering and qualification for the agreed deployment. **Start a real pilot only once its customer-specific approvals and operational gates below are signed.** An accepted trial, a paid order and realized revenue are separate milestones.

| When | Accountable owner | Required evidence and go/no-go decision |
|---|---|---|
| Before handling customer data | Buyer sponsor + security lead | Named workflow, human decision owner, allowed fields/scopes, retention/erasure terms, region for primary/backup, IdP requirements, DPA and security approval. Record the decision if a requirement is unmet. |
| Before enabling intake | CRM owner + operator | Consent for one full-retention installation, least-privilege credentials, worker isolation, tenant-bound live status, known source record, initial/incremental watermarks, successful revoke and kill switch. Exclude fixtures from live traffic and metrics. |
| Before admitting reviewers | IT owner | Buyer-IdP login, negative cross-tenant check, role mapping, active-session revocation, test audit export and retention agreement. |
| Before production shadow traffic | SRE + sponsor | Release SHA and migration head, dated final-schema restore and rollback evidence, measured RTO/RPO versus signed targets, erasure replay, historical sealing, alerts or staffed monitoring, named escalation contact and support hours. |
| Before measuring value | Operations lead + analyst | Freeze both starting snapshots. Pre-register category/action mix, outcome source and maturity window, minimum coverage, paired comparison, costly-miss weights, reviewer cost and success threshold. Score before labels arrive. |
| During the pilot | Founder + authorized reviewer | Adjudicate the first 50 distinct HubSpot events in shadow and version the identity/link policy. Report false merges/links and uncertain bands. Keep unsupported classes under review. Reassess prospectively at event 200. Track verified support interactions separately. [Calibration protocol](jm_v2_design_v1.md#211-pilot-configuration) |
| At the decision date | Buyer sponsor + finance | Present denominators, label delay/coverage, paired benefit and uncertainty, costly misses and net savings after review and fees. Show one dispute, duplicate, closure and recovery. Sign expand, extend or stop, with data export/erasure and credential revocation on exit. |
| To count the first paid customer | Founder + procurement/billing owner | Execute order and support terms, confirm SKU, effective quotas, price and invoice recipient, reconcile payment or contracted receivable against the signed order. Track cash collected separately. |
