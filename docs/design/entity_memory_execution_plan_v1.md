# JM Entity Memory execution plan v1

**2026-12-10 · Proposed delivery sequence · 13 prompts, four phases.** Implement the [reviewed v3 specification](jm_entity_memory_design_v3.md). Start from the current integrated checkout. The recorded reference counts are 624 root, 461 hosted with two skipped, and 34 CDK. Record actual baseline, rerun and final counts per ticket. A different count on a newer head is a signal to inspect collection and intervening changes, never a reason to weaken assertions.

## Sending a prompt

Use the following envelope for **each** numbered ticket, inserting its model, reasoning, scope, task, tests and acceptance from this document. Start in `jm-service`. This keeps each ticket individually dispatchable. The guidelines govern baseline, regression, per-file mypy and final session logging. This is a hosted feature with its own Alembic chain. DLJ's root migration instructions apply only to DLJ tables.

```text
/model <ticket model>
/reasoning <ticket reasoning>
STEP -1: Read docs/session_state.md, docs/codex_prompt_guidelines.md and
docs/design/jm_entity_memory_design_v3.md. Run the baseline protocol in
docs/design/entity_memory_execution_plan_v1.md. Confirm prerequisite entries.
SCOPE: Read the ticket's named files and matching existing regression tests.
TASK: Implement this ticket, its proof cases and its acceptance criteria.
Run per-edit mypy and the ticket's exact targeted and shared verification.
FINAL STEP: Per guidelines §7, analyze every function in every modified file
line by line against v3. Trace failure, replay, authorization and rollback paths.
Append the ticket result to docs/session_state.md last, including counts, skips,
reruns, decisions, file list, migrations, mypy and evidence for each criterion.
```

**Common commands, from the root, before and after each ticket** (PowerShell). Use the repository's existing disposable PostgreSQL product and independent journal test configuration. Restore and purge tests require isolated databases. Record backend and actual optional skips. A persistent failure after the allowed rerun stops the ticket and is recorded in the session log. Never use a production database for acceptance.

```powershell
python -m pytest tests/ -q --timeout=120 --reruns 1 --reruns-delay 2
Push-Location hosted
python -m pytest tests/ -q --timeout=120 --reruns 1 --reruns-delay 2
Pop-Location
python -m pytest tests/cdk/ -q --timeout=120
```

Run type checking immediately after **each Python file edit**, including a new test or migration. In the following exact command `$changedFile` is the path just edited, relative to `jm-service`. For example, set `$changedFile = 'hosted/jm_hosted/storage/flows.py'`. At final verification set `$changedPython` to the array of all Python paths actually edited by this ticket, including new files, and run the second command. Avoid type checking the entire unrelated dirty checkout. For sibling GAE paths use `../graph-attention-engine-v50/...`, include those files in both checks, and additionally run that package's targeted tests there.

```powershell
python -m mypy "$changedFile" --config-file pyproject.toml
python -m mypy @changedPython --config-file pyproject.toml
```

**Lanes and merge points.** Lane A owns hosted entity memory, the HTTP SDK and the specified GAE adapter. Lane B owns `experiments/cdk/`, `tests/cdk/` and its artifacts. Lane C owns DLJ's root app, database and auth. Entity memory uses synthetic fixtures in its own tests. Coordinate the **explicit integration exception** for the entity router mount in root `combined_app.py` and its mount tests in EM-02. Review changes to shared startup/readiness with Lane C. Root `auth.py` and `db/migrate.py` have no entity implementation responsibility. In hosted code, coordinate `db/models.py`, `db/migrate.py`, migrations, `main.py`, `storage/flows.py`, `middleware/auth.py`, `worker.py` and `models.py` with any other hosted work. Avoid parallel edits to those files. Merge each hosted migration onto the actual single head, rerun admission and both suites, and append additive session entries against the latest log. Keep a tested hosted GAE dependency pinned. Sibling package work for local APIs must never change a running CDK environment implicitly.

### Sequence and effort

