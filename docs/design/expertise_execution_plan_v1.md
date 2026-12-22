# Expertise Scavenging execution plan

**Starting point.** At `cad474a` the deterministic scan, isolated receipt and verify paths, expert workspace and synthetic walkthrough exist. Do not replay the original S5/S6 build prompt. First close a real visibility gap in ingest replay. Treat the registry, external adapters and BrainEngine as separate opt-in releases. An operator can run the deterministic pilot without enabling external processing or the new queue. [Architecture review and proposed tests](expertise_scavenging_review_v1.md) · [v3 design](expertise_scavenging_design_v3.md)

## Prompt order and estimates

Estimates are newly collected feature cases, including deliberate backend parametrization. Effort is engineering days for implementation, tests and review, assuming existing CI and a disposable PostgreSQL instance. Existing regression reruns add zero to the projected count.

| Prompt | Dependencies | New cases | Effort | Acceptance boundary |
|---|---|---:|---:|---|
| R1 · Close S5/S6 replay gap | Shipped S1–S6 | 8 backend | 1–2 d | A retired hint cannot return actionable advice by either replay identity |
| R2 · Unify adapter admission | Shipped S1–S6 | 10 backend | 2–3 d | Every adapter passes identical binding, calibration, normalization and geometry checks |
| R3 · Register extractors and credentials | R2 interface | 12 backend | 3–4 d | Tenant-owned registration, controlled credentials, consent and isolated health |
| R4 · Build durable queue and leases | Shipped S1–S6 | 14 backend | 3–5 d | Two real workers enforce leases, fairness, scoped dedup and bounded recovery |
| R5 · Coalesce scans and budget calls | R2, R4 | 8 backend | 2–3 d | One reservation per equivalent scan, enforceable tenant and adapter budgets |
| R6 · Wire async scans, erasure and operations | R1, R4, R5 | 10 backend | 3–4 d | Worker cannot publish after revocation; API survives restart and DB outages |
| R7 · Add approved webhook extraction | R2, R3, R5 | 8 backend | 2–4 d | Transport and recipient checks hold for all delivery attempts |
| R8 · Add evidence-bound LLM extraction | R2, R3, R5 | 10 backend | 3–5 d | Unsupported fields abstain; model confidence cannot admit a hint |
| R9 · Qualify S6 and stage rollout | R1–R8 | 2 backend + 4 browser | 2–3 d | Independent rollout, rollback and end-to-end cross-tenant acceptance |

**Parallel work.** R1, R2 and R4 can start together. R3 can run alongside R4 or R5 once R2's interface is merged. R6, R7 and R8 can run in parallel once their listed dependencies land. R7 and R8 implement different adapter modules against the same admission/budget contracts. Reserve Alembic revision order before concurrent migration work and merge one linear head. Keep changes to shared mounts, lifespan and workspace coordinated in R6/R9. The deterministic pilot can exit after R1 and its existing S5/S6 regression suite. The external pilot requires the applicable adapter and R9 acceptance.

## Implementation prompts

### R1 · Close S5/S6 replay gap

Read `routers/expertise_ingest.py`, `routers/expertise_review.py`, `storage/expertise_intake.py` and the existing ingest/review suites. Factor the existing live-visibility decision into a dependency both routers can call. Under the same scoped lock, invoke it for request-key replay and source-identity replay before returning rankings or binding an alias. Preserve authorized replay, UUID, billing and expiry behavior. Return a stale outcome for graduated, remapped or calibration-invalid receipts. Document that preview eligibility is as of scan time. Run both replay branches on fixture memory and persistent storage, positive idempotency controls, and the existing primary-isolation, latch and browser suites. No schema change expected. This is the remaining corrective S5/S6 work independent of new features.

### R2 · Unify adapter admission

Wrap shipped deterministic and numeric provider behavior behind a versioned registry-facing protocol. Accept format and source kind as distinct axes. Keep current wire adapter names and calibration compatibility. Validate subject from the owner envelope, canonical aliases, finite normalized values, full coverage, aggregate quality, segment quality, eligibility, snapshot and detached proximity. Do not transfer subject, source enrollment, self-reported confidence or issuance authority to adapters. Put a common validator after all adapter paths and retain existing first-rejection reasons for current inputs. Add parity tests for all eight checks plus the geometry gate, uncertain identity and stale calibration. Compare complete API results and primary controls against S1–S4 fixtures.

### R3 · Register extractors and credentials

Implement owner-scoped, versioned registrations and approved space bindings. Use references to tenant- and destination-bound credentials and an operator-controlled secret store or versioned envelope. Demonstrate at-rest protection on a stored row, redacted responses, fail-closed key loading, rotation, revocation and purge. Include region/retention policy and explicit source-to-destination consent. Implement bounded health calls per registration, cached by revision, with isolated degraded status and recovery. Keep unauthorized and cross-tenant registrations invisible. Use the next available migration and both mounts' normal authorization. Acceptance includes a change of destination that invalidates the old approval.

### R4 · Build durable queue and leases

