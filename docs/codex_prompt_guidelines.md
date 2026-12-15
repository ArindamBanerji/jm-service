# Codex Prompt Guidelines — jm-service
**Version:** 1 · **Date:** Dec 8, 2026

This document governs all Codex prompts for jm-service. Every prompt
MUST reference this file in STEP -1: "Read docs/codex_prompt_guidelines.md."

---

## 1. Prompt Structure

Every prompt has exactly this shape:

```
/model <model>
/reasoning <level>

STEP -1: Read docs/session_state.md. Read docs/codex_prompt_guidelines.md.
Run baselines per §2 below. If baselines fail after reruns, STOP.

SCOPE: <what files to read and audit>

TASK: <what to fix/build — findings, evidence, expected tests>

FINAL STEP: Per §7 below.
```

Sections §2–§7 of THIS document supply the baselines, constraints,
decisions, migration rules, verification, and session-state protocol.
The prompt itself carries ONLY the scope and task. Do not duplicate
these sections in the prompt.

---

## 2. Baselines (Targeted-First Protocol)

NEVER run the full test suite as a pre-implementation baseline.
The root and hosted suites are large, so running both before any code change
wastes time and obscures failures in unrelated modules.

### Pre-implementation baseline (MANDATORY)

Identify the test files that cover the modules you will change. Run ONLY
those files, with the mandatory load-test exclusion:

```
python -m pytest <targeted test files> -q --timeout=120 \
  --reruns 1 --reruns-delay 2 -k "not test_full_cycle_load"
cd hosted
python -m pytest <targeted hosted test files> -q --timeout=120 \
  --reruns 1 --reruns-delay 2 -k "not test_full_cycle_load"
cd ..
```

Run the hosted command only when the change affects hosted modules. For a
documentation-only change, use the relevant static checks instead of pytest.
If no targeted test covers a changed module, state that gap and run the
narrowest relevant test or validation command.

Install pytest-rerunfailures if missing: `pip install pytest-rerunfailures`

The --reruns flag handles transient asyncpg/WinError 10054 connection
resets. If a test fails on BOTH the original run AND the rerun, it is a
real failure — STOP and record in session_state.md.

Use approximate thresholds, not exact expected counts. Baselines grow as
prompts ship. Run the full suites ONLY in the final EXIT verification.

---

## Accelerated Baseline Protocol

### Load test exclusion (mandatory)

The `test_full_cycle_load` test measures p95 latency on a shared runner
where timing is noisy. It is a performance test, not a correctness test.
It has caused repeated baseline failures (V2-06 blocked 3x, V2-08 blocked).

- Exclude from ALL baseline and intermediate runs: add
  `-k "not test_full_cycle_load"`
- Run it ONLY in the final isolated verification step
- It is informational only — do not stop on failure

### Targeted baseline (mandatory)

Before implementation, run ONLY the test files for modules being changed.
If targeted passes, proceed to implementation. Run the full suite ONLY in
the final EXIT verification.

Example: if changing `scoring/expressions.py` and `scoring/epochs.py`:

```powershell
python -m pytest tests/test_expressions.py tests/test_epochs.py -q --timeout=120 -k "not test_full_cycle_load"
cd hosted
python -m pytest tests/test_expressions.py tests/test_epochs.py -q --timeout=120 -k "not test_full_cycle_load"
cd ..
```

For intermediate checks, keep the run targeted to the changed modules and
retain the load-test exclusion. The final EXIT verification is the only
full-suite run:

```powershell
python -m pytest tests/ -q --timeout=120 --reruns 1 --reruns-delay 2 -k "not test_full_cycle_load"
cd hosted
python -m pytest tests/ -q --timeout=120 --reruns 1 --reruns-delay 2 -k "not test_full_cycle_load"
cd ..
python -m pytest tests/test_full_cycle_load.py::test_full_cycle_load -q --timeout=300
```

The isolated load-test result is informational. Record its p95 result or
failure in `session_state.md`, and continue verification.

---

## 3. Constraints (apply to ALL fix prompts)

1. **No design changes.** P2/P3 fixes correct implementation bugs:
   wrong types, missing bounds, stale reads, unsafe SQL, unvalidated
   input, missing indexes, unbounded scans. They do NOT change what
   the system decides, how it learns, or how the conservation gate
   works. If a finding touches scorer behavior, learning rules, or
   gate semantics, document it in session_state.md and move on.

2. **No questions back.** Make the conservative call. If two
   approaches are defensible, pick the one that changes less behavior.
   Document the choice in the session_state.md entry.

3. **DLJ root prompts do NOT modify hosted/ files.**
   JM hosted prompts do NOT modify DLJ root files.
   CDK prompts modify ONLY experiments/cdk/ and tests/cdk/.

4. **mypy after every file change:**
   `python -m mypy <changed_file> --config-file pyproject.toml`
   Fix before proceeding.

5. **Maintain all existing test assertions.** Do not weaken, skip,
   or xfail existing tests to make new code pass.

6. **Complete ALL checks even after finding blockers.** The findings
   report needs the full picture. Do not stop early.

---

## 4. Schema Changes & Migrations