| Phase | Tickets | Delivery boundary |
|---|---|---|
| 1 · five-day MVP target | EM-01 → 02 → 03 → 04 → 05 | Day 1 migration, day 2 CRUD, day 3 erasure, day 4 receipt path, day 5 client/pilot proof. A failed privacy, recovery or performance gate moves the release date. |
| 2 · expressions and versioning | EM-06 → 07 → 08 | Publish compiler and epoch activation together. Gate side effects and local parity separately. |
| 3 · importance and Dream | EM-09, 10 → 11 | Importance can be implemented independently of the worker after Phase 2. Serialize shared router/model edits. |
| 4 · relationships | EM-12 → 13 | Enable graph reads before linked factors. Enable linked scoring only after reverse erasure passes. |

Estimates below are engineering effort with a working PostgreSQL test environment. A five-day pilot assumes the low end of the estimates. Migration rehearsal, CI and coordinated SDK packaging may extend elapsed time. Every ticket includes all three common regression suites. The targeted commands below are additional and start in `jm-service` unless they contain `cd`.

## Phase 1 · Five-day MVP

### EM-01 · Create the hosted schema and upgrade journal enrollment

**Astra / high · Depends on hosted revision 019 · 0.75–1.25 days.** Pre-read v3 §§2–3/7, `hosted/migrations/env.py`, `hosted/migrations/versions/019_hosted_operations.py`, `hosted/jm_hosted/{db/migrate,db/models,storage/erasure,storage/schema}.py`, `hosted/tests/{test_operations,test_recovery,test_space_lifecycle}.py`. Verify that 019 is present on the actual deployment branch. Check for another lane's pending revision.

Create `hosted/migrations/versions/020_entity_memory.py`, `hosted/tests/test_entity_schema.py` and the explicit, operator-invoked journal upgrade in the hosted erasure/provisioning entry point. Modify hosted metadata, head constants, readiness, migration assertions and `hosted/docs/runbook.md`. Implement v3 product DDL and separate journal changes, same-space/immutable-parent guards, SQLite variants, ordered indexes, FK-safe downgrade refusal and journal identity/restore checkpoint handling. Make existing journal replay compatible before enabling entity writes anywhere. Preserve existing tenant tombstones.

**Proof target ~8 tests.** Upgrade a populated 019 with ledger triggers and legacy rows, dual-dialect round trip, exact head, concurrent PG upgrade, direct cross-space link/receipt rejection, indexed plans, refusal of lossy downgrade, and journal upgrade preserving identity plus missing/stale admission failure. Accept when old raw data and tenant replay survive, exactly one Alembic head exists, a second upgrade is idle, and populated unsafe downgrade fails atomically. Exercise the real PostgreSQL backend as well as SQLite.

```powershell
python -m mypy hosted/migrations/versions/020_entity_memory.py hosted/jm_hosted/db/models.py hosted/tests/test_entity_schema.py --config-file pyproject.toml
cd hosted
python -m alembic heads
python -m pytest tests/test_entity_schema.py tests/test_operations.py tests/test_space_lifecycle.py tests/test_recovery.py -q --timeout=120
```

### EM-02 · Implement scoped CRUD, atomic batch and timeline paging

**Astra / high · Depends on EM-01 · 0.75–1.25 days.** Pre-read v3 §§3–4, hosted `routers/{spaces,admin,ledger}.py`, `middleware/auth.py`, `auth.py`, `billing/tiers.py`, `safety/hook_keys.py`, `storage/postgres.py`, `models.py`, `main.py` and root `combined_app.py`. Check route order under both mounts, including static `/batch`.

Create hosted `jm_hosted/routers/entities.py`, `jm_hosted/storage/entities.py`, `jm_hosted/safety/entity_keys.py`, `jm_hosted/entity_models.py` and `tests/test_entity_api.py`. Modify hosted `config.py`, `main.py`, scoped storage/fixture registration, root `combined_app.py` and the existing mount test with its lane owner. Implement owner-only CRUD reads, create, CAS merge patch, batch full replacements, mutation/space caps, request limits, stable signed cursors, template field declarations and bounded hot/archive rollover. Add an explicit default-off feature setting. Hold public enablement until deletion and scoring work end-to-end. Include tenant-bound authenticated encryption, rotation, logical cleartext limits and scrubbed error bodies. EM-03 owns the DELETE operation.

