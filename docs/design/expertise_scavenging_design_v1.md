# Expertise Scavenging — Design Document v1

Reviewed December 21, 2026 · Approved specification for a measured, opt-in pilot

## Product and evidence

An expert can use an approved transcript, case note, or email to surface a plausible starting point for a new entity. A hint carries its source and requires review. The product promise for an established entity is testable: adding, reviewing, or deleting hints cannot change its primary ranking, gate, or history of verified outcomes. This specification does not promise a production accuracy lift. The benefit measured in the cold-start experiment was for a new adjuster with **zero** claims history. Extending eligibility to entities with one or more outcomes is a pilot policy.

### HARD-RELEVANCE · Relevance classification

| Signal | AUROC | Note |
|---|---|---|
| Factor proximity (centroid distance) | 0.909 | Strongest signal |
| Entity recognition alone | 0.692 | Too many false positives |
| Combined (factor + entity) | 0.880 | Proximity dominates |

Reported mean scores were 0.380 for adjacent topics, 0.380 for mixed discussion and 0.485 for direct claims segments. Entity recognition alone did not reliably resolve adjacent topics.

### HARD-EXTRACT · Injected extraction noise

| LLM Extraction Noise | AUROC | Verdict |
|---|---|---|
| 0.1-0.5 | 0.90-0.93 | Gate works reliably |
| 0.8-1.0 | 0.78-0.82 | Usable, losing signal |
| 1.5-2.0 | 0.69-0.72 | Gate unreliable — REJECT source |

### HARD-DILUTION · Increasing irrelevant meetings

| Irrelevant Meetings | No Gate R² | Gated R² | Gate Saves |
|---|---|---|---|
| 0 | 0.718 | 0.718 | 0 |
| 1 | 0.707 | 0.718 | +0.011 |
| 5 | 0.621 | 0.718 | +0.097 |
| 10 | 0.457 | 0.718 | +0.261 |
| 20 | 0.003 | 0.718 | +0.714 |

### HARD-COMBINED · Source-mixing strategies

| Strategy | R² | Δ vs baseline |
|---|---|---|
| Baseline (claims only) | 0.726 | — |
| No gate | 0.564 | -0.162 |
| Confidence gate | 0.620 | -0.106 |
| Relevance gate | 0.642 | -0.085 |
| Combined gate | 0.657 | -0.070 |

### HARD-ENTITY-NEW · New-adjuster result

| Scenario | R² | Note |
|---|---|---|
| Factor only (new adjuster) | -2.61 | No claims history |
| With meeting hints | -0.93 | +1.68, p<0.0001 |

### HARD-DISCOVERY · Team structure

| Baseline R² | With teams R² | Δ |
|---|---|---|
| 0.726 | 0.726 | 0.000 (p=0.99) |

These are reported experimental results. The dilution series has its own zero-meeting baseline of 0.718. The source-mixing comparison has a claims-only baseline of 0.726. The reported savings and deltas are preserved at the precision supplied; rounded endpoints need not subtract to the printed delta. The 0.097 result is a cumulative five-meeting difference. Negative cold-start R² after adding hints still falls below a mean-prediction baseline. The team experiment provides no basis for inheriting a colleague’s expertise. The noise axis is an experimental perturbation scale, not a probability of extraction correctness.

## 1. What the gate protects

Use three operator steps: inspect demand, scan a source, ingest a selected candidate. Verification, graduation, expiration, and erasure are lifecycle operations. A **primary outcome** is an independently observed operational result from a space-approved source, e.g. a settled claim or a completed advisory engagement. Document format alone establishes neither authority nor independence. An expert confirming a quotation is supporting its interpretation; that fact alone cannot verify an executed action.

Define scope as tenant, space, and registered subject entity UUID. The acting agent, the speaker, a mentioned colleague, and the subject are distinct. Require an explicit authorized subject binding (owner-confirmed mapping or a registry identifier from an approved connector); a name match only proposes a mapping. A new person must first be enrolled through the existing entity workflow. A new case type requires an already declared category and a supported entity representation; v1 creates neither categories nor entities from text. Never attribute Linda’s comments to Priya solely because both attended a meeting.

