# Judgment Memory v2/v3 — Prompt-by-prompt execution plan

**13 sequential slots, 17 prompts, four parallel pairs.** The [master design](jm_v2_design_v1.md) defines the product contracts. Slots 1–8 retain the 17-day v2 plan. Slots 9–10 qualify v3.0 in 6 more elapsed working days. Slots 11–13 budget 19 additional days for v3.1 ingestion. The complete schedule is **42 elapsed working days** assuming two sessions for each listed parallel pair. v3 alone takes **25 elapsed days / 28 engineer-days**. These estimates assume supported provider sandbox accounts, approvals and representative fixtures are ready at dispatch. Track external onboarding and the time to collect 50 founder-reviewed CRM events separately. The 200-event reassessment follows pilot launch.

| Slot | Release | Dispatch together | Depends on completed slot | Elapsed days | Proof groups |
|---:|---|---|---|---:|---:|
| 1 | Announce / v2.0 schema | JM-V2-00 Announcement **∥** JM-V2-01 Schema + Wire Contracts | Hosted 019 baseline | 2 | 2 + 11 |
| 2 | v2.0 | JM-V2-02 Entity CRUD + Factor Maps | 1 | 3 | 13 |
| 3 | v2.0 | JM-V2-03 Scoring + Verification | 2 | 2 | 8 |
| 4 | v2.0 | JM-V2-04 Revision-checked Cache **∥** JM-V2-05 Subject Erasure + Restore | 3 | 2 | 4 + 10 |
| 5 | v2.0 pilot | JM-V2-06 SDK + Pilot Qualification | 4 | 1.5 | 10 |
| 6 | v2.1 / v2.2 | JM-V2-07 Expressions + Epochs **∥** JM-V2-08 Factor Importance | 5 | 2.5 | 23 + 6 |
| 7 | v2.2 | JM-V2-09 Dream Worker + Scheduling | 6 | 1.5 | 15 |
| 8 | v2.3 / evaluation | JM-V2-10 Relationships + NHAMCS Eval | 7 | 2.5 | 23 |
| 9 | v3.0 | JM-V3-01 Propagation Engine + Rules **∥** JM-V3-02 Agent Registry + Partitions | 8 | 3 | 13 + 12 |
| 10 | v3.0 qualification | JM-V3-03 Tenant Conservation + Qualification | 9 | 3 | 20 |
| 11 | v3.1 | JM-V3-04 Connectors + Dream intake | 10 | 8 | 20 |
| 12 | v3.1 | JM-V3-05 Entity resolution + correction | 11 | 5 | 14 |
| 13 | v3.1 qualification | JM-V3-06 Relationship discovery + factor extraction | 12 | 6 | 16 |
| | **Total** | **11 v2 + 3 v3.0 + 3 v3.1 prompts** | | **42** | **125 + 45 + 50 = 220** |

Proof counts are estimated cases or parameterized groups. Consolidation assigns each proof one owner. Rerunning it at a merge or release gate adds zero to the total. The qualified Slot 1 snapshot recorded 594 root tests passed, 461 hosted passed with two skipped, and 49 standalone SDK tests passed in a separate suite. These are historical comparison counts. Record actual counts at each checkout.

## Common dispatch and verification instructions

On a fresh checkout, build the DLJ browser bundle before the root baseline. From `frontend/` run `npm ci` and `npm run build`, then return to the JM root. The browser tests serve the generated assets from `frontend/dist/assets/`. Each worktree needs its own build.

Send this section with each ticket. `/model` and `/reasoning` use its tier and level. Start in `jm-service`. Read `docs/session_state.md`, `docs/codex_prompt_guidelines.md` and `docs/design/jm_v2_design_v1.md` first. Check dependencies, inspect current code and tests named by the ticket, and run the targeted baseline before editing. Run each targeted check plus the common suites at EXIT verification. Per guidelines, record persistent failures after the allowed rerun. Keep current assertions and raw API compatibility.

```powershell
# Targeted baseline — run ONLY test files for modules being changed
python -m pytest <targeted_test_files> -q --timeout=120 -k "not test_full_cycle_load"
Push-Location hosted
python -m pytest <targeted_test_files> -q --timeout=120 -k "not test_full_cycle_load"
Pop-Location
python -m pytest tests/cdk/ -q --timeout=120
```

Per codex_prompt_guidelines.md §Accelerated Baseline Protocol: run targeted baselines before implementation. Full suites run ONLY at EXIT verification. The test_full_cycle_load test runs in isolation as informational only.

Run the following from the root after each Python file edit (including migrations/tests) and once for the entire ticket. Set `$changedFile` to the just-edited relative path and `$changedPython` to an array of all Python files that ticket changed. Each ticket's verification block starts at the repo root.

```powershell
python -m mypy "$changedFile" --config-file pyproject.toml
python -m mypy @changedPython --config-file pyproject.toml
```

```powershell
# EXIT verification — full suite with load-test excluded
python -m pytest tests/ -q --timeout=120 --reruns 1 --reruns-delay 2 -k "not test_full_cycle_load"
Push-Location hosted
python -m pytest tests/ -q --timeout=120 --reruns 1 --reruns-delay 2 -k "not test_full_cycle_load"
Pop-Location
python -m pytest tests/cdk/ -q --timeout=120
# Isolated load test (informational — do not stop on failure)
python -m pytest tests/test_full_cycle_load.py -q --timeout=300
```

**Parallel handoff.** Start each pair in separate worktrees at the same merged revision, with independent disposable product/journal databases, test fixtures and artifacts. Use the ticket's write set below. Other files are read-only until the join. For parallel tickets, each session returns its completed §7 session-entry text to the integrator; only the integrator appends both entries to `docs/session_state.md`, serially after the join. Serial tickets append their own entry last. Read every function in each modified file line by line, trace failure/rollback, isolation and replay, and record tests, mypy, file list, migrations and acceptance evidence. Keep benchmarks off a shared load-test machine during another team's performance run.