**Proof target ~12 tests.** Test both mounts, role/foreign object, ZDR, delinquency, duplicate key, chunked byte/mutation caps, malformed/deep state, no-op retry, conflict rolls back earlier batch rows, concurrent last slot, 10K rollover and cursor ties/filter misuse. Validate raw DB state only holds sealed payloads and context substitution fails. Accept when reads never cross a scope, mixed batches commit once or roll back entirely, and cap checks hold for two keys of one tenant.

```powershell
python -m mypy hosted/jm_hosted/routers/entities.py hosted/jm_hosted/storage/entities.py hosted/jm_hosted/safety/entity_keys.py hosted/jm_hosted/entity_models.py --config-file pyproject.toml
python -m pytest tests/test_combined_app.py -q --timeout=120
cd hosted
python -m pytest tests/test_entity_api.py tests/test_mount_auth.py tests/test_auth.py tests/test_ledger.py -q --timeout=120
```

### EM-03 · Erase a subject and fence live admission and restored backups

**Astra / high · Depends on EM-01/02 · 1–1.5 days.** Pre-read v3 §7 in full, `hosted/jm_hosted/{purge,worker}.py`, `storage/{erasure,purge,postgres,flows}.py`, `safety/audit.py`, scoped ledger/webhook reads, `hosted/docs/tenant-erasure.md` and hosted tenant purge/recovery tests. Enumerate every direct or derived copy before editing.

Create `hosted/jm_hosted/storage/entity_erasure.py` and `hosted/tests/test_entity_erasure.py`. Modify erasure and tenant purge, admission/worker bootstrap, authorized storage operations and router DELETE, audit operation allowlist and recovery docs. Implement durable barrier → independent journal → bounded product purge → completion. Enforce the barrier on every data release and delivery path. Retire request keys. Preserve aggregate billed usage. Use synthetic populated receipts with valid vectors and observations to prove deletion before the public score adapter exists. Cover cache eviction and both standalone/combined readiness.

**Proof target ~10 tests.** Interrupt at each commit boundary; replay a pre-deletion snapshot; attempt same-identity stale, wrong, empty and missing journal; race delete/replay/verify; assert audit chain integrity, sidecar/ledger/outbox cleanup, authorized repeat 204, neighboring tenant unaffected and no raw/null constraint violations. Accept only when a successful delete cannot reappear on restore and all authoritative reads remain closed through an interrupted erase. Verify tenant erasure still removes the complete space/tensor.

```powershell
python -m mypy hosted/jm_hosted/storage/entity_erasure.py hosted/jm_hosted/storage/erasure.py hosted/tests/test_entity_erasure.py --config-file pyproject.toml
cd hosted
python -m pytest tests/test_entity_erasure.py tests/test_tenant_purge.py tests/test_recovery.py tests/test_audit.py -q --timeout=120
```

### EM-04 · Compile simple maps and issue and verify entity receipts

**Astra / high · Depends on EM-02/03 · 1–1.5 days.** Pre-read v3 §§4–6, hosted `models.py`, `routers/{score,verify,compat}.py`, `storage/flows.py`, `scoring/{scorer_wrapper,gate,evidence,checkpoint}.py`, metering and SQLite fixtures. Capture a pre-020 raw digest/replay vector from the old serializer in a regression fixture.

Create `hosted/jm_hosted/scoring/entity_factors.py` and `hosted/tests/test_entity_scoring.py`. Modify entity config/DTOs, native score/verify handlers, fixture path, `storage/{entities,flows}.py` and focused checkpoint/gate adapters where required. Install an immutable simple map in an empty space, implement fixed bounds, typed coercion, missing flags and exact axis order. Keep raw/SystemOne models and digests stable. Join entity/map revisions, compute off-loop and recheck under ordered commit locks. Atomically store sealed vector, sidecar, events, quota and audit. Decode once in all entity consumers. Implement three replay branches, scoped 410, final/provisional verify and historical projection. Start cache disabled. An optional cache must pass both revision checks and bounded eviction.

**Proof target ~14 tests.** Compare entity and raw scores on known vectors under cold and live gates, reversed mapping order, bad types, `"72"`, clipping, null/missing, both/neither inputs, historical raw/ZDR replay, same entity key after mutation, mismatched key, two concurrent instances, last quota unit, rollback and verification after state changes. Accept when one issued receipt produces exactly one debit/event and only eligible mature evidence trains with issuance factors. Compare replay, ledger and SystemOne against old shapes.

