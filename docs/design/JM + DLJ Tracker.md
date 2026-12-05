# JM + DLJ Execution

jm-service (judgment memory API) + DLJ data safety — 6 weeks to CDK-ready

15

Codex prompts

177

Total tests

770

Total LOC

6

Weeks

**CDK target.** Both products must be running for CDK engagement — jm-service scorer for AIVA (10-dealer pilot, service scheduling show/no-show) + DLJ beta for annotation quality on 257M customer IDs. Data safety architecture (reference field, ZDR, upload preprocessor, DPA) is the "Bounded by Design" proof point for Ramakrishna.

W1 48 tests cumulative

JM-1a Scaffold, config, models, health/spaces/score routers, GAE adapter pending Spark/high · 20t

SAFE-1 Reference field + validation (with JM-1a) safety pending Spark/med · 8t · 30L

SAFE-3 PII validator (start — audit chain finishes W2) safety pending Spark/high · 15t · 120L

JM-1b Scoring/oracle, gate, verify routes pending Spark/high · 20t

W2 104 tests cumulative

JM-2 Compat router (reject prose, match native score/quota/replay) pending Spark/med · 10t

JM-3 Storage, migrations 001-004, auth, admin, 005 safety upgrade pending Spark/high · 25t

SAFE-3 Audit chain (finish) safety pending cont'd

SAFE-2 ZDR mode — tenant flag, conditional persistence, checkpoint verify safety pending Spark/med · 6t · 40L

W3 124 tests cumulative · shared wheel extracted

JM-4 Paddle billing, usage outbox, webhooks, tier transitions pending Spark/high · 15t

SAFE-4 Extract dakshineshwari-common wheel (pii, auth, tenant, billing, audit) safety pending Spark/med · 5t · 0L

DLJ data safety (depends on shared wheel from W3)

W4 159 tests cumulative

JM-5 JEV, ledger, webhook delivery worker pending Spark/high · 20t

DLJ-1 Upload preprocessor — strip, pseudonymize, validate PII DLJ pending Spark/high · 15t · 200L

W5 172 tests cumulative

JM-6 Docs, runbook, health probes, telemetry, deploy rehearsal pending Spark/med · 5t

DLJ-2 Content mode + consent + TTL + project migration DLJ pending Spark/med · 8t · 80L

W6 177 tests · launch gate

JM-7 Vercel adapter + consumer contract tests pending Spark/med · 5t

DLJ-3 Integration sweep — canary, deletion drill, full suites DLJ pending Astra/high · 0t

Post-launch · CDK deployment gates

jm-service live on jm.dakshineshwari.net (Railway) pending

DLJ data safety live on dlj.dakshineshwari.net pending

DPA template reviewed (counsel at first enterprise ask) pending

CDK outreach email sent (Ramakrishna + VP Fixed Ops) pending

10-dealer pilot setup (service scheduling, show/no-show oracle) pending

DLJ Label Health Report demo for CDK data engineering pending

Dakshineshwari LLC · December 2026 · jm-service Plan v1 + DLJ Safety Design v1\
15 prompts (8 base + 4 JM-safety + 3 DLJ-safety) · 177 tests · 770 LOC · PostgreSQL 16+