**Join ownership.** The earlier-numbered ticket owns the serial join, including shared imports, router mounts, startup wiring, registry exports and migration-head checks when specified. Verify that the two branch write sets are disjoint before merging. Run both targeted suites plus common verification on the merged checkout before advancing. Slot duration includes this work. Do not publish a branch-local or intermediate Alembic head. Coordinate changes to root `combined_app.py` with the DLJ lane. CDK retains its experiment/test paths. Hosted JM uses its own migrations, never DLJ's `db/migrate.py`. Keep sibling GAE changes isolated from the pinned hosted dependency.

**Source and interpreter check.** Before splitting Slot 1, verify that the shared checkout contains migrations 017–019, their runtime/readiness dependencies and both master documents. The qualified JM start commit is `9567516eca`. Run `python -m alembic heads` from `hosted/` on that checkout. For Slot 5 identify the sibling GAE snapshot that includes the public hosted SDK, callback and their tests. Record the JM and GAE source revisions (or snapshot hashes), `importlib.metadata.version("graph-attention-engine")` and `gae.__file__` for each test environment. Run the hosted release suite with the 0.8.0 pin and full hosted dependencies. Use a separate environment for the 0.9.2 public client. The shared development interpreter can resolve 0.9.2 even when launched from `hosted/`.

For an intentionally unmounted router or provisional migration head, run branch-local tests on the private schema. The merged checkout supplies the final public-route, exact-head and full regression results for both tickets. Record those results before marking either ticket complete.

**Release boundary.** Keep entity features disabled through Slot 4 and enable only for qualified pilots after Slot 5. The v2.0 pilot now follows 10.5 days of scheduled work. The design's strict aggregate-only ZDR profile (§18.1) and three competitive pilot extensions (§20) still need separate implementation and sizing; verify legacy factor-redacted ZDR throughout. Searchable precedents remain post-pilot.

## Slot 1

### JM-V2-00: Announcement

**Sol / high · 0.5 working days · 2 proof groups.** Depends on the hosted 019 baseline. Read `docs/design/jm_v2_design_v1.md` and the common dispatch instructions above.

**Can run in parallel with JM-V2-01. No shared files. Merge before proceeding to Slot 2.**

**Read / write.** Read design §§1, 1.6 and 8 and the current health/version sources. Own `README.md`, `../rgi-site/jm/index.html`, `hosted/pyproject.toml`, `hosted/jm_hosted/config.py`, `hosted/jm_hosted/main.py`, the health response if necessary and a dedicated `hosted/tests/test_product_version.py`. Schema readiness assertions in `test_operations.py` belong to the other lane. Keep the master design a read-only input in both lanes.

**Deliver and accept.** Announce “JM v2: Entity-Aware Decision Intelligence” and link the master design. Distinguish the announced build from features available behind pilot flags. Set the hosted distribution, app metadata and healthy/unavailable `/health` version to `2.0.0`; retain `/v1` and `/jm/v1`. Check standalone/mounted health and the README/landing copy. Leave the SDK distribution version under SDK ownership.

```powershell
python -m pytest tests/test_combined_app.py -q --timeout=120 -k "not test_full_cycle_load"
cd hosted
python -m pytest tests/test_product_version.py tests/test_operations.py tests/test_score.py -q --timeout=120 -k "not test_full_cycle_load"
```

### JM-V2-01: Schema + Wire Contracts

**Astra / high · 2 working days · 11 proof groups.** Depends on the hosted 019 baseline. Read `docs/design/jm_v2_design_v1.md` and the common dispatch instructions above.

**Can run in parallel with JM-V2-00. No shared files. Merge before proceeding to Slot 2.**

**Read / write.** Read §§2–4 and 7, `hosted/migrations/env.py` and revision 019. Own `hosted/migrations/versions/020_jm_v2_schema.py`, hosted `db/{models,migrate}.py`, `entity_models.py`, `storage/{schema,erasure}.py`, journal provisioning/runbook and schema/contract/recovery/head tests. Leave app version, app factory, config and health router to the announcement lane.

**Deliver and accept.** Ship one hosted product revision, 020 after 019, covering the entity/timeline/link tables and supporting map, barrier, receipt, quota and retired-key objects. Include nullable agent attribution and indexes, FK and same-space guards, two-dialect defaults, single-head readiness and downgrade refusal on live data. The independently deployed journal still needs its explicit identity-preserving upgrade. Implement strict DTOs, the raw/entity request union, output projections, batch cap, revisions, route/error and privacy admission contracts and golden schema examples. Keep legacy `ScoreIn`, raw response and digest byte-compatible. Implement the actual routes in Slots 2–3. Test populated upgrade, round trip/unsafe downgrade, concurrent PG startup, foreign scope, journal integrity, validation and raw compatibility. At the join confirm both version and readiness using the newly migrated database.

```powershell
cd hosted
python -m alembic heads
python -m pytest tests/test_entity_schema.py tests/test_entity_contracts.py tests/test_operations.py tests/test_space_lifecycle.py tests/test_recovery.py -q --timeout=120 -k "not test_full_cycle_load"
```


## Slot 2

### JM-V2-02: Entity CRUD + Factor Maps

**Astra / high · 3 working days · 13 proof groups.** Depends on JM-V2-00 and JM-V2-01. Read `docs/design/jm_v2_design_v1.md` and the common dispatch instructions above.

**Read / write.** Read §§3–5 and 7. Own the hosted entities router/store, `entity_models.py`, `safety/entity_keys.py`, `scoring/entity_factors.py`, feature-flag config, fixture store, `main.py`, `combined_app.py` and focused API/factor tests.