Start with shared storage/worker and erasure conventions, including existing retention, webhook and Dream jobs. Migrate scoped jobs, lease ownership, dedup, attempts and result/effect identities. Use short transactions and an atomic per-tenant slot. A claim sets heartbeat and expiry; renewal, publication and acknowledgement compare the current lease token. Implement periodic and startup stale recovery, budgeted retry, terminal failure and shutdown. Wake with bounded polling; LISTEN/NOTIFY may reduce latency while polling reconciles missed notifications. Archive terminal metadata after seven days in bounded batches with an explicit final expiry and purge hook. Implement a deterministic memory double for portable contract tests. Run two worker processes/connections on PostgreSQL for death before heartbeat, death after effect, stale writer, duplicated schedules, tenant fairness, attempt exhaustion and ambiguous non-idempotent dispatch. Keep the engine disabled.

### R5 · Coalesce scans and budget calls

Add a scoped source-reference/version identity, content-conflict rule and revision-specific scan reservation in the same transaction as quota reservation. Define pending, ready, expired, failed and retry behavior for fresh and replayed request keys. Keep the existing receipt identity and one-charge semantics. Atomically cap classified adapter calls, tokens/cost, concurrent work, health checks, retries and confidence calls. Require explicit reconciliation for an ambiguous provider charge and a lower-only hierarchy for tenant limits. Test at least two tenants, two distinct keys racing for the same scan, changed content, expiry, changed configuration, retry and exhausted budgets. Rework the existing daily-capacity fixture to generate genuinely distinct source versions so it continues testing capacity.

### R6 · Wire async scans, erasure and operations

Keep the existing synchronous request/result schema. Offer explicit async selection for enrolled immutable sources only, with a stable scan ID and scoped status retrieval separate from the internal job ID. Queue references only. Bound the incoming stream before parse. Recheck authorization, destination consent, version, privacy and erasure at dispatch and publish. Make subject, linked subject, source, space and tenant deletion cover running jobs, results, archives and aliases. Never depend on local files surviving a restart. Install one logical scheduler across mounts/replicas and preserve current retention while migrating ownership. Implement poll/backoff/reconnect, bounded worker tasks, sanitized metrics, alert thresholds, graceful draining and terminal reconciliation. Test with a paused worker, late results, database loss, empty workdir and expired source. Demonstrate a runtime rollback that keeps existing scan and hint endpoints usable. Register the scan and extraction-drain paths without double dispatch. Give cleanup, seven-day archive and daily cohort checks distinct scoped schedule keys. Cohort alerts use the existing primary metric and emit at most one alert per scheduled window. A graduation sweep may reconcile trusted primary finals only; keep the synchronous latch authoritative. Refresh transfer readiness from primary data after a genuine graduation, never from a hint review. Exercise repeated schedules and feature-off behavior.

### R7 · Add approved webhook extraction

Use a tenant-bound destination record and an egress policy shared with approved HTTPS transport. Verify recipient ownership/authorization at endpoint or account granularity. Validate all resolved addresses, connect to a checked address with the correct TLS origin, disallow redirects and ambient proxies, cap decoded streaming response at 1 MiB, and enforce connect/read/total deadlines. Recheck on retry and config change. Apply schema, locator, provenance and common admission checks to results. Use controlled resolver, credential and transport doubles for policy tests without calling real services. Include mixed public/non-public DNS answers, IPv4-mapped addresses, metadata denial, a second tenant on the same hostname, response expansion and timeout. No content or credential in logs.

### R8 · Add evidence-bound LLM extraction

Send only the enrolled, consented representation permitted for the tenant, provider region and retention. Make a provider's schema-conforming vector a proposal. Require locators, independently verifiable supporting values, canonical units, trusted binding and a held-out calibration version. Reject unsupported fields. Flag uniform output for review. If using a secondary confidence call, count it in the budget and prohibit it from raising a failed candidate into eligibility. Run synthetic fixtures for missing evidence, unsupported nonzero values, uniformly valid/invalid output, refusal, malformed response, cost limits and version drift. Document a held-out calibration acceptance set and false-admission criteria before enabling a real provider. A blocked adapter must leave the deterministic path available.

### R9 · Qualify S6 and stage rollout

Build on the existing workspace and demo. Add scoped pending/degraded/expired views for explicitly asynchronous scans. Preserve synchronous scan, expert deferral and independent outcome review. Exercise two tenants, two workers, both mounts, late deletion, replay after graduation, DB restart, scope isolation and primary-only parity with an established control. Add four browser flows covering polling to ready, scoped failure/recovery, stale replay after graduation and the synchronous fallback choice. Use synthetic data in staging. Migrate first with flags off, canary deterministic then queued work, and enable each external adapter separately only after its evidence and consent gates pass. Record monitoring owner, rollback drill and residual risks. Measure expert benefit on independently verified held-out cold-start cases. Record sample size and uncertainty and separate pilot outcomes from the research AUROCs.

## Test projection and release record

| Test layer | Baseline | Estimated additions | Projected |
|---|---:|---:|---:|
| Hosted expertise | 158 (124 S1–S4 + 34 review) | 82 | 240 |
| Workspace and demo browser tests | 22 (10 + 12) | 4 | 26 |
| **Feature total** | **180** | **86** | **266** |

The 86 additions are estimates across the nine prompts. The named tests in the review are the highest-value acceptance cases within that budget. Repository-wide regressions, manual canary drills and the held-out evaluation dataset are outside the count. Estimated effort totals 21–33 engineering days before parallelism. Each prompt records tests actually collected and run, storage backend, failures/reruns, migrations, and the feature flags exercised.
