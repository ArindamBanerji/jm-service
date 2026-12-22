# Expertise Scavenging v3 architecture review

**Decision, 2026-12-21.** Fix receipt replay before the human-reviewed pilot. Keep queued extraction and external plugins disabled until they pass their respective release gates. The strongest evidence for shipping the deterministic path is the separation between advisory receipts and primary decisions. The factor-proximity experiment (AUROC 0.909 versus 0.692 for entity recognition alone) supports retaining that admission check. Neither number measures improvement in customer decisions.

**Baseline.** Reviewed local HEAD `cad474a`. S1–S2 landed at `4cda0c6`, S3–S4 implementation at `36b2d01` with verification and purge follow-up at `506e1ea`. S5–S6 already shipped at HEAD. The requested single router and test file are split across policy, demand, scan, ingest and review modules. Local pytest collection confirms **124 S1–S4 cases plus 34 review cases**. The session log records 10 workspace and 12 pilot-demo browser cases. Four memory-backed regressions also passed during review: threshold increase after latching, cross-scan receipt deduplication, primary isolation and weight at graduation. These checks exercise current guarantees; they do not cover stale replay. Other execution results belong to the recorded sessions. The old v1 design review follows this report as a historical record.

**Severity.** P0 blocks implementation or activation of the affected capability as drawn. P1 must close before piloting that capability. P2 improves rollout or maintainability. P3 is optional. In the tables, quoted sentences are exact proposed design wording. Three P0 amendments are already in v3. The other edits are proposals for the corresponding execution prompts. [Design](expertise_scavenging_design_v3.md) · [Execution plan](expertise_execution_plan_v1.md)

## A. Design completeness

| Finding | What is specified or shipped | Decision and exact wording for v3 |
|---|---|---|
| A1 · P1 · Extractor unavailable | §3 defines health before first use and in deep health. It gives no failure, caching or recovery semantics. The current provider path rejects absent/unapproved configuration and times out. | “Cache bounded health results per tenant, extractor and config revision. On failure, keep configuration, mark that extractor unavailable, return a retryable error to callers selecting it, and recheck with bounded backoff. Other extractors and primary scoring stay available. Never send a source to a fallback provider implicitly.” |
| A2 · P1 · Repeat submission | Scan replays a matching request key, conflicts on changed content under that key, and reserves a daily slot before extraction. A fresh key can pay for the same source again. Ingest separately deduplicates source reference/version, locator, entity and category under tenant/space and checks content. Scheduled job dedup does neither job. | “Atomically reserve one scan per tenant, space, source reference/version and effective extractor/calibration/policy/scorer revision. Compare a canonical input digest, reject conflicting bytes for the same source version, and share a pending or live preview across request keys. After expiry allow a fresh authorized attempt under normal budgets. Retain version evidence only within the declared retention window.” Keep separately scoped, atomic job and receipt identities. |
| A3 · P0 · Queued source custody | §4 previously put the entire request into JSONB and later archived completed jobs. Inline text has no durable reread contract. A path on the Railway instance cannot identify content after replacement. S3 currently extracts inline and seals normalized previews. | Changed §4 enqueue example and **Source custody and erasure** rule. Persist references only. Require immutable, authorized reread for async work. Keep inline sources synchronous. Worker restart must succeed with an empty local directory or mark a missing version unavailable. |
| A4 · P1 · External spend and fan-out | A worker concurrency setting of one per tenant limits simultaneous jobs if enforced. It places no bound on calls, tokens, bytes or repeated health checks. S3 has 20 scan attempts per space/UTC day. | “Reserve per-tenant, per-extractor request and cost budgets before dispatch, including retries, health probes and any confidence call. Bound tokens, in-flight calls, request/response bytes and duration. Persist reservations across replicas. Return 429 with Retry-After on capacity exhaustion.” |
| A5 · P2 · Queue promotion | §4 describes an in-memory test double without heartbeat or dedup. §7 has a flag but no contract-parity or rollback procedure. | “Use memory only in tests. Run queue contracts and concurrency tests on migrated PostgreSQL in CI and staging. Start production with the flag off, canary one opted-in tenant, then expand. On rollback stop admission, drain or expire leases and retain job status. Never import test jobs or fall back to memory on database loss.” |
| A6 · P1 · ‘Creatable’ identity | `Binding.entity_id` comes from the owner envelope. `report` checks scoped registration and cold state. A missing UUID, unknown registration or ambiguous category abstains. A speaker name has no binding authority. | Replace checklist item 1 with “The owner bound this segment to a registered entity in this tenant and space and a configured category. An authorized owner may register a new entity separately and rescan. Extraction never creates or guesses an identity.” |
| A7 · P2 · Weight | §5 says weight decays. The shipped hints response actually computes it, and the UI can omit a graduated subject entirely. | “For an eligible hint display weight max(0, 1 − n/T), where n counts distinct trusted qualifying primary final outcomes and T is the current threshold. Hide hints for established or unknown-history entities. This weight is display metadata only.” |
| A8 · P0 · Deletion during work | S4/S5 erase hint material; S6 does not introduce a new primary store. Space deletion explicitly removes six expertise tables before soft deletion. Entity erasure follows dependencies, source withdrawal retracts affected material, and tenant intake consults the deletion journal. The proposed worker only promised cancellation of pending jobs. A live worker or archive could outlast that fence. | The A3 amendment also covers pre-dispatch checks, publish-time deletion barriers, archive/dedup purge, space and tenant erasure, and in-flight completion. Serialize publish with deletion using the existing scoped transaction. Retain only permitted anonymous counts after erasure. |

Evidence: [scan reservation and report](../../hosted/jm_hosted/routers/expertise_scan.py), [ingest identity and capacity](../../hosted/jm_hosted/routers/expertise_ingest.py), [scoped intake](../../hosted/jm_hosted/storage/expertise_intake.py), [physical retention and revocation](../../hosted/jm_hosted/storage/expertise_retention.py), [space deletion](../../hosted/jm_hosted/storage/postgres.py).

## B. Implementation against design

**B1 · P1 · Extractor contract.** The shipped `Provider.extract(rows)` accepts only prevalidated numeric fields and may return a subset. JM owns the bindings. The adapter selector has two literal values. There is no tenant plugin registry, plugin health interface or raw-document LLM/webhook extractor in this feature. A calibration bundle already binds format, source kind, tenant, schema, scorer revision and extractor. Preserve those constraints when wrapping the deterministic and numeric adapters. Add to §3: “supports() checks input format independently of source kind. The registry resolves a tenant-bound immutable adapter version. Health is scoped to that registration. Adapters propose fields; JM supplies bindings, calibrated confidence and admission.” [Extraction types and normalization](../../hosted/jm_hosted/scoring/expertise_extraction.py)