**Deliver and accept.** Implement owner-scoped create/list/read/CAS merge patch, atomic batch replacement, typed state validation, streamed byte caps, tenant mutation/space quotas, deduplicated events, bounded timeline/archive and signed keyset paging. Mount both prefixes and register literal `/batch` before UUID paths. Seal state and metadata under tenant keys, exercise rotation and redact errors. Install schema-only drafts and immutable first maps in eligible empty spaces. Compile by category/type with explicit normalization, bounded number parsing, declared boolean mapping, missing flags and exact axis order. Deny persistent entities on ZDR and handle past-due policy. Reserve DELETE completion for Slot 4 behind the default-off flag. Prove last-slot races, whole-batch rollback, equal-time rollover, clipping/defaults, foreign IDs, both mounts and sealed raw DB contents.

```powershell
python -m pytest tests/test_combined_app.py -q --timeout=120 -k "not test_full_cycle_load"
cd hosted
python -m pytest tests/test_entity_api.py tests/test_entity_factors.py tests/test_mount_auth.py tests/test_ledger.py -q --timeout=120 -k "not test_full_cycle_load"
```


## Slot 3

### JM-V2-03: Scoring + Verification

**Astra / high · 2 working days · 8 proof groups.** Depends on JM-V2-02. Read `docs/design/jm_v2_design_v1.md` and the common dispatch instructions above.

**Read / write.** Read §§4–6, 7 and 8, hosted score/verify/compat/ledger routes, scoring wrapper, evidence, checkpoint and metering. Own native/fixture flow changes, entity snapshots, typed score/verify responses, golden pre-020 replay fixtures and `hosted/tests/test_entity_scoring.py`.

**Deliver and accept.** Check replay before extraction, preserve old raw/ZDR commitments and scoped actor attribution, recheck entity/map and quota under ordered commit locks. Store sealed issuance vector, sidecar, event, audit and meter in one transaction. Verify and learn only from eligible evidence on the original vector, including provisional/final and window rules. Prove identical raw/entity scoring under the same factors, conflicting and historical replay, one charge/event, rollback, key rotation and active-space authorization. Trace all three replay paths. Publish the integration contract for Slot 4: the scorer takes an authoritative revision-keyed snapshot with a cache-off path, deletion publishes a post-commit invalidation, and authoritative scoped reads/commit tails consult the erasure fence. Keep features off until actual purge and restore are qualified.

```powershell
cd hosted
python -m pytest tests/test_entity_scoring.py tests/test_score.py tests/test_verify.py tests/test_compat.py tests/test_evidence_policy.py tests/test_signed_evidence.py tests/test_zdr.py -q --timeout=120 -k "not test_full_cycle_load"
```


## Slot 4

### JM-V2-04: Revision-checked Cache

**Spark / high · 2 working days · 4 proof groups.** Depends on JM-V2-03. Read `docs/design/jm_v2_design_v1.md` and the common dispatch instructions above.

**Can run in parallel with JM-V2-05. No shared files. Merge before proceeding to Slot 5.**

**Read / write.** Read §§5–7 and the Slot 3 snapshot/invalidation contract. Own `hosted/jm_hosted/storage/entity_cache.py`, score-side cache call sites in `storage/flows.py`, cache config and `hosted/tests/test_entity_cache.py`. The erasure lane owns the deletion/fence producer. Agree upfront on `(tenant,space,entity,revision)` and the post-commit invalidation signature.

**Deliver and accept.** Add immutable revision-keyed bounded LRU (1,000 entries, 16 MiB, 30 s TTL) with cache-off default. Revalidate scope/epoch and authoritative revision on hit and before commit. Test across two independent store/cache instances, including mutation, deletion, denied reads, size/TTL eviction and cold miss. At the serial join, wire deletion invalidation and inspect every score/replay/verify tail against the real barrier. Measure warm and cold with caching off/on. An unproven cache stays disabled.

```powershell
cd hosted
python -m pytest tests/test_entity_cache.py tests/test_entity_scoring.py -q --timeout=120 -k "not test_full_cycle_load"
```

### JM-V2-05: Subject Erasure + Restore

**Astra / high · 2 working days · 10 proof groups.** Depends on JM-V2-03. Read `docs/design/jm_v2_design_v1.md` and the common dispatch instructions above.

**Can run in parallel with JM-V2-04. No shared files. Merge before proceeding to Slot 5.**

**Read / write.** Read §§3, 5 and 7, independent journal, existing tenant purge, worker/startup admission, ledger and webhook delivery paths. Own `storage/{entity_erasure,erasure,purge,postgres}.py`, deletion/fence services, router DELETE, audit, recovery/worker wiring, erasure-facing ledger/delivery checks, runbook and `hosted/tests/test_entity_erasure.py`. Score-side edits in `flows.py` are reserved for the cache owner at the join.

**Deliver and accept.** Implement the durable space barrier, independent journal intent, bounded FK-safe receipt/observation/outbox/ledger purge, retired keys and final audit/completion. Check the barrier at actual data release, across both API mounts and worker restore admission. Prove crash recovery at each boundary, absent/wrong/stale journals, replay of pre-deletion backups, unchanged neighboring tenant, repeat DELETE and quota preservation. At join run delete/replay/verify races with cache populated and confirm same-scope reuse returns 410. No pilot enablement on an incomplete fence.

```powershell
cd hosted
python -m pytest tests/test_entity_erasure.py tests/test_tenant_purge.py tests/test_recovery.py tests/test_audit.py -q --timeout=120 -k "not test_full_cycle_load"
```


## Slot 5

### JM-V2-06: SDK + Pilot Qualification

**Astra / high · 1.5 working days · 10 proof groups.** Depends on JM-V2-04 and JM-V2-05. Read `docs/design/jm_v2_design_v1.md` and the common dispatch instructions above.

**Read / write.** Read §§1, 4–6 and 8, hosted pilot fixtures, `sdk/src/jm_sdk/{client,models}.py`, sibling `gae/profile_scorer.py` and its LangChain interface. Own HTTP client/types/exports, sibling local entity store, SQLite persistence, optional LangChain adapter, shared synthetic vector fixtures, SDK/local tests and the two pilot examples.

