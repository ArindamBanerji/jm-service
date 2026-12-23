```
/model astra
/reasoning high

STEP -1: Read docs/session_state.md.
         Read docs/design/expertise_scavenging_design_v3.md (the design to review).
         Read hosted/jm_hosted/routers/expertise.py (S1-S4 implementation).
         Read hosted/tests/test_expertise.py (existing 124 tests).

TASK: Deep architecture review of the Expertise Scavenging design (v3)
and its implementation (S1-S4), producing a review report and a
prompt-by-prompt execution plan for S5-S6 and the new components.

CONTEXT:
JM Enterprise Brain accumulates organizational expertise through its
decision-learning API. Expertise Scavenging is the opt-in pilot that
lets experts surface starting points for cold-start entities from
unstructured sources (transcripts, case notes, emails). It was validated
by experiments showing AUROC=0.909 for factor proximity gating but
only 0.692 for entity recognition alone. The design has three layers
(Demand, Scan+Extract, Ingest+Review), a plugin extractor architecture,
and a PostgreSQL-backed background job queue (BrainEngine).

S1-S4 are shipped (124 tests, commits 4cda0c6 and 506e1ea). S5-S6
(human verification UI + isolation + expert workspace) have a prompt
written but not yet executed.

v3 of the design incorporates Fable's review:
- P1-B1: SSRF protection for WebhookExtractor (DNS rebinding, pin IP, no redirects, 1MB cap)
- P1-B2: LLM prompt injection (structured output, separate confidence call, identical-value flag)
- A1: supports() and health() on ExtractorProtocol
- A3: LISTEN/NOTIFY scaling path + 7-day job archival
- A4: dedup_key for scheduled job idempotency
- B4: max_concurrent_per_tenant: 1
- C2: heartbeat_at + startup stale-job recovery

REVIEW SCOPE:

A. DESIGN COMPLETENESS
   For each of these, check whether the design addresses it:
   1. What happens when an extractor health check fails at startup?
      Does the space's extraction config degrade gracefully?
   2. What if the same source is submitted twice? Is there dedup at the
      scan level, not just the job level?
   3. How does the BrainEngine handle Railway's ephemeral filesystem?
      (Jobs that write temp files between restarts)
   4. Rate limiting per extractor type (LLM calls are expensive, webhooks
      can be weaponized). Is this addressed?
   5. What is the upgrade path from InMemoryJobQueue to PostgreSQL?
      (Test → dev → prod migration)
   6. How does entity matching work for cold-start entities that don't
      exist yet? The validation contract says "Entity exists or is
      creatable" — what does "creatable" mean?
   7. Advisory weight decay — how does the hint weight shrink as primary
      evidence accumulates? Is the formula specified?
   8. What happens to hints when a space is deleted? When a tenant is
      deleted? (Erasure-aware claim in §4)

B. IMPLEMENTATION GAPS (S1-S4 vs design)
   Read the actual implementation code and compare with the design:
   1. Does the implementation match the ExtractorProtocol interface?
   2. Does the validation contract match the 8-step check list?
   3. Are SHADOW receipts actually isolated from the primary gate?
   4. Is graduation actually permanent (latched)?
   5. Are there any hardcoded values that should be configurable?

C. SECURITY REVIEW
   1. Verify the SSRF protection is complete — any edge cases?
      (IPv6 mapped addresses, DNS rebinding with short TTLs,
      cloud metadata endpoints like 169.254.169.254)
   2. LLM prompt injection — is structured output mode actually
      sufficient? Can the source document influence which schema
      fields get non-zero values?
   3. Are encrypted API keys actually encrypted at rest in PostgreSQL?
      What encryption scheme? Who holds the key?
   4. Can a tenant's webhook URL point to another tenant's internal
      service? (Tenant isolation in the extraction layer)

D. OPERATIONAL READINESS
   1. What monitoring/alerting does the BrainEngine need before
      going to production? (Beyond the observability claim in §4)
   2. What happens if PostgreSQL is down when the BrainEngine polls?
      Connection retry? Circuit breaker?
   3. Memory pressure — what if a large source document is submitted?
      (256 KiB limit is in the protocol, but is it enforced?)

E. TEST COVERAGE GAPS
   1. Read the existing 124 tests. Identify what is NOT tested.
   2. Propose specific tests for each gap (name + one-line description).
   3. Prioritize: which missing tests would catch production bugs?

DELIVERABLES:

1. Write docs/design/expertise_scavenging_review_v1.md with:
   - Section per review area (A-E)
   - Each finding rated P0 (blocker), P1 (must fix before pilot),
     P2 (should fix), P3 (nice to have)
   - Specific fix for each P0 and P1
   - If any design changes are needed, write the exact text change

2. Write docs/design/expertise_execution_plan_v1.md with:
   - Prompt-by-prompt plan for remaining work
   - Each prompt: name, deps, estimated tests, effort
   - Which prompts can run in parallel
   - Total test count projection for the complete feature

3. If you find P0 issues in the design, update
   docs/design/expertise_scavenging_design_v3.md with the fixes
   (preserve everything else).

VERIFICATION:
1. mypy on any changed Python files
2. git diff --check
3. Line-by-line review of your own report for correctness

FINAL STEP: Per section 7 — append to docs/session_state.md.
```
