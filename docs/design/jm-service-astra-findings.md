# JM-Service Plan — Astra Review Findings

## Summary

- Total findings: 21
- P1 (must fix): 12
- P2 (should fix): 8
- P3 (nice to have): 1

Locations refer to the original in-repository `jm-service Plan.md` unless marked HTML. The review covers the document and proposed implementation; it is not a production certification.

## P1 Findings (must fix before execution)

### F-01: Execution plan / tree

**Location:** 223–290  
**Issue:** The proposed jm_service package shadows the existing DLJ module. Its deployment and migration commands can target the running product.  
**Fix:** Isolate jm_hosted, Alembic, Railway project, DB, worker and credentials.

### F-02: Billing lifecycle

**Location:** 56–66, 471–485  
**Issue:** Lemon Squeezy is closing. A payment webhook cannot count API requests or safely collect fractional usage.  
**Original review fix (superseded):** The review proposed Stripe metering. The [current JM billing plan](jm-service-Plan.md) uses Paddle, a receipt-level usage ledger, signed lifecycle webhooks and monthly reconciliation. The [DLJ cutover checklist](dlj_product_design_v1.md#dlj-paddle-cutover) tracks existing subscribers.

### F-03: Conservation and learning API

**Location:** 378–451, 553–565  
**Issue:** The scorer takes a category index and numeric vector. check_gate, learn and the stated DomainConfig path are unsupported. Cold admission and corrections were undefined.  
**Fix:** Pin GAE 0.8.0, use its real calls and specify the gate population, thresholds, empty window and override handling.

### F-04: Durability and concurrency

**Location:** 290–375  
**Issue:** Mutable verdict columns contradict the append-only ledger. Two replicas can double-charge or lose updates. Centroids alone omit scorer runtime state.  
**Fix:** Separate scores and observations, define scoped idempotency and lock order, serialize changes and rebuild from immutable history.

### F-05: API contracts

**Location:** 25–36, 378–458  
**Issue:** Only three incomplete handlers represented a larger API. Listing, usage, ledger, health, errors and webhook management lacked wire types.  
**Fix:** Supply a method/path/access/status registry, executable Pydantic models, a standard error envelope and pagination rules.

### F-06: Tenant and oracle authority

**Location:** 323–355, 595–623  
**Issue:** A receipt alone does not prove action execution or authorize durable learning. The example verifies unused recommendations and trusts caller booleans.  
**Fix:** Record category and score context, require scoped verifier evidence and executed action, distinguish abstention from correction, score only the executed branch.

### F-07: Database and migration ownership

**Location:** 246–288, 290–375  
**Issue:** Tier history, billing identifiers, event delivery, replay fields, tenancy constraints and query indices were incomplete.  
**Fix:** Map the storage contract to four migrations including periods, immutable snapshots, constrained outcomes and both outboxes.

### F-08: Economic arithmetic and deployment rates

**Location:** 56–78, 197–222, 710–722  
**Issue:** CPU minutes were called hours. $19 was called a floor, 250× a margin, and high-volume Builder sales were counted as profit.  
**Fix:** Use Railway minimum and measured usage, distinguish contribution from revenue, show both prices and recompute breakeven.

### F-09: Compatibility mapping

**Location:** 427–457  
**Issue:** Unstructured state and question definitions do not supply observed numeric factors. The example could not compile.  
**Fix:** Ship a bounded JSON-state Choice adapter, validate the configured mapping and return 422 for unsupported requests.

### F-10: Benchmark attribution

**Location:** 633–645, 666–676, 710–722  
**Issue:** The public BPI replay has no adjudicated accuracy baseline. Coverage and best-checkpoint accuracy came from a separate scenario.  
**Fix:** Give both populations, exposure counts, checkpoint selection and the final accuracy. Separate search retrieval gains from oracle validation.

### F-11: Production release sequence

**Location:** 38–55, 459–517  
**Issue:** An unauthenticated in-memory beta preceded tenant isolation. Migrations ran after deployment; provider configuration changes during the launch window.  
**Fix:** Gate external traffic on tenant tests and migrations, use dedicated service settings and pre-deploy upgrade, practice rollback and restore.

### F-12: Feedback delivery

**Location:** 357–367, 416–425  
**Issue:** Inline callback and plaintext signing key left failure, replay, secret rotation and tenant-supplied destinations unspecified.  
**Fix:** Use encrypted per-hook secrets, bounded outbound delivery and signed event IDs with retry/dead-letter rules.

## P2 Findings (should fix)

### F-13: Entitlements and tier changes

**Location:** 79–172, 475–481, 714–720  
**Issue:** Explorer learning and free JEV conflicted, Volume add-on and availability targets varied, and no transition path existed.  
**Fix:** Use one entitlement matrix, period boundaries, approval for Volume, charge snapshots and downgrade rules.

### F-14: Execution schedule and tests

**Location:** 259–289, 459–485, 567–577, 697–707  
**Issue:** Weekly totals, launch week, SDK placement and prompt outputs disagreed; router tests and actual day assignments were missing.  
**Fix:** Use eight dependent prompts with incremental/cumulative test counts, daily gates, named fixtures and post-launch adapters.

### F-15: Market claims

**Location:** 7–19, 155–196, 589–632  
**Issue:** Funding was conflated with ARR and a candidate list used as proof that every competing product lacks learning.  
**Fix:** Source funding and example endpoints, retain the shortlist, qualify unverified features, and keep the sidecar pitch.

### F-16: JEV measurement

**Location:** 647–661  
**Issue:** Counterfactual savings and catch-up time had no labels, denominators or monetary inputs.  
**Fix:** Score both policies before verification, report paired realized comparisons with coverage and return null for unsupported estimates.

### F-17: Oracle validation

**Location:** 633–645, 666–685, 710–714  
**Issue:** A single accuracy threshold could mask false confirmations, delayed outcomes and biased coverage.  
**Fix:** Gate each version on a separated adjudicated holdout with confusion counts, coverage, recurrence maturity and a withdrawal rule.

### F-18: Rate limits, telemetry and recovery

**Location:** 267–274, 486–552, 710–722  
**Issue:** Replicas did not share a limiter, and no thresholds, owner or action existed for outages, rejection spikes or closed gates.  
**Fix:** Specify shared per-key limits, tenant quotas, external health probes, alert thresholds and restore drills.

### F-19: Revenue assumptions and strategy

**Location:** 567–577, 624–631, 697–721  
**Issue:** Internal DLJ transfers counted as new revenue and zero customers supposedly cost nothing. Integrations promised results before validation.  
**Fix:** Distinguish receipts from forecasts, explicitly allow zero external revenue, align roadmap and test each partner oracle.

### F-20: Artifact identity and cross-document evidence

**Location:** 1–5, 633–645  
**Issue:** Repository filenames use spaces; the specified hyphenated path was absent. MCDM That Learns.md (original lines 51–99, 367–446, 571–595 and 658–729) combined two evidence populations, implied drop-in replacement, used a different vendor list and described unvalidated oracles as shipped.  
**Fix:** Publish identical Markdown at both paths, retain HTML, and synchronize the strategy, evidence populations, competitor shortlist and oracle maturity with MCDM That Learns.md.

## P3 Findings (nice to have)

### F-21: HTML document structure

**Location:** HTML 1–5, 80–86  
**Issue:** Title and metadata were inside body. The revised wide tables also overflowed a 390px viewport during QA.  
**Fix:** Repair head/body and metadata, contain wide tables and retain tier cards, typography and theme.

## Resolution and verification

All 12 P1 and 8 P2 findings were fixed in the revised plan. The P3 HTML repair was also applied. Code, production deployment and billing accounts remain outside this document review.

| Cross-document check | Verified result |
| --- | --- |
| Strategy | Keep the upstream classifier. Score an explicit numeric decision space; the Choice demo has a bounded mapping. |
| BPI and scenario evidence | 5,000 public replay cases, 3,279 auto-verdicts. Separate scenario: 177/450 (39.3%), best-checkpoint 76.7%, final 72.7%. |
| Competition | The 14 external candidate rows and their evidence status match verbatim. |
| Oracles | The same five domains, outcome signals and maturity statements appear in both tables. |

The plan contains 16 HTTP operations, 12 tables across four migrations and eight prompts targeting 115 Python plus five adapter cases. The weekly cumulative counts are 40, 75, 90, 110, 115 and 120. These are implementation targets. No release tests have been represented as already shipped.

Validation executed against the documents:

- Both plan Markdown paths are byte-identical. The canonical plan has 597 lines, 7,198 whitespace-delimited words and 34 section headings. All ten requested numeric checks passed and the plan has no stale Fable annotations.
- Instantiated the Pydantic v2 models and generated JSON Schema for the wire types. Executed the score, corrected update, admission-boundary and JSON tensor round-trip checks with installed graph-attention-engine 0.8.0.
- Applied the complete four-migration SQL in a transaction on disposable PostgreSQL 17.9. All 12 tables, indices and foreign keys were accepted. Rolled back and stopped the instance. PostgreSQL 16 migration CI remains a release gate.
- Parsed the Railway TOML example and validated HTML with a strict HTML5 parser. Confirmed HTML code listings match the Markdown and local evidence links resolve. Headless Edge rendered four tier cards and all sections without page-level overflow at widths of 390px and 1280px.
- Checked all four cross-document dimensions against the supplied Markdown. The HTML plan and review are local artifacts. No publication or paid provider transaction was performed.

Commercial and operational authorities: [TypeSafe funding](https://typesafe.ai/blog/series-ai), [Railway rates](https://docs.railway.com/pricing/plans), [Railway deployment configuration](https://docs.railway.com/config-as-code/reference), [Lemon Squeezy closure](https://www.lemonsqueezy.com/blog/saying-goodbye-to-lemon-squeezy), [Stripe metering](https://docs.stripe.com/billing/subscriptions/usage-based/recording-usage-api).