**Deliver and accept.** Preserve positional raw `score()`, add typed `score_entity` and keyword entity/agent support plus CRUD/pages. Match hosted and local vectors using real responses from both mounts. Deliver in-memory local scoring for v2.0. Prepare durable SQLite/CAS and optional LangChain behavior for v2.1 with backward compatibility for `factor_fn`. Test reopen, local/hosted parity, historical responses, and the full score→verify→timeline→erase journey. Benchmark 64 KiB state and 10K events under concurrent edits; record hardware, p50/p95/p99, RSS and plans. Qualify the v2.0 pilot only after p95 <200 ms with privacy and recovery gates green. Freeze the Slot 6 read contract (epoch, prior, live tensor, axis order, default flags and surviving final count) and an epoch-tagged fixture representing two revisions. Both branches consume this contract independently.

Own both public clients in this slot, including sibling `graph_attention_engine/hosted/{client,models}.py` and `graph_attention_engine/integrations/langchain/callback.py`. Keep `score_entity` on the client namespace and preserve the existing `gae.score_entity` numerical helper. Use the §8 two-client contract matrix against a real service. Cover the strict standalone client's current evidence/plan fields, the GAE client's additive responses and optional import, and hosted callback verification when the local suggestion differs from the executed action. Verify signed and ambiguous outcomes plus stable receipt retries. Include the C27 adapter in raw compatibility checks. Keep its routes and CDK-owned files outside the write set. The 1.5-day Slot 5 allowance now covers both distributions and the callback. Re-estimate that slot if passing the compatibility matrix requires a separate client release.

```powershell
python -m pytest sdk/tests/ -q --timeout=120 -k "not test_full_cycle_load"
python -m pytest tests/cdk/test_live_adapter.py -q --timeout=120
Push-Location hosted
python -m pytest tests/test_entity_pilot.py tests/test_scoring_scale.py tests/test_entity_cache.py tests/test_entity_erasure.py -q --timeout=120 -k "not test_full_cycle_load"
Pop-Location
cd ../graph-attention-engine-v50
python -m pytest tests/test_entity_store.py tests/test_entity_local_adapters.py tests/test_public_langchain_integration.py tests/test_profile_scorer.py -q --timeout=120 -k "not test_full_cycle_load"
python -m pytest tests/test_hosted/ tests/test_sdk_models.py -q --timeout=120 -k "not test_full_cycle_load"
```


## Slot 6

### JM-V2-07: Expressions + Epochs

**Astra / high · 2.5 working days · 23 proof groups.** Depends on JM-V2-06. Read `docs/design/jm_v2_design_v1.md` and the common dispatch instructions above.

**Can run in parallel with JM-V2-08. No shared files. Merge before proceeding to Slot 7.**

**Read / write.** Read §§4–8 and the Slot 5 epoch read contract. Own migration `021_entity_epochs.py`, hosted checkpoint, map compiler/DTOs, config activation, gate/Jev/flow queries, hook store and purge integration, sibling expression adapter, expression/epoch/hook tests. Leave importance router, projection and tests to its own lane.

**Deliver and accept.** Compile the eight typed expressions with finite, bounded arithmetic, fixed clock and persisted golden vectors. CAS-activate immutable epochs, reset the full runtime and gate, MAC-bind checkpoints, support explicit validated warm starts, filter by epoch before LIMIT, retain prior maps and raw epoch zero. Prove legacy replay and that late old evidence can finalize but never trains the new geometry. Add scoped post-verify derived hooks using observation provenance/watermarks, atomic final-only writes, deduplication, late-result protection and erasure. Test migration rollback, simultaneous activation/score/verify and local parity. At the join wire common router/SDK exports and prove importance uses the newly activated prior, including after erasure.

```powershell
Push-Location hosted
python -m alembic heads
python -m pytest tests/test_entity_expressions.py tests/test_entity_epochs.py tests/test_entity_hooks.py tests/test_entity_scoring.py tests/test_entity_erasure.py -q --timeout=120 -k "not test_full_cycle_load"
Pop-Location
cd ../graph-attention-engine-v50
python -m pytest tests/test_entity_store.py tests/test_entity_local_adapters.py -q --timeout=120 -k "not test_full_cycle_load"
```

### JM-V2-08: Factor Importance

**Spark / high · 2.5 working days · 6 proof groups.** Depends on JM-V2-06. Read `docs/design/jm_v2_design_v1.md` and the common dispatch instructions above.

**Can run in parallel with JM-V2-07. No shared files. Merge before proceeding to Slot 7.**

**Read / write.** Read §§4, 6 and 8. Own dedicated `hosted/jm_hosted/{routers,scoring}/entity_importance.py`, a read-only importance projection and `hosted/tests/test_entity_importance.py`. Work against the merged Slot 5 contract/fixtures. Shared epoch DTOs, migrations, app mounts and SDK exports are outside this branch's write set.

**Deliver and accept.** Return scoped, category-level centroid displacement with prior/map revision, deterministic ties, supported final count and per-axis missing/default support. With insufficient support return an empty ranking; handle zero displacement, raw-factor observations, purge and epoch isolation. Test a known tensor, revisions and cross-tenant denial without consuming score quota. Register the isolated router in a test app on the branch. Run public hosted/mounted route and SDK tests against actual epoch activation at the Slot 6 join. Release the endpoint under the v2.2 gate.

```powershell
cd hosted
python -m pytest tests/test_entity_importance.py tests/test_entity_erasure.py -q --timeout=120 -k "not test_full_cycle_load"
```


## Slot 7

### JM-V2-09: Dream Worker + Scheduling

**Astra / high · 1.5 working days · 15 proof groups.** Depends on JM-V2-07 and JM-V2-08. Read `docs/design/jm_v2_design_v1.md` and the common dispatch instructions above.

**Read / write.** Read §§4, 6.5 and 7. Own revision `022_entity_dream.py`, Dream storage, hosted worker/config, router/DTOs, purge, SDK and runbook; include manual and scheduled worker tests.

