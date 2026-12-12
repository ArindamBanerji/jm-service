# RGI Support Agent · Phase 1 execution plan

**Deliverable:** one email-only pilot for DLJ and JM, on hosted JM v1. A founder approves the recipient, strategy and exact reply before any customer send. The three-day timebox buys a working, inspectable loop. At ten tickets a month it cannot demonstrate a resolution-rate improvement.

Use the [reviewed design](rgi_support_agent_design_v2.html) as the behavioral contract. The [JM slot plan](jm_v2_execution_plan_v1.md) and [entity design](jm_v2_design_v1.md) govern later work. Schedule the pilot after the Trmeric demo. At planning time HEAD was `956a84d`; the latest session entry (TRM-01) reports 657 root passes, 461 hosted passes and 2 skips, 54 CDK passes and 13 Trmeric passes. These are recorded baselines, not fixed collection counts.

## Dispatch and budget

Six consolidated prompts total **24 engineering hours and 72 planned regression cases**. Hours include implementation, review and local proof authoring. CI wall time, DNS propagation, founder availability and the seven-day outcome window run on separate clocks. With one engineer the 24 hours consume three eight-hour days. With separate owners the longest dependency chain is 16 hours: SA-01 → SA-02 → SA-05 → SA-06. Allow the remaining calendar time for integration and a controlled-mailbox rehearsal. If infrastructure or approval is late, the timebox ends in held-mail mode.

| Prompt | Deliverable | Depends on | Hours | Planned tests |
| --- | --- | --- | ---: | ---: |
| SA-01 | Storage, state and shared contracts | none | 3 | 10 |
| SA-02 | Mail intake, identity and scrubbing | SA-01 | 5 | 14 |
| SA-03 | Public index, extraction and drafting | SA-01 | 4 | 12 |
| SA-04 | Trial assignment, scoring and verification | SA-01 | 4 | 14 |
| SA-05 | Founder queue, push and safe delivery | SA-02, SA-03, SA-04 | 4 | 12 |
| SA-06 | Digests, Railway integration and release rehearsal | SA-05 | 4 | 10 |

Dispatch the shared instructions plus **one** numbered prompt with `/model astra` and `/reasoning high`. Each proof filename resolves under `tests/support_agent/`. After SA-01, the three middle lanes can use its immutable DTOs and fake ports without editing each other's files. Test file names below are also ownership boundaries. SA-05 integrates the branches serially; SA-06 owns runtime composition and deployment. Separate worktrees use separate support test databases. The support schema has its own migration entrypoint and credentials. No migration of hosted JM or DLJ is part of these prompts.

**Shared pre-check for every prompt.** Read `docs/session_state.md`, `docs/codex_prompt_guidelines.md`, this plan and the linked design sections. Check HEAD, branch dependencies and clean ownership of the intended files. Build the root UI assets in a fresh checkout as required by the Slot 1 session entry. Run the root and hosted baselines per guidelines §2 with the documented local Postgres coverage; record actual counts. Apply the repository's failure/rerun procedure. The C28 latency exception was scoped to that task. Check existing Python files with mypy before editing. Use fictional mail, a controlled SMTP sink, disposable databases and synthetic signing keys for proofs.

**Shared post-check for every prompt.** Run its named test module(s) with `python -m pytest <paths> -q --timeout=120`, then all implemented `tests/support_agent/` proofs. Type-check every changed Python file using `python -m mypy <files> --config-file pyproject.toml`. Inspect failed/unknown cases and the complete changed functions. Record actual results, remaining proof and decisions per guidelines §7, merging session-state entries serially. Counts below are estimates of distinct cases; existing root/hosted regressions and repeated runs do not add to 72.

## SA-01 · Freeze the five-table contract

**Model and effort:** Astra / high · 3 hours. **Dependencies:** none.