**History.** Count distinct primary receipts with one final CONFIRM or OVERRIDE that satisfies the space’s evidence policy, including outcomes recorded while learning was closed. Scope both receipt and subject to the space and tenant. Exclude NO_LABEL, duplicates, feedback actions, meeting hints, and unresolved provenance. Use a left join from eligible registry entities so zero is representable. Keep a durable per-entity graduation latch and reconcile it with the count; this is lifetime operational history within the space, independent of category gate windows and scorer switches. Existing receipts have no trusted document-origin field. A space owner may attest a bounded legacy connector/import population with an audit record. When unresolved history could change eligibility, report `history_unknown` and decline ingestion. Never classify missing attribution as a new entity.

**Policy.** Feature off by default. Owner-only versioned configuration sets trusted primary bindings, permitted evidence classes (cannot weaken the space’s evidence policy), extractor/calibration versions, source consent and retention, and graduation threshold T (integer 5–50, default 10). Freeze policy at preview and recheck at commit. Count < T is necessary for eligibility. At count ≥ T latch established in the same transaction as the qualifying final outcome. Lowering T applies immediately at read/write eligibility checks; raising T never automatically reopens a graduated entity. Reassess policy changes explicitly after evaluating a held-out cohort. Deletion/erasure removes personal state per retention rules. In an advisory-only space with no independent outcomes, show reviewed case material as advisory; it cannot promote itself to primary evidence.

**Graduation.** Use an abrupt stop for new admissions. For already outcome-reviewed hints show an advisory weight `max(0, 1 − n/T)`, where n is the verified primary count; the latch overrides the weight to zero. Use the weight only for optional hint ranking/display within the subject. Never multiply the canonical action probabilities by it. At T suppress active hints including previously issued pending hints from suggestion views, retain permitted audit history, and decline delayed review for further use. The primary centroid and conservation gate receive no synthetic update at graduation. A real primary verification can independently change the gate in its ordinary transaction. Empty or closed categories can present human review material; a gate opening is neither a scan prerequisite nor an instruction to learn from a source.

## 2. Demand and relevance

`GET /v1/spaces/{id}/expertise/demand?kind=…&limit=…&cursor=…` returns `{as_of, policy_version, scorer_revision, items, next_cursor}`. Use a discriminated union. Each item includes kind, category if known, scope identifiers, availability/reason, supporting count, and observation window. Four variants:

| kind | Additional fields | Interpretation |
| --- | --- | --- |
| uncertainty | category, pending_count, mean_uncertainty | From ordinary pending non-ACT receipts; R1 uses minimum divided by mean action distance, including 1 for ties. |
| boundary | category, scorer_type, sample_count, near_tie_fraction | Compare the two nearest **distinct actions** in retained primary samples. A normalized margin (second − first)/max(second, epsilon) near zero marks a boundary. Default descriptive cutoff 0.1; unavailable for fewer than two actions or no samples. |
| stale | agent_id, last_primary_decision_at, age_days | Reuse the configured F3 inactivity window. Agent inactivity does not identify a subject entity or make it eligible. |
| cold_start | entity_id, verified_primary, graduation_threshold, state | Include registered never-scored entities and entities with only pending receipts. Report indeterminate history separately. |

Use deterministic ordering by kind then stable scope ID/category and a scoped, versioned cursor. Paginate at query time (default 50, max 100). Page from a bounded snapshot or reject a changed snapshot with 409; no per-entity network calls. Aggregate demand from a bounded, documented sample (latest 100 eligible primary receipts per category for uncertainty/boundaries); include sampled/available counts. Return empty items for an empty inventory. Demand helps prioritize review and cannot confer eligibility.

**Proximity.** Use the space’s canonical ordered factor vector and category-specific minimum native distance across actions in a read-only, detached snapshot of the approved primary profile or GLVQ scorer. GLVQ chooses among prototypes within an action; taking the two nearest prototypes of one action does not imply an action boundary. Compare distances only within matching model geometry/category/schema. R1’s ratio can equal 1 both near and far from every centroid. R2 diagnostics summarize verified variance and do not return segment proximity. Call the common scoring adapter, never the public score endpoint during scan. Do not create a partition, receipt, ledger entry or quota charge for a dry run.