**Deliver and accept.** Implement typed `stale_field_decay`/`recompute` rules, owner 202/status, idempotent jobs and fenced item progress. Include Free manual runs, Pro/Scale opt-in UTC schedules, coalesced catch-up and downgrade checks. Use the 15 s poll, fair tenant slots, at most two Dream connections on the default worker, 45 s leases, bounded pages, jitter, alerts and graceful shutdown in §6.5. Install both worker branches. Prove lease takeover, no duplicates or lost cursor, stale CAS, source-time semantics, cancellation/restore, two-worker slot uniqueness, noisy-neighbor isolation and pool headroom. Validate 021→022 on both backends.

```powershell
cd hosted
python -m alembic heads
python -m pytest tests/test_entity_dream.py tests/test_entity_dream_schedule.py tests/test_worker_resilience.py tests/test_tenant_purge.py -q --timeout=120 -k "not test_full_cycle_load"
```


## Slot 8

### JM-V2-10: Relationships + NHAMCS Eval

**Astra / high · 2.5 working days · 23 proof groups.** Depends on JM-V2-09. Read `docs/design/jm_v2_design_v1.md` and the common dispatch instructions above.

**Read / write.** Read §§1.5, 3–8 and 11, the typed relationship/erasure contract, `nhamcs_eval_v1.py`, `nhamcs_eval_results.json`, `nhamcs_clinical_1000.json`, its parser and `../rgi-site/src/evals/index.html`. Own `023_entity_dependencies.py`, hosted link/linked-factor storage and routes, dependency purge, SDK/local parity and tests, `experiments/jm_v2_nhamcs.py`, NHAMCS tests/artifacts and evals source.

**Build, then evaluate in the same ticket.** Implement declared directed type pairs/cardinality, bounded/cycle-safe traversal, scoped cursor paging, metadata sealing, revision bumps and stable locking. Add one-hop `linked_entity` with unique/explicit bounded aggregate, capture every source/edge revision, and erase dependent decisions after edits or relinking, including restored backups. Prove concurrency, both-direction index plans, deterministic selection, neighbor erasure, raw compatibility and latency on dense/sparse cases.

Run real hosted scoring/verification with identical priors and five pinned stratified splits. Reproduce the 48.1% raw historical row; add identity-map parity and a training-selected entity map, preserving three-action labels, issue-time availability, per-class metrics and paired uncertainty grouped by visit. Exercise linked extraction using a documented source-supported relationship (for example, an encounter linked to its own intake measurements when the source contains those measurements at intake). Record join keys, normalization and coverage. Never infer longitudinal patient links. If a historical field is unavailable at intake, reproduce it only for the historical comparator and identify the restricted paired cohort separately. Keep adverse seeds and publish flat or negative outcomes. A representation-parity result can validate linked extraction without claiming a predictive gain. Verify purge in a real-case fixture plus the two synthetic journeys. The 48.7% comparator in `nhamcs_consolidated_results.json` has its own protocol. Publish raw/entity results on matched held-out visits with per-class denominators, recall and majority-discharge predictions on those visits. Audit routing as an input: the parser chooses categories from the primary diagnosis and uses total diagnoses in `lab_trend` and `comorbidity_load`. Preserve that behavior for historical reproduction; use a documented intake routing field or a predeclared common category for the prospective comparison.

Write `artifacts/jm_v2/nhamcs/{manifest,results}.json` with cohort, splits, code, policy and fixture hashes. Update the live evals source and the named `rgi_evals_v15.html` export (generate the versioned copy from the reviewed page if absent). Verify published metrics match the artifacts. At handoff freeze the v3 interface for a new final observation (tenant, space, receipt, entity/partition, epoch, changed fields, observed time), erasure contribution cleanup and feature-flagged router/worker registration. Use that contract in both Slot 9 branches.

```powershell
python -m pytest sdk/tests/ -q --timeout=120 -k "not test_full_cycle_load"
python -m pytest tests/test_jm_v2_nhamcs.py -q --timeout=120 -k "not test_full_cycle_load"
Push-Location hosted
python -m pytest tests/test_entity_links.py tests/test_entity_linked_factors.py tests/test_entity_pilot.py tests/test_entity_erasure.py -q --timeout=120 -k "not test_full_cycle_load"
Pop-Location
python -m experiments.jm_v2_nhamcs --data nhamcs_clinical_1000.json --seeds 0,1,2,3,4 --output artifacts/jm_v2/nhamcs
cd ../graph-attention-engine-v50
python -m pytest tests/ -q --timeout=120 -k "not test_full_cycle_load"
```


## Slot 9

**Impact of ingestion on existing prompts.** JM-V3-01 supplies rule budgets, frozen manifests and retraction. JM-V3-02 supplies principal and derived-field visibility. JM-V3-03 qualifies explicit-only propagation and tenant conservation with the connector feature absent. These three prompts ship v3.0 independently. Reuse their interfaces in v3.1 and run their regressions at Slot 13. The consolidated plan previously ended at JM-V3-03; JM-V3-04 is the first new prompt.

### JM-V3-01: Propagation Engine + Rules

**Astra / high · 3 working days · 13 proof groups.** Depends on JM-V2-10. Read `docs/design/jm_v2_design_v1.md` and the common dispatch instructions above.

**Can run in parallel with JM-V3-02. No shared files. Merge before proceeding to Slot 10.**

**Read / write.** Read §§6.5, 13, 14, 14.1 and 18. Own migration `024_jm_v3_propagation.py`, dedicated rule/work/effect schema and storage, rule router, propagation worker/verify handlers, reverse-provenance cleanup modules and `hosted/tests/test_propagation.py`. Use a global/unattributed receipt against the Slot 8 interface. The agent tables are unnecessary for this branch.