**Scope and files.** Own `support_agent/{__init__,contracts,config,store,migrate}.py`, `support_agent/migrations/001_support.sql`, `tests/support_agent/{__init__,conftest,test_storage}.py`. Read the [storage model](rgi_support_agent_design_v2.html#storage) and existing migration conventions. Define immutable, typed input/output records and ports for intake, scrubbed work, index snapshots, factor vectors, routing assignments, score receipts, judgment events, approval, dispatch and suppression. Publish the wire examples before splitting the lanes.

**Pre-check.** Verify the test DSN points at a disposable support database. Specify review-state transitions, tenant scoping, purge deadlines and the transaction boundary for an approved send. Identify where mailbox UID checkpoints and notification/dispatch leases live.

**Build.** Migrate exactly five domain tables: customers, interactions, verifications, learnings and known_issues. Allow typed control events without a ticket; require one for customer evidence. Implement unique event/observation keys, at most one ticket decision/final, revision-checked approvals and a reclaimable work lease. Provide separate DB roles for sanitized intake, processing, editorial review and delivery. Default runtime off. Keep reversible routing data and key material out of general worker reads.

**Proof and post-check.** Run `test_storage.py`. Ten cases: migration/restart/reapply/rollback in a fresh DB (3); duplicate/concurrent event, final and intent constraints (3); cross-tenant and restricted-role denial (2); lease recovery and scoped retention/erasure (2). Hand the three lanes a schema fingerprint and sample DTOs with distinct customer, ticket, receipt and event IDs.

## SA-02 · Ingest and sanitize a real mail-shaped event

**Model and effort:** Astra / high · 5 hours. **Dependencies:** SA-01.

**Scope and files.** Own `support_agent/{imap_reader,mail_parser,scrub,identity}.py`, `tests/support_agent/test_intake.py`, synthetic MIME fixtures under `tests/support_agent/mail/`. Implement the [mail protocol](rgi_support_agent_design_v2.html#email) and [trust boundary](rgi_support_agent_design_v2.html#security). The outward contract is a sanitized ticket or an auditable hold.

**Pre-check.** Verify the fixture mailbox and parser's denied egress. Obtain approved MIME limits, trusted mail-provider authentication-result headers and alias mapping from the contract. Mark unconfigured account lookup as unknown.

**Build.** Lease a 60-second poller, commit UID checkpoints with intake and recover safely from UIDVALIDITY changes. Resolve threads by participant scope and message references. Detect loops, bounces and uncertain joins before producing work. Normalize and scan MIME inside bounds, drop quoted/attachment content, quarantine uncertain encodings, and inspect residual identifiers before persistence/egress. Route DSNs to the delivery event port. Keep risk routing deterministic and email-only entitlements unknown until independently linked.

**Proof and post-check.** Run `test_intake.py`. Fourteen cases: duplicate/restarted poll, UID reset, known references, forged cross-customer references (4); autoreply, list/self-loop, correlated bounce (3); encoded synthetic credential, structured token, international identifier, oversized/nested input, quoted/attachment material (5); unverified identity and zero parser outbound/tool capability (2). Inspect captured worker inputs and logs for fixture canaries.

## SA-03 · Retrieve, extract six factors and draft with sources

**Model and effort:** Astra / high · 4 hours. **Dependencies:** SA-01.

**Scope and files.** Own `support_agent/{corpus,index,extract,draft}.py`, `support_agent/prompts/`, `tests/support_agent/test_knowledge.py` and its fictional corpus. Read [factor definitions](rgi_support_agent_design_v2.html#factors) and [KB publication](rgi_support_agent_design_v2.html#knowledge). Work against sanitized DTOs; no dependency on a live mailbox.

**Pre-check.** Pin an available Haiku snapshot, model/provider capabilities, prompt and enum schema, embedding model revision and approved public crawl roots. Record index and model hashes in fixtures. Define the default public-only corpus for unlinked customers.

**Build.** Produce an atomic local index of allowlisted RGI site and DLJ docs with canonical URL, heading, content hash and crawl time. Extract the three deterministic values and three validated classifier buckets. Store the immutable snapshot before outcome. Expose separate extract and draft calls: routing (SA-04) occurs between them. The tool-free drafter takes a chosen route and retrieved excerpts, produces sanitized text and chunk IDs, and resolves citations server-side. Require an approved template and source citation for clarifications. On abstention, missing model or missing source, hold for manual composition. Implement offline shadow comparison for extractor changes with a fresh space/version cutover.

**Proof and post-check.** Run `test_knowledge.py`. Twelve cases: allowlist/redirect, reproducible chunk provenance, failed refresh keeps last snapshot (3); known/unknown accounts, bounded count and product/alias conflicts (3); enum validity, evidence-match grading and retirement/version mismatch (3); grounded answer, invented citation and untrusted instructions with no tools or unauthorized links (3). Run the 50-ticket extractor comparison as a fixture report, separate from test count.

## SA-04 · Score and adjudicate without exposing mail

**Model and effort:** Astra / high · 4 hours. **Dependencies:** SA-01.

**Scope and files.** Own `support_agent/{trial,jm_gateway,adjudication,evidence_worker}.py`, `tests/support_agent/test_judgment.py`. Read the [cold-start policy](rgi_support_agent_design_v2.html#cold-start), [conflict rules](rgi_support_agent_design_v2.html#verification), [evaluation contract](rgi_support_agent_design_v2.html#evaluation), hosted score/verify models and C27 signed-retry adapter. Use the existing hosted SDK/attestation format. Keep model, hosted gate and scoring code unchanged.

**Pre-check.** Confirm attested-only support space, category/action axes, signer registration, key roles and retention long enough for the seven-day window. Use an in-process hosted service and recording HTTP transport. Prove the parser cannot obtain either key.

**Build.** Assign the eligible thread once to baseline or JM before any label, with both arms founder-reviewed. Persist the score operation key, snapshot and opaque reference before I/O. Validate exact outgoing fields and bind the response to the same ticket/version. Implement seven-day finalization, replay-identical signed evidence and local late-correction records. Hold uncertain commits, ignore absence of telemetry, honor Retry-After. Expose gate/tier/revision and a fallback result for SA-05. Synthetic prior rehearsal stays outside live evidence counters.

**Proof and post-check.** Run `test_judgment.py`. Fourteen cases: stable allocation/control isolation and pre-outcome snapshot (2); exact wire fields, rejected extras/nonfinite values and cross-space denial (3); zero live synthetic evidence and 19/20 boundary with passing/failing quality (2); editorial edit, corrected route, reopen and missing/conflicting telemetry (4); lost score reply, signed retry/finality and outage fallback (3). Exercise real hosted score/verify/gate routes with synthetic evidence. Inspect both positive and NO_LABEL traces and distinguish OPEN, learned and ACT.

## SA-05 · Review, notify and deliver the approved version

**Model and effort:** Astra / high · 4 hours. **Dependencies:** SA-02, SA-03, SA-04.

**Scope and files.** Own `support_agent/{queue,admin,notify,dispatch,smtp_worker}.py`, `support_agent/templates/review.html` and `tests/support_agent/test_delivery.py`. Integrate the three lanes through SA-01 ports. Implement the [queue budget](rgi_support_agent_design_v2.html#queue) and [email delivery policy](rgi_support_agent_design_v2.html#email).

**Pre-check.** Compare DTO/DB revisions from all three lanes. Test credentials against a closed SMTP sink, founder-only authenticated UI with CSRF protection, and an internal push test destination. Show the ticket and citations but hide arm/recommendation until the founder records an independent routing judgment.

**Build.** Provide approve/edit/reject/defer and separate route/answer labels. Bind approval to recipient, revision and text hash. Deduplicate push notifications and send only a ticket pointer to the authenticated queue. Enforce 12 active reviews, two urgent slots, deferred cap 48, age escalation and recovery below six. A worker rechecks off mode, suppression, caps and approval under a lease before SMTP. Reconcile uncertain acceptance by stable outbound ID. Treat bounces as delivery facts. Queue expiry never sends a substantive reply.

**Proof and post-check.** Run `test_delivery.py`. Twelve cases: unauthorized/CSRF, stale edit and recipient substitution (3); active/urgent cap, deferred overflow, recovery/age alert and deduplicated push (4); concurrent sends, uncertain acceptance, permanent versus transient DSN handling, atomic rate cap and kill-switch veto after approval (5). Follow one approved reply through the SMTP sink and one rejected reply through a restart.

## SA-06 · Operate the pilot and qualify the release

**Model and effort:** Astra / high · 4 hours. **Dependencies:** SA-05.

**Scope and files.** Own `support_agent/{app,worker,digest,health}.py`, `support_agent/deploy/` (Railway role/overlay definitions), `docs/runbooks/support_agent.md` and `tests/support_agent/test_operations.py`. Read the [deployment assumptions](rgi_support_agent_design_v2.html#stack), existing Railway config, JM entrypoint and the [founder decisions](rgi_support_agent_design_v2.html#open-questions). Keep the hosted entrypoint, migrations and health route working.

**Pre-check.** Identify the operator, isolated service roles, pool and memory budgets, DNS owner, authorized test addresses and private push destination. Confirm current SPF/DKIM/DMARC before suggesting DNS edits. Production secrets, DNS changes and customer sends require the named owner's operational authorization. A controlled inbox is sufficient for the three-day rehearsal.

**Build.** Co-host the support entrypoint alongside JM on its Railway instance with a separate support DB and scoped processes. Prove credential and network separation; if same-instance isolation is unavailable, document the adjacent-service topology for founder approval and leave live delivery off. Wire preflight, health/lag metrics, idle stop/resume, leases, bounded retry and independent rollback. Emit weekly digests at ≥20 arrivals in the trailing 30 days, monthly below that threshold. Alerts for backlogs, critical holds and downtime are immediate regardless of digest frequency. Include per-arm counts/coverage, mature outcomes, unknowns, corrections, gate windows, latency, review minutes, delivery and measured cost. Detailed tickets remain in the authenticated console.

**Proof and post-check.** Run `test_operations.py`. Ten cases: digest cadence and denominator/censoring arithmetic (2); parser isolation, signer/SMTP isolation and tenant boundary (3); stop while queued and safe restart after an uncertain side effect (2); controlled mail-to-receipt rehearsal, rollback with JM healthy and low-volume inconclusive reporting (3). Rehearse approved and held paths using a controlled mailbox and a simulated clock to reach day seven. Verify recipient headers/DNS and record operational evidence separately. Run the full support, root and hosted suites plus affected SDK tests. Report measured counts, any skips, and actual readiness in session state.

## Phase 1 Definition of Done

- [ ] All six proof modules pass, with actual test counts and per-module mypy results. The support DB can be recreated and rolled back without touching JM or DLJ.
- [ ] An eligible controlled email yields exactly one assigned ticket, frozen factors, cited draft and authenticated approval record. Inspect the actual gateway payload for a JM-assigned ticket. A baseline ticket uses the same corpus and review policy.
- [ ] A confirmed route, supported override, ambiguous outcome, reopen and conflicting late signal produce the documented outcomes with no duplicate final or SMTP resend. Synthetic runs leave real gate evidence at zero.
- [ ] The parser has no tools or outbound access. Logs, push notifications and the JM request contain no test secret or customer text. Authorization, unknown-sender isolation, purge and recovery drills pass.
- [ ] A closed gate, open gate, missing citation, reviewer absence, quota outage, full queue and operator stop each lead to the prescribed safe state. No substantive reply can leave without a current founder approval.
- [ ] A controlled mailbox proves SPF, DKIM, DMARC alignment, threaded replies, loop suppression and bounce handling. Readiness identifies the named backup, approval of retention, role isolation and live enable/rollback owner. Outstanding operational approvals keep delivery off.
- [ ] Digest reports costs, founder capacity, both arm denominators and uncertainty. Record the first analysis date and target sample before reading for lift. Phase 2–4 dependencies remain in the design; the three-day closeout makes no statistical performance claim.
