# jm-service — Deployment & Pricing Plan

Judgment Memory as a Service. Learned MCDM with conservation bounding, verification receipts, and per-tenant compounding — hosted on Railway.

Internal planning document · December 2026 · Dakshineshwari LLC

## Market context — why now

TypeSafe announced an $870M Series A at a $7.5B valuation on October 9, 2026. Jev, Cloudflare Clef, and OpenAI Decisions document demand for typed model outputs. The investment documents the company’s reported valuation. Revenue, ecosystem size and adoption of our proposed service require separate evidence. [TypeSafe funding announcement](https://typesafe.ai/blog/series-ai) · [Cloudflare Clef](https://developers.cloudflare.com/workers-ai/models/clef-flash/) · [OpenAI Decisions](https://developers.openai.com/api/docs/guides/decisions)

Customer hypothesis: teams already paying for classification will pay for tenant-specific recommendations when a downstream outcome can be linked to the action actually taken. In private beta, count partners with an instrumented outcome, measured coverage and an approved paid pilot.

## What jm-service is

A hosted API accepts ordered decision-space definitions, scores numeric factors against learned centroids and records outcomes and model revisions under a tenant key. A caller can keep its classifier and use JM for decisions with observable outcomes.

### API surface

Six core operations are marked **core**. The additional management, billing and operational routes are part of the release contract. Every scope lookup joins the authenticated tenant. Shape names below refer to the Pydantic definitions under Endpoint signatures.

| Method and path | Request → success response | Access |
| --- | --- | --- |
| POST /v1/tenants | TenantCreate → 201 TenantCreated | operator provisioning identity |
| POST /v1/spaces | SpaceCreate → 201 Space | **core**, all |
| GET /v1/spaces | PageQuery → 200 SpacePage | all |
| POST /v1/spaces/{space_id}/score | ScoreIn with bounded reference → 201 Score, 422 on invalid fields | **core**, all |
| POST /v1/spaces/{space_id}/verify | VerifyIn → 200 Verification | **core**, verifier key |
| GET /v1/spaces/{space_id}/gate | — → 200 GateView | **core**, all |
| GET /v1/spaces/{space_id}/jev | — → 200 Jev | **core**, full analytics |
| GET /v1/spaces/{space_id}/ledger | PageQuery → 200 LedgerPage | **core**, full analytics |
| GET /v1/spaces/{space_id}/jev/report | — → 200 Jev | all, read-only summary |
| POST /v1/compat/systemone | CompatIn → 201 CompatOut | all, same score quota |
| GET /v1/usage | — → 200 Usage | all |
| POST /v1/spaces/{space_id}/webhooks | HookIn → 201 HookCreated | full analytics, owner |
| GET /v1/spaces/{space_id}/webhooks | PageQuery → 200 HookPage | full analytics, owner |
| PATCH /v1/spaces/{space_id}/webhooks/{hook_id} | HookPatch → 200 Hook | full analytics, owner |
| DELETE /v1/spaces/{space_id}/webhooks/{hook_id} | — → 204, empty body | full analytics, owner |
| POST /v1/billing/events | raw signed Paddle event → 200 | Paddle-Signature |
| GET /health | — → 200 or 503 Health | public readiness |

Score latency includes authentication, database I/O and a durable commit. Benchmark p50/p95/p99 by shape and concurrency before quoting latency to customers. A CPU instance suffices for the numeric scorer.

## § Zero Data Retention (ZDR)

ZDR controls retention of **score-time factor vectors**. The operator sets `zdr` when creating the tenant (default false). The policy applies to every space and both score routes. It is fixed for that tenant at launch. Moving an existing tenant to ZDR requires an explicit purge of prior vectors, caches and backup copies before advertising the new policy.

| Stage | Retained for a ZDR tenant | Used only in memory |
| --- | --- | --- |
| Score | Timestamp, space, category, opaque reference, live and cold actions, model scores, revision and keyed request commitment | Ordered normalized factors for both scoring calls |
| Verify | Evidence ID, verdict, gate counts, admission and resulting revision | Original factors resupplied by the customer for an admitted centroid update |
| Recovery and ledger | Current tenant-scoped scorer checkpoint, receipts and verification history. The ledger omits the factors key. | Individual vectors cannot be replayed for debugging |

**Delayed outcomes.** Scoring precedes verification. A verdict and confidence alone cannot reproduce the GAE update. At issue time compute a versioned HMAC over tenant, space, request key and canonical ScoreIn (configured factor order and finite float64 encoding). Store the commitment and key version. The customer retains the original factors or a deterministic score-time snapshot under the opaque reference. On an otherwise admissible ZDR verification, the trusted customer-side evidence adapter resupplies those exact factors transiently. Recompute the commitment from the bound receipt and compare before updating. A mismatch returns 409. An unavailable snapshot returns a retryable 503 without committing a final verdict or changing geometry. Held labels, abstentions and identical committed retries need no vector fetch. The public verify body stays receipt-based. Never learn at score time or substitute current case values.

**Recovery.** Save only allowlisted aggregate scorer state in scorer_runtime, excluding the last input, request caches and any per-decision update deltas. Commit the current versioned checkpoint (centroids plus every mutable GAE counter, calibration or pause state needed for the next update), receipt, gate and revision atomically. Retain a single logical current checkpoint per space. Verify its keyed integrity, shape, scope, version and revision on load. Fail closed on corruption and restore from a tested backup. Test next-update parity across restart with only permitted durable state. Standard-mode replay remains available. Gate coverage and correctness use issued receipts and mature outcomes. JEV uses the saved cold and live actions paired with the verified action. Neither computation needs stored factor vectors.

## § Data Safety Architecture

Run `compute_factors()` and the raw evidence oracle inside the customer environment. For a six-factor space the scoring payload contains six normalized numbers in the declared factor schema. Other registered shapes, including the seven-factor P2P space, keep their existing dimensions. JM accepts an opaque case reference and at most five bounded tags. Use business-neutral aliases for space, factor, category and action names. Apply the shared PII checker to customer-defined identifiers and tags. Reject extra fields and scrub values and customer-supplied field names from validation errors. Use allowlisted schema paths or indices and rule codes. The Jev interface described in the industry survey can accept freeform text in `state`. JM's decision contract accepts numeric factors and bounded identifiers. Validate the serialized compatibility payload with the same schema before persistence. [Industry data-safety patterns](industry_data_safety_patterns_v1.md)

A customer-side oracle returns a scoped, authenticated outcome envelope containing only the receipt/reference and evidence identifiers, observation time, executed/resolved action and verdict inputs. Keep event logs, source records and reviewer names at the customer. Separate account contacts and Paddle billing records from decision content. Restrict operational metrics to allowlisted aggregate counts, timings and status codes. Exclude decision content from logs, traces, exceptions, audit entries and outbound telemetry. ZDR additionally excludes factor vectors from queues, responses saved for retry, database writes, disk spools and backups. A filtered input or an aggregate model can still contain sensitive information. Tenant isolation and access controls also apply to derived state.

The product commitments cover limited processing, tenant-private learning with no content telemetry, and deletion within 30 days of termination or authorized request. Track deletion through live stores, workers, logs and backup expiry. Replay pending deletions before a restore can serve traffic. Before revenue, test these controls and publish the scoped template. At the first enterprise request, have counsel review the processing schedule and applicable transfer terms. Scope a future SOC 2 examination when customer demand warrants it. Assess regulated deployments separately before accepting such data. [DPA template](../legal/dpa-template.md)

## § Shared Infrastructure (dakshineshwari-common)

Build the primitives in JM during W1–W2, including Paddle signature and event-deduplication fixtures for JM-4. Extract and version the private Python distribution in W3. Both applications pin the same tested release but inject their own database sessions, tenant resolvers, secrets and Paddle destinations.

| Import | Responsibility | Estimated implementation LOC |
| --- | --- | ---: |
| `common/pii_validator.py` | Detect SSNs, email, phone and plausible payment cards on normalized allowed fields. Return schema paths and rule codes. | 80 |
| `common/auth.py` | Validate API keys and resolve the scoped principal with the calling product's repository. | 60 |
| `common/tenant.py` | Coordinate create, suspend and delete, including retryable purge jobs. | 50 |
| `common/billing/paddle.py` | Verify webhook signatures, deduplicate event IDs and provide metering primitives. Each product owns its tariff and entitlement policy. | 100 |
| `common/audit.py` | Append a tenant-scoped SHA-256 chain over canonical operation metadata, sequence and previous digest. | 40 |

Serialize audit append with the business mutation. Anchor chain heads separately under restricted credentials to detect truncation or rewriting. Use internal random IDs, timestamps and operation codes. Exclude payloads and personal identifiers. Verify sequence, scope and chain at restore. Erase tenant-linked audit data under the same deletion policy.

## Railway deployment architecture

Deploy the new API and worker in a dedicated Railway project and PostgreSQL database. The existing DLJ entry point, database, domain and deployment pipeline continue serving their customers. The new Python package is `jm_hosted` to avoid shadowing the repository’s existing `jm_service.py`.

### Infrastructure stack

| Component | Setting | Operational gate |
| --- | --- | --- |
| API | Two stateless replicas, shell expands Railway PORT | Readiness queries Postgres and checks the expected Alembic revision |
| Worker | One process, same image, separate start command | Claims due outbox rows with SKIP LOCKED and expiring leases |
| PostgreSQL | Private network, automated backups, separate application credentials | Rehearse restore in staging and compare receipt counts and scorer replay |
| Billing | Paddle Billing, merchant of record | 5% + $0.50 per checkout transaction, no monthly platform fee. Paddle handles tax and invoicing. [Standard pricing](https://www.paddle.com/pricing) |
| Domain | jm.dakshineshwari.net, TLS | Verify DNS ownership, certificate and public health response before announcing |

Railway Pro has a $20 monthly minimum credited against resource usage. CPU is billed at $0.000463 per vCPU-minute. Budget separately for RAM, database, storage, backups, traffic and worker usage. The earlier $19 figure was a planning scenario. [Railway plans and rates](https://docs.railway.com/pricing/plans) · [How the invoice is calculated](https://docs.railway.com/pricing/understanding-your-bill)

### Scaling profile

At 30 days/month, 1K, 10K, 100K and 1M paid decisions/day gross $150, $1,500, $15,000 and $150,000 respectively at Builder rates. At Volume base rates those same workloads gross $30, $300, $3,000 and $30,000 if eligible. Free decisions earn $0. Estimate infrastructure from an actual mixed score/verify load test, varying hot spaces and number of tenants. Scoring a known category costs O(actions × factors). A row lock serializes learning within each space.

## Pricing model

Meter each newly committed score once, including one score per accepted compat request. Reads, verification and identical retries are free. Paid accounts settle usage monthly in arrears. `Usage.verified` counts only first terminal labels, in their UTC verification month. There is no fixed JM platform fee.

| Tier | Price | Entitlements |
| --- | --- | --- |
| Explorer | Free, 1,000 scores per tenant per UTC calendar month | One writable space, score, verify, gate and summary report. Community support. |
| Builder | $0.005 per score | Unlimited spaces, detailed JEV, ledger, verdict webhooks and email support. |
| Volume | $0.001 per score at 10K/day committed or approved historical volume | Unlimited spaces and core scoring. Full analytics, ledger and webhooks available for an additional $0.003 per score ($0.004 total). |
| Enterprise | Contract | Dedicated deployment options, audit export, negotiated rates and service levels. SSO and self-hosted packaging require a separate delivery agreement. |

Builder/Volume availability objective is 99.5%; 99.9% is an Enterprise negotiation target. Advertise contractual SLAs only after monitoring, incident response, exclusions and service credits are agreed. Full analytics means detailed JEV, ledger and webhook management. Diagnostic summary, usage and gate remain available to every tier.

### Pricing rationale

At a hypothetical $0.02–$0.24 per million input tokens and 1,000 tokens/call, inference costs $0.00002–$0.00024 per call. Builder adds $0.005 for each decision the customer elects to score. Track the classifier bill and the JM bill separately.

**The pitch:** Keep the classifier that works for your team. Add a receipt when JM recommends an action, return the verified outcome, and measure the next recommendations against a frozen baseline.

## Competitive landscape

The original shortlist contains 14 external vendors. An inventory of model endpoints cannot establish a vendor-wide absence of learning. Use this table to scope integration diligence; validate endpoint, price, license and tenant learning features at procurement.

| Vendor | Candidate product from shortlist | Evidence status |
| --- | --- | --- |
| TypeSafe | Jev | [Vendor](https://typesafe.ai/blog/series-ai) |
| Cloudflare | Clef / Clef Flash | [Vendor](https://developers.cloudflare.com/workers-ai/models/clef-flash/) |
| Perplexity | pplx-decider v1.2 | Listed for evaluation |
| OpenAI | Decisions API | [Vendor](https://developers.openai.com/api/docs/guides/decisions) |
| Microsoft | Decision-1 | Listed for evaluation |
| Liquid AI | D1 / D1-Omni | Listed for evaluation |
| Together AI | Tev1-4B | Listed for evaluation |
| Jared Palmer | Kev (0.8B–27B) | Listed for evaluation |
| Baseten | Mammoth-1 (27B) | Listed for evaluation |
| H2O | Lightning-4B | Listed for evaluation |
| Convai | Laya (421M) | Listed for evaluation |
| Upstage | Solar Decide | Listed for evaluation |
| Inception | Mercury Decide | Listed for evaluation |
| Respan | Span-01 | Listed for evaluation |

JM’s proposed distinction is a tenant-scoped, outcome-linked receipt and a reproducible update decision. Test that distinction on shared customer workflows before making exclusivity claims.

## Unit economics

| Planning quantity | Value | Interpretation |
| --- | --- | --- |
| Assumed marginal serving cost | $0.00002/score | Sensitivity input pending load test, excluding payment and fixed costs. |
| Builder unit economics | $0.005/score | Price is 250× assumed marginal serving cost. Variable contribution before fees is 99.6%. |
| Volume base | $0.001/score | Equivalent price/cost ratio is 50× and variable contribution before fees is 98%. |
| Original gross-revenue threshold | 3,800 decisions/mo | $19 ÷ $0.005 covers only the illustrative fixed cost before variable costs and fees. |
| Production sensitivity | 4,017 Builder or 20,409 Volume scores/mo | Ceiling of $20 ÷ (price − $0.00002), before payment fees. Use actual infrastructure and provider bill for profitability. |

For example, 100K/day for 30 days at the Volume base rate produces $3,000 gross and $60 assumed variable serving cost. For net breakeven use ceil((fixed cost + fixed payment fees) / (unit price × (1 − percentage fees) − variable serving cost)). Include credits, taxes where applicable, support and acquisition separately. At zero customers the infrastructure bill still accrues.

## Execution plan — six weeks to launch

Deliver a separate hosted sidecar in this repository. Existing DLJ remains a reference implementation and potential design partner. Its receipts, signing keys and billing customers stay in their own namespace.

### Repo structure

Paths below are relative to the new `hosted/` directory under jm-service. Include package initializers in every Python package.

```text
jm_hosted/main.py, config.py, auth.py, models.py
jm_hosted/routers/{tenants,health,spaces,score,verify,gate,jev,ledger,compat,usage,webhooks,billing}.py
jm_hosted/scoring/{scorer_wrapper,oracle,gate,jev_measure}.py
jm_hosted/storage/{postgres,tenant_store,decision_journal,outbox}.py
jm_hosted/billing/tiers.py, jm_hosted/billing/metering.py, jm_hosted/billing/paddle.py
jm_hosted/middleware/{rate_limit,telemetry}.py
jm_hosted/worker.py, jm_hosted/admin.py
migrations/env.py, migrations/script.py.mako, alembic.ini
migrations/versions/{001_spaces,002_decisions,003_webhooks,004_usage,005_data_safety}.py
tests/conftest.py
tests/test_{tenants,health,spaces,score,verify,gate,jev,ledger,compat,usage,webhooks,billing}.py
tests/test_{isolation,migrations,replay,concurrency,rate_limit,delivery,operations}.py
pyproject.toml, requirements.lock, Dockerfile, README.md, docs/api.md, docs/runbook.md
adapters/vercel/{package.json,src/index.ts,test/provider.test.ts}
```

Use Python 3.11, GAE 0.8.0, NumPy 1.26.4, FastAPI with Pydantic v2, SQLAlchemy 2 async, asyncpg, Alembic, uvicorn, httpx, cryptography and the official Paddle Python SDK (paddle-python-sdk, imported as paddle_billing). JM-1a locks all direct/transitive versions from a passing install. Fixtures supply two tenants with owner/verifier keys, a small deterministic prior, frozen UTC clock, separate PostgreSQL connections, migrated empty DB per test, signed billing fixtures, oracle snapshots and a callback transport with a controlled failure clock. No paid or live provider calls in unit tests.

### Database schema

PostgreSQL 16 or later. CI tests against the current stable release. Alembic applies the following schema in dependency order. Tenant identity is derived from the authenticated key. Scoped endpoints select spaces by both tenant ID and space ID; child queries join their parent. All timestamps are UTC. UUIDs are generated by the application unless a database default is shown.

```sql
-- 001_spaces
CREATE TABLE tenants (
 id uuid PRIMARY KEY, email text NOT NULL UNIQUE, paddle_customer_id text UNIQUE, zdr boolean NOT NULL DEFAULT false,
 UNIQUE(id,zdr), created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE api_keys (
 id uuid PRIMARY KEY, tenant_id uuid NOT NULL REFERENCES tenants, key_hash text NOT NULL UNIQUE,
 role text NOT NULL CHECK(role IN ('owner','scorer','verifier')), revoked_at timestamptz
);
CREATE INDEX api_keys_tenant ON api_keys(tenant_id);
CREATE TABLE spaces (
 id uuid PRIMARY KEY, tenant_id uuid NOT NULL REFERENCES tenants, name text NOT NULL,
 config jsonb NOT NULL, shape integer[] NOT NULL, tensor_cold jsonb NOT NULL, tensor jsonb NOT NULL,
 revision bigint NOT NULL DEFAULT 0 CHECK(revision>=0), engine_version text NOT NULL,
 scorer_runtime jsonb, checkpoint_mac text, CHECK ((scorer_runtime IS NULL) = (checkpoint_mac IS NULL)),
 UNIQUE(tenant_id,name), UNIQUE(tenant_id,id),
 CHECK(cardinality(shape)=3 AND 0<ALL(shape) AND array_position(shape,NULL) IS NULL),
 CHECK(jsonb_typeof(tensor)='array' AND jsonb_typeof(tensor_cold)='array'),
 CHECK(jsonb_array_length(tensor)=shape[1]*shape[2]*shape[3]
   AND jsonb_array_length(tensor_cold)=jsonb_array_length(tensor))
);
CREATE INDEX spaces_tenant_page ON spaces(tenant_id,id);
CREATE TABLE rate_windows (
 key_id uuid REFERENCES api_keys, minute timestamptz, used integer NOT NULL CHECK(used>=0),
 PRIMARY KEY(key_id,minute)
);
-- 002_decisions
CREATE TABLE decisions (
 receipt_id uuid PRIMARY KEY, space_id uuid NOT NULL REFERENCES spaces, tenant_id uuid NOT NULL, request_key uuid NOT NULL,
 request_hash text NOT NULL, mac_key_version integer NOT NULL,
 reference_id VARCHAR(64) NOT NULL CHECK(length(reference_id)>0),
 reference_tags TEXT[] NOT NULL DEFAULT '{}' CHECK(cardinality(reference_tags)<=5
   AND coalesce(array_ndims(reference_tags),1)=1 AND array_position(reference_tags,NULL) IS NULL),
 category text NOT NULL, factors jsonb, tenant_zdr boolean NOT NULL,
 FOREIGN KEY(tenant_id,tenant_zdr) REFERENCES tenants(id,zdr),
 CHECK ((tenant_zdr AND factors IS NULL) OR
        (NOT tenant_zdr AND factors IS NOT NULL AND jsonb_typeof(factors)='array')),
 action text NOT NULL, cold_action text NOT NULL, score_response jsonb NOT NULL,
 revision bigint NOT NULL, scored_at timestamptz NOT NULL, UNIQUE(space_id,request_key), UNIQUE(tenant_id,receipt_id),
 FOREIGN KEY(tenant_id,space_id) REFERENCES spaces(tenant_id,id)
);
CREATE INDEX decisions_page ON decisions(space_id,scored_at,receipt_id);
CREATE TABLE observations (
 id uuid PRIMARY KEY, receipt_id uuid NOT NULL REFERENCES decisions, evidence_id text NOT NULL,
 evidence_hash text NOT NULL, observed_at timestamptz NOT NULL, verified_at timestamptz NOT NULL,
 oracle_version text NOT NULL, verdict text NOT NULL CHECK(verdict IN ('CONFIRM','OVERRIDE','NO_LABEL')),
 executed_action text NOT NULL, resolved_action text, response jsonb NOT NULL,
 UNIQUE(receipt_id,evidence_id),
 CHECK((verdict='NO_LABEL')=(resolved_action IS NULL))
);
CREATE UNIQUE INDEX one_final_label ON observations(receipt_id) WHERE verdict<>'NO_LABEL';
CREATE INDEX observations_receipt ON observations(receipt_id,verified_at,id);
-- 003_webhooks
CREATE TABLE webhook_configs (
 id uuid PRIMARY KEY, space_id uuid NOT NULL REFERENCES spaces, url text NOT NULL,
 secret_ciphertext bytea NOT NULL, events jsonb NOT NULL, active boolean NOT NULL DEFAULT true
);
CREATE INDEX webhook_space ON webhook_configs(space_id,id);
CREATE TABLE deliveries (
 id uuid PRIMARY KEY, hook_id uuid NOT NULL REFERENCES webhook_configs, observation_id uuid NOT NULL REFERENCES observations,
 payload jsonb NOT NULL, attempts integer NOT NULL DEFAULT 0, due_at timestamptz NOT NULL,
 lease_until timestamptz, state text NOT NULL, UNIQUE(hook_id,observation_id)
);
CREATE INDEX deliveries_due ON deliveries(state,due_at);
-- 004_usage
CREATE TABLE billing_accounts (
 tenant_id uuid PRIMARY KEY REFERENCES tenants, paddle_subscription_id text UNIQUE,
 account_status text NOT NULL DEFAULT 'active', writable_space uuid, pending_plan text, effective_at timestamptz,
 FOREIGN KEY(tenant_id,writable_space) REFERENCES spaces(tenant_id,id)
);
CREATE TABLE monthly_usage (
 tenant_id uuid REFERENCES tenants, month date, plan text NOT NULL
 CHECK(plan IN ('explorer','builder','volume','volume_full','enterprise')),
 scored bigint NOT NULL DEFAULT 0, verified bigint NOT NULL DEFAULT 0,
 unit_usd numeric(12,8) NOT NULL CHECK(unit_usd>=0),
 PRIMARY KEY(tenant_id,month), CHECK(extract(day from month)=1)
);
CREATE TABLE billing_events (
 provider_event_id text PRIMARY KEY, payload jsonb NOT NULL, received_at timestamptz NOT NULL, processed_at timestamptz
);
CREATE TABLE meter_outbox (
 receipt_id uuid PRIMARY KEY REFERENCES decisions, tenant_id uuid NOT NULL, month date NOT NULL,
 quantity integer NOT NULL CHECK(quantity=1),
 plan text NOT NULL, unit_usd numeric(12,8) NOT NULL CHECK(unit_usd>=0),
 state text NOT NULL, due_at timestamptz NOT NULL, lease_until timestamptz,
 FOREIGN KEY(tenant_id,receipt_id) REFERENCES decisions(tenant_id,receipt_id),
 FOREIGN KEY(tenant_id,month) REFERENCES monthly_usage
);
CREATE INDEX meter_due ON meter_outbox(state,due_at);
CREATE TABLE billing_batches (
 id uuid PRIMARY KEY, tenant_id uuid NOT NULL, month date NOT NULL,
 amount_cents bigint NOT NULL CHECK(amount_cents>=0),
 carry_out_usd numeric(12,8) NOT NULL CHECK(carry_out_usd>=0 AND carry_out_usd<0.01),
 state text NOT NULL, paddle_transaction_id text UNIQUE,
 UNIQUE(tenant_id,month), FOREIGN KEY(tenant_id,month) REFERENCES monthly_usage
);
```

**Migration 005_data_safety.** The listing shows the final schema. JM-3 builds or rehearses the first four revisions. JM-SAFE-2 adds the retention columns, reference fields, composite FK and runtime checkpoint to existing installs and creates the audit table below. Backfill only legacy opaque references that pass validation, use empty tags and mark historical rows as standard. Quarantine unmappable cases for operator resolution. Keep the previous request-hash version for old idempotent replays. Validate constraints and next-update restore before tightening nullability or retiring the legacy reference column. New ZDR spaces initialize a non-null, authenticated checkpoint at revision zero.

~~~sql
-- 005_data_safety, in addition to the changes identified above
CREATE TABLE audit_operations (
 tenant_id uuid NOT NULL REFERENCES tenants, seq bigint NOT NULL CHECK(seq > 0),
 occurred_at timestamptz NOT NULL, operation text NOT NULL, object_id uuid,
 previous_digest char(64) NOT NULL, digest char(64) NOT NULL,
 PRIMARY KEY(tenant_id,seq)
);
~~~

Store wire config and an operator-only admin_act_enabled flag in the config JSON envelope. Keep the wire config separate when returning Space.config. Store config as ordered category/action/factor names, prior definition and oracle policy version. Validate positive shape with deployment caps of 32 categories, 32 actions and 64 factors before SQL. For a 5×5×7 configuration store 175 cells per tensor. Encode finite float64 values in [0,1] using C-order flattening and JSON with allow_nan=False. On load, reject booleans, strings, invalid dimensions, nonfinite or out-of-range numbers and mismatched versions before reshape(shape, order="C"). Preserve the immutable prior. For standard tenants, rebuild scorer runtime counters and geometry by replaying admitted observations in revision order from that prior; verify restored centroids match the cached tensor before accepting another update. Use a new space for scoring schema or conservation-policy changes. Tenant retention policy is set at provisioning.

Use one transaction for score, quota and meter outbox; one for verification, gate history, model update and delivery outbox. Lock tenant then space then monthly usage in the same order across writers. Recheck receipt/idempotency under lock before checking quota. Cross-tenant ID returns 404. A previously committed request with matching canonical payload returns its saved response; conflicting replay returns 409. New score returns 201, replay 200. FINAL outcomes are immutable. NO_LABEL is a dated observation and may be followed by later mature evidence. Unique evidence IDs are receipt-scoped; the trusted source must bind an evidence ID to its original case. Refuse attribution to another case. Failed transactions leave no observable charge, receipt or update.

### Endpoint signatures

The route table is the wire signature. All bodies are JSON except the signed raw webhook. POST /v1/tenants is operator-only, uses a separate provisioning credential and binds a verified customer contact. The admin CLI consumes this same contract. Path IDs are UUIDs. Tenant Bearer keys have roles owner, scorer and verifier. Owners manage spaces and billing, scorers can score/read, verifiers can verify/read, and owners may perform either. Ledger, detailed JEV and webhook management also require the full entitlement. Use `Idempotency-Key: <uuid>` on native and compat scores. A repeated create-space name with identical config returns the original space (200), differing config returns 409. Space definitions are immutable at launch. List using opaque cursors and a stable unique secondary key. No global tenant counts in health.

```python
from datetime import date
from typing import Annotated, Generic, Literal, TypeVar
from uuid import UUID
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl, Json

Unit = Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)]
Name = Annotated[str, Field(min_length=1, max_length=128)]
PlanName = Literal["explorer", "builder", "volume", "volume_full", "enterprise"]
Verdict = Literal["CONFIRM", "OVERRIDE", "NO_LABEL"]
class Wire(BaseModel):
    model_config = ConfigDict(extra="forbid")
class TenantCreate(Wire):
    email: str = Field(min_length=3, max_length=254)
    zdr: bool = Field(default=False, strict=True)
class TenantCreated(Wire):
    tenant_id: UUID
    zdr: bool
Opaque = Annotated[str, Field(strict=True, min_length=1, max_length=64,
                              pattern=r"^[A-Za-z0-9_-]+$")]
class Reference(Wire):
    reference_id: Opaque
    reference_tags: list[Opaque] = Field(default_factory=list, max_length=5)
class SpaceCreate(Wire):
    name: Name
    categories: list[Name] = Field(min_length=1, max_length=32)
    actions: list[Name] = Field(min_length=2, max_length=32)
    factors: list[Name] = Field(min_length=1, max_length=64)
    prior: list[Unit] | None = None
    oracle_policy: Name
class Space(Wire):
    id: UUID
    config: SpaceCreate
    revision: int
class ScoreIn(Wire):
    reference: Reference
    category: Name
    factors: dict[Name, Unit]
class Ranked(Wire):
    action: Name
    probability: Unit
    distance: float
class Score(Wire):
    receipt_id: UUID
    action: Name
    ranked: list[Ranked]
    confidence: Unit
    category: Name
    tier: Literal["SHADOW","PROPOSE","ACT"]
    revision: int
class VerifyIn(Wire):
    receipt_id: UUID
    evidence_id: Name
    observed_at: AwareDatetime
    executed_action: Name
class Gate(Wire):
    category: Name
    verified: int
    alpha: Unit
    q: Unit | None
    signal: float
    theta: float | None
    status: Literal["OPEN","CLOSED"]
class GateView(Wire):
    revision: int
    categories: list[Gate]
class Verification(Wire):
    receipt_id: UUID
    evidence_id: Name
    verdict: Verdict
    resolved_action: Name | None
    gate: Gate
    learned: bool
    revision: int
class Jev(Wire):
    scored: int
    paired: int
    coverage: Unit | None
    cold_accuracy: Unit | None
    learned_accuracy: Unit | None
    delta: float | None
    catchup_n: int | None
class LedgerEntry(Wire):
    reference_id: Opaque
    reference_tags: list[Opaque] = Field(max_length=5)
    factors: list[Unit] | None = None
    event_id: UUID
    at: AwareDatetime
    kind: Literal["score","verification"]
    data: Score | Verification
class PageQuery(Wire):
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = None
T = TypeVar("T")
class Page(Wire, Generic[T]):
    items: list[T]
    next_cursor: str | None
SpacePage = Page[Space]
LedgerPage = Page[LedgerEntry]
class Choice(Wire):
    type: Literal["choice"]
    options: list[Name]
class CompatIn(Wire):
    space_id: UUID
    state: Json[ScoreIn]
    questions: dict[Name, Choice]
class CompatOut(Wire):
    answers: dict[str, Ranked]
    jm: Score
class Usage(Wire):
    month: date
    plan: PlanName
    scored: int
    verified: int
    quota: int | None
    accrued_usd: str
class HookIn(Wire):
    url: HttpUrl
    events: set[Verdict] = Field(min_length=1)
class HookPatch(Wire):
    active: bool
class Hook(Wire):
    id: UUID
    url: HttpUrl
    events: set[Verdict]
    active: bool
class HookCreated(Hook):
    signing_secret: str
HookPage = Page[Hook]
class Health(Wire):
    status: Literal["ok","unavailable"]
    version: str
class Error(Wire):
    code: str
    message: str
    request_id: UUID
```

**Validation and responses.** Reject blank/duplicate axis names, reserved ambiguity, mismatched prior length, boolean or nonfinite factors, missing/unknown keys, unknown category/action or unregistered oracle policy before writing. A missing prior initializes every coordinate to 0.5. Sort ties by configured action order. Enforce a 64 KiB request limit (413). Score and compat return a receipt to the same tenant; require one stable score request UUID across network retries. Ledger keyset watermarks use server commit timestamps assigned after acquiring the space lock. Grab the upper watermark under the same lock; exclude later writes from subsequent pages. Standard JSON Error for 400 bad cursor/signature, 401 missing/invalid/revoked key, 402 quota or inactive paid service, 403 role/feature, 404 absent or foreign resource, 409 contradictory replay, 422 invalid typed request, 429 short-term rate limit (Retry-After seconds), and 503 unavailable dependency. A health 503 uses Health. Never echo raw state, tokens or evidence. Page cursors bind scope, filters and last sort key with HMAC. Space and hook lists order by UUID, ledger by ascending (at,event_id,kind), using the corresponding per-source indices and a stable upper watermark.

**Decision reference.** A native scheduling request carries `"reference":{"reference_id":"svc-apt-2024-03-15-001","reference_tags":["dealer_15000","routine"]}`, its configured category and named normalized factors. The space is the URL parameter and JM chooses the recommended action. Both native and compat reject the legacy freeform context, unrecognized fields, invalid references and PII with 422 before charging. The reference joins later evidence to the decision. Verify reads it from the receipt, so a caller cannot change it by sending a new reference. Every ledger event returns reference_id and reference_tags. Populate factors only on standard score ledger entries. Serialize each ledger entry with absent optional fields excluded so a ZDR ledger never emits a factors key. Preserve nullable fields inside the saved gate and JEV responses.

**Scoring.** Pass the category index and a float64 vector in declared factor order to GAE. Sort the returned probabilities descending with stable configured order, attaching corresponding distances. Record live and cold actions on the same inputs before any future outcomes. Score never updates the prior or geometry. Confidence is a model score. It carries no guarantee of calibration.

**Conservation policy for the hosted pilot.** Per category, use the most recent 100 issued scores ordered by (scored_at,receipt_id), including the current candidate verdict where it belongs. V is the number with mature CONFIRM/OVERRIDE outcomes, α = V / number issued in this window, q = confirmed recommendations / V. These count-based service inputs are versioned policy choices. At V=0, return CLOSED, q=null, signal=0, theta=null. Otherwise calculate θ_min with GAE and pass α,q,V,θ_min to check_conservation. OPEN requires V≥20 and check.passed (α·q·V ≥ θ_min). All finalized labels in the window count, including held labels. An observation outside the window still appears in the ledger and JEV denominator. Never apply a delayed label outside this window to geometry. For autonomy use the two-sided 95% Wilson lower endpoint (z=1.96) of verified agreement: SHADOW when CLOSED or below 0.70, PROPOSE otherwise. ACT additionally requires an operator-enabled space (config.admin_act_enabled, set only by admin CLI and default false), ≥80 verified and lower bound ≥0.90; launch defaults to human approval. 

**Verification transaction.** Before launching a domain, the operator registers its trusted customer-side adapter version and envelope verification key. For the private fixture, accept only preloaded case snapshots; require the sandbox to use distinct keys and storage. A new evidence ID identifies a later snapshot after an abstention. A transient source-read error returns 503 and rolls back. The verifier supplies the action actually taken and an immutable evidence reference. The operator verifies a signed, minimized envelope from the customer-side adapter bound to the same tenant and reference_id, enforce score time ≤ observation time ≤ now, and honor the policy’s observation/recurrence horizon. The customer-side CEL EventLogOracle.observe(case_id, decision_time, recommended_strategy, now) reads as-of snapshots; map only supported CEL actions. Pending/review/immature/ambiguous evidence yields NO_LABEL. For a mature successful action require that it matches the executed action. Matching the recommendation is CONFIRM; a different verified successful action is OVERRIDE. The manual-attestation adapter verifies a signed reviewer record keyed by evidence ID with case, executed and successful action, timestamp and an opaque verifier identity. Acquire consistent locks, recheck evidence digest, return the original verification on identical replay; a changed or second final judgment is 409. OPEN plus a final in-window label permits update; hold otherwise. Read standard-mode factors from the parent decision. For ZDR use the transient commitment-checked vector described above. Retain chosen indices, confidence and the immutable verification response. Increment space revision once per admitted update and commit outbox entries atomically. For standard mode restore from the prior and admitted updates in revision order or a replay-validated cache. For ZDR restore the authenticated full runtime checkpoint at the latest committed revision. Closed gates permit new observations and reads.

```python
import numpy as np
from gae.profile_scorer import ProfileScorer
from gae.calibration import check_conservation, compute_theta_min

def build_scorer(config: SpaceCreate) -> ProfileScorer:
    shape = (len(config.categories), len(config.actions), len(config.factors))
    mu = (np.full(shape, 0.5) if config.prior is None
          else np.asarray(config.prior, dtype=np.float64).reshape(shape, order="C"))
    return ProfileScorer(mu=mu, categories=config.categories, actions=config.actions,
                         factors=config.factors, eta_override=0.01, auto_pause_on_amber=False)

def admit(alpha: float, q: float, verified: int) -> bool:
    return verified >= 20 and check_conservation(
        alpha, q, verified, compute_theta_min(alpha, verified)).passed
```

After admission call `scorer.update(x, category_index=c, action_index=chosen, correct=chosen == resolved, gt_action_index=resolved, confidence=score.confidence)`. Score with `scorer.score(x, category_index=c)`. Keep constructor settings/version fixed on replay.

**Compat.** This is a bounded demo adapter. Accept exactly one named Choice with options matching the configured action order. Accept state only as a serialized ScoreIn validated by Pydantic Json[ScoreIn]. A client-side adapter converts prose into factors before sending a request. Validate against the tenant's space, call the same score transaction once and return the top Ranked object under the question name plus the full JM receipt. Reject prose, Noul, Score, mismatched options and multiple questions with 422. Production customers can run an upstream classifier and an explicitly versioned feature extractor on their side.

**JEV and ledger.** For the space’s lifetime compute paired agreement with the same final verified action, using the live and frozen-prior suggestions recorded at issuance. Report numerator/denominator via scored, paired, coverage=paired/scored and paired accuracies. Delta is learned minus cold; use null for undefined denominators. The free report exposes this aggregate only. Catchup_n is null until a pre-registered longitudinal comparison exists. A caller can read receipts via score/verify on all plans. Detailed ledger reads union immutable scores with each observation and its saved gate. A receipt describes a recommendation and observed outcome, without establishing causal savings.

### Week-by-week execution

The weekly counts include 120 base cases and 57 additional safety cases across both products. Run legacy regressions separately. Days are engineering weekdays. Run the eight base prompts in order. Interleave the safety prompts using their stated dependencies. Within JM-SAFE-3, make the validator available to JM-SAFE-1 in W1 and finish the audit chain in W2.

| Week | Daily delivery sequence (days 1 through 5) | New tests | Cumulative gate |
| --- | --- | ---: | ---: |
| W1 | Isolated scaffold and dependency lock → priors/score → key-scoped in-process fixture → verify/gate → deterministic replay on fixture plus reference validation (JM-SAFE-1) | 48 | 48 |
| W2 | Typed compat → Alembic and private DB → tenant keys and spaces → atomic persistence/quota → two-replica concurrency and restore plus PII/audit and ZDR (JM-SAFE-3, JM-SAFE-2) | 56 | 104 |
| W3 | Paddle sandbox tenant → usage outbox → signed lifecycle events → tier transitions → month-end charge and invoice reconciliation plus shared wheel extraction (JM-SAFE-4) | 20 | 124 |
| W4 | Paired JEV → cursor ledger → encrypted subscriptions → retry worker → signed callback redelivery plus DLJ preprocessing (DLJ-SAFE-1) | 35 | 159 |
| W5 | Example and API reference → free report walkthrough → deployment rehearsal → monitoring and backup restore → private partner signoff plus DLJ project consent and TTL (DLJ-SAFE-2) | 13 | 172 |
| W6 | Vercel adapter → consumer contract tests → capacity run → billing reconciliation and rollback drill → launch decision plus DLJ-SAFE-3 deletion/restore sweep | 5 | 177 |

### Base Codex sequence (8 prompts, plus 7 safety prompts below)

Read the repository session state before each prompt, run strict mypy and the cumulative new suite, append exact counts, commit identifiers and open gates. No production credential or deployment is required for a local gate.

| Prompt | Model | Scope, files and acceptance | New |
| --- | --- | --- | ---: |
| JM-1a | Spark/high | Build hosted package, config, models, health/spaces/score router shells and GAE adapter. Define the nested reference with JM-SAFE-1. Check score ordering, shape, invalid inputs, readiness, cold parity and import isolation. | 20 |
| JM-1b | Spark/high | Implement scoring/oracle.py and gate.py plus verify/gate routes. Exercise candidate admission, held labels, mature overrides, NO_LABEL then mature, revision and replay parity. | 20 |
| JM-2 | Spark/medium | Implement routers/compat.py and test_compat.py; reject unsupported text/questions and match native score, quota and replay. | 10 |
| JM-3 | Spark/high | Implement storage, base migrations 001–004 and the 005 upgrade fixture (reference_id, reference_tags, tenant zdr), auth, admin invite/key CLI, spaces listing, tier snapshot and shared limiter. Two concurrent connections must respect isolation, deduplication and quota; migrate blank and prior staging DBs. | 25 |
| JM-4 | Spark/high | Implement billing/paddle.py with paddle-python-sdk, authenticated Paddle Checkout, signed webhooks, usage/billing routers and the month-close worker. Append signed-event operation metadata to the tenant audit chain in the same transaction. Test Explorer quota, verified activation, Builder and both Volume rates, cent carry, tier changes, late/duplicate events and a lost charge response. Reconcile one sandbox invoice to its receipts before enabling paid traffic. | 15 |
| JM-5 | Spark/high | Implement JEV, ledger and webhook routers and delivery worker. Test empty/paired JEV, authenticated pagination, encrypted secret, redelivery, hostile destinations, archive and rotation. | 20 |
| JM-6 | Spark/medium | Write docs/api.md, runbook, health probes, telemetry, deployment and restore tests. Validate the free report and receipts in staging. | 5 |
| JM-7 | Spark/medium | Ship adapters/vercel with five executable consumer tests. Require clean API contract and test invoice, restore, monitoring and capacity gates before opening paid traffic. | 5 |

Base verification totals 115 Python cases and 5 adapter cases. The combined release estimate is 177 after the safety gates. Credit use depends on the execution environment. Python SDK, LangGraph, dashboard integration and OTEL export follow launch.

## § Data-Safety Execution Plan

Run the following seven prompts alongside the base JM sequence. Read session state and the two product contracts before each prompt. Apply migrations only to an isolated test database, run strict mypy on changed Python and record actual tests and open items in session state. Estimated cases are additional to the base 120.

### Prompt JM-SAFE-1: Reference Field + Validation (Spark/medium)

W1, with JM-1a before JM-1b. Define hosted models and exercise the native/compat, verification and ledger projections against fixture adapters. JM-2, JM-3 and JM-5 must rerun those contract tests against their real routes and storage. Bind verification to the original reference. Reject freeform context, extra nested keys, six tags, overlength IDs and PII with sanitized 422s. Preserve idempotent retries. Test exactly 64 characters and five tags, retrieval through the ledger and cross-tenant denial. Gate on wire-contract parity and strict mypy. Estimate 30 LOC and 8 tests.

### Prompt JM-SAFE-2: ZDR Mode (Spark/medium)

W2, after JM-3's storage layer and the shared validation primitives in JM-SAFE-3. Implement operator tenant creation, migration, nullable decision factors, conditional ledger serialization and the ZDR checkpoint/verification path above. Use the customer-held score-time vector for admitted updates. Inspect SQL rows, receipt JSON, queue contents and error output for a seeded vector. Exercise lost acknowledgments, mismatched and unavailable resupply, concurrency and next-update parity after restart. Compare gate/JEV against standard mode. Gate on a database-level rejection of a ZDR row containing factors and strict mypy. Estimate 40 LOC for the policy switch and 6 tests. Checkpoint integration effort must be re-estimated if the pinned scorer needs a new state adapter.

### Prompt JM-SAFE-3: PII Validator + Audit Chain (Spark/high)

Start in W1 with JM-SAFE-1 and finish in W2 before enabling JM-SAFE-2. Build the shared validator and audit primitives locally in JM. Exercise email, SSN, phone and Luhn-confirmed card patterns, Unicode normalization, false positives on offsets and dates, malformed/nested metadata, sanitized diagnostics, concurrent chain append, tamper detection and rollback. Wire the validator into both score paths and control-plane names. Gate on safe errors, integrity fixtures and strict mypy. Estimate 120 LOC and 15 tests.

### Prompt JM-SAFE-4: dakshineshwari-common Extraction (Spark/medium)

W3 after JM-4's Paddle adapter and JM-SAFE-1–3. Package all five modules as a private wheel with explicit imports, version lock and product-specific adapters. Use an isolated install to exercise JM and DLJ consumers with distinct stores and secrets. Check that DLJ's fixed Starter price and JM's per-score usage remain separate. Gate on five integration tests, existing billing/auth regressions and strict mypy. Extraction moves existing code and adds approximately 0 net implementation LOC.

### Prompt DLJ-SAFE-1: Upload Preprocessor (Spark/high)

W4 after the shared wheel gate. Implement the three functions and allowlist in the DLJ safety design. Apply them to bounded report intake, project batch/single import and connector writes before any persistence. Use tenant-scoped digests and collision-safe display aliases. Exercise nested content, disguised PII, aliases, invalid scalar forms, atomic rejection and disk-spool/log inspection. Gate on 15 preprocessing tests and strict mypy. Estimate 200 LOC. [DLJ ingestion contract](dlj-design.md)

### Prompt DLJ-SAFE-2: Content Mode + Consent (Spark/medium)

W4–W5 after DLJ-SAFE-1. Migrate the project backing table, version owner consent, implement TTL/withdrawal, protect legacy readers and enable content only on authorized paths. Preserve metadata-only reports. Attach the two-product DPA and test stripped, opt-in and deployment-gated self-hosted modes, replays, expiry and restore. Gate on 8 policy/integration tests and strict mypy. Estimate 80 LOC for the mode and consent path.

### Prompt DLJ-SAFE-3: Integration + Sweep (Astra/high)

W6 after the six implementation gates. Trace a canary through the actual browser upload, reports (JSON, HTML, PDF), Label Studio connector, API exports, storage, retries, logs and deletion on restored backups. Compare agreement and geometry from stripped and permitted opt-in fixtures. Verify tenant isolation, no-egress enterprise configuration and the two deletion deadlines. Run both full suites, migration rehearsals, strict mypy and the frontend checks. Gate on observed results and reconciled deletion evidence. Verification only, approximately 0 new LOC or new counted tests.

**Budget.** The seven prompt estimates total **470 implementation LOC and 57 new cases** (8 + 6 + 15 + 5 + 15 + 8 + 0). The wider delivery estimate is **770 LOC**: 70 for JM reference/ZDR, 330 for the five shared modules, 200 for preprocessing and 170 for DLJ integration including consent and tests. The 300-line difference comprises 210 lines of auth/tenant/billing primitives developed in base JM tasks and 90 lines of DLJ integration/test scaffolding. The 120 validator/audit and 80 consent lines are already included. Re-estimate after the checkpoint and upload-path spikes.

### Deployment and billing operations

**Railway settings.** Select the dedicated hosted project, environment and service; set source root to `/hosted`. Use its Dockerfile with a non-root runtime. API start command: `sh -c 'exec uvicorn jm_hosted.main:app --host 0.0.0.0 --port "$PORT"'`. Pre-deploy command on the API service: `alembic -c alembic.ini upgrade head`. Health path /health, timeout 120s. Worker command: `python -m jm_hosted.worker`, one replica, restart on failure, no HTTP domain. Run only one release migration at a time using a PostgreSQL advisory lock. Prefer expand/contract migrations and roll the app back against the compatible schema. New services use Railway service settings or supported infrastructure-as-code. The root DLJ railway.toml remains scoped to its existing service. Legacy TOML equivalents are build.builder=DOCKERFILE, deploy.preDeployCommand, deploy.startCommand, deploy.healthcheckPath and deploy.healthcheckTimeout; no service.internalPort setting. Verify the effective config in staging. [Railway configuration reference](https://docs.railway.com/config-as-code/reference)

**Runtime configuration.** API and worker share DATABASE_URL (private asyncpg DSN), JM_ENV, JM_VERSION, KEY_PEPPER, CURSOR_SIGNING_KEY, HOOK_ENCRYPTION_KEY (versioned 32-byte encryption key) and PUBLIC_BASE_URL. Railway secrets are `PADDLE_API_KEY` and `PADDLE_WEBHOOK_SECRET` (the notification destination secret). Set `PADDLE_ENVIRONMENT` to sandbox or production and supply `PADDLE_FREE_PRICE_ID`, `PADDLE_PRO_PRICE_ID`, and `PADDLE_SCALE_PRICE_ID` for the flat monthly subscriptions. Decisions are blocked at each plan limit; no usage charges are submitted. Configure the approved checkout domain/default payment link with the matching public PADDLE_CLIENT_TOKEN for Paddle.js. Keep the API key server-side. Sandbox and live have separate keys, IDs and notification destinations. Require PORT on the Railway API. CORS_ORIGINS defaults to an empty HTTPS allowlist and LOG_LEVEL to INFO. Alembic env.py reads DATABASE_URL and uses an async engine with run_sync. Configure the tenant oracle verification key and scoped outcome-envelope transport. Raw source credentials stay at the customer. Provision versioned request/checkpoint MAC keys independently of the API-key pepper. Reject missing configuration at startup, redact logs and rotate credentials with an overlap window. [Python SDK](https://developer.paddle.com/sdks/libraries/python/) · [Sandbox](https://developer.paddle.com/sdks/sandbox/)

**Signup and changes.** An authenticated operator verifies email ownership, calls POST /v1/tenants with the selected zdr setting, creates the Explorer billing period and displays the random 256-bit owner key once. Store HMAC-SHA256(key,KEY_PEPPER). The admin CLI issues and revokes role keys. Landing-page signup requests an invite. For a paid upgrade, persist the owner-approved checkout intent and customer binding, create a Paddle transaction for the base price and pass its ID to checkout. Activate Builder only after a signed active subscription matches the intended transaction, customer and price. Start charging on subsequent scores. The JM-4 sandbox gate must demonstrate saved payment details on the zero-base checkout and collection of the first usage-only bill. Volume requires opt-in and either a signed 10K/day commitment or 300K scores in the last complete 30-day period. The owner requests Builder, Volume, full analytics or Explorer changes through JM. Persist the approved plan and effective UTC month boundary. A downgrade to Explorer keeps one owner-designated writable space. Freeze the effective rate on each paid receipt. Past-due accounts receive 402 for new scores and retain reads and verification. Enterprise terms remain operator-managed. Open authenticated Paddle portal sessions for invoices, payment details and cancellation. Portal plan switching requires product collections and early access and cannot enforce JM's Volume qualification. [Checkout](https://developer.paddle.com/build/transactions/pass-transaction-checkout/) · [Customer portal](https://developer.paddle.com/build/subscriptions/customer-portal-upgrades-downgrades/)

**Metering and reconciliation.** Each paid score writes one immutable usage row in its receipt transaction. Sum exact USD decimals across the tenant's closed UTC month, including Builder $0.005, Volume $0.001 and Volume full $0.004 per score. Usage.accrued_usd includes delivered rows. Under the tenant lock, seal one billing batch per month in chronological order. Add the prior fractional-cent carry, bill whole cents and persist the remainder. For example, 1,000 Builder decisions produce a single $5 usage line. Zero usage generates no charge. Carry sub-cent amounts forward and waive the residual fraction on final closure. Retain receipts for reconciliation and route offline Enterprise contracts to manual invoicing.

For a collectible batch, use the SDK to submit one non-recurring inline price against the usage product, quantity 1, USD unit_price.amount in whole cents, with the batch ID in its description. Use POST /subscriptions/{subscription_id}/charge with effective_from set to immediately. Record the Paddle transaction ID from the associated signed transaction event after matching the subscription and batch line item. Compare the invoice's usage subtotal before tax to the sealed batch. After a timeout or lost reply, quarantine the batch and match the subscription, batch ID and amount against provider transactions before retrying. Defer whole-cent batches below the provider minimum, retaining the outstanding balance for the next collectible bill. For cancellation, reconcile open batches and arrange a final payable invoice or record an explicit write-off. The launch gate includes small-ticket pricing and the final-bill path. Paddle's native metering beta uses prepaid allowances. JM meters locally to preserve monthly postpaid terms. [One-time subscription charges](https://developer.paddle.com/build/subscriptions/bill-add-one-time-charge/) · [Custom subscription charges](https://developer.paddle.com/changelog/2023/bill-custom-items-one-time-subscription-charge/) · [Native usage billing](https://developer.paddle.com/build/usage-based-billing/)

**Billing webhooks.** Verify Paddle-Signature against the raw request bytes with the SDK verifier and timestamp check. Reject invalid signatures with 400. Persist verified events under their event_id and acknowledge with HTTP 200 within five seconds, including committed duplicates. Process asynchronously. Use subscription.activated, subscription.updated, subscription.past_due and subscription.canceled for access changes. Use transaction.completed, transaction.payment_failed and transaction.past_due for settlement and dunning. Compare occurred_at per provider object and reconcile stale or conflicting state against Paddle. A checkout redirect grants no access. [Webhook delivery](https://developer.paddle.com/webhooks/about/respond-to-webhooks/) · [Signature verification](https://developer.paddle.com/webhooks/about/signature-verification/) · [Subscription lifecycle](https://developer.paddle.com/build/subscriptions/provision-access-webhooks/)

**Rate limits and monitoring.** Atomic PostgreSQL fixed-minute windows per authenticated key: Explorer 60 requests/minute, Builder 600, Volume 3,000, Enterprise contract (default 3,000). Count successful and rejected authenticated requests; expire window rows after two minutes. Exempt readiness and signed billing callbacks. Limit ingress for invalid credentials separately at the edge. Quota is per tenant across all keys. Return 429 until next minute, 402 on score 1,001 for Explorer. Emit counts/latencies by endpoint, tier and status, gate changes, oldest queued job, verification coverage and provider reconciliation differences. Omit factors, receipt payloads and keys from telemetry.

**Delivery and incident response.** Each webhook sends a stable event ID, timestamp and HMAC-SHA256 of timestamp + "." + raw body. HookPatch toggles active. To change URL or event mask, create a replacement and archive the old hook. Return signing secret once; rotate by creating a replacement and disabling the prior hook. HTTPS only, validate resolved public destinations at connection time, block private/link-local addresses, disable redirects, enforce five-second timeout. Worker claims leased rows; 2xx succeeds, 408/429/5xx or timeout retries after 1m, 5m, 30m, 2h and 12h, then dead-letter. Disable stops pending sends. Soft delete preserves audit FKs. On-call pages after three failed external one-minute probes, 5xx >2% for 5 min (≥100 requests), or oldest due job >15 min. Notify tenant owner when 429s exceed 5% for 10 min. Alert oracle owner when every previously open category closes for 30 min with ≥20 new labels. Continue scoring the last committed model, keep receipts and hold updates. Restore DB in staging weekly, target RPO ≤24h and RTO ≤4h, reconcile outboxes before enabling writes.

**Legacy TOML translation.** This example documents the API settings for an existing Railway service that still reads TOML. Configure replicas and the separate worker in service settings. The deployment gate compares the effective settings with these values.

```toml
[build]
builder = "DOCKERFILE"
dockerfilePath = "Dockerfile"

[deploy]
preDeployCommand = "alembic -c alembic.ini upgrade head"
startCommand = "sh -c 'exec uvicorn jm_hosted.main:app --host 0.0.0.0 --port $PORT'"
healthcheckPath = "/health"
healthcheckTimeout = 120
restartPolicyType = "ON_FAILURE"
```

### Verification ladder

From hosted/, install the locked environment; run `python -m pytest tests -q`, `python -m mypy --strict jm_hosted`, and the Vercel package tests. Compare the existing DLJ regression suite and frozen assets against their pre-change baseline. In staging run two API replicas against one migrated database, submit an identical score concurrently through both, verify exactly one billable receipt and replay a held then admitted standard example. Restore a ZDR checkpoint and verify next-update parity using customer-resupplied factors. Restore to a fresh DB, compare tensor, counters and next update, exercise an actual signed sandbox invoice and a callback receiver. Public release additionally requires TLS, uptime probe, backup drill and measured end-to-end latency. Capture redacted evidence in session state.

### What already exists

| Component | Verified source | Work for this service |
| --- | --- | --- |
| ProfileScorer and calibration | graph-attention-engine==0.8.0, gae.profile_scorer and gae.calibration | Wrap typed vector/index calls, service-specific gate and replay. |
| EventLogOracle | gae_celonis.oracle, exported from gae_celonis | Install the pinned adapter in the customer-side P2P worker and return a signed, bounded outcome envelope. Other domains implement the same evidence contract. |
| DLJ Railway, auth and billing patterns | Repository root railway.toml, auth.py and billing.py | Reuse DLJ’s Paddle checkout and webhook patterns. Keep the two databases, credentials and customer bindings separate. See the [DLJ production migration note](dlj_product_design_v1.md#dlj-paddle-cutover). |
| Hosting, DNS and provider accounts | Staging release checklist | Verify ownership, TLS, restore and live-mode billing configuration before enabling paid traffic. |

### Revenue milestones

| Week | Milestone | Monthly external gross revenue target | Downside case |
| --- | --- | ---: | ---: |
| W1 | Internal fixture demo and partner discovery | $0 | $0 |
| W3 | Private Explorer signup and billing sandbox | $0 | $0 |
| W6 | Launch conditional on engineering and payment gates | $0 | $0 |
| W10 | DLJ internal adoption, seek first external pilot | $99 | $0 |
| W12 | First external Builder cohorts | $500 | $0 |
| W16 | Three paying Builders targeted | $2,000 | $0 |
| W24 | First Enterprise contract targeted | $5,000+ | $0 |

These are scenarios, not booked revenue. Track external paid scores and realized price separately from free traffic, pipeline, and transfers between products. $500 requires 100K monthly Builder scores; $2,000 requires 400K at that rate.

## Go-to-market channels

### Three GTM channels

**1. Developer self-serve:** Sign up, get an API key, define a decision space, start scoring. Free tier → Builder. The DLJ playbook.

**2. Partnership integrations:** Celonis (oracle for P2P), Weaviate (learned search routing), LangSmith (judgment memory for agent evaluation). Each partner's adapter is a pre-built decision space + domain-specific oracle.

**3. Enterprise direct:** Start with a customer whose procurement or data-ops team can link observable outcomes to decisions. Dedicated deployment and commercial terms are contract options.

## Competitive strategy — the layer above

Use the customer's existing classifier for initial triage. Earn the additional integration by showing what happened to the recommendation after execution.

### 1. Sidecar architecture — keep Jev, add jm-service

Jev or another classifier can process freeform text. JM scores measured factors for a named category. Choose the high-consequence branch before issuing a JM receipt. Persist the receipt with the business action and send evidence when the observation window matures.

```python
def triage(classifier, jm, ticket, space_id, score_input, request_key):
    upstream = classifier(ticket)
    if upstream["severity"] < 2:
        return upstream["action"], None
    scored = jm.score(space_id, score_input, idempotency_key=request_key)
    return scored.action, scored.receipt_id
```

Here classifier and jm are application adapters. The trusted verifier independently links receipt, executed action and event evidence. A rejected suggestion counts as an override only when the alternative action has a verified successful outcome.

### 2. Keep Jev. Add judgment memory.

The adoption question is what a wrong decision costs the customer. Measure how often the sidecar can verify the eventual outcome and how its recorded recommendations compare to the cold policy. Any customer claim about dollar savings needs their own cost model.

### 3. Domain oracles are the product

The scorer is shared. The domain-specific work is deciding which observable events establish an outcome, when the window closes and when to abstain.

| Domain oracle | Outcome signal | Evidence and release status |
| --- | --- | --- |
| P2P Procurement | Resolution held, rework and 30-day recurrence | Public BPI 2019 replay: 5,000 cases, 3,279 automatically classified as confirm/override (65.58%). Separate 450-case P2P scenario: 177 verified (39.3% coverage after filtering). Display seed 12 reached 76.7% best checkpoint accuracy, 72.7% final on 150 holdouts. Holdout-selected peak is descriptive. |
| Search Routing | Adjudicated relevance; clicks, dwell and reformulation are candidate proxies | Procurement priors: +9.3 nDCG over fixed .75 (zero training, 81 queries). ESCI 5K: +1.66 nDCG learned vs fixed .75 (5,000 e-commerce queries, discovery intent drives lift). NFCorpus: +0.33 (flat). DBpedia: -1.95, CQADupStack: -2.25 (fixed wins on factoid/Q&A). Operating envelope: learning helps where query intent varies per tenant; fixed is optimal on flat surfaces. GAE 0.8.0 pinned. |
| Label Quality | Reviewer agreement, flips and boundary stability | DLJ workflow exists. Use independently adjudicated labels before enabling automated verification. |
| O2C / Order-to-Cash | Payments, disputes and credit notes | Proposed oracle. Transfer results in a fixture do not validate outcome labels. |
| Trading | Matured thesis outcomes, drawdown and exit evidence | Prototype evidence only. Require a time-separated evaluation before activation. |

[Public replay results](../../../copilot-sdk/integrations/gae-celonis/tools/bpi_replay_results.json) · [Scenario and checkpoint results](../../../copilot-sdk/integrations/gae-celonis/tools/numbers.json) · [Weaviate evaluation](../../../copilot-sdk/integrations/gae-weaviate/examples/data/numbers.json)

### 4. JEV measurement as the free hook

The summary report is free on Explorer, alongside the normal verified learning loop. Show the counted cases, coverage, cold accuracy, learned accuracy and paired delta. Sparse or missing labels leave some fields null. Never extrapolate recoverable losses from an unobserved alternative.

### 5. Measure the cost of rebuilding history

Count mature outcomes per category and chart paired agreement against the frozen prior. An estimated catch-up distance requires an independently measured learning curve on comparable cohorts. Until then show the observed history count and return null for catchup_n.

## Winning integrations — where the oracle already exists

Prioritize integrations with stable case IDs, actions, timestamped events and a reviewer who can audit a sample. Only mature, validated signals can become automatic labels.

### Tier 1 — Flywheel integrations (built-in oracle)

| Integration | Decision | Natural oracle | Volume | Why it wins |
| --- | --- | --- | --- | --- |
| LangChain / LangGraph router | Tool or workflow | Accepted result, execution success, retries | Pilot estimate: millions/day | High-volume candidate; sample disagreements and link to final outcomes. |
| Celonis Process Connector | P2P/O2C exception handling | Resolution, rework, recurrence | Pilot estimate: 1K–50K/month | Existing P2P replay and integration shorten pilot setup. |
| Weaviate search routing | Hybrid weight | Adjudicated relevance, then validate behavioral proxies | Pilot estimate: 10K–1M/day | The existing integration supplies retrieval and reproducible evaluations. |
| MCP hosts | Tool or approach | Verified task completion and user acceptance | Workload-dependent | Instrument one bounded workflow before expanding. |

**The flywheel:** link decisions to observable outcomes, validate the oracle, admit qualified updates, and measure the next cohort. Budget for abstentions and human review.

### Tier 2 — Enterprise accelerants (oracle from existing systems)

| Integration | Decision | Natural oracle | Buyer |
| --- | --- | --- | --- |
| Datadog / PagerDuty | Alert triage | Resolution, recurrence, escalation and MTTR | DevOps / SRE teams |
| Jira / Linear | Ticket routing: which team, priority, category | Resolution time · Reopen rate · CSAT · Reassignment count | Support teams — 100s of routing decisions/day |
| Salesforce | Deal scoring: pursue, nurture, disqualify | Deal closed · Close price vs forecast · Time-to-close · Lost reason | Sales ops — pipeline accuracy = revenue |
| Labelbox / Scale AI | Label quality: accept, flag, relabel, escalate | Reviewer agreement, flips and consensus | ML teams with an adjudicated quality sample |
| Coupa / SAP Ariba | Procurement decisions beyond P2P exceptions | Supplier performance · Contract compliance · Savings realized | Procurement — extends the Celonis story |

### Tier 3 — Ecosystem infrastructure (required, not differentiating)

| Integration | Purpose | Effort |
| --- | --- | --- |
| Vercel AI SDK provider | Route selected high-consequence decisions through the native JM contract. | 200 LOC estimate |
| OpenTelemetry exporter | Export opt-in operational timings and status only to the customer's collector. Exclude decision attributes and payloads. | 300 LOC estimate |
| Postgres extension (pg-jm) | Score inside SQL. Oracle = trigger on outcome table. Appeals to data engineers who don't want an external API. | 500 LOC |
| n8n / Zapier nodes | No-code users define decision spaces and wire oracles through workflow tools. | 400 LOC |
| HuggingFace Spaces demo | Interactive try-before-you-buy. Like the RGI demo (abanerji-rgi-demo-v2.hf.space). | 1 day |

### Integration priority — the first 90 days

| Week | Integration | Why now |
| --- | --- | --- |
| Week 7 | Celonis Process Connector | First post-launch partner pilot; Vercel provider shipped in W6. |
| Week 8 | LangChain / LangGraph adapter | Developer volume play. Volume tier ($0.001) makes agent routing viable. Rides existing Jev ecosystem. |
| Week 9 | Weaviate search routing | Use the completed procurement and public benchmark runs to select a customer evaluation. |
| Week 10 | MCP server | Claude ecosystem momentum. Every Claude Code user becomes a potential tenant. Agent decisions verifiable. |
| Week 11 | OpenTelemetry exporter | Enterprise gate. Required before first enterprise deal closes. |
| Week 12 | Datadog / PagerDuty adapter | DataOps copilot use case. Alert triage oracle from incident lifecycle. High-value buyer. |

Prioritize Tier 1 in weeks 7–10. Schedule the Python SDK after the first partner validates the HTTP contract. OTEL export follows launch monitoring. Tier 2 adapters follow demand.

## Risks

| Risk | Mitigation |
| --- | --- |
| Oracle quality | For each domain and version require ≥500 independently adjudicated cases, entity/time-separated splits, a frozen holdout of ≥100 with ≥20 confirmations and ≥20 negatives. Publish coverage, false-confirm and false-override confusion counts, abstentions, and 95% Wilson intervals. Pilot targets: ≥70% accuracy on labeled holdout, ≥30% coverage and ≤5% false-confirm rate among proposed confirms. With inadequate support or a failed threshold, run in shadow and require human attestation. Withdraw automated verification on observed drift or broken event linkage. These are release criteria, not claims that existing fixtures passed. |
| Classifier vendors add feedback | Differentiate through portable receipts, auditable gates and domain validation; review competing features quarterly. |
| Builder price sensitivity | Offer Volume under the published threshold and compare total workflow cost on a measured pilot. |
| Ecosystem adoption | Ship the native sidecar first; make adapter investment contingent on partner usage. |
| Improving upstream accuracy | Measure residual errors and incremental paired value for each domain before selling automation. |
| Low initial volume | Budget for ongoing infrastructure and zero external revenue; monitor actual paid volume by tier. |
| Operational or provider outage | Use external probes, transaction-safe retries, restore drills, billing reconciliation and the on-call runbook. |

jm-service · Dakshineshwari LLC · December 2026  
Internal planning document · Not for external distribution