**Deliver and accept.** Compile allowlisted rules, pin source/edge manifest, bound each chain (10 default distinct targets, 100 effects, depth 3), apply eligible small batches in the verify savepoint, enqueue larger batches atomically and process under Dream leases. Cover 0/4/5/10/11 targets, stale edges, cycles, diamonds, retry deduplication, retraction and restore. Probe incremental trips, rows, lock wait/hold and pool use. Keep SQL, schema and router definitions in propagation-owned modules. At the serial join wire common hosted `db/models.py`, `db/migrate.py`, app/combined mounts, worker, `storage/{flows,purge}.py` and head assertions for both lanes. Exercise the real verify transaction with an attributed receipt and one propagation chain.

**Migration join.** Develop and test 024 from 023. The partner can test its private 025 operations against 023 in its own DB. Before merging the partner, set the unpublished 025 down-revision to 024, run the full 023→024→025 chain and verify one head plus safe downgrades on SQLite and PostgreSQL. No branch-only revision is deployed. Slot 10 starts from integrated 025.

```powershell
cd hosted
python -m pytest tests/test_propagation.py tests/test_entity_dream.py tests/test_entity_erasure.py -q --timeout=120 -k "not test_full_cycle_load"
```

### JM-V3-02: Agent Registry + Partitions

**Astra / high · 3 working days · 12 proof groups.** Depends on JM-V2-10. Read `docs/design/jm_v2_design_v1.md` and the common dispatch instructions above.

**Can run in parallel with JM-V3-01. No shared files. Merge before proceeding to Slot 10.**

**Read / write.** Read §§13, 15, 15.1 and 17. Own migration `025_jm_v3_agents.py`, dedicated agent registry/credentials/partition schema and storage, agent router and scoring adapter, permission checks in agent-owned modules and `hosted/tests/test_agent_partitions.py`. Build against the merged Slot 8 interface and a synthetic committed field revision; do not depend on rule tables or the other lane's code.

**Deliver and accept.** Bind authenticated keys to scoped identities; implement suspension, rotation, role/type/field checks, partition and checkpoint MAC, old-global attribution, per-agent gate and importance. Only the issuance partition can train. Check the A/B/global hashes, eligibility, historical replay and scoped visibility. Compare B's ranking and gate separately. Exercise storage and routes in an isolated app using branch-local migration fixtures. Supply normal score/verify wiring for the serial join. Demonstrate deferred-effect visibility and no pooled double counting with the partner after merge. Check the C27 revision-matched `spaces.tensor` reader (§15) with global and attributed receipts. A stale or foreign partition must yield no centroid overlay.

```powershell
cd hosted
python -m pytest tests/test_agent_partitions.py tests/test_entity_epochs.py tests/test_signed_evidence.py -q --timeout=120 -k "not test_full_cycle_load"
```


## Slot 10

### JM-V3-03: Tenant Conservation + Qualification

**Astra / high · 3 working days · 20 proof groups.** Depends on JM-V3-01 and JM-V3-02. Read `docs/design/jm_v2_design_v1.md` and the common dispatch instructions above.

**Read / write.** Read §§6.5, 13–18, 18.1 and 20. Own `026_jm_v3_conservation.py`, hosted tenant policy, window/member/day rollups, gate/admin/report handlers, admission fence, release switches, SDK and `hosted/tests/{test_tenant_conservation,test_v3_qualification}.py`.

**Build and qualify in one ticket.** Add scoped tenant-admin CAS policy/permissions, audit, disjoint pooled evidence windows and the authoritative per-issuance fixed-point budget. Implement ranked LIFO/LOWEST_ACCURACY closures, stable ties, reopening, UTC rollover and weighted report snapshots. A replay cannot consume a second authorization. Compare racing PG transactions to a serialized reference with the zero denominator, exact boundary, lowered ceiling and inactive/erased space cases. Assert one eligible partition update, no reopened local veto and correct actor scope.

Then run both synthetic pilots, cross-agent learning/propagation races, full 023→026 migration/downgrade and journal restore/erasure rehearsals, worker failure and all SDK/GAE, root, hosted and CDK regressions. Measure §14.1 on 0/1/4/5/10 targets and 100 effects with contention and 64 KiB state. Verify §6.5 lease fairness, p95 incremental synchronous verify <25 ms and pilot scoring/report targets. Record measured values separately from design budgets. Qualify full-retention and existing factor-redacted ZDR. Keep strict aggregate-only mode unavailable until its separately sized storage, counter, restore and telemetry proofs pass. Check pilot integration assumptions for receipt events, policy previews and field freshness without treating those additional features as shipped. Target 12 conservation + 8 integrated proof groups. Release switches and rollback are independent for rules, agents and ACT. Include C27 raw signed retries and EX-5 receipt-specific outcomes in dealer qualification (§§8, 15.1). Confirm a propagated fact leaves neighboring checkpoints unchanged until independently verified. Keep v2 displacement distinct from the demo’s between-action spread.

```powershell
python -m pytest sdk/tests/ -q --timeout=120 -k "not test_full_cycle_load"
Push-Location hosted
python -m alembic heads
python -m pytest tests/test_tenant_conservation.py tests/test_v3_qualification.py tests/test_propagation.py tests/test_agent_partitions.py tests/test_zdr.py tests/test_tenant_purge.py -q --timeout=120 -k "not test_full_cycle_load"
Pop-Location
cd ../graph-attention-engine-v50
python -m pytest tests/ -q --timeout=120 -k "not test_full_cycle_load"
```

## Slot 11

### JM-V3-04: Connector framework, source adapters and Dream intake

**Astra / high · 8 working days · 20 proof groups.** Depends on JM-V3-03. Read §§6.5, 7, 18.1 and 21.1–21.7 and the common instructions. Confirm the qualified v3.0 head, retention policies, Dream lease API and per-source sandbox grants. Capture fixture versions and scrubbed provider contract samples. Allocate two days for the common delivery path, four for adapter families and two for qualification. A provider awaiting sandbox access remains disabled and is reported as unqualified.