Admit at distance ≤ the versioned radius calibrated on independent labeled relevant/irrelevant segments for the same space or validated domain template, category and scorer type. Store the measured distance and cutoff; `relevance_score = 1/(1+d)` is a monotone display score for nonnegative d, not a probability. A calibration bundle records schema, model compatibility, validation dates, sample support, false-accept rate and subgroup results. Set a predeclared precision/false-accept operating target with the pilot owner; choose radius on calibration data and evaluate on separate held-out sources. Untrained or out-of-calibration geometry returns `uncalibrated`; offer manual inspection, no ingest. This also handles a brand-new space without a validated prior. An established space with a new entity can use its approved primary space geometry.

## 3. Scan and extraction

`POST /v1/spaces/{id}/expertise/scan` is owner-only, subject to the normal tenant fence, feature setting and input limits. A scan persists a **temporary preview**, never a decision. Body: `source_ref` (scoped opaque ID), `source_version`, `source_kind` (meeting, case_note, email), and exactly one input variant. A transcript contains ordered speaker/turn IDs and text; structured input contains typed rows, subject reference, category and named factor values; text contains a bounded plain-text document. Source kind and input format are independent. Treat speaker IDs as attribution context only. Owner enrollment defines source authority; client confidence, prompt instructions, unknown fields and claimed gate status cannot affect admission.

An adapter implements `extract(input, schema, budget) -> list[Candidate]`. Each candidate carries stable segment offsets/row index, supported entity binding, category, exact factor values plus units and evidence spans, extractor ID/version, and raw confidence features. The service owns validation and calibration. Structured parsing requires explicit types and declared units; deterministic text/transcript extraction uses versioned whole-field aliases, labeled values and subject spans. A word such as “risk” without a value and unit is insufficient. Ambiguous aliases, unresolved references, missing factors, conflicting values, booleans, nonfinite values and values outside [0,1] are rejected with a field code. Convert only declared source units by a versioned mapping before validation; no clipping, inferred zero, or silent padding. Profile vectors must have exactly the configured factors. If entity mapping would substitute a different vector, abstain with `factor_map_conflict`; scan, preview and issuance must use the identical vector.

Optional model extraction uses the same typed output, validation and capacity limits. No tool invocation, external lookup, or ability for document text to change policy. Remote providers require tenant opt-in, approved retention/region and redaction before dispatch. Timeout or malformed output cannot trigger a more permissive fallback. Disable persistent scanning/ingestion for ZDR tenants and whenever entity persistence or erasure controls are unavailable.

**Quality.** Per-segment confidence estimates the calibrated probability that the subject, category and entire factor vector were extracted correctly within declared tolerances. Calibrate by extractor/version, source kind and schema on adjudicated examples split by source/entity; never trust a model’s self-rated confidence. Default acceptance floor 0.80, configurable upward to 1.00 per space. Below-floor segments cannot be admitted, including when padded with good segments. Reject the whole source if its mean calibrated confidence falls below the floor (include every deterministic input unit, assign zero to unparseable units); reject invalid/empty input separately. No calibrated bundle means no automatic admission. An operator can inspect abstentions and resubmit corrected structured evidence. 0.60 is available for offline evaluation only. These are conservative product defaults; the noise experiment did not calibrate either cutoff.

**Response.** 200 `{scan_id, expires_at, policy_version, scorer_revision, extractor_version, calibration_version, segments_total, eligible_segments, eligible_entities, ingested:0, mean_confidence, reason_counts, items, next_cursor}`. Items contain opaque candidate ID, segment locator, subject/category if resolvable, approved normalized factors, confidence, distance, radius, decision and one primary reason. Apply deterministic reason priority: source_quality, invalid_factors/ambiguous_entity, history_unknown/established_entity, uncalibrated, low_confidence, outside_radius, eligible. Surface field detail independently. Counts sum to segments_total; entity counts are distinct. Example: six relevant segments referring to two established subjects produce eligible_segments=0, ingested=0 and `{"established_entity":6}`. Relevance can be reported when computed; avoid implying it was measured on early exits. Page results via `GET …/expertise/scans/{scan_id}` (owner). A successful scan never silently issues receipts.