```powershell
python -m mypy hosted/jm_hosted/scoring/entity_factors.py hosted/jm_hosted/storage/flows.py hosted/tests/test_entity_scoring.py --config-file pyproject.toml
cd hosted
python -m pytest tests/test_entity_scoring.py tests/test_score.py tests/test_verify.py tests/test_compat.py tests/test_evidence_policy.py tests/test_signed_evidence.py tests/test_entity_erasure.py -q --timeout=120
```

### EM-05 · Ship HTTP and in-memory SDK parity and qualify the pilot

**Astra / high · Depends on EM-01–04 · 0.5–1.25 days.** Pre-read v3 §§1/5/6/8, `sdk/src/jm_sdk/{client,models}.py`, `sdk/tests/test_client.py`, sibling `gae/profile_scorer.py`, hosted scoring-scale tests and the GAE pin. Confirm the sibling package target before releasing an adapter.

Create `sdk/tests/test_entity_client.py`, sibling `gae/entity.py` and `tests/test_entity_store.py`, `hosted/tests/test_entity_pilot.py`, and shared synthetic golden vector fixtures. Modify HTTP SDK models/client/public exports, hosted API docs and the two pilot examples in the entity lane. Preserve positional raw score, provide typed `score_entity`, CRUD and page traversal, correct strict response parsing, implement scoped local in-memory `EntityStore`, and run ThetaRho and CDK-shaped synthetic cases. Record benchmark environment, query plan, throughput, RSS and latency distribution in the release evidence. Only enable the hosted feature in an explicitly opted-in pilot.

**Proof target ~8 tests and one benchmark.** Round-trip SDK against both mounts, past raw response decoding, redacted errors, local/hosted vector agreement, score→verify→timeline→erase, two-process cache freshness. Compare raw score and entity score using cache off/on at 64 KiB, 10K timeline events, independent spaces and concurrent edits. Accept when all P1 release cases pass and end-to-end p95 is under 200 ms on the declared pilot workload. Publish a missed target and keep pilot enablement pending if measured above it.

```powershell
python -m mypy sdk/src/jm_sdk/client.py sdk/src/jm_sdk/models.py ../graph-attention-engine-v50/gae/entity.py --config-file pyproject.toml
python -m pytest sdk/tests/test_client.py sdk/tests/test_entity_client.py -q --timeout=120
Push-Location hosted
python -m pytest tests/test_entity_pilot.py tests/test_scoring_scale.py -q --timeout=120
Pop-Location
cd ../graph-attention-engine-v50
python -m pytest tests/test_entity_store.py tests/test_profile_scorer.py -q --timeout=120
```


## Phase 2 · Expressions, versioning and SDK persistence

### EM-06 · Compile the bounded expression language

**Astra / high · Depends on EM-04/05 · 0.75–1 day.** Pre-read v3 §§4–6, the MVP compiler, wire DTOs, pilot golden vectors, map installation and sibling local extractor. Freeze a data-only interchange format. Reserve future `linked_entity` for EM-13.

Create `hosted/jm_hosted/scoring/entity_expressions.py`, `hosted/tests/test_entity_expressions.py` and shared expression golden vectors. Modify `entity_models.py`, `scoring/entity_factors.py` and sibling `gae/entity.py`. Implement the eight named methods, strict discriminators, declared typed inputs, bounded arithmetic, finite outputs, and immutable receipt time for recency. Provide method-specific parameter models and OpenAPI examples. Keep untrusted config declarative. Until EM-07 delivers epoch activation, only install expressions on a new, empty opted-in space.

**Proof target ~9 parametrized groups.** Exercise every method, valid boundary values, missing versus zero, invalid types, bad paths, too-deep/wide inputs, denominator/overflow errors, recency replay across clocks and SDK/host parity. Accept when the same config, state and issuance clock yield bitwise-equivalent ordered vectors across both adapters within the defined floating-point contract; every malformed map fails before persistence.

```powershell
python -m mypy hosted/jm_hosted/scoring/entity_expressions.py hosted/jm_hosted/scoring/entity_factors.py ../graph-attention-engine-v50/gae/entity.py --config-file pyproject.toml
Push-Location hosted
python -m pytest tests/test_entity_expressions.py tests/test_entity_scoring.py -q --timeout=120
Pop-Location
cd ../graph-attention-engine-v50
python -m pytest tests/test_entity_store.py -q --timeout=120
```