**Read / write.** Own the next hosted Alembic revision after 026 (candidate 027), scoped grant/cursor/intake schema and purge, a dedicated `hosted/jm_hosted/ingestion/` package for transports and a separate credential-bearing runner entry point. Own the enrollment and webhook routes, permission grants and Dream due-work integration. Put provider fixtures and new tests under `hosted/tests/ingestion/`. Preserve the explicit API and existing worker no-egress mode.

**Deliver.** Implement HubSpot Free first as the reference adapter. Within the eight-day budget target one day for initial connectivity. Install a scoped single-account app, verify its four event subscriptions and rehearse the 60-second fallback against the same portal. Follow §21.2 for email HMAC lookup, provider quotas and record/event keys. Prove the SA-06 process environment isolates the connector token and signing secret from web, scorer and drafting processes. Keep the framework provider-neutral. Implement webhook, polling, file watch and API pull. Ship IMAP, HubSpot, SAP OData, S3 and GCS, Slack and Teams, and GitHub bindings. Record the supported provider versions, auth scopes, replay horizon and renewal/reconciliation procedure for each. Project untrusted raw input at source, emit the versioned envelope, atomically admit/deduplicate and checkpoint, and limit tenant load across replicas. For this ticket, exercise a sink with no JM mutation rights. An authorized, shadow-only pilot enrollment may collect calibration evidence before launch. Enable live CRM-to-JM mutations only after Slot 13 qualification and the applicable founder calibration gate.

**Proofs (20).** Eight provider contracts, one each for IMAP, HubSpot, OData, S3, GCS, Slack, Teams and GitHub. Eight shared groups cover opt-in/scope/ZDR, raw-data exclusion, authenticated delivery and revocation, duplicate/conflicting versions, cursor crash recovery, lease fairness and lost claims, backpressure/redrive, and dual-dialect migration/purge/restore. Use deterministic time and isolated databases. Include two tenants and two replicas. Rehearse one authorized read on each selected sandbox before claiming live compatibility.

**Four additional HubSpot proof groups.** (1) Deliver a signed, multi-item batch twice, then poll the same record version. Assert one admitted change per event and one projection revision. (2) A ticket and contact event resolve by scoped email HMAC and stable portal/contact ID to the same expected customer, including an ambiguous lookup. (3) Map verified tier, prior distinct tickets and product area to the support factor contract, including missing fields and the current-thread exclusion. (4) Capture the first 50 distinct events in shadow, collect founder match/non-match verdicts, and generate the versioned cutoff report with precision, recall, error counts and denominators. For development run the harness on 50 labeled synthetic events and assert the metrics against known answers. Groups 2–3 use contract fixtures at Slot 11 and rerun against the real resolver/extractor at Slots 12–13. Group 4 has a separate live acceptance artifact: start authorized shadow capture here, adjudicate with the Slot 12 resolver and require the founder-signed report before automatic activation. CI verifies the method; pilot status records actual reviewed volume.

~~~powershell
Push-Location hosted
python -m alembic heads
python -m pytest tests/ingestion/test_connectors.py tests/ingestion/test_intake.py tests/ingestion/test_hubspot_pilot.py tests/test_entity_dream.py -q --timeout=120 -k "not test_full_cycle_load"
Pop-Location
~~~

**Handoff.** Publish adapter fixture matrix, queue schema, cursor contract, measured lag and safe disable/drain procedure. Check intake leaves the decision ledger, ACT counters and scorer hashes unchanged.

## Slot 12

### JM-V3-05: Scoped identity resolution, review and reversible corrections

**Astra / high · 5 working days · 14 proof groups.** Depends on JM-V3-04. Read §§3–5, 7, 14, 18, 21.1, 21.2 and 21.4. Verify the Slot 11 intake schema and source-side tokenization boundary. Confirm reviewer roles, source suppression after erasure and access to a labeled alias corpus with ambiguous names. Use fictional fixtures in CI.

**Read / write.** Own the next hosted migration after Slot 11 (candidate 028), token membership, identity assertions, review/correction state, scoped reviewer routes and resolution worker under the ingestion package. Integrate existing entity CAS, reverse-lineage cleanup and restore barriers. Add `hosted/tests/ingestion/test_resolution.py` and `test_identity_correction.py`.

**Deliver.** Bind source and type, derive private lookup variants, calibrate match score and margin, bulkhead ambiguous cases into review, and create scoped UUIDs only on authorized evidence. Add idempotent, revision-checked merge/split with resumable retraction/recomputation. Fence affected reads and automation, preserve issuance facts and purge identity material on deletion and restore. Until calibration passes, keep fuzzy resolution in review. Budget two days for candidate generation/calibration, two for corrective transactions and one for purge/restore qualification.

**Mandatory pre-launch calibration.** Use §21.1 defaults: identity ≥0.95 auto-merge, [0.70, 0.95) founder review, <0.70 new given an admissible unclaimed identity. Relationship ≥0.85 create, [0.50, 0.85) suggest, <0.50 discard. Keep authority/conflict checks. Before live automatic resolution, require founder adjudication of the first 50 real, deduplicated events and the Slot 11 report: observed false merges <1% and false links <5% on the respective automatic classes. Keep unsupported classes in review. Record uncertainty and founder approval, lock the version and schedule a prospective reassessment at 200 events. Consider relaxing only after 200+ verified interactions.

**Proofs (14).** Scoped HMAC isolation and key rotation; no clear identifiers at rest/in logs; alias corroboration; same-name ambiguity and threshold boundaries; conflicting type/authority; racing auto-create; review authorization/idempotency; merge reassigning contributions; split with ambiguous membership; crash/retry and concurrent work; historical receipts and automation fence; erasure/restore/backfill suppression. Publish pair-level precision, review rate and cohort sizes by type/source, including false merges.

**Two additional proof groups.** (1) Test just below, exactly at and just above 0.70 and 0.95 with eligible HubSpot identities, including no binding, margin failure and an authoritative conflict. Pair with relationship classification at 0.50 and 0.85. (2) Founder flags a false auto-merge after activation: suspend the binding, split the incorrect membership, retract dependent fields/links, fence automation and recover idempotently after restart. Verify historical receipt vectors, both customers’ corrected state, and the updated false-merge numerator. Run through the public correction path.