Bound input before extraction: 256 KiB, 100 deterministic source units per scan, reject larger inputs with 413 before provider calls or preview writes. TTL 15 minutes, server clock. No retained raw document, speaker name, email address or model prompt. Keep encrypted scoped preview values and opaque upstream locators; fetching upstream text requires separate source permission. Erase previews, receipts, review records, deduplication records and caches on applicable erasure; omit source content and factor values from logs. Reapply the same checks after a retry or restart.

## 4. Ingest, verify and serve

`POST …/expertise/ingest` (owner) accepts **one** `{scan_id,candidate_id}` and the standard UUID Idempotency-Key. No raw vector, target rebind, confidence override or auto_verify field. First issuance returns 201 with `{receipt_id,scan_id,candidate_id,entity_id,origin:"hint",source_kind,review_state:"pending",score,graduation_threshold,verified_primary}`. Replays return the original body/status. A changed request with the same key conflicts. Unexpired previews with an intrinsically rejected candidate return 422 plus reason; graduated, changed policy/schema/calibration/epoch or stale model return 409 with a fresh-scan instruction; expired preview returns 410. Scope lookup before disclosing existence. Lookup a completed same-scope replay before transient checks, subject to current authorization and erasure.

**Storage boundary.** Store advisory receipts and final reviews in separate tenant/space/entity-scoped tables. Reuse the same score preparation and ranking code that backs POST /score, via an internal typed issuance path. Canonical issuance continues to write decisions/ledger and to meter usage. Hint issuance uses the approved primary snapshot, preserves original normalized factors and ranked actions, records an explicit SHADOW review tier, charges the standard score quota once and writes only the hint receipt, provenance, replay and budget records. Do not simply POST a tagged normal decision: the ordinary 100-receipt window counts issued decisions before verification. Keep all hint rows out of primary training, R1/F3/R2 populations, gate denominators, transfer donors, chain propagation and webhook automation. Scoring without hint context must remain reproducible. No mixing, mutating or unlearning a shared prototype tensor.

Reserve source identity `(tenant,space,source_ref,source_version,segment_locator,subject,category)` uniquely across scans and keys. A repeat with identical normalized content returns the recorded receipt; conflicting content at the same identity requires a new approved source version. Rate-limit scan cost (default 20 scans per space per UTC day), hint intake (100 receipts per space/day, 5 per entity/day) and usual API/plan limits. These pilot budgets remain effective for billing/rate-exempt keys. Coordinate the scope counter, primary final verification/graduation, scorer revision check, replay key, quota charge and receipt insert under a consistent tenant→space→entity lock order in the commit transaction. Compute expensive extraction/scoring outside write locks and revalidate before committing. Concurrent workers, retries and midnight boundaries must not double-charge or admit an established entity. 429 carries the existing error envelope, Retry-After and seconds until reset. A 1,000-unit source is refused before extraction; splitting it cannot evade daily budgets.

**Verification.** Reuse POST /spaces/{id}/verify and VerifyIn with owner/verifier and existing credential binding, receipt scope, observation-time and evidence rules. Resolve hint receipts only within the authorized space; enforce unique receipt identity across primary/hint stores or use a scoped receipt registry. For hints record NO_LABEL as pending, or one idempotent independently supported final outcome; return ordinary Verification fields with primary gate snapshot, learned=false and no propagation. Keep attested vs reported evidence distinct from document origin. Conflicting finals return 409. Reading or endorsing a source without an observed outcome is review material only; never manufacture an executed action. No implicit/explicit feedback training, auto-verification, graduation credit or gate change from hint verification. Block the normal feedback and chaining paths for hint receipts. Suppress further use if the space/subject is erased, graduated, remapped or retention expires.

**Operator view.** Add an owner/verifier-scoped `GET …/expertise/hints?entity_id=&state=&origin=hint&limit=&cursor=` returning the standard page plus receipt/source kind, source locator, subject, category, recommendation, review state, calibrated extraction confidence, model revision, verified_primary/T and advisory weight. A cold subject’s workspace can display outcome-reviewed hints alongside the untouched canonical recommendation. Rank suggestions within the same category by advisory weight × proximity score; break ties by receipt ID, exclude pending/expired/graduated from suggestions. Pending hints remain in a separate human review queue. Badge primary operational decisions and meeting/case-note/email hints distinctly, separate extraction confidence from scorer confidence, and expose the underlying document only through a separately authorized source link. Where no verified outcome exists, offer defer; never label it “confirmed” merely for reading. Include empty, blocked, stale-scan, loading, error and keyboard/mobile states.