**B2 · P0 · Validation omits the decisive admission test.** The design's eight checks are necessary input checks. A new adapter could satisfy all eight and still be outside every calibrated radius. Shipped `report` goes further. It checks a compatible bundle, snapshots mapped factors, and calls `probe` on detached primary geometry. Added **Admission after validation** to §3 with the exact required test. The following is the correspondence for all eight design checks. [Report](../../hosted/jm_hosted/routers/expertise_scan.py) · [Geometry](../../hosted/jm_hosted/scoring/expertise_geometry.py)

| §3 check | Actual behavior |
|---|---|
| 1. Entity | Caller-bound UUID, configured category, scoped registration and eligibility. No implicit creation. |
| 2. Names | Case folding and approved aliases precede exact canonical coverage. Ambiguity and duplicate canonical fields reject. |
| 3. Finite and in range | Explicit ratio/percent conversion, finite numeric values and normalized [0,1] bounds. |
| 4. No clipping | Invalid values reject the whole vector. |
| 5. Segment confidence | Comes from deployed calibration by unit feature; the policy floor applies. No model self-rating. |
| 6. Complete vector | Normalized key set must equal configured factors. |
| 7. Cold | Established, unregistered and unknown-history entities abstain. Ingest rechecks eligibility under lock for new issuance. |
| 8. Source quality | With a bundle, mean confidence across all units is checked first, against the same policy floor. Malformed units contribute zero. A separately tunable source floor and the promised rejection order are absent. |

**B2a · P1 · Consistent rejection and calibration.** Specify the aggregate, denominator and rejection reason precedence so asynchronous and synchronous adapters cannot produce different previews for the same input. Proposed §3 text: “Normalize units first. Compute the mean over all submitted units, including rejected units at zero. Apply the source floor, individual eligibility and segment confidence, then the calibrated proximity test. The pilot uses confidence_floor for both floors until separately calibrated.” Treat self-reported source quality as untrusted. The experimental noise level and the policy confidence floor use different scales; 0.80 is a pilot policy choice, not a threshold estimated by the cited AUROC.

**B3 · P1 regression guard · Isolation holds on the shipped write path.** Ingest emits a UUIDv5 receipt into isolated hint/replay/dependency storage and accounts for issuance. Verify dispatches hint IDs before primary verification, resolves independent evidence, reads the ordinary gate, writes an isolated review and returns `learned=false`. Tests compare primary ranking, gate and downstream views and check ordinary verification still learns. §6 nevertheless depicts a graduation job after hint review. Replace that trigger with “Only a qualifying primary final or an authorized threshold change evaluates graduation under the entity's space lock. Recording a hint review schedules no primary learning, gate, chain, transfer or graduation operation.” [Verify dispatch](../../hosted/jm_hosted/routers/verify.py) · [Human review](../../hosted/jm_hosted/routers/expertise_review.py) · [Isolation controls](../../hosted/tests/test_expertise_review.py)

**B4 · P1 · A latched entity can receive a replayed recommendation.** The latch itself is durable. SQL sets a false flag to true, memory sets the same flag, and raising T cannot undo it. Qualifying primary finals and policy updates invoke the latch. List and verify consult live visibility. But both early returns in `ingest` call `restored`, which checks expiry and returns the original response including rankings before checking current eligibility, calibration or snapshot. This does not write a new primary decision. It can re-display actionable advice after graduation or remapping. Fix both request-key and source-identity replay under the existing lock. Proposed §5 text: “A replay authorizes delivery again. Return the original receipt only while it is live and eligible under the current policy, geometry and entity snapshot. Otherwise return a scoped stale/expired outcome without rankings, a new charge or an alias.” Mark preview eligibility as scan-time information and revalidate before action. [Latch and eligibility](../../hosted/jm_hosted/expertise.py) · [Primary final hook](../../hosted/jm_hosted/storage/flows.py) · [Both replay branches](../../hosted/jm_hosted/routers/expertise_ingest.py)

**B5 · P2 · Configuration boundaries.** Existing policy already bounds T (default 10, range 5–50), confidence (default/minimum 0.8), enrollment and retention. Scan TTL 15 minutes, 20 attempts per day, 100 hints per space/day, five per subject/day, provider timeout three seconds, 100 units, 64 extracted fields and 256 KiB are implementation constants. Make budgets and timeouts deployment ceilings with optional lower tenant limits. Keep byte, vector validity and privacy bounds server-enforced. Version changes that affect admission. The proposal's 30–60 second external timeout is a separate adapter policy, not the existing timeout.

## C. Security review

| Finding | Assessment and disposition |
|---|---|
| C1 · P1 · Outbound transport | v3 specifies HTTPS, DNS pinning, no redirects, connect/read limits and a 1 MiB response. No WebhookExtractor exists to verify end to end. JM's separate notification worker already resolves all addresses, rejects non-public destinations, connects to a selected address, preserves the host for TLS and disables environment proxies and redirects. Reuse that transport pattern, not the notification payload or credentials. Proposed §3 text: “Validate every A/AAAA answer on each connection attempt, normalize IPv4-mapped IPv6, and deny non-public, reserved, multicast, link-local and metadata destinations including 169.254.169.254. Connect only to the vetted address with the original TLS identity. Disable redirects and proxy inheritance. Apply a wall-clock deadline and a streamed decoded-body limit before JSON parsing. Restrict worker network egress independently.” A short DNS TTL does not invalidate a pinned connection; retries require fresh validation. [Resolver](../../hosted/jm_hosted/webhook_destination.py) · [Delivery](../../hosted/jm_hosted/worker.py) · [OWASP SSRF prevention](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html) |
| C2 · P1 · Semantically wrong structured output | Yes, the source can influence which fields are nonzero while the JSON remains valid. A second model that sees only extracted values cannot attest those values came from the source. Identical-value flags miss other errors and can flag valid uniform vectors. Shipped numeric provider output cannot invent fields or values absent from its approved input. Replace the confidence claim in §3 with “Treat model output and secondary confidence as proposals. Require a verified source locator and evidence for each value, abstain on unsupported fields, and calibrate acceptance on held-out labeled segments per adapter/version. A uniform vector triggers review. Only server-authorized entities and consented sources can produce advisory hints.” Keep raw-document adapters disabled without held-out evidence. [OWASP on indirect prompt injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/) |
| C3 · P0 · Credential custody | **Extractor API key encryption in PostgreSQL is unimplemented.** No plugin credential table, write/resolve API or wrapping operation was found for this surface. Existing **hint data** uses application-side tenant/context-bound Fernet envelopes with operator-supplied ZDR_MASTER_KEY and previous keys. Persistent intake requires a journal and configured master material. Notification secrets separately have tenant-bound Fernet wrapping, operator-managed HOOK_ENCRYPTION_KEY and previous-key rotation. Neither proves extractor key custody. Amended §3 to accept opaque tenant-owned credential references only, scope registry keys by tenant and name, and forbid tenant-selected process environment names. Validate binding on use and rotation, redact reads, and fail closed if the secret or wrapping key is unavailable. [Intake authorization](../../hosted/jm_hosted/storage/expertise_intake.py) · [Entity envelopes](../../hosted/jm_hosted/safety/entity_keys.py) · [Notification-secret envelopes](../../hosted/jm_hosted/safety/hook_keys.py) |
| C4 · P1 · Recipient authorization | Blocking private routing protects network boundaries only. Another tenant's service can be public, or multiple tenants can share one hostname. The proposed registry accepts a URL. The shipped scan accepts no webhook URL. Add to §3: “Before sending source data, bind an owner-approved destination and exact endpoint/account to this tenant and credential using operator approval or an ownership challenge. Reapprove changes. Reject credentials or registrations from another tenant. Record source-specific consent, region and retention terms for this destination and verify them at dispatch.” |