If your fix adds columns, tables, or indexes to db/models.py:

1. jm-service uses db/migrate.py, NOT alembic. Read the existing
   revisions in db/migrate.py to understand the pattern.
2. Add a new revision function at the end of db/migrate.py.
3. Number it sequentially after the last existing revision.
4. Include both upgrade AND downgrade logic.
5. Run the migration: `python -c "from db.migrate import upgrade; import asyncio; asyncio.run(upgrade())"`
6. Verify the S25 test passes (it spawns processes against real PostgreSQL):
   `python -m pytest tests/harness/scenarios/test_s20_s27.py::test_s25 -v`

If your fix does NOT change db/models.py, skip this section.

---

## 5. Standing Decisions (do not re-ask these)

| Topic | Decision |
|-------|----------|
| Late outcomes (outside 100-decision window) | Record but do not train. Preserve current learning rule. |
| Webhook test endpoint HTTP status | 202 Accepted. Update any 201 expectations. |
| Rate limiting scope | Per-tenant, not per-key. 60/600/3,000 (Free/Pro/Scale). |
| DLJ rate counter storage | The default in-memory counters are independent per worker. A restart or redeploy resets active windows. Startup logs a warning when the limiter uses local memory. |
| DLJ PostgreSQL pool | Set `DLJ_DB_POOL_SIZE` to a positive integer per process (default 5). Allow 10 additional overflow connections per process in the deployment budget. |
| set-tier validation | Already correct — validates tier and writes billing audit. |
| Month-boundary tier resolution | Fixed in JM-FIX-2. Verify no residual paths; do not re-implement. |
| Conservation gate semantics | Do not change. α·q·V ≥ θ_min is a standing architectural rule. |
| SQLite vs PostgreSQL | Tests run on both. Use dialect-aware SQL. No PostgreSQL-only syntax without SQLite fallback. |
| Encryption at rest | Use tenant data key (or derived key). Decrypt only at use time. |

If you encounter a decision not listed here, make the conservative
choice that changes the least behavior and document it in the
session_state.md entry.

---

## 6. Verification

Run after all changes are complete:

```
python -m pytest tests/ -q --timeout=120 --reruns 1 --reruns-delay 2 -k "not test_full_cycle_load"
cd hosted && python -m pytest tests/ -q --timeout=120 --reruns 1 --reruns-delay 2 -k "not test_full_cycle_load"
python -m mypy <all_changed_files> --config-file pyproject.toml
```

Both suites must pass after reruns. The isolated load test is informational
and does not block completion. mypy must be clean.

---

## 7. Session State Protocol

## Auto-Commit Rule (MANDATORY)

Every Codex prompt's FINAL STEP must end with an automatic commit:

```powershell
git add -A
git status
git commit -m "<PROMPT-ID>: <one-line summary of what changed>"
```

Example: `git commit -m "JM-V3.2-01: expert feedback loop, preference learning, migration 031"`

Codex commits its own work. The user should NOT need to commit manually between prompts.

WHY: Every prompt's pre-check verifies the working tree is clean. If the prior prompt's
results sit uncommitted, the next prompt fails its pre-check and wastes a Codex slot.
This occurred 4 times in this project (V3-03, R06, V3.1-02, CDK-R07). Each required
manual recovery. The fix: Codex commits before the session ends, not the user after.

FINAL STEP of every prompt:

1. Read every function in every modified file line by line.
   Verify correctness against the finding or spec.
2. Append results to docs/session_state.md:

```
## <PROMPT-ID>: <Title>
- Date: YYYY-MM-DD
- Status: PASS/FAIL
- Root: N passed (reruns: N)
- Hosted: N passed, K skipped (reruns: N)
- Findings fixed: list with status
- Decisions made: any choices from §5 not already listed
- Files modified: list
- Files created: list
- Migrations: revision number or "none"
- mypy: clean/errors
```

3. After the line-by-line review and session-state append, commit as the LAST action:

```powershell
git add -A
git status
git commit -m "<PROMPT-ID>: <one-line summary of what changed>"
```

---

## 8. Model Routing

| Task type | Model | Reasoning |
|-----------|-------|-----------|
| Grep, extraction, file moves | Spark | low |
| Small fixes, extending harnesses | Spark | medium |
| Multi-file fixes, experiments with hard gates | Spark | high |
| Find-all-fix-all sweeps, architecture | Astra | high |
| Design docs, final reviews | Sol/Astra | high |

---

## 9. Prompt Size Budget

A prompt should be ≤40 lines of task-specific content (scope + findings).
Everything else comes from this document. If the finding list exceeds
40 lines, split into two prompts by file affinity.

---

## 10. CDK Experiment Prompts

CDK prompts are independent of fix prompts and can always be sent in
parallel. They follow the same baseline and verification rules but
additionally:

1. Score before revealing outcome — no data leakage.
2. Frozen baseline must be truly immutable (no centroid updates).
3. Use GAE ProfileScorer directly — do not call hosted JM endpoints.
4. Derive tensor dimensions from fixtures/cdk/schema.json — do not hardcode.
5. Charts render via matplotlib to artifacts/cdk/<run>/<experiment>/.