**Common API conventions.** Mount the same router under /v1 and /jm/v1. Demand and hint reads allow owner/verifier within scope; scan, preview, ingest and policy changes require owner. Credentials bound to an agent see only explicitly permitted scopes; deny if scope cannot be represented. Feature-disabled and cross-tenant identifiers receive a non-disclosing 404, ZDR/role/scope restrictions 403, missing credentials 401, malformed models 422. Use Wire with forbidden extras, UTC Z timestamps, PageQuery/Page conventions, stable reason codes and the existing stage/error/detail envelope. Feature settings changes use an owner-only version-checked PUT …/expertise/policy; no secrets or raw source text in settings. All defaults are proposals for v1.

### Storage and wire acceptance examples

Start with an immutable primary-source binding attached to authorized ordinary issuance. Imported history needs a bounded, auditable attribution rule. Store subject eligibility under a unique (tenant_id, space_id, entity_id) key. Store preview headers/candidates, advisory receipts and hint observations separately from decisions and observations. Use scoped foreign keys, unique source identity, tenant-scoped replay keys, a unique final per hint receipt, an expiry index and a demand-query plan that includes registered entities with no decisions. Use the existing migration head at implementation time. Keep the primary read path usable during a rolling deployment; enable ingestion only after both application entry points and the erasure worker understand the new rows.

For scan retry, require the UUID Idempotency-Key and bind it to source scope, version and payload identity. Reuse an unexpired preview for an identical replay; a changed body conflicts. Reserve one scan attempt before provider work. A provider timeout consumes that attempt and yields 503 with a retry time; retrying the same attempt must not dispatch parallel jobs or duplicate a completed preview. Limit provider wall time and output to the same request budget. Structured source revisions and opaque locators come from an approved source namespace. A client cannot mint multiple subject identities by changing a display name.

Example ingest request (the authenticated URL already selects the space):

```json
{"scan_id":"00000000-0000-4000-8000-000000000001","candidate_id":"00000000-0000-4000-8000-000000000002"}
```

When n=0 and T=10 the advisory weight is 1. At n=9 it is 0.1. Multiplying every hint for the same entity by this weight alone does not change their order. Display the weighted strength numerically, and show a proactive suggestion only when its weighted strength is at least 0.20 (a pilot display setting). A reviewer may still inspect permitted history. A reviewed hint reports the independently resolved action, retaining the original recommendation for comparison; an override must never be displayed as an endorsement of the original action. Default normalized receipt retention is 30 days or the shorter tenant limit. Expiration removes it from all live views and erases retained content; the source system's own access policy governs any external locator. Persist only policy-permitted replay metadata for that retention window. After erasure a replay cannot restore the record.

## 5. Demonstration and release criteria

The Expertise Scavenging demo tab presents two separate views. The experiment view labels each frozen dataset and displays its own baseline. The live view shows a scoped, synthetic transcript, established subjects skipped with counts, eligible candidates reviewed, and one pending hint receipt; verification requires an actual supported outcome. Show primary gate, primary count and canonical ranking before/after adding hints for an established control. Demonstrate graduation by crossing T with an independent primary outcome. Never present frozen R² values as live tenant measurements or the new entity’s absolute performance as good. In a domain where meetings are the main knowledge source, demonstrate abstention until independent outcomes exist.

Ship disabled until holdout calibration and shadow evaluation exist for the chosen domain. Pre-register a maximum false-admission rate and minimum useful cold-start improvement with the pilot owner; report per-source precision, recall, coverage, false accepts with confidence intervals and reviewer time. Compare primary-only and assisted cold-start workflows on independently verified outcomes, grouped by entity and source, with a time-separated holdout. Require exact equality of canonical primary outputs/gates under hint-only traffic, finite capacity under burst load, successful erasure and no double issuance on replay. Keep disablement immediate and leave primary scoring available. Measured effects in the six controlled experiments do not establish a cross-domain SLA or a competitive exclusivity claim.

Implementation order and individually runnable prompts are in the [engineering review](expertise_scavenging_review_v1.md).
