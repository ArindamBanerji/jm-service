# JM + DLJ Execution Tracker v2

jm-service + DLJ data safety — 8 steps, 3 parallel pairs, CDK-ready

**11** prompts · **8** steps · **177** tests · **770** LOC · **3** parallel pairs

---

**CDK target.** Both products running for Ramakrishna engagement — jm-service scorer for AIVA (10-dealer pilot, show/no-show oracle) + DLJ beta for 257M customer IDs. Data safety (reference field, ZDR, preprocessor, DPA) = "Bounded by Design" proof point.

---

## Step 1 — W1 · 38 tests cumulative

| Prompt | Scope | Status | Model | Tests |
|---|---|---|---|---|
| **P1** | JM-1a + SAFE-1 + SAFE-3(PII) — scaffold, models, reference field, PII validator, health/spaces/score routers, GAE adapter | pending | Spark/high | 38 |

> Foundation. All Pydantic models, Wire extra="forbid", bounded Reference, PII patterns. In-memory store.

## Step 2 — W1-W2 · 68 tests cumulative

| Prompt | Scope | Status | Model | Tests |
|---|---|---|---|---|
| **P2** | JM-1b + JM-2 — scoring/oracle, gate, verify routes + compat router | pending | Spark/high | 30 |

> Needs P1. Admission, held labels, overrides, NO_LABEL→mature, replay parity. Compat rejects prose/Noul/Score.

## Step 3 — W2 · 108 tests cumulative

| Prompt | Scope | Status | Model | Tests |
|---|---|---|---|---|
| **P3** | JM-3 + SAFE-3(audit) — storage/migrations 001-005, auth, admin + audit hash chain | pending | Spark/high | 40 |

> Needs P2. PostgreSQL schema, Alembic, tenant keys, concurrent isolation, SHA-256 audit chain with tamper detection.

## Step 4 — W2-W3 · 129 tests cumulative · ⚡ PARALLEL

| Prompt | Scope | Status | Model | Tests | LOC |
|---|---|---|---|---|---|
| **P4a** | SAFE-2 — ZDR mode, tenant flag, conditional persistence, HMAC commitment, checkpoint verify | pending | Spark/med | 6 | 40 |
| **P4b** | JM-4 — Paddle billing, usage outbox, webhooks, tier transitions, month-close | pending | Spark/high | 15 | — |

> Both need P3. P4a touches decisions/tenants, P4b touches billing tables — no file overlap.

## Step 5 — W3 · 134 tests cumulative · shared wheel gate

| Prompt | Scope | Status | Model | Tests |
|---|---|---|---|---|
| **P5** | SAFE-4 — extract dakshineshwari-common wheel (pii, auth, tenant, billing, audit) | pending | Spark/med | 5 |

> Needs P4a + P4b. Refactor only — packages existing code as private wheel. DLJ prompts depend on this.

---

### DLJ data safety unlocked (shared wheel shipped)

---

## Step 6 — W4 · 169 tests cumulative · ⚡ PARALLEL

| Prompt | Scope | Status | Model | Tests | LOC |
|---|---|---|---|---|---|
| **P6a** | JM-5 — JEV, cursor ledger, webhook delivery worker, encrypted secrets | pending | Spark/high | 20 | — |
| **P6b** | DLJ-SAFE-1 — upload preprocessor: strip, pseudonymize, validate PII | pending | Spark/high | 15 | 200 |

> P6a needs P5 (JM repo). P6b needs P5 (DLJ repo). Different repos — no conflict.

## Step 7 — W5 · 187 tests cumulative · ⚡ PARALLEL

| Prompt | Scope | Status | Model | Tests | LOC |
|---|---|---|---|---|---|
| **P7a** | JM-6 + JM-7 — docs, runbook, deploy rehearsal + Vercel adapter + consumer tests | pending | Spark/med | 10 | — |
| **P7b** | DLJ-SAFE-2 — content mode + consent + TTL + project migration | pending | Spark/med | 8 | 80 |

> P7a needs P6a (JM). P7b needs P6b (DLJ). Different repos.

## Step 8 — W6 · 177 tests final · launch gate

| Prompt | Scope | Status | Model | Tests |
|---|---|---|---|---|
| **P8** | DLJ-SAFE-3 — integration sweep: canary, deletion drill, full suites, mypy, frontend | pending | Astra/high | 0 |

> Needs all 7 prior gates. Final verification — no new code.

---

## Post-launch · CDK deployment gates

| Gate | Status |
|---|---|
| jm-service live on jm.dakshineshwari.net (Railway) | pending |
| DLJ data safety live on dlj.dakshineshwari.net | pending |
| DPA template reviewed (counsel at first enterprise ask) | pending |
| CDK outreach: Ramakrishna + VP Fixed Ops + Data Engineering | pending |
| 10-dealer pilot (service scheduling, show/no-show oracle) | pending |
| DLJ Label Health Report demo for CDK | pending |

---

## Prompt files

| Prompt | File | Tests | Created |
|---|---|---|---|
| P1 | codex_jm1a_safe1_safe3pii.md | 38 | ✅ |
| P2 | codex_p2_jm1b_jm2.md | 30 | ✅ |
| P3 | — | 40 | — |
| P4a | — | 6 | — |
| P4b | — | 15 | — |
| P5 | — | 5 | — |
| P6a | — | 20 | — |
| P6b | — | 15 | — |
| P7a | — | 10 | — |
| P7b | — | 8 | — |
| P8 | — | 0 | — |

---

Dakshineshwari LLC · December 2026 · Tracker v2 (parallelized)
11 prompts, 8 steps, 3 parallel pairs · 177 tests · 770 LOC · PostgreSQL 16+
Was: 15 prompts, 15 steps, 0 parallel. Saved: 4 prompts, 7 steps, ~2 weeks.