### EM-07 · Activate immutable map epochs and isolate learning

**Astra / high · Depends on EM-06 · 1–1.5 days.** Pre-read v3 §5, `storage/flows.py`, `scoring/{checkpoint,gate,jev_measure,scorer_wrapper}.py`, `routers/{spaces,jev}.py`, scoped query indexes and the hosted migration head. Trace where cold priors, global runtime counters, checkpoint MACs, verified windows and Jev reports come from.

Create the next hosted migration (proposed `021_entity_epochs.py`) for retired checkpoints/prior metadata and `hosted/tests/test_entity_epochs.py`. Modify hosted `db/{migrate,models}.py`, entity config router/DTOs, scoring, storage, purge predicates and head checks. Stage canonical definitions, activate with expected-revision CAS under the space lock, rebuild the full space runtime, authenticate map and scorer revisions, support explicit shape-checked warm starts, exclude old epochs before LIMIT. Retain old mappings and receipt snapshots. Include final/billable old observations while fencing training. Preserve raw-only epoch zero and legacy checkpoint loading.

**Proof target ~10 tests.** Concurrent competing activations, score/verify at activation, cold/prior reset, late old final, reopened gate after new eligible finals, stable replay, prior MAC mismatch, Jev epoch separation, wrong-shape warm start, and upgrade/downgrade including populated data. Accept when a new map starts closed, old evidence never moves its tensor, the gate formula is unchanged and reports can be reproduced by epoch.

```powershell
python -m mypy hosted/jm_hosted/scoring/checkpoint.py hosted/jm_hosted/scoring/jev_measure.py hosted/tests/test_entity_epochs.py --config-file pyproject.toml
cd hosted
python -m alembic heads
python -m pytest tests/test_entity_epochs.py tests/test_entity_schema.py tests/test_entity_scoring.py tests/test_verify.py tests/test_signed_evidence.py -q --timeout=120
```

### EM-08 · Attach verified hooks and local durable adapters

**Astra / high · Depends on EM-06/07 · 0.75–1.25 days.** Pre-read v3 §§5–8, observation/verify transactions, entity erasure, SDK client, sibling `gae/{entity,profile_scorer}.py` and `gae/integrations/langchain.py`. Trace provisional, duplicate, late and attested observations.

Create hosted `jm_hosted/storage/entity_hooks.py`, `tests/test_entity_hooks.py`, sibling `gae/state/entity_sqlite.py` and `tests/test_entity_local_adapters.py`. Modify hosted `storage/{flows,entity_erasure}.py`, existing entity DTOs, sibling `gae/entity.py` and `gae/integrations/langchain.py`. Implement opt-in field assignments limited to declared derived keys. Store source observation/receipt IDs and event-time watermark inside the protected derived state. Apply changes in the verify transaction. Add SQLite local persistence and optional local LangChain mapping; preserve the existing callback interface and `factor_fn` callers. Keep local custom callables out of portable map configs.

**Proof target ~8 tests.** Final observation exactly once, provisional ignored by hook, late final cannot overwrite newer fact, rollback, erased source subtraction, SQLite reopen/CAS, local/in-memory parity, and existing callback compatibility. Accept when issue/replay/verify/timeline have the same evidentiary behavior with hooks on/off and the local example requires no hosted credentials.

```powershell
python -m mypy hosted/jm_hosted/storage/entity_hooks.py ../graph-attention-engine-v50/gae/state/entity_sqlite.py ../graph-attention-engine-v50/gae/integrations/langchain.py --config-file pyproject.toml
Push-Location hosted
python -m pytest tests/test_entity_hooks.py tests/test_entity_erasure.py tests/test_verify.py -q --timeout=120
Pop-Location
cd ../graph-attention-engine-v50
python -m pytest tests/test_entity_local_adapters.py tests/test_public_langchain_integration.py tests/test_langchain_integration.py -q --timeout=120
```

## Phase 3 · Importance and Dream

### EM-09 · Report supported centroid displacement

**Spark / high · Depends on EM-07/08 · 0.5–0.75 day.** Pre-read v3 §§4/6, `scoring/{scorer_wrapper,checkpoint}.py`, `routers/jev.py`, current epoch queries and the evidence window. Keep the comparison scoped to the same category, axes and prior.