## D. Operational readiness

**D1 · P1 · Detect stuck or unsafe work.** Logging job completions cannot detect a dead poll loop. Proposed §4 text: “Export last successful poll/sweep, oldest ready age, pending/running counts, tenant-slot saturation, lease losses, retry/dead-letter counts, extractor health, costs and erasure lag. Measure queue wait separately from service duration. Alert on missed heartbeats, expired work remaining runnable, sustained queue age over preview TTL, budget breaches and failed erasure. Redact payloads, URLs, secrets and identifying labels. Keep high-cardinality IDs in access-controlled traces.” Assign the on-call service owner. Start with pause-admission, quarantine, drain, reconcile and recovery drills before enabling the pilot.

**D2 · P1 · Poll failure and duplicate effects.** The skeleton does not catch poll exceptions. A null first heartbeat never satisfies the stale SQL predicate. Startup-only recovery misses later worker deaths on a live replica. SKIP LOCKED coordinates claimers; a worker can still die after an external effect and before acknowledgement. A tenant concurrency constant and a list of job IDs do not fence stale writers. Replace both “exactly-once” claims and apply this §4 contract:

> Deliver jobs at least once. Acquire a database-enforced tenant slot and a fresh lease token in the same short transaction as claim. Set the first heartbeat and expiry at claim. Renew, publish and acknowledge only for the current unexpired token. Reclaim expired leases periodically and on startup, with bounded attempts and terminal reconciliation. Commit results and their unique effect key atomically. Reuse a provider idempotency key when supported; an ambiguous non-idempotent dispatch requires reconciliation before retry. Perform network I/O outside database transactions. Back off with jitter on database failure, expose degraded health, bound global work and resume from PostgreSQL after reconnection. Retain periodic polling even with LISTEN/NOTIFY.