~~~powershell
Push-Location hosted
python -m alembic heads
python -m pytest tests/ingestion/test_resolution.py tests/ingestion/test_identity_correction.py tests/test_entity_erasure.py tests/test_propagation.py -q --timeout=120 -k "not test_full_cycle_load"
Pop-Location
~~~

**Handoff.** Supply stable identity and correction revision interfaces, calibrated source/type policies and unresolved sample counts. Demonstrate that the same authorized fact arriving twice creates one entity and no score.

## Slot 13

### JM-V3-06: Discovered links, event-derived factors and ingestion qualification

**Astra / high · 6 working days · 16 proof groups.** Depends on JM-V3-05 and the qualified JM-V3-01–03 contracts. Read §§5–7, 13–16, 18 and 21.1–21.7. Check the merged migration head, scoped reviewer grants, immutable map axes and the Slot 12 correction fence. Establish a frozen comparator and labeled links before enabling discovery.

**Read / write.** Own the next hosted migration after Slot 12 (candidate 029), candidate links and evidence, extractor configuration, source contributions, shadow snapshots/suggestions, discovery jobs and owner operations. Integrate with typed links, revision checks, propagation manifest/retraction, agent visibility and erasure. Add `hosted/tests/ingestion/{test_discovery,test_event_factors,test_ingestion_qualification}.py`. Budget two days for graph admission, two for extractors/evaluation and two for integrated qualification.

**Deliver.** Keep prospective links isolated until their calibrated score, support and type/direction checks pass. Preserve explicit edge authority. Materialize approved facts through the v2 state and map contracts. Compare suggested fields on held-out verified decisions available at issue time. An owner authorizes each changed rule/epoch. Carry source/ACL lineage to downstream fields and receipts. Exercise the source-to-explicit-score-to-verify journey under scoped agent permissions.

**Proofs (16).** Six graph groups cover co-occurrence dedupe, lag/direction validation, threshold/calibration boundaries, explicit-edge coexistence, cardinality/cycles/visibility and revocation/descendant retraction. Five factor groups cover PO event-to-vector, stale/conflicting sources, issuance-time replay, held-out suggestion support/leakage and approval/epoch activation. Five release groups cover ingestion-only zero decision/learn/ACT writes, explicit verified chain plus independent neighbor score, mixed-tenant backlog/latency, migration/restore/correction on both dialects, and connector-off explicit API/SDK parity. Re-run earlier proof groups without counting them twice.

~~~powershell
Push-Location hosted
python -m alembic heads
python -m pytest tests/ingestion/ tests/test_propagation.py tests/test_agent_partitions.py tests/test_tenant_conservation.py tests/test_v3_qualification.py -q --timeout=120 -k "not test_full_cycle_load"
Pop-Location
python -m pytest sdk/tests/ -q --timeout=120 -k "not test_full_cycle_load"
~~~

**Release.** Record per-source/type match precision, link precision, human review volume, suggestion support/lift and source-to-apply lag. Run the §18 scoring/verify workload beside ingestion, reproduce the explicit-only baseline, and demonstrate independently disabling a connector, fencing in-flight grants, and reversing a mistaken association. Verify a single migration head, full 026→029 upgrade and empty downgrade on both dialects, and refusal of unsafe downgrade with live derivatives. Keep any unqualified adapter, matcher or rule disabled and disclose its status. The three pilot extensions in §20 and the strict counts-only product in §18.1 retain separate release decisions. Re-run the HubSpot contact-to-entity and factor proofs end to end with the real resolver and extractor. Demonstrate one explicit support score, an eligible verification and one permitted centroid update. Report the status of the founder calibration separately from CI.

## v3.3 roadmap slots

The historical v3.1 implementation remains documented in Slots 11–13 above. The following are the logical v3.3 release slots requested for the roadmap after the v3.2 feedback and temporal-query work; they are labeled 11–12 by release track to preserve the product roadmap numbering without deleting the shipped v3.1 execution record.

## Release Slot 11 (v3.3 backend)

### V3.3-01: Calendar + Slack connectors

**Parallel, two Codex sessions.** Build the Calendar/Google Meet connector and Slack connector in parallel. Both use `ConnectorBase` from V3.1-01 and the same contract, fixture, cursor, idempotency, erasure and qualification pattern as HubSpot.

- **V3.3-01a: Google Calendar/Meet connector** — one prompt, Spark/high. List events, attendees and recurrence through Calendar API v3; ingest available Meet transcripts; create meeting timelines and decision/attendance links; extract meeting factors; enforce tenant OAuth grants and cursor/backoff behavior.
- **V3.3-01b: Slack connector** — one prompt, Spark/high. Ingest channels, users, messages and threads; map reactions to implicit feedback; resolve action-concluding threads into decisions; extract message/thread factors; use OAuth2, batching and cursor pagination under Tier 2 limits.

### V3.3-02: Dream worker enrichment

**One prompt, Spark/high.** Add cross-entity pattern discovery and stale-entity detection after the existing replay phase. Depends on V3.3-01 because it needs entities and verified decisions from multiple sources. Preserve evidence, attribution, review state and the rule that stale entities are surfaced for review rather than auto-archived.

## Release Slot 12 (v3.3 frontend)

The dashboard prompts run sequentially on main, with no branching:

- **V3.3-FE-01:** Space overview + gate status dashboard — one prompt.
- **V3.3-FE-02:** Entity explorer + temporal view — one prompt.
- **V3.3-FE-03:** Connector status + feedback queue — one prompt.

Use Vite + React and serve the dashboard at `/jm/dashboard/`. Keep the first release read-only except for merge-candidate resolution, and authenticate with the existing tenant API key model.

**Estimated:** six prompts, eight–ten working days.