Create hosted `jm_hosted/scoring/entity_importance.py` and `tests/test_entity_importance.py`. Modify entity router/DTOs and SDK `models.py`/`client.py`. Implement the owner-scoped importance route, with epoch, supported final count, missing/default support per factor, mean absolute displacement across actions and normalized ranks. Derive support with bounded projection or a transactional summary if necessary; avoid deserializing every decision or retaining subject-level values in caches. Account for erasure and current epoch. Report the support population and method in the response.

**Proof target ~6 tests.** Analytic tensor with known ranks, deterministic ties, zero movement, fewer than 20 finals, missing-factor support and epoch/tenant/erasure isolation. Accept when no scorer update or quota increment occurs on read and published weights sum to one for nonzero displacement.

```powershell
python -m mypy hosted/jm_hosted/scoring/entity_importance.py hosted/tests/test_entity_importance.py --config-file pyproject.toml
cd hosted
python -m pytest tests/test_entity_importance.py tests/test_entity_epochs.py tests/test_entity_erasure.py -q --timeout=120
```

### EM-10 · Run a manually requested, resumable Dream job

**Astra / high · Depends on EM-08; integrate after EM-09 for shared DTOs · 1–1.5 days.** Pre-read v3 §§4/6/7, `hosted/jm_hosted/{worker,config}.py`, `storage/{database_url,purge,postgres}.py`, existing leases in worker/webhooks, `hosted/tests/test_worker_resilience.py` and journal replay admission.

Create the next hosted migration (proposed `022_entity_dream.py`), `hosted/jm_hosted/storage/entity_dream.py` and `hosted/tests/test_entity_dream.py`. Modify hosted `db/{migrate,models}.py`, worker, router/DTOs, purge, SDK and head tests. Persist tenant-owned runs, lease token/expiry, cursor, rule version, deduplicated item results and optional schedule metadata for EM-11. Manual POST coalesces active work and returns 202. Implement deterministic, allowlisted local enrichment and GET status. Install a bounded poll task on both worker startup branches. Release connections while computing and recheck ownership/lease, subject, map and source watermark before committing progress.

**Proof target ~9 tests.** Concurrent triggers/one active row, lease takeover, stale-token refusal, atomic item checkpoint, retry/backoff and terminal failure, CAS conflict, scope/deletion/epoch fence, no-egress worker branch, no training/meter effects. Accept when a process crash between writes cannot advance the cursor past uncommitted work or duplicate applied changes. Validate both dialects against populated 021 and tenant/subject purge.

```powershell
python -m mypy hosted/jm_hosted/storage/entity_dream.py hosted/jm_hosted/worker.py hosted/tests/test_entity_dream.py --config-file pyproject.toml
cd hosted
python -m alembic heads
python -m pytest tests/test_entity_dream.py tests/test_worker_resilience.py tests/test_entity_erasure.py tests/test_tenant_purge.py -q --timeout=120
```

### EM-11 · Schedule and operate opt-in overnight enrichment

**Spark / high · Depends on EM-10 · 0.5–1 day.** Pre-read v3 §6, manual job claim/completion, plan entitlement snapshots, worker pool configuration, both worker branches and hosted runbook. Treat scheduler replicas and API worker counts as independent inputs.

Create `hosted/tests/test_entity_dream_schedule.py`. Modify `hosted/jm_hosted/{worker,config,entity_models}.py`, `storage/entity_dream.py`, entity router, SDK and `hosted/docs/runbook.md`. Implement owner-controlled Pro/Scale scheduling, explicit UTC slots, slot uniqueness, bounded fair due-work selection and job status/lag metrics without subject fields. Free remains manual. On downtime coalesce missed work to at most one catch-up per space. Document worker concurrency, total connections across replicas, maintenance backpressure, disabling schedules and journal restore admission.

**Proof target ~6 tests.** Two workers claim one slot, downgraded/disabled space, re-enable after downtime, expiry and retry, slow tenant versus other tenant, worker shutdown/in-flight lease recovery. Accept when manual jobs work independently of scheduling, duplicate UTC slots cannot produce duplicate changes, and a saturated pool leaves capacity for existing jobs.