Use tenant-scoped scheduler keys, drain on shutdown, and stop new external dispatch on lease or DB loss. Retain reconciliation keys long enough to cover the replay horizon, subject to erasure. [PostgreSQL locking clauses](https://www.postgresql.org/docs/current/sql-select.html#SQL-FOR-UPDATE-SHARE)

**D3 · P1 · Memory and throughput.** S3 reads at most 256 KiB of the **whole encoded JSON request** via the bounded streaming BodyReader path before parsing, then caps the input at 100 units. It also checks any cached body size. The existing oversized test checks a large document and 101 rows. A post-parsing FastAPI model or an unbounded middleware cache in the proposed async path would lose the first protection. Proposed §4 text: “Apply the same streaming limit before buffering, validation or reservation on both mounts. Apply 100-unit and schema bounds after decoding. Bound candidates, rejected segments, metadata and decoded response bytes from every adapter. Bound concurrent parsing/extraction across tenants; abort at the first exceeded limit.” [Body reader](../../hosted/jm_hosted/middleware/body.py) · [Scan bounds](../../hosted/jm_hosted/scoring/expertise_extraction.py)

**D4 · P1 · API compatibility.** The existing expert workspace consumes a synchronous preview with counts and eligible candidates. The proposed code substitutes a queued job ID for the public scan ID. The existing retention sweep and background worker also contradict the premise that all operations are request-driven. Add to §§4/7: “Keep the synchronous scan response for existing clients. Opt into asynchronous scans explicitly. Return 202 plus the stable scoped scan/status reference. Poll through pending, ready, expired or terminal failure under the same authorization. Use the existing retention and worker lifecycle where appropriate and ensure each scheduled effect has a single logical owner across both application mounts.”

## E. Test coverage and highest-value additions

The first four suites collect **28 policy, 29 demand, 36 scan and 31 ingest cases**. They already cover permission and version checks, unknown primary provenance, latch persistence, detached geometry/GLVQ, paging isolation, numeric and source rejection, provider timeout, bounds, same-key replay and quota, cross-scan receipt dedup, concurrent final capacity on PostgreSQL, rollback, restart and erasure. The 34 later review cases add evidence policy, competing finals, feedback isolation, control rankings, weight, remap, erasure, cursor and observation-time behavior. Counting parameterized backends is appropriate for regression inventory; those runs do not simulate external delivery or multiple queue workers. [Policy tests](../../hosted/tests/test_expertise_policy.py) · [Demand tests](../../hosted/tests/test_expertise_demand.py) · [Scan tests](../../hosted/tests/test_expertise_scan.py) · [Ingest tests](../../hosted/tests/test_expertise_ingest.py) · [Review tests](../../hosted/tests/test_expertise_review.py)

The following are proposed test names and acceptance checks, ordered by release risk. Each belongs to the prompt named in the plan. Use local controlled transports and disposable PostgreSQL for these tests.

| Priority | Proposed test | One-line acceptance check |
|---|---|---|
| P0 | `test_async_source_never_enters_queue_archive_or_logs` | Inspect pending, failed and archived records and logs for a synthetic source marker and credential marker. |
| P0 | `test_erasure_fences_inflight_publish` | Pause a claimed scan, erase subject/space/tenant or revoke source, then resume; no result, alias or archive resurrects it. |
| P0 | `test_credential_reference_bound_to_tenant_and_destination` | A tenant can resolve only its own approved credential at its bound destination; process-environment selectors are invalid. |
| P0 | `test_every_adapter_requires_versioned_radius` | For every adapter reject a complete high-confidence vector with absent, stale or insufficient radius. |
| P1 | `test_ingest_replay_rechecks_visibility` | Exercise both replay identities after graduation, remap and calibration change; no actionable score or new charge. |
| P1 | `test_scan_identity_coalesces_concurrent_requests` | Different request keys share one provider invocation for one source version; conflicting content returns 409. |
| P1 | `test_leased_worker_cannot_ack_after_reclaim` | Kill before first renewal and resume the old worker after reclaim; only the current lease publishes. |
| P1 | `test_ambiguous_external_dispatch_requires_reconciliation` | Lose acknowledgement after a provider call; retry only under a supported idempotency guarantee. |
| P1 | `test_two_workers_share_tenant_budget_and_slot` | Two DB connections enforce daily costs and one in-flight slot while a second tenant proceeds. |
| P1 | `test_extractor_transport_uses_approved_peer` | A fake resolver/transport checks mixed A/AAAA, mapped addresses, metadata denial, pinning on connect/retry, TLS identity, redirects and proxies. |
| P1 | `test_shared_hostname_requires_owned_endpoint` | Sharing an origin across customer accounts grants no authority to send another account's source. |
| P1 | `test_health_outage_is_local_to_registration` | Startup, expiry and recovery of one registration preserve other tenants, deterministic extraction and primary scoring. |
| P1 | `test_schema_valid_unsubstantiated_fields_abstain` | A model fixture returns well-shaped unsupported fields; confidence and nonuniform values cannot admit them. |
| P1 | `test_cold_subject_requires_explicit_registration` | Missing or cross-space identities cannot create entities; owner enrollment followed by rescan works. |
| P1 | `test_all_adapters_agree_on_denominator_and_reasons` | Mixed-quality units exercise aggregate-first and per-segment rejection using the same calibrated inputs. |
| P1 | `test_hint_final_emits_no_primary_jobs` | Inspect the actual outbox after review, then verify a trusted primary final triggers only its designated effects. |
| P1 | `test_scoped_key_rotation_and_purge` | Inspect stored credentials and redacted API/log output; rotate, revoke and erase without orphaning another tenant's records. |
| P1 | `test_chunked_limits_precede_parse_and_dispatch` | Exercise both mounts with streamed inputs and a bounded synthetic adapter response; no provider call on oversized ingress. |
| P1 | `test_db_outage_recovers_without_hot_loop` | Simulate poll, renew and publish failures; observe degraded health, bounded retries and recovery. |
| P1 | `test_queue_alerts_detect_silent_stall` | A stopped poller and overdue erasure surface on the monitoring path without exposing source identifiers. |
| P1 | `test_async_client_preserves_sync_contract` | Existing workspace gets a preview; opted-in user polls one stable scan ID with scoped access through terminal states. |
| P1 | `test_duplicate_schedulers_emit_one_scoped_effect` | Two schedulers enqueue the same cohort, cleanup or archive window; one effect commits per scope and independent tenants both run. |
| P2 | `test_restart_with_empty_workdir` | A second worker rereads an authorized immutable reference after restart; an unavailable version expires safely. |
| P2 | `test_queue_contract_on_postgres_and_memory` | Shared portable semantics match; PostgreSQL alone proves multi-process locking, restart and migration behavior. |
| P2 | `test_limits_accept_stricter_tenant_overrides_only` | Tenant configuration can lower operational ceilings without relaxing hard admission or privacy rules. |

**Release order.** Run stale-replay tests first for the current pilot. Before the first queued source, run custody, erasure-race and stale-lease tests on PostgreSQL. Before the first external source, require credential, destination and semantic-evidence tests. Use independently adjudicated held-out outcomes to assess expert benefit separately from these implementation gates.

---

## Historical review of design v1

The text below records the earlier engineering and buyer review against design v1. Its implementation prompts and release verdict refer to that earlier revision.

<details>
<summary>Read the original v1 review and implementation prompts</summary>

# Expertise Scavenging v1 — engineering and buyer review

**Decision: ready to implement as a disabled, human-reviewed pilot.** The engineering acceptance test is whether hint traffic leaves established primary decisions unchanged. The buyer acceptance test is whether a new expert reaches better independently judged outcomes, sooner, with access to reviewed hints. Passing the first test does not establish the second. The proposed first release delivers advisory hints alongside the official recommendation. Allowing them to change an autonomous recommendation would require a separate evaluation and design.

## Findings A–E

P0 identifies a design that could contaminate primary evidence, expose tenant data or invalidate the core protection claim. P1 identifies a missing contract, a material measurement error or an implementation blocker. P2 identifies a limitation worth tracking in the pilot. Section numbers below refer to the [revised design](expertise_scavenging_design_v1.md).

| Check | Severity | Finding and disposition |
| --- | --- | --- |
| A1 · Layers | P0 | Demand, scan and ingest are useful operator boundaries. The original scan required an open conservation gate and ingestion wrote ordinary decisions. That both excluded the intended cold start and could move the gate on issuance alone. §§1–4 separate read-only measurement, temporary preview, SHADOW hint issuance, human verification and graduation. |
| A2 · Cold start | P1 | The new-adjuster evidence concerns zero history. Nothing in the six result tables estimates a transition at 10. §1 makes T a bounded policy default, defines qualifying final outcomes and treats unknown provenance as indeterminate. |
| A3 · Graduation | P0 | The existing scorer cannot subtract a historical meeting contribution from a shared tensor. §§1,4 isolate hints from the outset. Eligibility closes at T; advisory influence shrinks before T. The latch prevents reactivation after a policy change. |
| A4 · Quality | P1 | Injected extraction noise and calibrated extraction confidence have different units. The observed bands cannot decide between 0.6 and 0.8 confidence. §§2–3 require held-out calibration and separate source and segment rejection. |
| A5 · Automatic verification | P0 | A proposed factor vector, high confidence and absence of contradictory history provide no executed action or outcome. §4 requires independent evidence and preserves NO_LABEL. Source-only hints cannot verify themselves. |
| A6 · Claims-first rule | P1 | Advisory engagements and other domains have different systems of record. §1 classifies sources by independent operational authority; new sources do not become authoritative merely because a space lacks outcomes. |
| B1 · Demand contract | P1 | R1 returns pending receipts, R2 reports variance and F3 reports on agents. No existing endpoint returns an entity demand profile. §2 defines four typed records, scope, ordering, support, bounded samples and missing-data behavior. |
| B2 · Scan inputs | P1 | A transcript is an input structure; a meeting is a source kind. §3 separates these axes, accepts three typed inputs and normalizes adapter output into one validator. |
| B3 · Issuance | P0 | Calling /score directly with a reference tag would affect the primary gate and might silently use a mapped or propagated vector. §§3–4 prescribe a shared internal scorer, isolated persistence and a final revision/eligibility check. |
| B4 · Wire contract | P1 | Original examples lacked role/tenant rules, pagination, idempotency, expiry, partial failure and quota semantics. §§2–4 specify both mounts, one candidate per issuance, typed error outcomes and count units. |
| B5 · All subjects established | P1 | An empty list alone cannot distinguish no relevant material, low extraction quality and six valid segments about experienced people. §3 defines a dry-run result, explicit zero ingestion, reason counts and distinct subject counts. |
| C1 · Source trust | P0 | Source instructions, self-rated confidence, ambiguous names and a source link without access checks could determine who receives advice. §§1,3–4 restrict identity binding, factor aliases, server calibration, subject scopes, provider permissions and source access. |
| C2 · Numeric input | P1 | Clipping outliers would manufacture plausible values. §3 allows explicit unit conversion, then rejects incomplete, ambiguous, out-of-range or nonfinite vectors. |
| C3 · Intake bounds | P0 | A cap on returned items would still permit unbounded extraction or writes. §§3–4 bound bytes and units before extraction, and enforce durable per-space and per-subject budgets plus existing plan limits. |
| C4 · Feedback loop | P0 | Hint receipts could influence their own future relevance through training, pending queues, transfers, chain propagation or gate windows. §§2–4 use a primary-only snapshot and isolated hint storage throughout. |
| C5 · Conservation | P0 | Entity eligibility, evidence policy and the per-category conservation gate are separate decisions. §§1,4 require graduation and primary verification to serialize with ingest. Graduation itself writes no synthetic final, scorer revision or gate transition. |
| D1 · Confidence setting | P1 | Resolved in §3. The calibration version and a restrictive override travel with a preview. |
| D2 · Graduation setting | P1 | Resolved in §1. Eligibility and graduation use the identical definition of primary history. |
| D3 · Extractor interface | P1 | Resolved in §3. Providers can propose; only the shared service can admit. |
| D4 · UI provenance | P1 | Resolved in §§4–5. Experts see the source kind, state, confidence and eligibility; live figures and research results have distinct labels. |
| E1 · Standalone scoring | P1 | Yes, a complete schema-matched vector and detached primary scorer can produce ranked action distances without issuing a receipt. Loading the right revision/partition and ensuring the scan does not mutate runtime are separate implementation obligations. §§2–4. |
| E2 · Entity counts | P1 | Entities have identity, state and revision; last_seq is not a verified count. §§1–2 require a scoped, set-based query joining decisions to terminal observations, trusted origin attribution, and a persistent graduation latch. |
| E3 · Centroid provenance | P0 | Stored tensor/checkpoint state is aggregate numerical state. A centroid tag cannot separate training contributions or undo updates. §4 puts origin on isolated receipts/reviews; an advisory weight needs no centroid mutation. |
| E4 · Extraction feasibility | P1 | The fixtures contain composite field IDs and ordinary words. §3 limits deterministic extraction to explicit field/value evidence under a space schema and gives ambiguous text a reason code. |
| Buyer evidence | P2 | There is no demonstrated production SLA, universal threshold, or competitor benchmark. §5 limits the product claim and requires domain-specific pilot evidence. |

### Code and data behind the findings

- **Distances.** The oracle adjudicates receipt-bound outcomes. The scorer wrapper validates exact factor keys, finite numeric units and category, and returns per-action distances/probabilities. R1 computes min/mean, with all-zero ties at one. For example, distances [0.01, 0.01] and [10, 10] are equally uncertain but have very different absolute proximity. R2’s diagnostics stream verified retained vectors into variance estimates. Its endpoint cannot act as a segment scoring API. [Oracle](../../hosted/jm_hosted/scoring/oracle.py) · [Scorer wrapper](../../hosted/jm_hosted/scoring/scorer_wrapper.py) · [R1 formula](../../hosted/jm_hosted/scoring/uncertainty.py) · [R1 router](../../hosted/jm_hosted/routers/uncertainty.py) · [R2 diagnostics](../../hosted/jm_hosted/routers/diagnostics.py)
- **History and gates.** Decisions contain entity_id, agent_id, partition, epoch, scored_at and a stored score response. Observations enforce a unique non-NO_LABEL final per receipt. Scorer actors can select a partition; request.credentials and tenant/space ownership remain significant. Entity mapping can replace provided factors. Durable and in-memory score and verify paths must agree. Even counting new, unverified ordinary decisions in the latest 100 could evict primary evidence. [Tables and indexes](../../hosted/jm_hosted/db/models.py) · [Entity snapshots](../../hosted/jm_hosted/storage/entity_snapshot.py) · [Durable flows](../../hosted/jm_hosted/storage/flows.py) · [Score router](../../hosted/jm_hosted/routers/score.py) · [Verify router](../../hosted/jm_hosted/routers/verify.py)
- **Product conventions.** Wire rejects extra fields; the list convention is items/next_cursor. Space CRUD owns the configuration lifecycle. F3 stale alerts are based on agent history; an inactive agent cannot be equated to an untrained entity. [Wire types](../../hosted/jm_hosted/models.py) · [Spaces](../../hosted/jm_hosted/routers/spaces.py) · [Cohorts](../../hosted/jm_hosted/routers/cohorts.py)
- **Actual vocabulary.** Insurance uses claim_history and region_risk, aviation uses history_band, payroll uses review_history, and the procurement spaces distinguish invoice_match from match_status. Dispatch’s recurrence is an ordinary English noun. Matching “history” or “match” does not identify a field, a subject or a value. Whole-schema aliases and a declared scale are necessary; some natural-language sources will abstain frequently. [Insurance](../../experiments/je-demo/fixtures/eb01_insurance.json) · [Procurement](../../experiments/je-demo/fixtures/eb03_procurement.json) · [Aviation](../../experiments/je-demo/fixtures/eb04_aviation.json) · [Payroll](../../experiments/je-demo/fixtures/eb05_payroll.json) · [Dispatch](../../experiments/je-demo/fixtures/eb06_dispatch.json)

### Evidence reconciliation

| Controlled experiment | Result retained in the design | What the result supports |
| --- | --- | --- |
| HARD-RELEVANCE | AUROC 0.909 proximity, 0.692 identity, 0.880 combined; adjacent and mixed 0.380 each, direct 0.485 | Absolute factor proximity merits validation. AUROC does not specify the precision at an admission radius. |
| HARD-EXTRACT | Noise 0.1–0.5 yielded AUROC 0.90–0.93; 0.8–1.0 yielded 0.78–0.82; 1.5–2.0 yielded 0.69–0.72 | Increasing simulated noise impaired discrimination. No pointwise mapping to model confidence was supplied. |
| HARD-DILUTION | Both arms start at R² 0.718. At 20 irrelevant meetings the unprotected arm is 0.003 and the gated arm is 0.718. | Protection in this workload. The reported 0.097 benefit at five meetings is cumulative. |
| HARD-COMBINED | Claims-only 0.726; no gate 0.564; confidence 0.620; relevance 0.642; combined 0.657, reported Δ −0.070 | Even the best mixed strategy diluted this established baseline. |
| HARD-ENTITY-NEW | −2.61 to −0.93, reported improvement 1.68, p<0.0001 | Relative improvement for a new adjuster. Neither absolute result beats the mean baseline. |
| HARD-DISCOVERY | 0.726 with and without teams, Δ 0.000, p=0.99 | No observed additional team benefit in this comparison. |

The six result tables were checked against the supplied design, preserving its rounded values. An independent reproduction requires the original runs, splits, sample sizes, uncertainty estimates and extractor setup. A reported result cannot establish those missing details. In particular, the 0.726 and 0.003 endpoints belong to different experiments.

## Open questions resolved

| Question | Decision | Justification |
| --- | --- | --- |
| D1 | Default minimum calibrated confidence 0.80, adjustable upward per space. Use 0.60 only in offline evaluation. | Underestimated extraction errors destroy the usefulness of proximity. Calibration and a segment floor matter even when the overall source looks good. |
| D2 | Default T=10 verified primary outcomes; owner-selectable integer 5–50, versioned and audited. Established status latches. | The experiment demonstrated the zero-history case. Domain thresholds require separate validation; a settings change must not silently reactivate hints. |
| D3 | Versioned extract(input, schema, budget) protocol with structured, deterministic text and optional tenant-approved model adapters. | A shared verifier can judge the same spans, vector and subject regardless of extraction technology. Model self-confidence is not an admission credential. |
| D4 | Label source kind and review state, show extraction and scorer confidence separately, and show reviewed hints next to primary recommendations. | Experts can inspect attribution, defer or submit supported outcomes while the product preserves primary evidence. |

## Design changes

| Before | Revised choice | Reason |
| --- | --- | --- |
| The research narrative linked the 0.726 and 0.003 endpoints. | Keep six separate experimental comparisons and a separately labeled live demo. | The comparator determines what a buyer can infer. |
| Use uncertainty as relevance and wait for an open gate. | Use absolute calibrated proximity for relevance, relative distances for demand, and separate eligibility from learning. | Near ties occur far from the training population; a new category can be closed. |
| Thresholds were recommendations with ambiguous units. | Choose explicit versioned product defaults; require calibration before admission. | Research did not measure these operating points. |
| Learn from tagged meeting decisions, then shrink shared centroids by 0.1. | Reuse score math and verification checks with isolated hint receipts, separate review and an advisory weight. | Shared tensors cannot reverse source-specific learning, and a new ordinary receipt already affects the gate denominator. |
| Assume claims and silently attribute a meeting to a new person. | Declare authoritative sources by space; resolve the subject explicitly; unknown provenance blocks admission. | A service engagement can be primary evidence, while a speaker’s identity is insufficient to assign expertise. |
| Unspecified quotas, expiration, outcomes and UI visibility. | Use bounded preview, one candidate per ingest, atomic replay/budget checks, role-scoped pages, source badges, and explicit abstention. | Makes operational failure, user decisions and cleanup testable. |

## Copy-ready implementation prompts

Each numbered section below is a standalone implementation request. Test estimates count the named cases; parameterized backend variants can increase collected items. New migrations must follow the actual head at implementation time.

### JM-S1 · Trusted evidence and entity eligibility

Work in jm-service. First read docs/session_state.md, then docs/design/expertise_scavenging_design_v1.md. Implement this slice under the design’s tenant, source-provenance and primary-isolation rules.

1. **Build.** Build owner-only versioned GET/PUT /v1/spaces/{id}/expertise/policy, trusted primary attribution, a set-based eligibility query and a graduation latch. Default feature off, T=10 (5–50); mark ambiguous legacy origin history_unknown. Persist source binding with ordinary issuance and count independent qualifying CONFIRM/OVERRIDE finals once. Implement the threshold transition under a lock shared with future hint writers. Add a scoped entity/count index only after inspecting the query plan. Supply forward/backward migration behavior, erasure and in-memory parity. Existing nonparticipating spaces retain current behavior.
2. **Read before coding.** hosted/jm_hosted/models.py, auth.py, db/models.py, routers/spaces.py, routers/verify.py, storage/flows.py, storage/entity_snapshot.py, entity erasure and the two app mounts.
3. **Pre-checks.** Inspect actual Alembic head, HEAD constant, entity feature/ZDR checks, receipt-final uniqueness and primary actor binding. Collect existing policy, entity and evidence tests; capture ordinary gate output on a closed and an open fixture before editing.
4. **Named tests.** Add hosted/tests/test_expertise_policy.py. Cover these cases:

   - `test_policy_off_preserves_existing_score`
   - `test_owner_can_version_policy`
   - `test_verifier_cannot_set_primary_source`
   - `test_threshold_must_be_integer_5_to_50`
   - `test_stale_policy_revision_conflicts`
   - `test_registered_zero_history_is_cold`
   - `test_duplicate_final_counts_once`
   - `test_no_label_and_untrusted_sources_excluded`
   - `test_unresolved_legacy_history_abstains`
   - `test_same_entity_other_space_is_isolated`
   - `test_tenth_final_latches_established`
   - `test_raising_threshold_keeps_latch`
   - `test_fresh_migration_and_erasure_clear_state`

5. **Dependencies.** None. Start with the existing primary score and verify paths.
6. **Recommended model tier.** astra.
7. **Estimate.** 13 named tests. Run the named suite, affected regressions, type checks and git diff --check; record actual results in docs/session_state.md per §7.

### JM-S2 · Demand and read-only geometry

Work in jm-service. First read docs/session_state.md, then docs/design/expertise_scavenging_design_v1.md. Implement this slice under the design’s tenant, source-provenance and primary-isolation rules.

1. **Build.** Build GET /v1/spaces/{id}/expertise/demand, typed demand records and a detached geometry service. Page all four kinds with stable scoped cursors, latest 100 qualifying primary receipts per category and explicit sample support. Use min native action distance and a version-compatible calibrated radius for preview; use R1 only for uncertainty. Measure GLVQ boundaries across distinct actions. Use F3 inactivity only for agents. Register the router under both app prefixes, owner/verifier with scope checks. Never issue a receipt to compute a distance.
2. **Read before coding.** hosted/jm_hosted/routers/uncertainty.py, diagnostics.py, cohorts.py, scoring/uncertainty.py, scoring/scorer_wrapper.py, storage/flows.py, hosted/jm_hosted/conservation/partitions.py, main.py, combined_app.py.
3. **Pre-checks.** Inspect both scorer geometries, partition selection and detached checkpoint loading. Run existing uncertainty, diagnostics and cohort tests. Compare a database-backed and an in-memory ordinary score on a complete vector. Check snapshot and cursor patterns before selecting an implementation.
4. **Named tests.** Add hosted/tests/test_expertise_demand.py. Cover these cases:

   - `test_all_four_demand_kinds_serialize`
   - `test_empty_space_has_no_zones`
   - `test_registered_never_scored_entity_visible`
   - `test_far_tie_has_high_uncertainty_low_relevance`
   - `test_glvq_boundary_uses_distinct_actions`
   - `test_snapshot_probe_matches_score_distances`
   - `test_scan_geometry_has_no_state_changes`
   - `test_missing_calibration_abstains`
   - `test_stale_agent_is_not_assumed_subject`
   - `test_cursor_cannot_cross_tenant`
   - `test_bounded_queries_for_many_entities`
   - `test_both_apps_mount_demand`

5. **Dependencies.** Requires S1’s scoped eligibility query, policy revision and primary-origin attribution.
6. **Recommended model tier.** astra.
7. **Estimate.** 12 named tests. Run the named suite, affected regressions, type checks and git diff --check; record actual results in docs/session_state.md per §7.

### JM-S3 · Extraction adapters and scan previews

Work in jm-service. First read docs/session_state.md, then docs/design/expertise_scavenging_design_v1.md. Implement this slice under the design’s tenant, source-provenance and primary-isolation rules.

1. **Build.** Build POST …/expertise/scan and GET …/expertise/scans/{scan_id} for owners. Implement structured rows, transcript turns and text; provide a deterministic extractor and an optional provider adapter behind a typed, time-bounded interface. Test the provider through an injected fake; external extraction remains disabled without consent and an approved calibration. Persist only short-lived encrypted normalized candidates and locators. Enforce 256 KiB, 100 units, 20 scans/space/UTC day, 15-minute TTL and source/segment floors. Return reconciled counts and reasons even when nothing qualifies. Never write a primary score or run document-supplied instructions.
2. **Read before coding.** hosted/jm_hosted/models.py, contracts.py, scoring/scorer_wrapper.py, storage/entity_snapshot.py, privacy/erasure and middleware limit paths; read the six EB fixture schemas and S1/S2 interfaces.
3. **Pre-checks.** Find current feature flags, request-body byte limits, quota and storage/encryption helpers. Check whether active maps override client vectors. Pin representative ambiguous and missing-value fixtures. Run S1/S2 tests and inspect DB head before changing schema.
4. **Named tests.** Add hosted/tests/test_expertise_scan.py. Cover these cases:

   - `test_structured_unit_mapping_is_explicit`
   - `test_transcript_speaker_is_not_subject`
   - `test_text_requires_supported_value`
   - `test_ambiguous_alias_abstains`
   - `test_incomplete_or_nonfinite_vector_rejected`
   - `test_model_confidence_cannot_override_policy`
   - `test_provider_timeout_writes_no_candidates`
   - `test_calibrated_good_mean_cannot_hide_bad_segment`
   - `test_whole_source_quality_rejection_reconciles`
   - `test_established_only_scan_explains_zero`
   - `test_conflicting_entity_map_abstains`
   - `test_oversized_source_stops_before_extractor`
   - `test_zdr_and_unapproved_provider_are_blocked`
   - `test_expired_preview_is_unreadable`
   - `test_raw_document_absent_from_storage_and_logs`

5. **Dependencies.** Requires S1 policy/identity and S2 snapshot geometry and calibration contract.
6. **Recommended model tier.** astra.
7. **Estimate.** 15 named tests. Run the named suite, affected regressions, type checks and git diff --check; record actual results in docs/session_state.md per §7.

### JM-S4 · Atomic hint issuance and capacity

Work in jm-service. First read docs/session_state.md, then docs/design/expertise_scavenging_design_v1.md. Implement this slice under the design’s tenant, source-provenance and primary-isolation rules.

1. **Build.** Implement POST …/expertise/ingest with UUID Idempotency-Key and one {scan_id,candidate_id}. Share typed score preparation/ranking with normal /score; persist the hint receipt, normalized input, provenance, replay identity, billable usage and both intake budgets atomically. Use isolated scoped storage and SHADOW review tier. Recheck authorization, graduation, schema, model, map, policy and erasure at commit. Preserve ordinary score semantics. A successful replay returns the original receipt without consuming the daily caps of 100/space and 5/entity.
2. **Read before coding.** hosted/jm_hosted/routers/score.py, storage/flows.py, storage/postgres.py, scoring/scorer_wrapper.py, storage/entity_snapshot.py, routers/spaces.py, billing/metering.py, middleware/errors.py, and S1–S3 contracts.
3. **Pre-checks.** Trace both branches of issue_score through idempotency, snapshot revalidation, quota, ledger and post-issue gate calculation. Inspect database constraints and lock order. Record counts, transfer state and the latest 100 canonical category receipts before any hint is issued.
4. **Named tests.** Add hosted/tests/test_expertise_ingest.py. Cover these cases:

   - `test_ingest_requires_owner_and_uuid`
   - `test_preview_only_accepts_stored_candidate`
   - `test_wrong_tenant_preview_is_hidden`
   - `test_changed_request_key_payload_conflicts`
   - `test_duplicate_source_across_scans_returns_receipt`
   - `test_stale_snapshot_demands_rescan`
   - `test_graduated_between_scan_and_commit_conflicts`
   - `test_parallel_writers_share_last_daily_slot`
   - `test_failed_commit_leaves_no_charge_or_receipt`
   - `test_retry_after_restart_charges_once`
   - `test_primary_window_unchanged_after_101_hints`
   - `test_normal_score_still_uses_canonical_pipeline`
   - `test_tenant_erasure_wins_against_late_commit`

5. **Dependencies.** Requires S1–S3 and an unexpired, scoped scan candidate. Keep external feature enablement off until S5 protects review and erasure.
6. **Recommended model tier.** astra.
7. **Estimate.** 13 named tests. Run the named suite, affected regressions, type checks and git diff --check; record actual results in docs/session_state.md per §7.

### JM-S5 · Human verification, isolation and graduation

Work in jm-service. First read docs/session_state.md, then docs/design/expertise_scavenging_design_v1.md. Implement this slice under the design’s tenant, source-provenance and primary-isolation rules.

1. **Build.** Extend the existing /v1/spaces/{id}/verify dispatch for isolated hint receipts. Reuse VerifyIn, trusted adjudication and the space’s evidence policy. Store hint-only review outcomes, learned=false, ordinary gate snapshot and no propagation. Implement owner/verifier GET …/expertise/hints and weight max(0,1−n/T) for optional cold-subject suggestions. Exclude hints from ordinary gate/feedback replay, diagnostics, transfer, cohorts, queue and primary outcomes. No auto_verify. Hide graduated or stale suggestions and erase all subject/source derivatives. Test cold and established control subjects in the same space.
2. **Read before coding.** hosted/jm_hosted/routers/verify.py, scoring/oracle.py, scoring/evidence.py, storage/flows.py, routers/feedback.py, uncertainty.py, diagnostics.py, cohorts.py, chains.py, transfer.py, and entity/space deletion paths.
3. **Pre-checks.** Trace NO_LABEL vs final, duplicate evidence, time/evidence checks, persisted effects, in-memory hooks and startup replay. Snapshot a primary scorer, gate, queue, transfer preview and both subjects’ scores. Run prior restart regression before adding new replay behavior.
4. **Named tests.** Add hosted/tests/test_expertise_review.py. Cover these cases:

   - `test_verify_hint_requires_verifier_or_owner`
   - `test_hint_without_outcome_stays_pending`
   - `test_signed_evidence_policy_is_preserved`
   - `test_competing_final_outcomes_cannot_both_commit`
   - `test_closed_gate_allows_review_without_learning`
   - `test_hint_has_no_primary_side_effects`
   - `test_hint_cannot_train_via_feedback`
   - `test_ordinary_verify_still_learns_when_eligible`
   - `test_weight_reaches_zero_at_threshold`
   - `test_primary_verification_racing_ingest_serializes`
   - `test_graduation_suppresses_late_review`
   - `test_stale_hint_hidden_after_remap`
   - `test_erasure_removes_advisory_material`
   - `test_startup_ignores_deleted_hint_scopes`

5. **Dependencies.** Requires S1 primary-final lock/latch and S4 hint receipts; S2/S3 supply the end-to-end test source.
6. **Recommended model tier.** astra.
7. **Estimate.** 14 named tests. Run the named suite, affected regressions, type checks and git diff --check; record actual results in docs/session_state.md per §7.

### JM-S6 · Expert workspace, demo tab and pilot evidence

Work in jm-service. First read docs/session_state.md, then docs/design/expertise_scavenging_design_v1.md. Implement this slice under the design’s tenant, source-provenance and primary-isolation rules.

1. **Build.** Add source-aware review and advisory surfaces to ExpertPanelPage and an Expertise Scavenging tab in the brain demo. Show demand → dry-run reasons → selected pending receipt → evidence-supported verification → graduation; keep the primary recommendation visible and unchanged alongside advisory hints. Distinguish source kind, extraction confidence, scorer confidence, exclusions and review status. Add a frozen experiment view separated from live counters, explicit failure/deferral states and a written pilot evaluation recipe. Run existing product/demo builds and browser suites and both new suites with live local API fixtures. Keep optional external providers disabled for tests.
2. **Read before coding.** jm-frontend/src/pages/ExpertPanelPage.tsx, shared/ApiProvider and shared components, experiments/je-demo/brain.html, fixtures and Playwright tests, both app mounts and the reviewed design’s six evidence tables.
3. **Pre-checks.** Inventory existing pane navigation, auth, theme and responsive components. Check both app OpenAPI documents for policy/demand/scan/ingest/verify/hints shapes. Seed a local isolated tenant; snapshot an established primary control and one cold subject. Verify the pilot’s calibration/release criteria with held-out, grouped sources; label missing evidence explicitly.
4. **Named tests.** Add jm-frontend/tests/expertise-panel.spec.ts and experiments/je-demo/tests/test_expertise_scavenging_demo.py. Cover these cases:

   - `test_source_badge_distinguishes_review_origin`
   - `test_preview_reports_established_skips`
   - `test_selecting_candidate_issues_pending_receipt`
   - `test_defer_does_not_post_outcome`
   - `test_outcome_review_refreshes_hints`
   - `test_graduation_removes_active_suggestion`
   - `test_primary_control_remains_unchanged`
   - `test_stale_preview_offers_rescan`
   - `test_mobile_keyboard_review_is_usable`
   - `test_dark_mode_preserves_provenance_labels`
   - `test_research_chart_uses_its_own_baseline`
   - `test_no_claim_of_live_r_squared_without_outcomes`

5. **Dependencies.** Requires mounted S1–S5 endpoints, public schemas and a synthetic tenant fixture with primary cases and distinct new/established subjects.
6. **Recommended model tier.** sol.
7. **Estimate.** 12 named tests. Run the named suite, affected regressions, type checks and git diff --check; record actual results in docs/session_state.md per §7.

The six slices specify **79 named acceptance tests** before cross-backend parameterization.

## Risk register and release decisions

| Risk | Signal to watch | Owner and response |
| --- | --- | --- |
| False admission on a new domain or changed GLVQ geometry | Held-out precision falls, near/far distances shift, calibration expires | Scoring lead disables that bundle, recalibrates on independent sources and measures coverage before re-enabling. |
| Cold entities receive little useful material | High abstention, negative absolute cold-start R², no improvement over primary-only review | Product lead measures reviewer time and verified outcomes on a grouped holdout. Stop the pilot if usefulness is unproven. |
| A source names the wrong subject or repeats a prior recommendation | Ambiguous bindings, duplicate locators, repeated mentions without independent outcomes | Data owner resolves subject in the registry or leaves it unresolved. Provenance checks and per-entity budgets cap repeated material. |
| Split requests or retries inflate counts and spend | Duplicate receipts, reservation/commit discrepancies, 429 bursts | API owner tests transactional uniqueness, UTC resets and parallel cap exhaustion. Bound provider work before dispatch. |
| Primary gate or ranking drifts after hint-only traffic | A/B fixtures disagree on primary ranks, revisions, R1/F3 populations, ledger or transfer | Storage owner keeps physical isolation and blocks enablement on any difference. Exercise more than 100 hints across synthetic days and subjects to test window eviction without bypassing production caps. |
| Entity map, epoch, erasure or primary count changes mid-scan | Stale version errors, dangling previews or pending work on deleted subjects | Storage owner rechecks inside commit, drops stale work, tests restart/erasure interleavings and verifies retention sweeps. |
| Provider or UI leaks sensitive source text | Raw text in logs/cache, an authorized metadata reader can open an unauthorized source | Privacy owner restricts retention and provider use, checks access on source navigation, and verifies deletion across derivatives. |
| Read volume or model extraction cost grows faster than intake | Query plans show per-entity scans, preview latency or provider budget rises | API owner pages upstream, enforces request/day/provider limits and benchmarks at both empty and large space sizes. |
| Demo overstates value or obscures who verified a hint | View displays frozen R² next to live receipt counts without provenance | Product owner requires separate panels, no unsupported competitor claim, labeled comparators and manual outcome evidence. |

**Readiness check.** A–E identify a disposition for each requested review item; §§1–5 of the design specify the controls behind every P0/P1. The prompts cover foundations, demand, scan, ingest, verification/graduation and the product/demo surfaces. Proposed test names are implementation acceptance criteria, not a claim that these tests already exist or have passed. This review changes documentation only.

</details>