```powershell
python -m mypy hosted/jm_hosted/storage/entity_dream.py hosted/jm_hosted/worker.py hosted/tests/test_entity_dream_schedule.py --config-file pyproject.toml
cd hosted
python -m pytest tests/test_entity_dream_schedule.py tests/test_entity_dream.py tests/test_worker_resilience.py tests/test_hosted_operations.py -q --timeout=120
```

## Phase 4 · Relationships

### EM-12 · Expose typed, space-scoped relationships

**Astra / high · Depends on EM-01/02/07/11 · 0.75–1 day.** Pre-read v3 §§3/4/6/7, the direction indexes/guards from 020, entity cursor implementation, entity type registry and FK-safe purge. Check whether existing map versions need a new relationship configuration schema.

Create hosted `jm_hosted/storage/entity_links.py` and `tests/test_entity_links.py`. Modify hosted entity router/DTOs, map compiler, archive/purge handlers and HTTP/local SDK. Implement directed link create/list/delete, declared relationship names and endpoint type pairs, cardinality, immutable scoped identities, ingress/egress keyset pages, idempotent create and conflict on changed metadata. Lock parent rows in stable order, enforce graph constraints under space lock, bump both revisions, write deduplicated link events, seal metadata. Enable relationships independently of linked-factor extraction.

**Proof target ~8 tests.** Foreign owner and foreign-space endpoints, direct DB same-space guard, duplicate versus differing metadata, direction and ties, cycle rejection and traversal cap, concurrent conflicting cardinality, deletion cascade/peer timeline cleanup, PG plans for both directions. Accept when cursors cannot cross a space/filter and hierarchical traversal has deterministic fail-closed bounds.

```powershell
python -m mypy hosted/jm_hosted/storage/entity_links.py hosted/tests/test_entity_links.py --config-file pyproject.toml
cd hosted
python -m pytest tests/test_entity_links.py tests/test_entity_schema.py tests/test_entity_api.py tests/test_entity_erasure.py -q --timeout=120
```

### EM-13 · Score linked factors with reversible subject provenance

**Astra / high · Depends on EM-07/08/12 · 1–1.5 days.** Pre-read v3 §§5–7, entity link guards, score replay, dependency purge, map epochs and local golden vectors. Enumerate all new sources a receipt can depend on, including neighbors reached by incoming edges.

Create the next hosted migration (proposed `023_entity_dependencies.py`), reverse-indexed receipt/source provenance metadata and `hosted/tests/test_entity_linked_factors.py`. Modify hosted `db/{models,migrate}.py`, expression compiler, `storage/{flows,entity_links,entity_erasure,purge}.py`, local SDK and runbook. Add one-hop `linked_entity`, unique target or explicit bounded aggregation, stable source ordering and complete source revision capture in the issuance transaction. Recheck every selected parent and relevant edge-set revision under commit locks. Extend purge to all dependent decisions, observations and derived state on surviving subjects. Include legacy unlinked receipts and tenant purge in migration/recovery tests.

**Proof target ~9 tests.** Known linked vector, empty/ambiguous target, bounded multi-neighbor aggregate, link mutation while scoring, immutable replay after relink, erase a neighbor after an edge was deleted, old backup replay, exact audit/meter effects and low-degree/high-degree indexed plans. Accept when immutable old decisions remain reproducible until erasure and erasing any recorded source removes dependent personal material. Run the entire hosted/SDK/local suite, both synthetic pilots and the Phase 1 latency protocol against linked extraction before enablement.

```powershell
python -m mypy hosted/jm_hosted/storage/entity_erasure.py hosted/jm_hosted/storage/entity_links.py hosted/tests/test_entity_linked_factors.py --config-file pyproject.toml
python -m pytest sdk/tests/ -q --timeout=120
Push-Location hosted
python -m alembic heads
python -m pytest tests/test_entity_linked_factors.py tests/test_entity_links.py tests/test_entity_epochs.py tests/test_entity_pilot.py tests/test_entity_erasure.py tests/test_tenant_purge.py -q --timeout=120
Pop-Location
cd ../graph-attention-engine-v50
python -m pytest tests/ -q --timeout=120
```

Each phase closes with an entry recording which capabilities can be enabled, migration and SDK versions tested, outstanding deployment warnings and the evidence supporting release. Keep historic session entries and previous prompt artifacts intact.
