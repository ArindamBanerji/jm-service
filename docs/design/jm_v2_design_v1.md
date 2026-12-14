# Judgment Memory v2 — Entity-Aware Decision Intelligence

*From scoring API to decision platform*

**JM v2 (product version). API remains /v1/ (fully backward compatible — no breaking changes).** Standalone routes use `/v1`, the combined deployment uses `/jm/v1`, and existing health routes retain their paths. `score(entity_id=...)` adds an input mode to the existing endpoint. Product releases 2.0 through 2.3 do not introduce a `/v2/` URL prefix. The release and acceptance criteria are in the [execution plan](jm_v2_execution_plan_v1.md).

## 1. Problem statement

JM v1 scores decisions. JM v2 understands the entities those decisions are about — and discovers which entity attributes predict outcomes. That discovery is a product objective with two distinct measurements. JM ranks movement on mapped factors. Held-out evaluation establishes whether those fields predict outcomes on a specified cohort.

A space can remember the subject of a decision across visits. An owner writes a typed fact such as a vehicle's odometer reading. A scorer supplies that vehicle's opaque JM ID and a case reference. JM issues a receipt recording exactly which revision, factor map and normalized values it used. Later verification learns only through the existing evidence resolver, oracle and conservation gate. A later odometer correction affects future receipts. It cannot rewrite the earlier decision.

The two pilot customers exercise different parts of the contract. ThetaRho can test longitudinal vitals and prior visit counts with synthetic patients. CDK can map scheduling to a customer and recall to a vehicle. Both keep source records and any identity crosswalk in their own systems. A feature map is a measurement specification. Clinical ranges, ROI, and improvements over the reported NHAMCS ceiling require separate evaluation. Sub-200 ms is a latency acceptance target. An outcome change after a new fact is possible, never guaranteed.

### 1.5 Why v2

In JM v1 the caller assembles context, extracts factors and normalizes them. JM scores the decision and learns when the caller verifies it. The published synthetic clinical evaluation reported **85.0%** with oracle-designed factors and **83.3%** through the warm-started hosted API. Those results concern four actions and 60 held-out synthetic cases. The structured-field NHAMCS experiment reported **48.1%** on a different, three-action physician-disposition task drawn from 1,000 visits. The gap makes factor quality a bottleneck worth testing. Differences in cohorts, labels and task difficulty prevent attributing that gap to the caller alone. [Evaluation source](../../../rgi-site/evals/index.html)

In JM v2 the caller sends allowed entity facts such as a vital reading, service history or odometer update. JM applies a versioned factor map to those facts, issues the score, then learns from verified outcomes. The caller updates the entity when a new fact arrives and verifies what happened. Importance identifies candidate fields. The final evaluation prompt tests their contribution against raw inputs on the same cases, including class-specific results.

The switching cost changes. In v1 a customer controls the inputs and can replace the scorer, although it must preserve or rebuild the learned geometry. In v2 a replacement must also reproduce the evolving entity state, its revision history and the evidence behind factor importance. The durable value is that all three can be interpreted together at the time a decision was made.

### 1.6 Upgrade Path for Existing Callers

Existing callers can keep `score(factors={...})` and `verify()` exactly as they are. To opt in within an eligible space:

1. Create each entity with its initial state in one `POST /entities`, using the space's declared field schema. A new installation can provision the field schema and map together before its first upload. A schema-only draft may accept declared facts while scoring remains raw.
2. Define the category/type `factor_map` once through `PUT /entity-config`, the space's separately versioned configuration resource. An undeclared field is rejected even while staging.
3. Switch selected categories to `score(entity_id=...)`; keep the remaining categories on raw factors in the same space. The SDK also exposes `score_entity`. Existing positional raw calls retain their signature and replay behavior.
4. Continue calling `verify()` on the receipt. JM records that observation on the entity timeline in the same transaction.

The v2.0 pilot enrolls an empty decision space. An existing caller can opt into a fresh space immediately. In-place enrollment of a space with a raw scoring history arrives with v2.1 epoch activation. That explicit operation preserves historic receipts, resets the gate for the new geometry and allows gradual category-by-category adoption. The product announcement precedes pilot enablement.

### What to take from GBrain

Garry Tan's GBrain represents each entity as a durable Markdown page indexed in PGLite or PostgreSQL. An agent can fetch its current synthesis, inspect the dated evidence behind it and add a scoped timeline entry or typed relationship through MCP. Local clients use stdio. Remote clients can use HTTPS with OAuth 2.1 scopes. JM adopts the distinction between current state and historical evidence through structured HTTP and SDK writes. Its decision receipt binds a score to a particular state revision. [GBrain README](https://github.com/garrytan/gbrain/blob/master/README.md) · [Compiled truth and timeline](https://github.com/garrytan/gbrain/blob/master/docs/guides/compiled-truth.md) · [MCP transports and permissions](https://github.com/garrytan/gbrain/blob/master/docs/mcp/DEPLOY.md)

GBrain's Dream workflow revisits stale pages, reconciles links and consolidates timeline entries. Its scheduled recipes and optional model-assisted synthesis have explicit provenance and access boundaries. JM's corresponding job computes allowlisted derived fields from the tenant's recorded events. None of the reviewed GBrain interfaces supplies JM's ordered per-category feature vector, executed-action verification, centroid update and conservation test. [Operational disciplines](https://github.com/garrytan/gbrain/blob/master/docs/guides/operational-disciplines.md) · [Scheduled maintenance](https://github.com/garrytan/gbrain/blob/master/docs/guides/cron-schedule.md)

JM v1 scores caller-supplied factors. JM v2 binds the score to an entity revision and a declared factor map. The consolidated product comparison and JM v3 positioning are in §20.

## 2. Hosted implementation reviewed

The paths below are relative to `hosted/jm_hosted/` unless otherwise stated. Wire fields, path parameters and columns are snake_case. The live package is `routers/`. Gate, evidence and scorer code is under the hosted `scoring/` directory. DLJ's product database and root `auth.py` are separate.

| Source | Current behavior and integration consequence |
|---|---|
| `db/models.py` | Core `Table` definitions with mapped wrappers. `uuid_type` is PostgreSQL `UUID(as_uuid=False)` / SQLite `String(36)`. `json_type` is JSONB / JSON. `timestamp` is timezone-aware. `spaces.id` is a UUID PK with `uq_space_scope(tenant_id,id)` and `deleted_at`. Decisions use UUID `receipt_id`, FK `space_id`, a composite tenant/space FK and unique `(space_id,request_key)`. Use UUIDs on the wire and canonical strings at repository boundaries. |
| `db/migrate.py`, `../migrations/env.py`, `../migrations/versions/019_hosted_operations.py` | Hosted Alembic head `019_hosted_operations` follows `018_tenant_admission`. 019 creates several objects in one revision. PostgreSQL locks before Alembic reads its head. When `JM_DB_SCHEMA=jm`, it sets the hosted search path and uses `jm.jm_alembic_version`. Unnamespaced deployments and SQLite use `alembic_version`. Readiness compares against `db.migrate.HEAD`. Root `db/migrate.py` manages DLJ only. |
| `models.py`, `routers/score.py`, `routers/verify.py`, `routers/compat.py` | Pydantic v2 `Wire(extra="forbid")`. Models are `ScoreIn`, `Score`, `VerifyIn`, `Verification`. UUID `Idempotency-Key` required for score. New score 201, replay 200, conflicting reuse 409. SystemOne embeds `Json[ScoreIn]`, delegates to native score and expects the original `Score`. Preserve that contract. |
| `storage/flows.py` | `score()` checks tenant/active space, builds a vector, checks replay, computes cold/live rankings off-loop and fences the insert, meter and audit. There are multiple replay branches including an insert conflict. `verify()` locks the space, resolves receipt-bound evidence, deduplicates, adjudicates, may update the checkpoint, inserts observation/ledger/outbox effects atomically. Integrate inside these transactions. |
| `scoring/scorer_wrapper.py`, `scoring/gate.py`, `scoring/evidence.py` | Hosted pins GAE 0.8.0. `vector()` maps exact named keys to finite `np.float64` in the space's order. `_gate_window` reads the latest 100 issued category receipts and joins final observations. `category_gate` requires at least 20 verified and GAE conservation. Wilson bounds determine autonomy. Reported and Ed25519-attested evidence remain distinct. `attested_only` requires a signature. Neither state nor Dream supplies an evidence signature. |
| `auth.py`, `middleware/auth.py`, `storage/postgres.py` | Production middleware resolves bearer, CIDR, principal, tenant, role, status and plan. It calls `rate_limit(key_id,...)`, whose database window is **per tenant** per UTC minute. Free/Pro/Scale are 60/600/3,000 requests. `Depends(tenant_id)` supplies identity and `require_role` checks capability. Every storage query still needs scope. `X-API-Key` demo identities and process dictionaries are development fixtures. |
| `billing/metering.py`, `billing/tiers.py` | `usage_snapshot` resolves period and entitlement. `initialize_month` performs the conditional counter write inside the receipt transaction. Current flat plans count scores and final verifications. The monthly decision limits are 10K/50K/250K. A score creates no separate per-call charge. |
| `routers/`, `main.py`, root `combined_app.py` | Spaces, gate, usage, Jev, ledger and webhooks illustrate role/scoped reads. Admin, auth, billing, register and health have distinct admission rules. Ledger uses a signed, scope-bound cursor. Admin log drain accepts up to 500 rows and 1 MiB via streamed body limits and `TypeAdapter`. There is no general entity batch-upsert endpoint. Register routes in both standalone `/v1` and combined `/jm/v1` before the DLJ catch-all. `routers/tenants.py` is not an automatic route discovery mechanism. |
| Errors and privacy | `HTTPException` usually yields `{"detail":"..."}`. Both apps redact request-validation failures to `{"detail":"Invalid request fields"}`. Middleware has 401/403/429 responses. Rate 429 has `Retry-After`; monthly decision exhaustion uses its own body and mounted upgrade URL. The `Error` class does not set a universal envelope. Preserve each existing response and raw ledger shape. |
| `storage/database_url.py`, `worker.py`, `scoring/evidence.py` | PostgreSQL API pool defaults to 20 + 5 overflow, worker 4 + 0, journal 2 + 0, each timeout 10 s. `JM_{API,WORKER,JOURNAL}_POOL_{SIZE,OVERFLOW,TIMEOUT}` override them. API size falls back to `DATABASE_POOL_SIZE`. Separate replay lock connection uses `NullPool`. Evidence already caches parsed registry and public keys (LRU 1 and 256). Fixture dictionaries/locks are not a production distributed cache. |
| `storage/erasure.py`, `storage/purge.py`, `purge.py`, `safety/audit.py` | Independent identity-pinned journal currently accepts a **tenant** UUID. Reverse-order tenant purge uses explicit predicates for indirectly owned tables. Restore replays even completed requests before API and worker admission. Audit is a tenant-locked hash chain with a named operation allowlist. New tables and journal kinds require explicit integration. |

Existing tenant-owned tables reviewed include tenants, API keys, spaces, rate windows, decisions, observations, ledger events, hook configs and deliveries, billing accounts, retired subscriptions, checkout intents, monthly usage, meter outbox, billing batches and audit operations. Other metadata owns public rate windows, global log entries, provider events and their bindings/watermarks, and journal admission. None is a general-purpose subject archive. [Hosted schema](../../hosted/jm_hosted/db/models.py) · [Receipt transactions](../../hosted/jm_hosted/storage/flows.py) · [Mount wiring](../../combined_app.py)

## 3. JM v2 schema upgrade

Reserve `020_jm_v2_schema`, down-revision `019_hosted_operations`. Recheck the live Alembic graph before claiming the number. Use frozen revision-local Alembic operations and `db/models.py` metadata, update `HEAD` and head assertions in `tests/test_operations.py` and `tests/test_space_lifecycle.py` under `hosted/`. Do not import a later mutable table definition into a historical revision. The SQL below is the PostgreSQL product-schema form inside the existing migration transaction. Generate IDs via Python `uuid4()` on both backends. No extension or server-generated UUID is needed.

**Dispatch baseline (10 December 2026).** Both Slot 1 sessions start from qualified JM commit `9567516eca`. It includes hosted migrations through 019 and the matching readiness, admission, journal and worker code. Alembic reports `019_hosted_operations` as the sole head. Confirm that head from a fresh checkout before branching. The first v2 revision still follows 019.

```sql
CREATE TABLE entities (
  id uuid PRIMARY KEY, space_id uuid NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
  entity_type varchar(64) NOT NULL, external_id varchar(64),
  state jsonb NOT NULL,
  revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
  last_seq bigint NOT NULL DEFAULT 0 CHECK (last_seq >= 0),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (space_id, id), UNIQUE (space_id, entity_type, external_id),
  CHECK (jsonb_typeof(state) = 'object')
);
CREATE INDEX entities_type_page ON entities(space_id, entity_type, id);
CREATE INDEX entities_alias_page ON entities(space_id, external_id, id) WHERE external_id IS NOT NULL;
CREATE TABLE entity_timeline (
  id uuid PRIMARY KEY, entity_id uuid NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  event_seq bigint NOT NULL CHECK (event_seq > 0), event_type varchar(16) NOT NULL,
  source_id uuid NOT NULL, event_data jsonb NOT NULL, source varchar(16) NOT NULL,
  receipt_id uuid REFERENCES decisions(receipt_id) ON DELETE CASCADE,
  peer_id uuid REFERENCES entities(id) ON DELETE CASCADE,
  agent_id uuid,
  created_at timestamptz NOT NULL DEFAULT now(), archived_at timestamptz,
  UNIQUE(entity_id, event_seq), UNIQUE(entity_id, event_type, source_id),
  CHECK (event_type IN ('fact','decision','outcome','enrichment','link')),
  CHECK (jsonb_typeof(event_data) = 'object')
);
CREATE INDEX timeline_recent ON entity_timeline(entity_id, created_at DESC, id DESC)
  WHERE archived_at IS NULL;
CREATE INDEX timeline_by_agent ON entity_timeline(entity_id,agent_id,created_at DESC,id DESC)
  WHERE agent_id IS NOT NULL AND archived_at IS NULL;
CREATE INDEX timeline_archive_due ON entity_timeline(archived_at,id) WHERE archived_at IS NOT NULL;
CREATE INDEX timeline_receipt ON entity_timeline(receipt_id) WHERE receipt_id IS NOT NULL;
CREATE INDEX timeline_peer ON entity_timeline(peer_id) WHERE peer_id IS NOT NULL;
CREATE TABLE entity_links (
  id uuid PRIMARY KEY, from_entity_id uuid NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  to_entity_id uuid NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  relationship varchar(64) NOT NULL, metadata jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(from_entity_id, to_entity_id, relationship), CHECK(from_entity_id <> to_entity_id),
  CHECK(jsonb_typeof(metadata) = 'object')
);
CREATE INDEX links_out_page ON entity_links(from_entity_id, id);
CREATE INDEX links_in_page ON entity_links(to_entity_id, id);

ALTER TABLE spaces ADD COLUMN factor_map_revision bigint NOT NULL DEFAULT 0;
ALTER TABLE decisions ADD COLUMN agent_id uuid;
ALTER TABLE decisions ADD COLUMN factor_map_revision bigint NOT NULL DEFAULT 0;
CREATE UNIQUE INDEX decision_space_receipt ON decisions(space_id, receipt_id);
CREATE INDEX decisions_map_gate ON decisions(space_id, factor_map_revision, category,
                                             scored_at DESC, receipt_id DESC);
CREATE INDEX delivery_observation_erase ON deliveries(observation_id, id);
CREATE TABLE entity_maps (
  space_id uuid NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
  revision bigint NOT NULL, definition jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(space_id, revision)
);
CREATE TABLE entity_receipts (
  receipt_id uuid PRIMARY KEY, space_id uuid NOT NULL, entity_id uuid NOT NULL,
  entity_revision bigint NOT NULL, map_revision bigint NOT NULL, defaulted jsonb NOT NULL,
  FOREIGN KEY(space_id, receipt_id) REFERENCES decisions(space_id,receipt_id) ON DELETE CASCADE,
  FOREIGN KEY(space_id, entity_id) REFERENCES entities(space_id,id),
  FOREIGN KEY(space_id, map_revision) REFERENCES entity_maps(space_id,revision)
);
CREATE INDEX entity_receipts_erase ON entity_receipts(entity_id,receipt_id);
CREATE TABLE entity_write_windows (
  tenant_id uuid NOT NULL REFERENCES tenants(id), minute timestamptz NOT NULL,
  used integer NOT NULL CHECK(used>=0), PRIMARY KEY(tenant_id,minute)
);
CREATE INDEX entity_windows_prune ON entity_write_windows(minute,tenant_id);
CREATE TABLE erased_score_keys (
  space_id uuid NOT NULL REFERENCES spaces(id) ON DELETE CASCADE, request_key uuid NOT NULL,
  PRIMARY KEY(space_id,request_key)
);
```

Use the existing UUID/JSON/timestamp variants, SQLite `CURRENT_TIMESTAMP`, `json_type(...)= 'object'`, FK enforcement and UTC decoding. Add columns/defaults in place. Avoid a parent table rebuild over 007's ledger triggers and cascading children. For equal-space edges, the JM v2 schema keeps both endpoint FKs and derives space from the endpoints, as Fable requested. Install **before insert and endpoint update** triggers comparing both parents' space. PostgreSQL uses a trigger function and `IS DISTINCT FROM`; SQLite uses `WHEN ... IS NOT ...` and `RAISE(ABORT,...)`. Forbid updating entity `space_id`, `id`, `entity_type` and `external_id` at both API and DB boundaries. Apply the same equal-space check to non-null timeline peers/receipts. There is no link API until phase 4. This prevents direct SQL writes from breaking the invariant.

The PostgreSQL migration installs these row guards with the hosted product schema on its search path. Downgrade drops the triggers before their functions. Revision 007 establishes the trigger pattern. Pin the trigger function's runtime search path to the trusted hosted schema or explicitly qualify its table references.

```sql
CREATE FUNCTION entity_parent_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.id,NEW.space_id,NEW.entity_type,NEW.external_id)
     IS DISTINCT FROM (OLD.id,OLD.space_id,OLD.entity_type,OLD.external_id) THEN
    RAISE EXCEPTION 'immutable entity identity' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
END
$$;
CREATE TRIGGER entity_immutable BEFORE UPDATE ON entities
  FOR EACH ROW EXECUTE FUNCTION entity_parent_immutable();

CREATE FUNCTION entity_edge_scope() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (SELECT space_id FROM entities WHERE id=NEW.from_entity_id) IS DISTINCT FROM
     (SELECT space_id FROM entities WHERE id=NEW.to_entity_id) THEN
    RAISE EXCEPTION 'invalid edge scope' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
END
$$;
CREATE TRIGGER entity_edge_guard BEFORE INSERT OR UPDATE ON entity_links
  FOR EACH ROW EXECUTE FUNCTION entity_edge_scope();

CREATE FUNCTION entity_event_scope() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE owner_space uuid;
BEGIN
  SELECT space_id INTO owner_space FROM entities WHERE id=NEW.entity_id;
  IF (NEW.peer_id IS NOT NULL AND owner_space IS DISTINCT FROM
       (SELECT space_id FROM entities WHERE id=NEW.peer_id))
     OR (NEW.receipt_id IS NOT NULL AND owner_space IS DISTINCT FROM
       (SELECT space_id FROM decisions WHERE receipt_id=NEW.receipt_id)) THEN
    RAISE EXCEPTION 'invalid event scope' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
END
$$;
CREATE TRIGGER entity_event_guard BEFORE INSERT OR UPDATE OF entity_id,peer_id,receipt_id
  ON entity_timeline FOR EACH ROW EXECUTE FUNCTION entity_event_scope();
```

`state` is legal unquoted in PostgreSQL. A 64 KiB limit means **65,536 bytes of canonical UTF-8 JSON**, recursively sorted keys, compact separators, `ensure_ascii=False`, finite numbers. Apply after merge and validation, before every write including batch and Dream. Specify this canonicalization in SDK fixtures. PostgreSQL TOAST normally starts compressing or moving values out-of-line when the **row** exceeds about 2 KiB. Compressed size and `pg_column_size` cannot enforce the product contract. Scoring addresses an entity by scoped UUID and reads a projected row. B-trees cover UUIDs, external-key upsert, both edge directions and keyset paging. A GIN index on state would add write cost without speeding point extraction in Python or support meaningful predicates over ciphertext. Future searchable JSON predicates require a separately approved searchable projection. [PostgreSQL keywords](https://www.postgresql.org/docs/current/sql-keywords-appendix.html) · [TOAST](https://www.postgresql.org/docs/current/storage-toast.html) · [JSONB indexing](https://www.postgresql.org/docs/current/datatype-json.html#JSON-INDEXING)

`UNIQUE(space_id,id)` serves unfiltered scoped paging. The natural-key unique index serves both lookup and conflict detection. Ordinary nullable uniqueness allows anonymous entities. Batch requires non-null external IDs. For entity type filtering use `entities_type_page`. The timeline seeks `(created_at,id) < (:time,:id)` in descending order with `limit+1`. Capture `last_seq` as the initial upper watermark, bound cursor fields and authenticate tenant, space, entity, direction, filters and watermark with the existing cursor signing key. Rows archived/erased between pages may disappear. Returned rows cannot repeat. Maximum page 100, default 50. A 10K history needs an index seek plus the page, without a deep offset or full history count.

Under the entity lock allocate increasing event sequence numbers. At each append, move the row exactly 10,000 sequences behind the new one to archive if present. Never edit historical payloads. Archive in the same table for at most 30 days and at most 10,000 additional sequences per entity. Delete overflow on append and expired rows in indexed worker pages of 256. Serve only hot rows through the timeline endpoint. Subject erasure includes both tiers. Atomic fact/score/verification writes own their events. Use source IDs for the mutation, receipt or observation, including distinct `NO_LABEL` observations. Timeline score events reference the receipt and project its immutable extracted vector on read. Store one authoritative vector in `decisions.factors`; never recompute it from state.

Implement the **separate journal upgrade** in §7 before feature enablement. Product downgrade drains API and worker, rejects live entity rows, maps, receipts, tombstones, archive or nonzero map revisions, and removes dependent objects before parents. A compatible empty product may roll back while the independent journal remains enrolled and intact. Refuse downgrade/old-binary restore against backups requiring entity replay. Test migration from populated 019, downgrade/re-upgrade, concurrent PG migration, data/trigger preservation, `alembic check` and exact-head readiness. Do not enable entity writes on mixed-version replicas.

**Storage protection.** Keep indexable IDs, revision numbers, event times and opaque aliases in typed columns. Store subject state, event payloads and relationship metadata as versioned authenticated ciphertext envelopes in their JSON object columns. Check canonical cleartext sizes and types before sealing. Reuse the configured key-ring/rotation approach in `safety/hook_keys.py` with a distinct entity key derivation domain, tenant binding and authenticated row/column context. Require an envelope on every application write, including empty objects. Decrypt only on authorized use. Treat unknown keys, changed context and invalid ciphertext as service errors and fail closed. Use TLS and encrypted DB volumes/backups as additional controls. Entity receipts keep the issued vector as an array containing one tagged authenticated envelope in `decisions.factors`, matching the existing non-ZDR array check. Identify this representation by the scoped sidecar. Centralize its decoding for verify, replay, ledger projections and timeline, including `_decision`. Legacy raw arrays retain their numeric representation and raw ZDR keeps SQL NULL. Use the same domain-separated protection for subject-bearing derived hook and job payloads. Include keys for old versions in the recovery procedure.

**Prior review probe (before the additive agent attribution columns).** All three original SQL blocks executed against temporary parent tables in PostgreSQL 17.11 and the transaction was rolled back. The server catalog confirmed that `state` is not reserved. Direct writes attempting to reparent an entity, link across spaces or add a foreign timeline peer were rejected. With 10,000 hot events for one subject sharing a timestamp, a middle-page `EXPLAIN (ANALYZE, BUFFERS)` returned `Limit → Index Scan using timeline_recent`, 51 actual rows at each node (0.150 ms on the local test instance). This verifies the seek under timestamp ties. HTTP latency, migration locking, SQLite parity and concurrent traffic have their own acceptance tests.

A second probe migrated a fresh SQLite 3.42 database through the repository's real Alembic 019 chain. Applying the proposed product tables, columns and indexes with the documented SQLite type/default substitutions preserved all three existing triggers and returned no rows from `PRAGMA foreign_key_check`. The journal DDL executed in a separate empty SQLite database. Populated upgrade/downgrade, SQLite guard installation and crash recovery remain JM-V2-01 and JM-V2-05 acceptance cases.

## 4. Wire contracts and admission

Keep the current `ScoreIn` intact for raw clients, ZDR canonicalization and `CompatIn.state`. Adding `Optional[UUID]` alone would leave `factors` required and change serialized hashes. Native score accepts strict raw, attributed raw and entity forms. Unknown fields are forbidden, so both inputs, neither input, and explicit null are 422. OpenAPI must show the three accepted request shapes. Keep `Score` untouched and return its extended sibling only on entity requests. Store the original `Score` JSON in `score_response` so ledger, `_decision` and historical replays can still decode it. The extra fields are reconstructed from the receipt sidecar. Example definitions below use the existing hosted `Wire`, `Reference`, `Name`, `Unit`, `Page`, `Score` and `ScoreIn`.

```python
from typing import Annotated, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, FiniteFloat, JsonValue

Code = Annotated[str, Field(strict=True, pattern=r"^[a-z][a-z0-9_]{0,63}$")]
Rev = Annotated[int, Field(strict=True, ge=1)]
State = dict[str, JsonValue]

class AttributedRawScoreIn(ScoreIn):
    agent_id: UUID

class EntityScoreIn(Wire):
    agent_id: UUID | None = None
    reference: Reference
    category: Name
    entity_id: UUID

class EntityScore(Score):
    entity_id: UUID
    entity_revision: Rev
    factor_map_revision: Rev
    extracted_factors: dict[Name, Unit]
    defaulted_factors: list[Name]

NativeScoreIn = ScoreIn | AttributedRawScoreIn | EntityScoreIn
NativeScoreOut = EntityScore | Score

class EntityCreate(Wire):
    entity_type: Code
    external_id: UUID | None = None
    state: State

class EntityPatch(Wire):
    state: State

class EntityView(EntityCreate):
    id: UUID
    space_id: UUID
    revision: Rev
    created_at: AwareDatetime
    updated_at: AwareDatetime

class UpsertRow(Wire):
    entity_type: Code
    external_id: UUID
    if_revision: Annotated[int, Field(strict=True, ge=0)]
    state: State

class BatchIn(Wire):
    items: list[UpsertRow] = Field(min_length=1, max_length=500)

class BatchOut(Wire):
    created: int
    updated: int
    unchanged: int

class TimelineEvent(Wire):
    agent_id: UUID | None = None
    id: UUID
    created_at: AwareDatetime
    event_type: Literal["fact", "decision", "outcome", "link", "enrichment"]
    source: Literal["update", "score", "verify", "link", "dream"]
    event_data: State

class LinkIn(Wire):
    to_entity_id: UUID
    relationship: Code
    metadata: State = Field(default_factory=dict)

class LinkView(LinkIn):
    id: UUID
    from_entity_id: UUID
    created_at: AwareDatetime

class FieldSpec(Wire):
    path: str
    kind: Literal["number", "boolean", "enum", "number_list"]
    minimum: FiniteFloat | None = None
    maximum: FiniteFloat | None = None
    choices: list[Code] = Field(default_factory=list, max_length=64)

class SimpleMap(Wire):
    entity_type: Code
    category: Name
    factors: dict[Name, str]

class MapIn(Wire):
    fields: dict[Code, list[FieldSpec]]
    mappings: list[SimpleMap]

class MapView(MapIn):
    revision: Annotated[int, Field(strict=True, ge=0)]  # 0 for a fields-only draft

class FactorWeight(Wire):
    factor: Name
    displacement: float
    importance: Unit | None
    rank: int
    defaulted_count: int = Field(ge=0)

class Importance(Wire):
    category: Name
    factor_map_revision: Rev
    decisions_analyzed: int
    method: Literal["centroid_displacement"]
    factors: list[FactorWeight]

class DreamRun(Wire):
    run_id: UUID
    status: Literal["queued", "running", "completed", "failed", "cancelled"]
    factor_map_revision: Rev
    examined: int
    changed: int

class DreamSchedule(Wire):
    enabled: bool = Field(strict=True)
    utc_hour: int = Field(strict=True, ge=0, le=23)

EntityPage = Page[EntityView]
TimelinePage = Page[TimelineEvent]
LinkPage = Page[LinkView]
```

| Relative to `/v1/spaces/{space_id}` | Authorized caller, success and contract |
|---|---|
| `PUT /entity-config`, `GET /entity-config` | Owner. A fields-only draft returns revision 0. First active install uses `If-Revision: 0`, returns `MapView` 201. Validate before persisting. Equal existing definition returns 200, conflicting replacement is 409 in MVP. Absence on GET is 404. Phase 2 replacement requires the current revision. Keep config in its own resource so strict `SpaceCreate`, `Space` and SDK consumers receive the usual shape. |
| `POST /entities`, `GET /entities`, `GET /entities/{id}` | Owner. Create returns `EntityView` 201 with generated UUID and revision 1. Duplicate natural key 409. Optional external IDs must be opaque UUID aliases generated by the caller, stored canonically. List filters `entity_type`, `external_id` and signed cursor. Return `EntityPage`, or one `EntityView` for detail. |
| `PATCH /entities/{id}`, `DELETE /entities/{id}` | Owner. Require integer `If-Revision` on PATCH. Apply recursive JSON Merge Patch under the state root (null removes a key, arrays replace), validate final state, compare-and-swap by revision. Return `EntityView` 200. Missing precondition 428, malformed 422, stale 409. Successful DELETE returns 204 after durable completion. See §7 for retries. |
| `POST /entities/batch` | Owner, 200 `BatchOut`. Register literal `/batch` before the UUID route. Replace each full state using `(type,external_id)`. `if_revision=0` means create-if-absent. Validate/lock the entire batch in stable key order. Identical existing state is an unchanged retry, even when its submitted revision is old. A differing existing state requires its exact revision. A positive revision for an absent row conflicts. Reject duplicate natural keys in the payload, and roll back the whole batch on conflict. Counts describe this invocation. An intervening different edit cannot be overwritten by a stale retry. |
| `GET /entities/{id}/timeline` | Owner, 200 `TimelinePage`. Subject identity and receipt fields screened. A fact event describes the changed declared paths and revision, without old/new raw values. Score events expose ordered factor values through the immutable receipt. An outcome carries verdict, source, executed action, receipt and observation ID. |
| `POST /score`, `POST /verify` | Owner/scorer for score, owner/verifier for verify. Scorer may see the extracted units and their configured names for its receipt. Owner alone can enumerate or read entity state. Verify takes the original `VerifyIn`, returns the original `Verification`. Durable writes only on a new receipt/observation. |
| `GET /factors/importance?category=…`, `POST /dream`, `GET /dream/status` | Phase 3 owner only. Importance returns `Importance` 200. Manual trigger returns `DreamRun` 202, coalescing an active run for the same space/map. Status returns latest `DreamRun` or 404. |
| `PUT /dream/schedule`, `GET /dream/schedule` | Phase 3 owner only. One `DreamSchedule` per space. Default disabled at 02:00 UTC. Enabling requires active Pro/Scale. A downgrade suppresses scheduling. Disabling remains available to the owner. GET and idempotent PUT return 200. |
| `POST /entities/{id}/links`, `GET /entities/{id}/links`, `DELETE /entities/{id}/links/{link_id}` | Phase 4 owner. Create `LinkView` 201, identical edge 200, differing metadata on existing edge 409. List `LinkPage` by `direction=in` or `out`. Delete requires the source in the path, returns 204. Validate endpoints as active in the same owned space before any mutation. |

**Authorization and billing.** Authenticate and rate-admit all routes, including retries. Then role-check, require matching tenant, active space and scoped entity. Use generic 404 for absent, foreign, wrong-space and deleted objects. A known authorized entity of an unmapped type/category gives 422. `past_due` blocks new scores, entity growth/mutations, new jobs and paid analytics (402). Owner may read/export subject records and erase, and existing verify and score replay retain current semantics. Deny persistent entity enablement, CRUD, enrichment and entity-score for ZDR tenants (403). Keep raw ZDR commitments and verified-factor resupply unchanged. In-memory mode is an explicit development fixture with scoped stores and `write_lock`; exercise both it and the database. Raw routes remain available without installing a map.

All entity HTTP calls use the existing per-tenant request bucket. Entity CRUD, reads, archiving and Dream add zero monthly score/verify units. An accepted new entity score increments `scored` exactly once. A final verify increments `verified` once. Replays and rolled-back requests add zero. Use a separate conditional upsert into `entity_write_windows` for actual created/changed rows, aggregated across keys per tenant per UTC minute. Enforce 100 Free and 10,000 Pro mutations per minute; Scale inherits Pro limits pending distinct product pricing. Cap live entities at 1,000 Free or 100,000 Pro/Scale **per space**. In MVP count under the space lock using the space-leading index only on creates, once per batch. On downgrade allow reads, existing-row changes and erasure while over cap, reject net growth. Validate `new_count + live_count` and reserve row budget under the tenant commit fence. Reuse indexed rate-window pruning. Granting 500 changes in a single Free request is impossible: return 429 with `Retry-After` and a safe instruction to split the batch. Ordinary request ceilings still apply at every tier. Internal timeline writes/mandatory erasure do not consume the user's mutation budget.

**Payload admission.** Stream a maximum 1 MiB per batch before parsing, including chunked requests without `Content-Length`. Single mutations accept at most 128 KiB of wire JSON and the final state limit still applies. Reject invalid/duplicate JSON keys, non-finite values, depth >8, more than 256 declared leaves, arrays >128 and undeclared fields. 413 for bytes/items above limits, 422 for invalid values. Enforce content bounds even with Pydantic's body parsing (use bounded dependency or route class). Do not place raw paths, state, external IDs or error inputs in telemetry or global logs. Apply existing PII screening and type/enum allowlists to keys and values. Admit synthetic or approved pseudonymous operational facts. Exclude direct identifiers, raw MRNs/VINs, free text, notes and embedded identity links. A UUID alias alone does not anonymize clinical facts.

The predecessor of this model block, without agent attribution, was executed with this checkout's Pydantic and hosted wire types. Its native union accepted raw-only and entity-only requests and rejected both, neither and either explicit null. Input/output, map, timeline, batch and job schemas generated successfully. Runtime request-size, role and commit checks remain implementation tests.

## 5. Extraction, score and verify

1. **Compile once at configuration time.** Validate nonempty distinct schema types and declared path specs. A fields-only draft has no executable mapping. Activation requires well-formed mappings with the exact configured factor key sets. Key each mapping by `(category,entity_type)` so a category can support more than one type. Accept only declared space categories. Factor names and their order remain the space's immutable axis. MVP data paths are `state.` followed by 1–8 field segments matching `[a-z][a-z0-9_]{0,63}`. Walk mappings by key only. Private attributes, methods, wildcards and implicit array indexing are invalid.
2. **Freeze normalization.** Simple path strings refer to field specs with fixed bounds, e.g. `{"path":"state.vitals_latest.bp_sys","kind":"number","minimum":80,"maximum":200}`. Require finite `lo < hi`. Normalize with `clip((x-lo)/(hi-lo),0,1)` using a finite result. `[0,1]` is an explicit identity scale. A caller may estimate extrema offline on a pre-evaluation cohort and publish those bounds as one map revision. No `MIN/MAX` scans, online refitting, or future/outcome data in normalization. Document units and sensitivity to bounds per pilot. A supplied `"72"` converts only for a declared numeric field using a bounded ASCII decimal grammar and finite conversion. Booleans, objects, empty strings and overflow in numeric fields are invalid (422). Null/absent map inputs alone use 0.5 and record `defaulted_factors`. This midpoint matches v2's missing-data convention and the default prior; the raw scorer still rejects missing keys. It is an imputation, not a calibrated neutral clinical finding.
3. **Pass one exact vector.** For `config.factors=["urgency","load"]` and mappings written in reverse order, `.5` for extracted urgency and `.2` for load must become `np.asarray([.5,.2],dtype=np.float64)`. Build the name/value dictionary iterating `config.factors`; pass it through `scorer_wrapper.vector` and then the existing cold/live `_score_pair(config.categories.index(category))` path. The scorer's dimensions are categories × actions × factors; ties retain action ordering. Return the named normalized values, not raw state. Never infer axes from JSONB iteration.
4. **Historical request identity.** At `storage.flows.score`, perform scoped replay lookup before mutable extraction. An unattributed raw request uses precisely today's `ScoreIn` serialization, including the database and fixture digest conventions. A raw ZDR request uses existing versioned HMAC bytes and ordered factor commitment. Entity requests use a domain-separated canonical hash of mode, tenant, space, category, opaque entity UUID and reference including ordered tags. Use the same UUID request key constraint. Keep current state revision, current map revision and newly extracted numbers **out** of this request identity. For all three replay branches share one response builder. A matching replay after a PATCH/map edit returns the historical entity revision, map, missing flags, ranks and vector. Different input or mode with the same key yields 409. Erasure takes precedence over replay. Keep raw byte-level regression fixtures for pre-020 rows and historical keys.
5. **Snapshot and commit.** Read scoped live entity, revision, map, space checkpoint and config at one database snapshot (one joined projection suffices). Compute outside long exclusive locks. Re-read under the short commit fence before inserting. If entity/map changed, restart with fresh data once, then return retryable 409. If deleted return 404. Checkpoint changes follow ordinary raw scoring's snapshot semantics within an epoch; return the exact revision scored. Recheck authorization, map epoch, quota, erasure and duplicate key before commit. Insert `decisions` (ordered factors, legacy base response, epoch), `entity_receipts` and timeline event, then existing month/audit effects, in the same transaction. Any failure removes all of them. Raw scores also stamp the current epoch. SQLAlchemy `space_write(tenant)` takes a shared PG lifecycle advisory lock; SQLite uses `BEGIN IMMEDIATE`.
6. **Lock ordering.** Within that lifecycle fence acquire space rows in UUID order, using PG `FOR NO KEY UPDATE` for commit tails that will fire the ledger trigger; acquire affected entity rows in UUID order, then the tenant audit/quota row. Last write is transaction-local. Align raw score's existing tenant-first commit tail with verify/soft-delete's space-first order before introducing entity writes. Recheck races at the replay boundary. Never lock the tenant while computing vectors, doing network I/O, or waiting for a Dream lease. Reserve batch budgets in the same transaction after locks. Integration tests must demonstrate no lock inversion across score, verify, patch, batch, delete and map activation.
7. **Verify once.** Evidence is bound to the original tenant, receipt and reference. Use `resolve_evidence` and `adjudicate` unchanged. Existing `NO_LABEL` history and partial unique final-label constraint remain authoritative. Create one outcome timeline event on newly inserted observation, including provisional outcomes. A replay emits none. Learn with stored **issuance** factors only when the final receipt is still in the active epoch's latest 100 and the gate opens (`V>=20` and `alpha*q*V>=theta_min`). Keep reported/attested counts and Wilson autonomy rules. Optional owner-defined post-verify hooks are allowlisted assignments triggered only by a new final outcome; compare observation time with the field's source watermark so late verification cannot overwrite a newer fact. MVP hooks are off. Phase 2 supports only derived keys with receipt provenance and erasure cleanup.
8. **Versioning.** The initial map is immutable in Phase 1. Enroll an empty space atomically (before its first receipt) with revision 1; historical raw-only spaces remain at 0 and can use a fresh space for opt-in. Phase 2 stages validated immutable definitions and activates the next revision with CAS, preserving old maps for historical receipts. A semantic change (including bounds, default policy or linked selection) starts a new **whole-space** epoch. GAE checkpoint has global counters and conservation state, so resetting only category centroid rows is insufficient. Rebuild cold/live tensors from the declared prior (explicit, shape-checked warm start optional), clear runtime counters, advance monotonically increasing scorer revision, capture and MAC the new runtime with its map epoch under the existing key version. Restore checks both revisions and MAC; legacy v1 checkpoints are valid only with epoch zero unless explicitly migrated during enrollment. Update cold comparator/config prior together because `_score_pair` reconstructs cold from config. Store retired checkpoint/axis hashes by map revision for explicit authorized warm-start. Filter the issued CTE **before** LIMIT by epoch for score/gate/verify. Older verified evidence can finalize and bill once, never update the new geometry or its gate. Jev reports must group or filter by epoch to keep cold/live comparisons meaningful. Original replay and ledger history remain interpretable.

Simple factor paths in Phase 1 may end in a declared number or boolean. A boolean maps `false→0.0` and `true→1.0`; strings representing booleans are invalid. Enums and bounded number lists may be stored but cannot feed a simple scalar map. Explicit Phase 2 expressions can select a declared enum value or aggregate/count elements. Validate these restrictions at map installation. The following synthetic examples illustrate the contract:

| Case | Observation available at issue | Extraction and receipt |
|---|---|---|
| ThetaRho synthetic visit | Subject revision 4 has `state.vitals_latest.bp_sys=140`; numeric map declares [80,200]. | The mapped axis receives 0.5 with no missing flag. If absent it receives 0.5 **with** the flag. Verification uses revision 4 even if a subsequent visit changes BP. Ranges here are illustrative, not clinical guidance. |
| CDK synthetic vehicle | Recall category mapped to vehicle type; revision 7 has `state.days_open="72"`; range [0,90]. | Axis receives 0.8. A service category may map to a customer in the same space. A recall request with an unmapped customer type gives 422. Link traversal between these records arrives in Phase 4. |

## 6. Cache, scale and worker behavior

Use a metadata-first read, with an optional per-process LRU of immutable decoded state keyed by `(tenant_id,space_id,entity_id,revision)`. Every score rechecks authoritative scope, active status, entity revision and map epoch before using cached values and again at commit. Do a single joined load on a cold miss when possible. Cache at most 1,000 entries **and** 16 MiB accounted bytes, TTL 30 seconds, evict after local committed mutation/delete. Disable state caching for sensitive deployments and start disabled until the benchmark demonstrates a benefit. A purge evicts locally and an older revision cannot be served on any replica. Other processes can hold unreachable bytes until expiry; require cache-off/restart if immediate physical eviction is required. Keep config/compiler caching separate and revision-keyed. Never cache authorization, erasure decisions or whole mutable scorers.

The Docker entry point starts Uvicorn without an explicit `--workers`; normally one worker per replica, overridable by environment/process manager. Railway replica count and live `WEB_CONCURRENCY` cannot be determined from Git. Worker is a separate service. The hosted source uses SQLAlchemy connection events, but has no PostgreSQL LISTEN/NOTIFY invalidation channel. Correctness does not depend on delivering a notification. Measure warm/cold p50/p95/p99 at full 64 KiB, 10K events/item, one and multiple processes, same and unrelated subjects, concurrent writer and bounded pools. Release target: end-to-end p95 <200 ms on the agreed pilot hardware/workload, including database access, gate, audit and commit. Publish raw-vs-entity comparison, contention, RSS, plans and cache hit rate. The threshold is unverified until implementation.

Phase 2 expressions are a discriminated union of built-in methods, each with a strict parameter schema, source type and fixed units. `passthrough`, `inverse_normalize`, `weighted_sum` (finite weights and declared output bounds), `vitals_composite` (owner-approved bounded component ranges), `recency_decay` (positive half-life and issuance clock), `count_normalize` (positive cap), `count` (bounded array length followed by declared normalization), `binary` (explicit presence policy). Reject bad references, empty weights, zero denominators and unsupported methods during install. Freeze reference time on the receipt when time-dependent. Local SDKs may register explicit callables in a separate local-only namespace. Hosted configuration never executes arbitrary Python.

For `recency_decay` in Phase 2, admit declared UTC timestamps via an additional typed field variant, or the trusted time of a specified timeline event. Define age as `max(0, issued_at - source_at)` in seconds and the value as `2 ** (-age / half_life_seconds)`. Read the selected source and its watermark in the same snapshot. Preserve the issue clock across a single score attempt and retain it as the receipt's `scored_at`. A retry of a committed request always uses its stored vector.

Phase 3 importance computes per-axis mean absolute displacement from epoch cold prior across actions in the named category, normalized to sum to one when positive, ties broken by axis order. Use the latest 100 issued receipts in that epoch/category and its surviving final observations for the reported support count. Count a default only for a final entity receipt whose sidecar lists the factor. A raw score supplies every factor. With fewer than 20 finals return an empty ranking and support count. With zero displacement return null normalized importance. The tensor displacement measures cumulative movement since that epoch's prior. The support counts describe recent evidence. Predictive discovery among unmapped fields would require a separate held-out experiment.

Dream runs deterministic, versioned aggregations over that entity's permitted state and timeline. Manual for Free; opt-in scheduled for Pro/Scale. Add persistent run/lease and schedule metadata with tenant-owned purge predicates in a later hosted migration. Enforce a unique active run per space/epoch and unique scheduled slot `(space_id, scheduled_for, rule_version)`. Claim in short transactions (PG `SKIP LOCKED`, SQLite guarded update), page by stable entity ID, release the connection to compute, commit with lease token, current map/subject revision and source watermark. CAS conflicts requeue with bounded attempts. Persist checkpoint and deduplicate each successful enrichment by `(run_id, entity_id, rule_version)` before advancing cursor. Check entitlement, deletion and epoch again on commit. Preserve progress on restart and expire superseded leases. Add an independent bounded `_poll` task to both worker branches, including no-egress/disabled webhooks. No model calls, email, remote state reads or implicit verifications. Choose source event time, not processing time, for longitudinal features.

Phase 4 defines allowlisted directed edge types, admissible endpoint types and cardinalities. `linked_entity` is one hop from an explicit direction/relationship to declared scalar fields. Require unique target or explicit bounded aggregation and stable ordering; ambiguous singleton gives 422. For hierarchical edge types reject a cycle under the space write lock using a visited set and bounded traversal (depth 8, 256 nodes, fail closed if proof exceeds either bound). Nonhierarchical reciprocal edges may exist, but extraction never recurses. Record source IDs and revisions in an indexed receipt dependency table, including all participating neighbors. Lock/recheck all sources and edge set/version at score commit. Any link change bumps the source entity's revision, both endpoints for incoming reads. Erasure uses this dependency table to remove receipts derived from either endpoint. Do not propagate personal fields into unrelated entities via Dream.

### 6.5 Dream worker contract

**Dispatch and fairness.** Use a shared worker pool and an indexed due-work queue for both manual and scheduled jobs. Install the Dream poller on both branches of the existing hosted worker, including no-egress mode. Poll every **15 seconds** when idle. After a productive batch, yield to other tenants and poll again while capacity remains. A poll considers at most 16 due tenants ordered by least-recently-served time and stable tenant ID. It claims at most two ready items per worker process and at most one active Dream item per tenant across replicas. Implement the tenant slot as an expiring database lease. PG uses short transactions with `SKIP LOCKED`; SQLite uses guarded updates. Reserve at most two of the default four worker-pool connections for Dream. Do not hold a connection while waiting for a slot or computing an enrichment. Manual requests enter the same queue. Monitor oldest-ready age per service class. The ≤60 s target covers first visibility/claim on a healthy idle queue, not total runtime during a backlog.

**Work unit and commit.** A v2 enrichment item reads at most 32 entity IDs by cursor. A v3 item advances one chain page, at most 16 effects and one hop (§14.1). Commit the next cursor, deduplication rows, mutations and lease ownership check together. Requeue unfinished work at the tail for that tenant. A dependency page can be processed without an extra idle-poll delay. Issue a fresh token on a 45 s lease and renew every 15 s conditional on token, tenant slot and expiry. A lost or expired lease cannot publish results. For slow work split the page before the lease runs out.

**Failures and shutdown.** Persist transient failure counts and `next_due_at` on the item. Retry after full jitter in the interval from zero to `min(60, 2 × 2^(attempt−1))` seconds. Five failed attempts move the item to terminal failure. Disallowed rules, erased inputs and invalid configuration get explicit cancelled/skipped/failed states and no automatic retry. Report counters, lease takeovers, oldest-ready age and safe error codes. Alert the worker operator on terminal failure or oldest eligible item above 60 s for three consecutive polls. Keep raw inputs and subject identifiers out of alerts. On shutdown stop claiming, allow up to 15 s for in-flight atomic commits and then cancel outstanding work. Roll back partial pages, release leases conditionally or let them expire, and resume from the last committed cursor on restart.

**Erasure fence.** Before reading payloads and again under the commit lock, check tenant admission, the §7 space barrier, active epoch and all source, peer and target dependencies. A barrier pauses claims and invalidates in-flight publish rights. Erasure cancels affected items, removes their manifests/effects and evicts decoded data. A reclaimed job must re-read dependency existence and permissions even after the barrier clears. A missing erased source cancels the chain. It cannot be reconstructed from its queued payload. Restore replays erasure before worker admission. Qualification covers a noisy tenant beside a quiet tenant, a crash before/after cursor commit, token expiry, shutdown mid-page and deletion between compute and commit.

## 7. Subject deletion, retention and restore

**Different scopes require different operations.** Hosted tenant erasure removes spaces and their trained checkpoints as well as decisions. Ordinary space deletion soft-deletes the space and disables hooks. Neither implements v2's entity deletion. In particular `ck_decision_factors` requires non-null factors for every non-ZDR decision. Setting only `decisions.factors=NULL` would fail and would still leave observations, response copies and timeline data. Choose physical deletion of affected entity receipts and their dependent data. Issuance and verification usage already consumed remains in aggregate monthly counters. Raw receipts without entity provenance are outside the subject association contract. Callers must keep direct identifiers out of raw references and tags.

1. **Enroll the external journal explicitly.** Its `initialize()` checks exact table sets, identity, product separation and an independent connection probe. Provide an operator `upgrade-entity-journal` transition verifying the existing enrolled identity under the journal provision lock. Add `jm_entity_erasure_requests(tenant_id,space_id,entity_id,requested_at,live_completed_at)` with the scoped triple PK and ordered replay index `(requested_at,tenant_id,space_id,entity_id)`. Accept the old known schema only for explicit upgrade. Ordinary replay/start must fail closed on missing/unrecognized schema, missing identity or a mismatched pinned journal. Deploy journal-capable binaries in a drained cutover. Preserve existing tenant requests, bindings and all completed markers. Never send an entity UUID to `request(tenant_id)`. The marker carries generated scoped IDs and dates only.
2. **Crash boundary.** Authorize owner, resolve active owned entity and record a product-side erasure barrier for its space under lifecycle and space locks. Use `entity_erasure_barriers(space_id PK FK spaces, entity_id UUID, requested_at timestamp)` in 020. Commit the barrier **before** requesting in the independent journal. A maintenance task resumes barriers without a corresponding journal record. Under the barrier fail closed for subject-state, score/replay, verify, ledger, Jev, gate, importance, Dream, link, batch and downstream delivery reads/writes for that space. Check stream/page and dispatch leases at release/commit. Requests admitted before the barrier complete under a compatible shared fence or are rechecked before release. A paused thread cannot publish a cached subject after deletion. Other spaces may continue. The delete workflow and tenant erasure can make forward progress through the barrier. A different simultaneous subject deletion in the same space retries with 409. Never acknowledge success before both durable journal intent and product purge commit.
3. **Remove the subject.** With barrier in force, page receipt IDs through `entity_receipts_erase` (and reverse provenance from Phase 4). For each page save the erased `(space_id,request_key)` keys, remove queued/retained webhook deliveries by observation, observation records, any legacy meter FK holders and receipt sidecars, then delete decisions. 007 ledger rows and receipt-linked timeline events cascade. Preserve authoritative monthly usage and settled financial aggregates; flat-plan entity scores do not enqueue chargeable usage. Remove hot/archived events, edges and peer references, derived hook state and job inputs/results that name the subject. Remove the entity. Remove derived data on surviving subjects using recorded source provenance and bump their revisions. Prune aggregate importance caches or compute on demand. Check all relational copies, including retry/error payloads. A recipient that previously received a webhook is outside the database purge. Never include state/vectors/external IDs in outgoing webhooks or global logs.
4. **Publish completion once.** Under the same final product fence append `ENTITY_ERASE` to the tenant audit chain using only a random operation UUID or null. Do not edit historic chained bytes. Existing opaque receipt IDs in audit are protected metadata with a separate retention/access policy. Do not put subject IDs, alias, state or field values in audit `object_id`/logs. Clear the barrier and invalidate local cache on commit. Mark external live completion afterwards. Crash between these commits is an idempotent retry; absence of subject/dependencies after a prior committed purge produces no second audit operation. Return 204 on an authorized retry of the same journaled triple, 404 on foreign/unknown scope. A retired score key gives 410 on authorized reuse, even if the payload mode changes. Use a domain-scoped 404 for new entity-key requests against an erased UUID. If live cleanup cannot finish in the request deadline return retryable 503 with the durable intention still pending.
5. **Restore and tenant cascade.** Replay the independent tenant queue and the entity queue including completed entries against the isolated restored product before `/health` readiness, the combined process or worker serves. Also reconcile outstanding product barriers. A tenant already purged dominates its subject requests. Replay uses only scoped IDs and never re-creates missing tenants/entities. Add explicit ownership predicates in `storage/purge.erase` for entities, timeline, links (through source subject), receipt sidecars, maps, barriers, retired keys and any future archive/job/dependency tables. `entity_write_windows` carries tenant_id directly. Iterate in FK-safe order while parent ownership joins still exist. Reject same-space rule violations even via direct DB writes. Include injection of journal or product commit failure in tests, restored pre-erasure backups and unaffected neighboring tenants. Purge is permanent for the erased JM UUID. A new caller submission with the same external alias creates a new subject only through a new authorized create.
6. **Aggregates and policy.** Individual online updates are order-dependent. Current tenant purge removes the aggregate with the space; there is no supported per-decision inverse update. Entity erasure leaves the shared learned tensor and aggregate checkpoint statistics intact under the documented pilot policy. Deleting receipts changes future gate support, so recompute from surviving history. Direct per-case material and linkage are erased. A controller requiring removal of model influence needs a scoped reset or approved retrain from retained eligible receipts, including warm-start priors and historical checkpoints. Do not promise that small-cohort models are anonymous. External aliases and clinical observations may identify a person in combination. MVP admits synthetic/policy-approved operational data only. Clinical production use requires a documented data-processing basis, applicable safeguards, access/retention/backup policy, assessment of residual model disclosure and any necessary BAA. The design establishes no GDPR/HIPAA certification. [European Commission on identifiable data](https://commission.europa.eu/law/law-topic/data-protection/information-business-and-organisations/application-gdpr_en) · [HHS de-identification guidance](https://www.hhs.gov/hipaa/for-professionals/special-topics/de-identification/index.html)

### Remaining migration objects and rollout

```sql
CREATE TABLE entity_erasure_barriers (
  space_id uuid PRIMARY KEY REFERENCES spaces(id) ON DELETE CASCADE,
  entity_id uuid NOT NULL, requested_at timestamptz NOT NULL DEFAULT now()
);
-- Independent, already enrolled JOURNAL database only, under its own upgrade lock.
CREATE TABLE jm_entity_erasure_requests (
  tenant_id varchar(36) NOT NULL, space_id varchar(36) NOT NULL, entity_id varchar(36) NOT NULL,
  requested_at timestamptz NOT NULL, live_completed_at timestamptz,
  seq bigint NOT NULL UNIQUE CHECK (seq > 0), chain_hash char(64) NOT NULL,
  PRIMARY KEY(tenant_id,space_id,entity_id)
);
CREATE INDEX jm_entity_erasure_order ON jm_entity_erasure_requests
  (requested_at,tenant_id,space_id,entity_id);
CREATE TABLE jm_entity_erasure_head (
  singleton integer PRIMARY KEY CHECK (singleton=1),
  seq bigint NOT NULL CHECK (seq>=0), chain_hash char(64) NOT NULL
);
```

Use rollback-tested SQLite equivalents for both databases. Grant access to the journal only to the erasure/replay paths. Production startup always checks the independently pinned identity. A deliberately stale copy of the **correct** journal identity is still a recovery risk: operate the journal independently, reconcile its durable high-water mark with the external recovery record and refuse an older copy. Back up and restore the journal under that separate policy. Retain minimal tombstones until every restorable backup predating deletion has expired. An installation that cannot establish the recovery boundary stays closed.

**Stale-journal recovery check.** Maintain an independently administered, monotonic recovery record for each journal identity. Under the journal provision/write lock serialize a new subject tombstone with a sequence and a hash of the prior head plus the canonical scoped deletion intent. Persist the new journal head atomically with the tombstone. Advance the independent record using compare-and-swap from the prior head before publishing live success. Never acknowledge a deletion while the record is unavailable. If the journal is ahead after an interrupted operation, verify the chain from the external head, advance the record and replay before admission. If the external record is ahead, missing on an enrolled installation, or the hashes differ at the same sequence, remain closed until an authoritative journal is restored. Bootstrap the external head explicitly at enrollment. Add the versioned journal head and append-only sequence/hash metadata in the independent migration; append a distinct compaction checkpoint before pruning any tombstones. Store the record outside both the product and journal backup domains. This is a new operational dependency for stale-copy detection, not a comparison of two values restored from the same snapshot.

## 8. SDK and release boundaries

JM exposes two synchronous HTTP clients: `jm-service/sdk/src/jm_sdk` and the sibling GAE distribution’s `graph_attention_engine.hosted`. Both currently require a raw factor mapping in positional `score(space_id, category, factors, reference, *, idempotency_key)`. Give both the entity overload `score(space_id, category, reference=ref, entity_id=subject, idempotency_key=key)`, optional `agent_id` on either mode, `score_entity` and typed entity CRUD/paging. Expose the new method on `JMClient`. GAE already exports a deprecated numerical `gae.score_entity` helper with a different signature; its existing callers retain that behavior. Preserve positional callers, the signature of existing raw requests and replay keys. Exercise real standalone and mounted responses against both clients with the same fixtures.

The standalone SDK currently rejects the hosted gate’s `evidence_basis`, `reported_count` and `attested_count` as extra fields and omits current plan names. Its strict DTOs must declare all supported fields, including verification provenance. GAE’s 0.9.2 hosted SDK accepts additive response fields and knows the evidence fields and Free/Pro/Scale. Preserve each client’s compatibility policy, validation of known literals, and the strict server request contract. Keep the legacy raw response shape and test evidence, compat, ledger and ZDR fixtures. The CDK adapter currently reads server models for gate/verify, so a passing demo alone cannot certify either public client.

GAE local storage is a separate deliverable in sibling `graph-attention-engine-v50` (verify the target package/release before changes). Implement pure extraction golden fixtures shared with hosted and an in-memory `EntityStore` scoped to a logical space. An adapter calls the existing `ProfileScorer` with the ordered vector. Prepare local SQLite persistence and optional LangChain callback wiring in Slot 5 for v2.1, preserving existing `factor_fn` users. Local-only custom code must never enter hosted map serialization. No hosted deployment depends on an unpinned sibling checkout. Both pilot examples must run with synthetic data against the same normalized vectors.

**Scorer and callback boundaries.** Hosted pins the GAE engine to 0.8.0. The sibling distribution and its hosted SDK identify as 0.9.2, while `gae.__version__` identifies the core as 0.9.0. Record distribution metadata and the imported scorer path in parity results. Run the service in its pinned environment and run the sibling wheel separately with its hosted extra. GAE’s `StateBackend` CAS protects one scorer/category. The entity revision, receipt, checkpoint and journal fences still belong to JM’s transaction. Keep local entity persistence separate from the existing category snapshots.

The public LangChain callback currently computes a local decision first, retains the remote receipt ID, and defaults `executed_action` to the local choice when `gt_action` is absent. For hosted entity scoring, retain the issued remote action/revision with the receipt and record what the application actually executed. A reported execution override remains distinct from a verified outcome label. For an attested policy, pass through the caller’s receipt-bound evidence and observed time, including across retries. Test deliberately opposed local/hosted rankings and an ambiguous outcome through the real verify path. [GAE public callback](../../../graph-attention-engine-v50/graph_attention_engine/integrations/langchain/callback.py)

The v2.0 MVP covers schema, durable erasure, CRUD/batch, simple extraction, receipt-aware score/verify and the SDK minimum. Enable feature by deployment flag only after the migration, restoration, privacy, dual-dialect, concurrency and latency tests pass. Slot 5 is the pilot release gate in the consolidated plan. Phase 2 adds version switching and expression parity, Phase 3 adds importance and Dream, Phase 4 releases relationship traversal. No external GBrain service, Redis, vector database, LLM or new broker is needed for the MVP.

### Release sequence and proofs

| Product release | Scope | Implementation prompts | Target proofs |
|---|---|---|---:|
| Phase 0 | Announce the JM v2 product and availability | JM-V2-00 | 2 |
| JM v2.0 — Entity-Aware Scoring | Qualified MVP in Slots 1–5 | JM-V2-01 through JM-V2-06 | 56 |
| JM v2.1 — Expression Mode + Versioning | Compiler, epochs and hooks; durable SDK adapter prepared in Slot 5 | JM-V2-07 | 23 |
| JM v2.2 — Intelligence + Dream | Importance, rules and scheduling | JM-V2-08 and JM-V2-09 | 21 |
| JM v2.3 — Relationship Learning | Typed links and linked factors (17) and paired NHAMCS evaluation (6) | JM-V2-10 | 23 |

### Release contracts validated against JM v3

| Shipped in | v2 implementation and proof | Consumer after v2.3 |
|---|---|---|
| v2.0 | JM-V2-01 and JM-V2-03 add nullable scoped attribution to decisions and timeline. `agent_id` is an opaque UUID. In v2 an attributed call must use the authenticated scorer/owner key's UUID (fixture keys have stable scoped UUIDs). It is provenance only. On entity score and outcome events copy it from the issued receipt. Facts/Dream events default to NULL. No registry or separate learning partition is needed. | JM-V3-02 can bind existing IDs to an authorized registry. Old attributed receipts remain global. |
| v2.0 | JM-V2-03 retains the tenant/space authorization check on the per-space gate read, including access by its tenant owner. Test two spaces in one tenant and denial for another tenant. | Tenant gate aggregation consumes the same scoped evidence. |
| v2.2 | JM-V2-09 persists an ordered list of strict rule objects. Each has `rule_id`, version, declared inputs/output and a discriminator (`stale_field_decay` with TTL, or `recompute` with a bounded expression). Validate types, deterministic ordering, source watermarks and idempotency. Unknown kinds fail installation. Local-only in v2. | JM-V3-01 registers typed cross-entity variants on the same worker and lease mechanism. |
| v2.3 | JM-V2-10 indexes typed directed traversal and enforces scoped endpoint/cardinality constraints. JM-V2-10 resolves `linked_entity` with bounded fan-out and records all source revisions. | The propagation engine traverses these same edges and erases derivatives by reverse provenance. |

For attributed requests, include the authenticated agent ID in a separately versioned, domain-separated request commitment (tenant-keyed HMAC where legacy factor-redacted ZDR permits it; §18.1 rejects attribution in aggregate-only mode). An omitted raw ID continues through the exact legacy serializer. Permit only an absent or valid UUID on attributed raw calls. Entity null/absent attribution canonicalizes to the same identity. A changed ID conflicts on replay. Carry the nullable column through all three score-replay branches. Strict legacy response models never acquire an extra key. Newly introduced timeline responses may omit nulls. A scorer key rotation in v2 can start a new attribution ID. Stable registry identities independent of credentials arrive in v3.

`PUT /entity-config` can store a validated fields-only draft (`mappings=[]`, no active epoch). Use revision 0 as the creation precondition. Store a draft at map revision 0 and compare its canonical bytes on replay. In v2.0 an owner may finalize that immutable schema with its first mapping in an empty decision space. CAS checks the draft under the space lock. Differing drafts conflict, and transactions never extract from a draft. In v2.1 migrate an occupied epoch-0 space with the same reset and old-verify fence as any other epoch activation.

The [execution plan](jm_v2_execution_plan_v1.md) specifies targeted commands. Parameterized cases can change collected totals. Launch files are `README.md`, `hosted/pyproject.toml`, `hosted/jm_hosted/config.py`, `hosted/jm_hosted/main.py`, `hosted/jm_hosted/routers/health.py` and `../rgi-site/jm/index.html`. The NHAMCS ticket uses `nhamcs_eval_v1.py`, `nhamcs_clinical_1000.json`, a new `experiments/jm_v2_nhamcs.py`, `tests/test_jm_v2_nhamcs.py`, the versioned `rgi_evals_v15.html` export and `../rgi-site/src/evals/index.html`.

**Pilot comparators.** C27’s `experiments/cdk/serve.py` forwards normal traffic to the combined app. Preserve its six-factor raw score flow, signed receipt replay and a no-show’s `NO_LABEL`. C27’s 63.1 ms p95 measures a local in-memory score/verify/gate loop. Measure v2 entity scoring and §14.1 propagation separately on PostgreSQL. The demo ranks factors by between-action centroid spread. The §6 importance endpoint measures displacement from the prior. Label them separately in any comparison. For NHAMCS, freeze the historical 48.1% protocol; the consolidated comparison also records 48.7% for its own GAE reference and 74.4% accuracy with zero escalation sensitivity for majority discharge. `nhamcs_parser_v3.py` uses primary diagnosis to choose the category and total recorded diagnoses in two factors. For a triage-time comparison, establish intake-time provenance for category routing as well as every input. If unavailable, use a documented intake-based route or a predeclared common category in both arms; keep the diagnosis-routed row as a retrospective comparator. Report held-out recall and support for each action alongside accuracy under the same paired splits. [C27 adapter](../../experiments/cdk/live_adapter.py) · [Historical results](../../nhamcs_eval_results.json) · [Consolidated comparison](../../nhamcs_consolidated_results.json)

## 9. Astra Review Findings

Each blocker below has a design decision and an implementation proof. “Resolved” here means the specification makes the choice; runtime evidence belongs to the execution prompts.

| ID | Issue in the original proposal | Resolution and impact | Proof |
|---|---|---|---|
| B01 | Raw PostgreSQL DDL misses SQLite, head checks and deployment namespace | §3 reserves hosted 020, variants, head/readiness/downgrade; separate journal upgrade | JM-V2-01 migration round trip |
| B02 | Two valid edge FKs can connect unrelated spaces | §3 immutable parents, same-space DB guards, indexed directions; §6 provenance | JM-V2-01 and JM-V2-10 direct SQL and foreign-scope tests |
| B03 | Timestamp-only cursor loses ties; archival never defined | §3 stable UUID tie, sequence watermark, bounded hot/archived retention | JM-V2-02 equal-time rollover |
| B04 | Optional field alone breaks strict DTOs, old replay hashes and consumers | §4 union, unchanged raw model/base response; §8 SDK parity | JM-V2-03 and JM-V2-06 old raw receipts and compat |
| B05 | Live entity changes can alter idempotent replay, snapshot or charge | §5 input identity separate from immutable extraction, ordered locks and transactional tail | JM-V2-03 patch/replay race |
| B06 | State and vectors contradict ZDR and some clinical data claims | §4 ZDR denial, bounded typed operational data, §7 accountable residual policy | JM-V2-02 and JM-V2-05 ZDR/privacy matrix |
| B07 | Live observed extrema drift, leak future inputs and have no cold-start rule | §5 frozen declared/calibrated bounds, typed conversion, exact axis order and missing flags | JM-V2-02 and JM-V2-06 golden vectors |
| B08 | Merely bumping a map counter preserves stale gates and global GAE state | §5 immutable epochs, MAC-bound checkpoint, late-evidence fence and Jev scope | JM-V2-07 epoch races |
| B09 | Local TTL invalidation assumes one process | §6 authoritative revision reads, post-commit recheck, bounded cache and cache-off deployment | JM-V2-04 and JM-V2-06 multi-process probe |
| B10 | Space FK alone confers no authority; combined router is explicitly wired | §2/4 role+scope+status checks on each path, both apps and fixture parity | JM-V2-02 and JM-V2-03 mount matrix |
| B11 | Entity micro-budgets confused with HTTP and billing units | §4 one tenant request per call, atomic mutation units and per-space admission | JM-V2-02 and JM-V2-03 last-slot race |
| B12 | Unconditional upserts lose parallel edits; 500×64 KiB too large | §4 streamed outer bound, CAS rows, identical-state retries and all-or-none batch | JM-V2-02 partial failure and concurrency |
| B13 | Nullifying one column violates checks, leaves personal material and breaks verification | §7 physical receipt purge, dependency ordering and retired keys | JM-V2-05 live purge/restore |
| B14 | Tenant-only journal, table whitelist and missing indirect purge predicates | §7 scoped durable tombstones, explicit enrollment/barriers, replay before admission | JM-V2-01 and JM-V2-05 crash matrix |
| B15 | Timeline/hook side effects can double-apply or outlive a failed verify | §3/5 observation ID deduplication, transactional events, watermark and trusted evidence | JM-V2-03 and JM-V2-07 provisional/final replay |
| B16 | Scheduled enrichment has no ownership, lease, retry or concurrency boundary | §6 tenant-owned jobs, fenced completion and bounded scheduling on both worker branches | JM-V2-09 worker takeover |

**Four warnings retained for deployment evidence.** W1: p95 <200 ms and the cache's benefit require a representative workload. W2: a sparse or default-heavy cohort can make displacement or pilot improvement uninterpretable. W3: one Uvicorn process per default launch does not establish the deployed worker/replica count or connection capacity. W4: privacy review of re-identification, external recipients, backups and model retention remains deployment-specific. Owners respectively are performance, pilot evaluation, operations and data governance. These are release measurements or reviews, not unresolved schema decisions.

## 10. Fable findings carried forward

| Fable finding | Disposition in JM v2 |
|---|---|
| Cache compiled truth | Incorporated §6, revision-validated, bounded and benchmark-gated |
| Map per entity type/category | Incorporated §§4–5, unique composite mapping |
| Optimistic concurrency | Incorporated §4, revision checks on PATCH and batch |
| Store score-time factors | Incorporated §§3–5, receipt vector plus revision sidecar and timeline projection |
| Version maps before Phase 2 | Incorporated §§3/5, epoch columns and immutable MVP configuration |
| Batch upsert | Incorporated §4, 500-row and byte cap |
| Cursor pagination | Incorporated §3, scope-bound tie-safe cursor |
| Rename compiled truth to state | Incorporated §§3–4 |
| Entity size limits from day one | Incorporated §§3–4, canonical bytes and bounded timeline |
| Erasure cascade | Incorporated §7, durable subject replay and dependency removal |
| CRUD rate limits | Incorporated §4, tenant and row admission |
| Test targets | Incorporated §8 and the plan's per-prompt acceptance cases |
| Salesforce/Databricks comparison | Incorporated §20 with product-specific sources |
| Replace special length accessor with count | Incorporated §6, declarative bounded method |
| Drop redundant space column from links | Incorporated §3, same-space constraint remains mandatory |

## 11. GBrain Integration Opportunity

**A · Standalone JM v2.** Most deployments can push facts directly to JM and retain one authority for each entity revision. The decision path needs only JM's database, configured map and local scoring runtime.

**B · GBrain as an entity source.** GBrain can own the Markdown page, timeline, discovered relationships and overnight synthesis. A tenant-authorized connector reads allowlisted fields via GBrain MCP, maps the remote page to a local opaque entity ID, and upserts a scoped snapshot with its source revision. Imports reject stale versions, redact free text, deduplicate retries and propagate source deletion. Scoring uses the committed local revision. Remote latency or an inaccessible page cannot change a replay. Expose source age and require a maximum freshness for deployments that need it.

**C · Feedback to GBrain.** With separate owner opt-in and a write-scoped credential, publish field names, support, method, epoch and held-out results in aggregate. GBrain Dream can prioritize corroborating those fields. Keep suggestions distinct from observed facts, cap updates per source, and never promote its synthesis to verified outcome evidence. The partnership flow is GBrain MCP → scoped entity snapshot → JM factor extraction → score → verify → centroid update → factor importance → GBrain enrichment.

**Proposed partnership pitch:** “Your agents remember everything. Ours learn what to do about it. MIT + Apache 2.0. MCP native on both sides.” GBrain is Garry Tan's MIT-licensed project. YC identifies him as its creator. The supplied “YC S26” batch affiliation is unconfirmed. JM's repository is Apache-2.0 and the site describes its existing local MCP tools. The hosted bidirectional adapter in B/C is a proposal outside the v2 delivery schedule. [GBrain](https://github.com/garrytan/gbrain) · [YC profile](https://www.ycombinator.com/people/garry-tan) · [JM license](../../LICENSE) · [JM MCP surface](../../../rgi-site/jm/index.html)

---

## 12. Forward: JM v3 — The Agentic Brain

**Proposed releases after v2.3. Sections 12–21 describe v3.0 shared judgment and v3.1 optional ingestion. Both use the explicit score and verify boundary.**

Every firm deploying AI agents faces the same problem: agents act independently. The triage agent doesn't know what the scheduling agent learned. The scheduling agent doesn't know what the billing agent discovered. Each agent has its own memory, its own model, its own evaluation rubric. The firm has no shared judgment.

JM v3 is the shared judgment layer. It remembers the permitted entities a firm interacts with, including patients, customers, vehicles, suppliers and tickets. It learns from verified decisions across agents, makes that learning available where it applies, and places an enforceable tenant-wide ceiling on authorized automation. Task routing remains with orchestrators and sequence definition with workflow engines. JM supplies institutional judgment beneath them.

Experienced employees already work this way. A nurse who notices a referral pattern can share it with the triage team. A service advisor who observes missed morning appointments can inform the scheduling desk. The computational equivalent must preserve what was actually observed, who could use it, and how much automation the evidence supports.

### Product thesis (verbatim)

JM v1 is a scoring API. JM v2 is a decision platform. JM v3 is
the firm's judgment layer.

v3 means: every agent in the firm reads from JM. Every verified
outcome improves JM. The conservation law bounds the whole system —
not just one category, but the firm's aggregate automation rate.

For ThetaRho: the ED's entity graph connects patients, physicians,
departments, protocols, and outcomes. A triage decision updates the
patient, informs the department's staffing model, and feeds back
into protocol effectiveness measurement.

For CDK: the dealer's entity graph connects customers, vehicles,
service records, parts inventory, and advisor performance. One graph,
one conservation bound, all seven AIVA surfaces.

No system in the market offers this. GBrain remembers. LangSmith
observes. Salesforce Einstein predicts. JM v3 learns, bounds, and
propagates — across entities, across agents, across time.

The passage above records the original product thesis. The market review in §20 found direct overlap with Aera and Palantir. Use the narrower, testable positioning in §20 for external materials. Actual learning remains conditional on evidence maturity, policy, epoch and gate status.

### Architecture sketch · NOT BUILT

1. **Cross-entity decision chains.** A verified triage disposition on a patient can update referral counts on the physician reached through `pcp_of` and a department's escalation rate. A future triage receipt can consume that physician-level aggregate through a declared map. In a dealer space a service event on the customer reaches the vehicle through `owns_vehicle`, then a parts record through `requires_parts`. The scheduling agent sees revised availability on its next score. All seven AIVA surfaces can share this graph where their permissions and maps permit.
2. **Shared graph, separate actors.** Triage, scheduling and billing score against scoped snapshots in the same space. A verified result can enrich a field read by another agent without an agent-to-agent protocol. Small changes commit with verification. The v2 Dream worker applies larger changes after commit and can recompute shared fields overnight. A consumer always sees a committed revision.
3. **Firm-level conservation.** Each space's category gate continues to assess its evidence. Across a tenant, pooled evidence and an atomic automation budget can reduce the permitted tier. Owners can inspect which gates were closed and why. The default closure order is newest-opened first.
4. **Progression.** v2.0 provides CRUD, extraction and scoring. v2.1 adds expressions and epochs. v2.2 adds importance and typed Dream enrichment. v2.3 delivers relationships and linked factors. v3.0 enables cross-entity rules, registered agent partitions and tenant conservation. The nullable attribution field shipped in v2.0 gains enforcement and learning semantics in v3.0. In v3.1, tenant-authorized connectors can populate the same entity state and propose typed links (§21).

## 13. JM v3 data model

Build on the hosted UUID, timestamp, JSON/JSONB, encryption, composite FK and Alembic conventions in §§2–3. In the following schema, IDs are UUIDs, times UTC, revision/sequence/count fields nonnegative BIGINTs, and payload/config fields validated JSON. State-bearing values are tenant-sealed. All space IDs reference active, tenant-owned spaces for admission. Database FKs enforce scope independently of admission.

| Relation | Key, contents and invariants |
|---|---|
| `propagation_rules` | PK `(space_id,id,version)`. `trigger_entity_type`, `trigger_field`, `target_relationship`, direction, target type, `target_field`, `rule_type`, `rule_config`, `enabled`, `created_at`, author-key ID and retired timestamp. Immutable versioned definitions, at most one enabled version per logical rule. Partial index `(space_id,trigger_entity_type,trigger_field,id) WHERE enabled`. |
| `agent_registry` | PK `(space_id,agent_id)`, name, bounded description, allowed entity types/categories, readable derived-field allowlist, per-category stricter thresholds, status, revision and creation/retirement times. Unique active name per space. Scope entries must resolve to the space's configured vocabulary. `agent_credentials(space_id,agent_id,key_id)` binds an active tenant key to an agent, with unique `(space_id,key_id)` and tenant-consistent parent FKs. Bind by server-verified ownership. |
| `tenant_conservation` | PK/FK `tenant_id`, `theta_min_aggregate` (finite nonnegative evidence signal), `max_automation_rate` (exact decimal [0,1]), `gate_closure_policy` (LIFO or LOWEST_ACCURACY), policy revision, enabled, updater and `updated_at`. Changes are audited and conditional on the prior revision. |
| `agent_partitions` | PK `(space_id,agent_id,map_revision)`. Prior identity, authenticated cold/live checkpoint, scorer revision and runtime counters. Composite registry/map FKs. Initialize from declared epoch prior. No per-agent state for the global partition. `decisions` gains nullable `partition_agent_id` in v3, FK `(space_id,partition_agent_id)` to registry. V2 `decisions.agent_id` and `entity_timeline.agent_id` already exist and remain nullable provenance UUIDs. The distinct partition column preserves historic global-learning semantics for old attributed receipts. |
| `propagation_work` and `propagation_effects` | Durable work keyed by `(space_id,source_event_id,rule_id,rule_version)` with encrypted frozen edge/source dependency manifest, cursor, attempt/lease token, next due, status and counts. Receipt and observation FKs bind the verified source. Effects unique by `(space_id,source_event_id,rule_id,rule_version,target_id,target_field)` record applied contribution or skipped reason, source subject, target, parent effect, depth, and source-time watermark. Link provenance to v2 source indices. Index pending work by `(due_at,id)` and effects by both source and target for erasure/recomputation. Retain lineage while any derivative is live. |
| `tenant_gate_windows` and `tenant_gate_members` | Window PK `(tenant_id,utc_day)` with `issued`, `act_authorized`, policy revision and sequence. Member keyed by tenant/space/category/partition/epoch, with verified-window statistics, evidence revision, opened sequence, overlay status and reason. Encode global partition with an explicit non-null tagged key for composite uniqueness on both dialects. Index `(tenant_id,locally_open,opened_seq,space_id)` and `(tenant_id,utc_day)` on space-level report rollups. Member changes and pooled statistics commit with score/verify. |
| Receipt and event additions | V3 adds nullable `tenant_policy_revision`, `authorization_tier` and `budget_day` on issued decisions for audit/reconciliation. Omitted for legacy rows. Rollups retain only anonymous counts after erasure. Extend event types/sources with `propagation`; preserve immutable v2 event shapes for v2 clients through negotiated projections. |

For reports use `tenant_gate_space_days(tenant_id,utc_day,space_id,issued,act_authorized)` with that composite PK. Scope agent-gate lookups by `(space_id,partition_agent_id,factor_map_revision,category,scored_at DESC,receipt_id DESC)`. Use `(from_entity_id,relationship,id)` and `(to_entity_id,relationship,id)` index seeks for propagation. Limit the eligible rule set to 32 per space/trigger. Use bounded static schema for config, finite numeric parameters and declared target types. SQLite uses equivalent partial indexes, FK enforcement and guarded transactions. Add FK-safe purge predicates for every relation.

Persist the shared chain budget in `propagation_chains(space_id,source_event_id,source_receipt_id,max_targets,max_effects,used_effects,status)`, PK `(space_id,source_event_id)`. Each work item points to this parent. A bounded target-membership set, sealed in the parent or stored as unique child rows, counts each target once even if two workers reach it through different rules. Reserve a target and an effect slot under the parent lock in the same transaction as the deduplicated effect. A duplicate spends neither slot. Include this parent and its members in revision 024 and reverse-provenance purge.

For pilot extensions, §20 defines the receipt-event key, source/time metadata and critical-field policy. Counts-only tenants (§18.1) bypass all case-level relations in this section.

## 14. JM v3 propagation engine

**Inputs and rule contract.** Only a newly accepted final verification with a source entity and a changed declared field starts a chain. `NO_LABEL`, duplicate observations, erased or retired epochs and raw decisions without entities create no work. Pin the map epoch, observed time, source revision, rule versions and source event at verification. A sample rule is `{"trigger_entity_type":"patient","trigger_field":"last_disposition","direction":"out","target_relationship":"pcp_of","target_type":"physician","target_field":"referral_outcomes","rule_type":"increment","rule_config":{"when_equals":"escalate","delta":1}}`. `copy` accepts one declared scalar and uses latest-source-time ordering. `increment` accepts bounded signed integer contribution with overflow checks. `aggregate` specifies sum/count/mean over indexed per-source contributions, with an explicit empty-set value. No custom code or network reads.

**Admission and execution.** The verify transaction computes changed paths and selects indexed rules. Resolve each typed edge in stable `(relationship,id)` order inside the same space. Track both distinct target entities and distinct `(rule,target,field)` effects across the chain, using a limit-plus-one seek for each traversal. Default budget **10 distinct target entities per source verification** across sync and deferred work, configurable 1–100. Multiple writes to an entity consume one target slot and one effect slot per distinct write. Also cap 32 rule evaluations per hop, three hops, and 100 total effects per chain. Distinct writes across two rules on one target count toward the effect cap. Owners must declare deterministic `first_n` priority or `reject_on_overflow` when registering. Record truncation/rejection and excluded count if cheaply available, otherwise a bounded overflow flag. A deferred run cannot multiply the budget.

**Transaction boundary.** One to four distinct targets execute under ordered space/entity locks in the verify transaction. Five or more, or an estimate above a 25 ms sync budget, writes an outbox row in that transaction and executes through Dream **after commit**. Zero targets is a completed no-op. The threshold applies to the whole verification, including multiple matched rules. Sync changes and their effect rows use one savepoint. On a recoverable sync failure roll back that savepoint and enqueue the entire frozen batch in the same transaction. A DB failure that prevents enqueue rolls back verification. Computation can continue at the next Dream poll. No worker can consume an uncommitted observation.

**Retries and graph changes.** Each chain carries a visited set over `(space,entity,field)` and a cumulative budget. Seed it with the source. Traverse breadth-first up to depth 3 in stable order. A cycle yields a skipped effect. If the original edge was deleted, the target retired, or its eligibility changed before deferred work, skip with reason. Never silently substitute a new neighbor. Workers use current lease tokens, rule policy, target CAS and the original source-time watermark. Commit each page of effects with its cursor. Uniqueness converts retries to no-ops while allowing another rule from the same event to update a different field. Retry transient failures with jittered backoff, maximum five attempts, then surface terminal status for an owner replay of the same work ID. Revoke a rule to cancel unapplied work. A derived update may feed another declared propagation rule within the same chain; it never creates a new verified observation.

**Retraction.** During subject erasure fence the space, cancel pending work, remove derived contributions by reverse lineage and recompute surviving aggregates. Restore the latest eligible prior source for copied fields, or clear them. Bump affected revisions and erase descendant receipts using v2.3 dependencies. Report counts and safe reason codes in audit. No raw clinical values appear in job diagnostics.

### 14.1 Cost model

Planning estimates for **incremental propagation work** on hosted PostgreSQL. The §3 probe measured a warm indexed seek returning 51 rows from 10,000 equal-time timeline events in 0.150 ms of server execution. That result supports the choice of indexed paging. It did not measure a network round trip, graph traversal, encryption, WAL flush, or lock contention. For the estimates below assume same-region pooled connections, warm indexes, 0.5–1.0 ms client/server RTT, 0.3–0.8 ms server work per small batched statement, 1–3 ms application work on the sync path, small scalar deltas, and no conflicting writer. Large TOASTed state, a cold cache, network tails and retries require separate measurements. No figure below is a production measurement.

| Path | Incremental database work and estimated latency | Locks and scheduling |
|---|---|---|
| Synchronous, 1–4 targets | **8–11 round trips** including savepoint/release: load eligible rules and bounded edge set, lock sorted parents/read versions, claim dedupe and budget, bulk-write state/effects/events and record progress. Use set-based writes. The existing verify BEGIN/COMMIT are common to both paths. `8 × 0.8 + 1` to `11 × 1.8 + 3` gives **about 7–23 ms** before contention or incremental commit flush. | Acquire target locks after discovery, hold through verify commit. Budget **4–15 ms** of remaining work under those locks, plus commit flush. Defer if the chain needs later hops, more than 8 sync effects, large payload processing, or its estimate consumes the 25 ms budget. |
| Deferred, ≥5 targets or over sync budget | **2–4 extra foreground round trips** for bounded indexed rule/edge preflight, freezing the manifest and enqueuing it with verify. Estimate **3–10 ms** for a small manifest. Each worker page of ≤16 effects uses **6–9 round trips** including claim/commit, dependency checks, dedupe and batched writes. Budget **8–25 ms active per page**, before contention. | Foreground holds no target mutation locks. Worker pages lock the affected rows in order through their own commit (roughly **4–15 ms** for small writes). A healthy idle queue adds **0–15 s** nominal first-poll wait with a **≤60 s** visibility target (§6.5). Report queue delay separately from compute time. |
| Default chain at its limits | **10 distinct targets total, up to 3 hops, 100 effects total**. These bounds compose across the whole chain: the work allowance is 100 effects, not 10 × 3 × 100 writes. At most **96 rule evaluations** (32 per hop across the frontier). Packing within hops takes at most **9 nonempty worker pages** because each hop can leave one partial page. Thus at most **4 + 9 × 9 = 85** incremental round trips on a healthy first attempt, including enqueue. A fully packed 100-effect chain takes 7–9 pages, about **56–225 ms active worker time** plus foreground and queue time. | Up to 100 deduplicated effect rows plus corresponding bounded event, membership and state writes. Commit between pages. Five failed attempts, expired leases or a busy tenant add load and wall time; the 85 estimate excludes them. |

For this budget, order and coalesce compatible rules by hop across the chain. A worker page is a single chain transaction even when several per-rule work records share its cursor; do not issue one claim or SQL statement per field. Bound preflight probes to the 32 selected rule/frontier pairs per hop and read at most the remaining target budget plus one indexed neighbor per probe. If admission cannot freeze the required manifest under the database deadline, roll back and return a retryable failure. Never substitute edges discovered after verification. On rollback of the sync savepoint the additional enqueue cost is outside the normal-path estimate.

Qualify on real PG with paired verifies on identical fixtures, propagation off/on, for 0, 1, 4, 5 and 10 targets and the depth-3/100-effect case. Record SQL round trips, rows touched, lock wait versus hold, commit time, end-to-end p50/p95/p99, queue age and worker pool occupancy. Repeat with 64 KiB states, concurrent writers and erasure. The sync acceptance criterion is **p95 incremental verify latency <25 ms including commit**. Lower the sync cutoff or defer on contention if the measured tail misses it.

For the §20 pilot, the immutable dependency manifest must retain original observation times and authority/conflict flags through each hop. A derived event's own processing timestamp is never evidence of fresh source data.

## 15. JM v3 multi-agent scoring

Registration is owner-only. The server generates a UUID or adopts an existing v2 attribution UUID after verifying that its credential belongs to this space's tenant. Display names and descriptions are screened. Bind one or more active keys with least privilege. Rotate bindings without changing the agent. Suspending an agent immediately blocks new scores, graph reads and derived writes under its identity. Retire identities without reusing their UUIDs. Retain the minimal registry stub until dependent receipt retention/erasure permits removal.

When an agent-bound credential scores, resolve the authenticated principal, tenant, space, agent status, entity type, requested category and all linked source permissions. Compare supplied `agent_id` with its binding; a bound key must supply its own ID in v3 agent mode. It cannot omit the field to use the global partition. An authorized unbound global credential may omit it. Existing v2 attribution keys keep their prior behavior until the owner explicitly activates agent mode. For mixed categories the owner grants each input mode separately. Raw scoring still requires category permission, even without an entity. Do not expose other agents' importance, gates, state or derived fields through linked traversal. An agent can read only its permitted projections and can write facts only with an explicit writer capability and field allowlist. The owner controls broad CRUD. Verification additionally requires the verifier role and receipt scope. Resolve the learning partition from the issued receipt, never from a field supplied at verification.

**Learning and attribution.** Score against the agent's current `(space,agent,epoch)` partition and its cold comparator. Verify writes exactly once to that same active partition with issuance-time factors. A historic/global receipt continues to train only under its original v2 rules. A retired partition can finalize evidence without advancing a live checkpoint. Authenticate tenant, space, agent, epoch, scorer revision and prior identity in checkpoint MACs. Map rollover starts new partitions lazily under a unique key. Cap active agents per space at 64 by default. Per-agent importance computes mean absolute centroid displacement from **that agent's prior**, plus support/default counts for that agent's 100 most recent issued receipts. Low support and zero displacement use §6 semantics. A result cannot establish causal feature importance.

C27’s adapter also reads `spaces.tensor` directly using the hosted score revision to display one centroid coordinate. Keep that legacy projection valid for its unattributed global receipt. If the epoch/revision has moved or the receipt uses an agent partition, suppress the overlay or read the authorized issuance partition at its exact revision. Never display a global coordinate as evidence of learning by an agent. [CDK centroid reader](../../experiments/cdk/live_adapter.py)

**Per-agent gates.** Maintain a category window per agent plus the existing space/category evidence gate over its scoped receipts. An agent can require higher verified count, confidence or evidence threshold, never relax the underlying conservation law. For `agent_id=None`, use the established global scorer. Effective automation requires the space gate, agent gate when applicable, tenant evidence floor and rate admission. For example the triage agent can be OPEN for `chest_pain` while the scheduling agent is CLOSED for lack of verified support. Return local/effective status separately on the new gate endpoint. Keep raw score and verify response shapes compatible.

### 15.1 Cross-agent learning

**One final observation has exactly one possible training destination:** the partition recorded on its receipt. A final for agent A may advance A's centroid checkpoint when the epoch, evidence window and learning gate permit it. It never updates agent B's centroids, the unattributed global partition or another agent's cold comparator. Global receipts train the global partition under the same rules. There is no merge, averaging, global-comparator opt-in or retroactive redistribution. Different categories can represent different actions and feature meanings. Even on identical axes the agents can have different priors, permissions and outcome mixes. Sharing parameters would blur attribution and could transfer restricted evidence.

**What B can learn from A.** A new eligible final can update a declared field on the same subject via the post-verify hook, or on a related subject via a §14 propagation rule. B's next score changes its input only if B can read that committed field and its map uses it. A scheduling agent might read a newly permitted referral count after triage verification. Before a deferred effect commits B sees the previous revision. A raw-factor request sees only what its caller supplies. Replaying B's historic receipt always uses its issuance snapshot. B's next ranking can change through the new vector; its partition revision and tensor remain unchanged until B receives eligible evidence of its own.

A's evidence can also change space/tenant evidence counts, so B's permitted automation tier can change **without changing B's vector or action ranking** (§16). The §12 thesis refers to this shared evidence and permitted institutional knowledge. It does not guarantee a model update or better accuracy from each observation. Proof: snapshot A, B and global checkpoint hashes; verify once for A, then replay. Assert at most one update to A, identical B/global hashes, correct visibility before/after a deferred effect, no disclosure to an unauthorized agent, and exact deduplication of pooled evidence.

Use CDK EX-5’s independent scorers and receipt-specific outcomes as the dealer regression fixture. Fan-out of a business fact can make it visible to several surfaces. Only an eligible executed action with its own mature evidence can train the corresponding partition. An ambiguous or unsupported result cannot manufacture downstream labels. EX-6 recorded the same first gate opening at 73, 79 and 76 local decisions for transfer and cold start on the three seeds. The pilot has no demonstrated transfer speedup to use as an acceptance threshold. [Fan-out replay](../../experiments/cdk/fan_out.py) · [Fleet-transfer replay](../../experiments/cdk/fleet_transfer.py)

## 16. JM v3 tenant-level conservation

**Policy and units.** A tenant admin sets `theta_min_aggregate`, a minimum dimensionless evidence signal, and `max_automation_rate`, a fraction between 0 and 1. Comparing an automation percentage directly to the existing `theta_min` would mix different units. A stricter tenant policy can close or downgrade any locally open gate. No tenant setting can reopen a closed space or agent gate.

Maintain one observation per receipt in the pooled evidence calculation. Include the latest 100 issued receipts per active space/category, counting them once even if attributed to an agent. Sum `I` issued, `V` final verified and `C` confirmed across those disjoint windows. Compute `alpha=V/I`, `q=C/V` and `signal=alpha*q*V` with zero signal for empty denominators. Require `V>=20` and `signal>=max(existing_conservation_threshold(alpha,V), theta_min_aggregate)` using the hosted calibration routine under its valid input domain. Dropping a space, epoch rollover, verification and erasure update the relevant member and tenant sums under the same fence. A separate agent window may tighten admission but never enters this sum a second time.

**Automation budget.** For a UTC calendar day across all tenant spaces, `A/N = sum(automated_decisions) / sum(total_decisions)`. Define `automated_decisions` at issuance as committed receipts **authorized for ACT**; all committed new scores enter `N` (SHADOW, PROPOSE and ACT). Replays, rejected scores and verifications enter neither. These APIs bound JM-issued authorizations. Whether an external agent executed an authorized action requires execution telemetry and is a separate reported measure. Do not infer execution from a recommendation or subsequent confirmation.

Before commit lock the current tenant policy and UTC-day budget row, calculate the candidate tier, and grant ACT only if local and pooled evidence pass, no overlay vetoes it, and `(A+1) <= rate_limit*(N+1)`. Otherwise issue the best permitted human-review tier and increment only `N`. Use fixed-point integer cross multiplication. For a ceiling of 25%, a fresh day permits three human-review receipts then at most one ACT on the fourth. Unused budget never carries forward. Atomically record tier/day/policy revision with the receipt and per-space and tenant counts. The counter and receipt insert share rollback, tenant erasure, idempotency and month-boundary fences. If the authoritative counter cannot be read, withhold ACT. Reads and dashboards can use cached snapshots; an asynchronous refresh cannot authorize ACT.

**Concurrency and reporting scope.** Keep the v2 order of scope/lifecycle fence, sorted space/entity locks, then tenant lock. Under the tenant tail take the policy, day and summary locks in a fixed order. A policy update that already holds that lock updates tenant-owned overlays only and never waits on a space row. A policy revision mismatch restarts an in-flight admission check. Training uses eligible verified evidence even while the tenant withholds ACT, so a closed automation budget can recover. A replay returns its original issuance tier and consumes no second authorization. Execution integrations must deduplicate by receipt ID. Keep already-issued historical space/day counts in tenant totals when a space is later closed or a subject is erased.

**Closures and reopening.** Evaluate locally eligible members by `(space,category,partition,epoch)`. Assign a monotonic tenant sequence when a local gate opens. LIFO suspends the newest eligible member first, with stable scope IDs for ties. LOWEST_ACCURACY suspends the least-supported Wilson lower bound for confirmed/final first (then lower point estimate, newest, stable scope). Return the evidence counts with the ranking. To plan closures, rank active members and remove their recent ACT demand from the projection until projected tenant demand fits the budget. Insufficient pooled evidence suppresses all ACT. Persist reason, revision, ordering and overlay state. Reevaluate on local transitions, policy changes and at least once per minute. Reopen eligible members in reverse closure order after two consecutive evaluations with headroom. The atomic per-receipt bound applies between evaluations. Lowering the ceiling mid-day cannot undo earlier grants: suspend new ACT until the ratio fits the new ceiling; report the overage and policy effective time. Surviving tenant/day usage counters persist as non-identifying counts when a subject is erased.

**Aggregated reads.** The report joins the tenant's owned spaces to `tenant_gate_space_days` on tenant, space and UTC day. Use an outer join for spaces with zero traffic. Aggregate `SUM(act_authorized)/NULLIF(SUM(issued),0)`; never average percentages across spaces. Example: two spaces with 2/2 and 0/98 yield **2%** tenant-wide. Report an empty period as null. Expose sorted, tenant-scoped cursor pages by `(automation_rate DESC NULLS LAST,space_id)`, snapshot day and policy revision. Flag a space near the tenant threshold at 90% of a positive configured ceiling; a zero ceiling flags any ACT. The single-row tenant gate summary is O(1) for counters. Membership and reporting queries are bounded indexed pages. Read-your-write for admin policy changes is mandatory.

For reconciliation, the unrounded daily authorization ratio can be computed from the space rollups with this query. The primary key starts with the two equality predicates. The commit path checks the locked tenant row and does not run this aggregation for each receipt.

```sql
SELECT COALESCE(SUM(act_authorized), 0) AS automated_decisions,
       COALESCE(SUM(issued), 0) AS total_decisions,
       1.0 * SUM(act_authorized) / NULLIF(SUM(issued), 0) AS automation_rate
FROM tenant_gate_space_days
WHERE tenant_id = :authenticated_tenant AND utc_day = :budget_day;
```

For deployments enabling the §20 freshness policy, apply the critical-input veto before ACT admission and include freshness in read-only policy previews. Downstream acknowledgements and business KPIs never retroactively change the issuance budget.

## 17. JM v3 API contract

Existing standalone prefix `/v1`, mounted prefix `/jm/v1`. In this table `S=/v1/spaces/{space}` and `T=/v1/tenants/{tenant}`. Request schemas reject unknown fields. Mutation retry keys use the existing UUID `Idempotency-Key` pattern; updates to existing policy or agent configuration also require `If-Revision`. Cursors authenticate scope, filters, day and snapshot watermark. Owner refers to a tenant-authenticated space owner. Tenant admin is an explicit tenant-scoped permission, separate from the existing global service-admin endpoint. Bootstrap it through an audited grant to the verified tenant owner. A path UUID or an `agent_id` grants no authority.

| Route | Input and success response | Access / semantics |
|---|---|---|
| `POST S/propagation-rules` | §14 definition plus `enabled`; 201 `{id,version,enabled,definition}`. Replacement identifies prior rule/version and uses CAS. | Owner. Validate endpoints, target permissions, types, bounds and graph compatibility before storing. |
| `GET S/propagation-rules` | `enabled`, `cursor`, `limit`; 200 `{items,next_cursor}`. | Owner. Include version and safe final/in-flight counts. |
| `DELETE S/propagation-rules/{id}` | 204 idempotent retirement for an owned known rule. | Owner. Cancel future/unapplied effects, preserve historical contributions and provenance. |
| `POST S/agents` | `{name,description,allowed_entity_types,allowed_categories,read_fields,key_ids,gate_overrides}`; 201 `{agent_id,space_id,status,revision,...scopes}`. | Owner, validate key ownership. No secret material in the response. |
| `GET S/agents` | Scope-bound cursor; 200 agent pages. | Owner. |
| `PATCH S/agents/{id}` / `DELETE S/agents/{id}` | PATCH scope/bindings/status with CAS; 200 revised registration. DELETE retires, 204. | Owner. Revoke pending access on commit. Stable receipt linkage survives rotation. |
| `GET S/agents/{id}/importance` | `category`; 200 `{agent_id,factor_map_revision,decisions_analyzed,method,factors}`. | Owner or the bound agent for its own allowed category. |
| `GET S/agents/{id}/gate` | `category`; 200 `{local,space,tenant_allowed,effective,reason_codes,evidence_revision}`. | Owner or self. Counts, evidence floor and basis included. |
| `GET T/gate` | 200 `{as_of,policy_revision,I,V,C,signal,theta_min_aggregate,max_automation_rate,issued,act_authorized,automation_rate,status,reason_codes}`. | Tenant admin or tenant owner with read permission. Unconfigured tenant reports `enabled=false`. |
| `PUT T/conservation` | `{enabled,theta_min_aggregate,max_automation_rate,gate_closure_policy}`; 200 versioned policy. | Tenant admin, CAS and audit mandatory. Only `LIFO` and `LOWEST_ACCURACY`. |
| `GET T/automation-report` | `day`, `cursor`, `limit`; 200 `{as_of,tenant_totals,policy_revision,items,next_cursor}`. | Authorized tenant summary reader. Include per-space local/overlay gate, counts, rate and near-ceiling flag; omit subject data. |
| `POST S/score` | v2 raw/entity shapes plus optional `agent_id`. Returns existing `Score` or entity-specific projection, 201 new or 200 replay. | Bound scorer or owner. Freeze partition and tenant budget result on issuance, retain them on replay. |
| `POST S/verify` | Existing receipt/evidence input and `Verification` output. | Verifier. Synchronicity and durable post-commit processing follow §14. Only a new final outcome triggers rules. |
| `GET S/entities/{id}/timeline` | Adds optional UUID `agent_id` filter to signed cursor; strict v2 clients receive existing event vocabulary. | Scoped owner; agent with explicit read grant only sees its projection. Opt in to extended events with `event_schema=3`. |
| `GET S/factors/importance` | Optional `agent_id` aliases the registered agent's view. Omission selects the global partition. | Owner or appropriately scoped self. Other agents cannot enumerate support. |

Ordinary entity reads/writes also enforce the registered actor's field/type policy. Changes to ownership, status or grants are rechecked at commit. Return 401 missing credential, 403 insufficient permission, scoped 404 foreign/missing object, 409 stale revision or conflicting replay, 422 invalid rule/field/shape, 428 missing update precondition and 429 rate/quota. None of these responses discloses a foreign agent's membership. All routes share existing tenant HTTP limits. Only newly issued scores and eligible final verifications consume monthly units. Rules, budgets and background work add no billable score.

The pilot-only event and preview routes, permission scopes and response semantics are in §20. Aggregate-only tenants use the separate strict admission contract in §18.1.

## 18. JM v3 migration, security, performance and testing

**Upgrade from v2.3.** The requested schema necessarily exceeds two tables: rules, agent registry and tenant conservation alone have three distinct owners and lifecycles. Durable deduplication, registered key bindings, separate learning partitions and race-free budget enforcement also need the support relations in §13. Both nullable provenance columns already exist in v2.0. Add only the v3 partition/policy columns to decisions. Never attach a newly registered agent to historic learning by interpreting a legacy UUID.

1. In JM-V3-01 create the next hosted revision after the actual v2.3 head (candidate `024_jm_v3_propagation`, after `023_entity_dependencies`). Add rules, durable work, effect lineage, indexes, purge predicates and event-schema compatibility. Flags default off in restored or upgraded installations.
2. JM-V3-02 adds registry, binding, partition storage and nullable receipt partition in `025_jm_v3_agents`. Existing shapes, checkpoint versions and global digests remain valid. Use a copy-on-first-use prior for a new registered partition, never clone learned global history as agent evidence.
3. JM-V3-03 adds tenant policies, day/member rollups, permission grants and nullable policy evidence on receipts in `026_jm_v3_conservation`. Keep staging tables or online indexes separate from production activation where lock duration requires it. Bootstrap evidence members from receipt-scoped windows while tracking a sequence watermark; reconcile writes since that watermark under the tenant fence. Activate atomically at a UTC day boundary with all serving writers upgraded. For a fresh opt-in tenant use a new budget period. Do not pretend to know historical ACT counts when the relevant event is unavailable.
4. Run tenant/subject restore and dependency replay before readiness; old binaries must remain fenced once v3 writes are enabled. Turn off propagation, registered mode and firm ACT grants independently for rollback. Drain leases and preserve audit/history. Physical downgrade is supported only with no dependent v3 rows. Test 023→026, upgrade replay, concurrent migrations, populated refusal and a complete empty round trip on PostgreSQL and SQLite.

**Security.** The tenant boundary is the outer fence. Keep linked traversal and propagation within a space; aggregate tenant reporting is a separate authorized read. Give each rule a durable owner-granted capability restricted to its declared source and target fields. Intersect that grant with tenant status, current policy and the original actor's permitted disclosure boundary. No rule can use a derived field to convey an otherwise forbidden value to a less privileged agent. Attach source access labels to derivatives and enforce them on subsequent factor extraction, timelines and SDK reads. Background jobs use service identity scoped to one tenant/space/rule version, never an acting owner's reusable key. Screen logs and audit identifiers. Erasure/restore includes contributions, work, neighbor receipts, hooks, partitions as applicable and cached material. For clinical and other retention-sensitive deployments, §18.1 specifies a separate counts-only gate, raw-only scoring and the migration boundary with current hosted ZDR.

**Operating targets (to qualify).** Preserve v2's end-to-end p95 <200 ms for scoring on the declared pilot benchmark. Target p95 <25 ms incremental synchronous verification cost, deferred work visible within one Dream poll (target ≤60 s for an idle queue) and p95 <200 ms for bounded report pages. Measure same-space hot keys, 10-target chains at depth 3, two replicas, 64 agents, one large tenant versus many small ones, restore backlog and worker pool exhaustion. Hard-enforce caps, page sizes ≤100, per-tenant fair worker concurrency and backoff. Expose source-to-effect lag, depth/overflow skips, pending retries, CAS conflicts, gate closure reason and budget contention. Use a short authoritative tenant commit tail for strict admission. If the tail saturates, withhold extra ACT grants and report queue/503 pressure. Never substitute a stale cache or drop the limit for throughput.

**v3.0 qualification (45 planned proof groups).** JM-V3-01 owns 13 for rule compilation, 0/4/5/10/11 targets, depth/cycles/diamonds, frozen edges, rollback, retries, lease takeover and retraction. JM-V3-02 owns 12 for credential binding and rotation, isolation, masked reads, spoof/missing ID rejection, null/global fallback, partition MAC/epoch transitions, agent importance and stricter gate. JM-V3-03 owns 12 for pooled weighted evidence, no agent double counting, LIFO and accuracy tie order, zero denominator, integer cap under races, replay, day rollover, ceiling change, scoped admin and report consistency. JM-V3-03 owns 8 for dual-dialect migration/restoration, legacy wire/SDK compatibility, cross-entity clinical and dealer journeys, purge of multi-hop derivatives, crash recovery, load and tenant isolation. Use deterministic simulated races, a serialized reference implementation for gate arithmetic and actual PostgreSQL concurrent sessions for the hard budget check.

### 18.1 Zero Data Retention mode

**Contract boundary.** The current hosted `tenants.zdr` contract omits `decisions.factors` and requires the caller to resupply factors with a commitment for learning. It still writes decisions, request commitments, responses, observations and receipt IDs in audit. The aggregate-only profile specified here is a **new, explicitly enrolled raw-scoring mode** for tenants such as ThetaRho. Existing factor-redacted tenants keep their documented replay/verify contract. A deployment must pass the storage and recovery tests below before offering the aggregate-only guarantee.

| Category | Aggregate-only contract |
|---|---|
| Durable operational state | Tenant credentials, non-subject configuration, approved static scoring prior, coarse billing totals and retention policy. For the gate keep only non-subject counts by tenant/approved space, category and epoch, plus aggregate sequence/watermark and expiry. Optional tenant budgeting retains only day-level issued/ACT totals and policy revision. These counts contain no patient, encounter, agent, receipt or reference identifiers. Operational account metadata still identifies the customer organization. |
| Transient only | Raw factor vector, recommendation and output envelope in request memory. Return the score to the authorized caller, who owns any case history. Disable body/response capture, tracing payloads, caches, dumps, persistent retry queues and exports on this path. Reject subject references/tags at ingress in the strict wire contract. |
| Prohibited at rest | Entity state, timeline, links, per-case factors or commitments, decisions/receipts, response snapshots, observations, per-receipt audit/outbox events, timestamps attributable to a particular case, and learned per-case or agent checkpoints. The rule applies to replicas, worker stores, logs, backups and telemetry. Audit enrollment and policy changes without clinical data. |
| Unsupported capabilities | Raw scoring against the approved prior only. Disable hosted online centroid updates, all factor importance, agent attribution/partitions, entity CRUD, Dream, propagation, receipt search/replay, execution history, preview and precedent search. Reject these operations before writing. The strict profile cannot reconstruct a lost per-case response or accept a legacy receipt verification against a server ledger. |

**Computing conservation from counts.** Keep case-level evidence and deduplication in the caller's authorized verifier. It submits a signed, expiring *replacement snapshot* for the most recent up-to-100 issued scores in one approved category/epoch, including issued `I`, final `V`, confirmed `C`, evidence basis counts and a monotonic window-end issuance counter. Enforce `0 ≤ C ≤ V ≤ I ≤ 100`, source counts summing to `V`, and the configured evidence trust policy. An authenticated aggregate sequence orders revisions to the same window when a late final arrives. Only the enrolled attester may sign; it must verify individual receipts/evidence locally and exclude duplicates. Bind signature to tenant, space, epoch, category, window end, sequence and expiry. Validate transiently and CAS-replace the latest counts. An old sequence cannot add support. A duplicate snapshot is a no-op. The caller retains the evidence needed to audit its attestation. JM cannot independently revalidate case membership from anonymous counts.

Use a dedicated aggregate-only raw-score handler with factors, category and expected issuance sequence. It returns a caller-held signed issuance envelope, including scope, category, epoch, sequence, recommended action and tier. The verifier authenticates the envelope locally and signs the aggregate snapshot. An owner-enrolled aggregate-verifier credential submits that snapshot on a separate scoped endpoint. The server does not route either handler through the receipt-writing `flows.score`/`flows.verify` transaction or the case-level ledger trigger. Validate `I=min(100, issued_in_category_epoch)` and the latest issuance watermark. If a required pooled category snapshot is stale, firm admission withholds ACT. Keep only the latest aggregate snapshot and necessary aggregate accounting in JM; the caller owns any individual receipts/replay logic.

Use the existing calibration function on `alpha=V/I`, `q=C/V` and `alpha*q*V`, the minimum of 20 finals, and the usual Wilson tier conditions. Empty, stale, inconsistent, disallowed or missing evidence yields CLOSED/SHADOW. Sum disjoint current category windows once for the tenant evidence floor (§16). ACT requires a fresh snapshot for the immediately preceding issuance watermark, the local gate and the tenant ceiling. Strict admission uses a caller-coordinated monotonically increasing issuance sequence per space/category. In one transaction compare the expected previous counter, check policy and atomically advance counters with any ACT debit. A repeated or out-of-order sequence returns a conflict with no new authorization and no response reconstruction. A lost response counts conservatively as issued. Without that protocol or a trusted aggregate verifier, withhold ACT. Never fill missing evidence with defaults. Limit report resolution to approved cohorts, suppress small-cell breakdowns and restrict access to tenant admins. Aggregate storage alone is no assurance of anonymity in small clinical cohorts.

**Enrollment and conversion.** Provision the strict profile in a clean namespace, with a signed aggregate-verifier binding and a tested erase/restore admission policy. Do not relabel a legacy database or its backups as counts-only. For strict → full, require an authorized owner to choose the new retention policy and effective time. Create a fresh full-retention tenant/space, issue new scoped credentials and install the declared fields/map. The caller can then import authorized facts from its own records via the ordinary bounded upsert path. Recheck purpose, allowed fields and source permissions before import. Start a fresh full-mode gate epoch, prior and receipt history. Do not backdate consent or reconstruct historic cases from counts. Keep old aggregates isolated until their retention deadline, then remove them under tenant policy. Coordinate billing cutover once for the effective period.

**Release proof.** Exercise strict raw score, duplicate/concurrent sequence, expired/replayed aggregate, signed late final, restart, reporting and restored backups. Inspect every product and auxiliary store after scoring/verification with a synthetic sentinel. Require zero per-case rows, factor/identifier payloads or receipt-linked audit events. Compare accepted aggregate gate results with a caller-side reference of the same window. Test refusal of agent/entity calls and authorized caller-side reimport into a fresh full space. These cases supplement the legacy factor-redacted ZDR regression suite.

## 19. JM v3 execution sketch · post v2.3

| Prompt | Dependency and deliverable | Effort |
|---|---|---|
| JM-V3-01 · Astra/high | Slot 9, after JM-V2-10. Rules, sync/deferred effects and revision 024. Parallel with JM-V3-02. 13 tests. | 3 days |
| JM-V3-02 · Astra/high | Slot 9, after JM-V2-10. Registry, partitions, importance/gate and revision 025. Parallel with JM-V3-01. Integrate 024→025 before Slot 10. 12 tests. | 3 days |
| JM-V3-03 · Astra/high | Slot 10, after both branches. Tenant conservation and revision 026, followed by integrated compatibility, recovery, load and pilot qualification. 12 + 8 tests. | 3 days |

v3.0 takes **6 elapsed working days** with two parallel sessions in Slot 9 (9 engineer-days, 45 proof groups). v2.3 evaluation finishes in JM-V2-10. v3.1 follows the qualified v3.0 release.

| v3.1 prompt | Dependency and deliverable | Elapsed days | Proof groups |
|---|---|---:|---:|
| JM-V3-04 | After JM-V3-03. HubSpot reference connector, shadow calibration harness, source adapters and Dream intake. | 8 | 20 |
| JM-V3-05 | After JM-V3-04. Scoped identity resolution, founder calibration gate, correction and erasure. | 5 | 14 |
| JM-V3-06 | After JM-V3-05. Edge discovery, field extraction, suggestions and end-to-end qualification. | 6 | 16 |

Budget **19 additional working days** for v3.1, **25 elapsed for v3 overall**. The 50 planned v3.1 proof groups divide 20/14/16 across the three prompts. Engineering estimates assume source sandboxes are available. Report calendar time waiting for 50 reviewed events separately. The [dispatch plan](jm_v2_execution_plan_v1.md) defines the release evidence. Strict aggregate-only mode (§18.1) and the three separate pilot extensions (§20) retain independent sizing. Ingestion uses ordinary source watermarks and scoped factors without requiring those extensions. Timing targets in §§6.5 and 14.1 still need measurement.

## 20. Competitive landscape and v3 feature additions

**Positioning decision.** Retire the “nobody offers this” claim. §12 preserves the original thesis as a quotation. The defensible claim is specific and testable: **JM v3 is designed to learn centroid updates receipt by receipt from eligible verified outcomes, bound automation through conservation gates, and propagate authorized context changes across linked entities with traceable provenance.** Demonstrate all three on the same pilot workflow. The comparison below describes documented capabilities, not benchmark results or proof of market exclusivity.

| Firm / product | What the vendor documents | What this means for JM |
|---|---|---|
| **Aera Decision Cloud** | Enterprise-wide decision memory, decisions in business context, user responses and rejection reasons, expected and actual impact, and learning from outcomes. [Decision data model](https://www.aeratechnology.com/decision-data-model/) · [Agentic intelligence](https://www.aeratechnology.com/technology/agentic-ambient-intelligence/) | Closest direct comparator. Decision memory plus feedback is already a product category. Test whether JM gives a customer better evidence about a specific authorization, execution and business outcome. |
| **Palantir Foundry / AIP** | Successful action submissions can become queryable Ontology objects. Its beta Scenarios feature runs isolated what-if analyses with actions and functions. [Action log](https://www.palantir.com/docs/foundry/action-types/action-log/) · [Scenarios](https://www.palantir.com/docs/foundry/ontology/overview-ontology-scenario) | A graph and an action log are established capabilities. Give the owner a way to inspect the impact of a proposed gate or propagation rule before activation. |
| **Hexagon / Milo Company Brain** | Cited company memory links decisions, exceptions and entity relationships. Live source reads can check facts that have changed since the synthesis. [Company Brain documentation](https://joinhexagon.com/docs/company-brain) | Make prior decisions retrievable as evidence. Keep source age and applicability visible when one agent reuses another agent's experience. |
| GBrain | Entity pages, relationships and agent recall. Its retrieval ranking does not issue verified business-action decisions. [Architecture](https://github.com/garrytan/gbrain#architecture) | Optional source of entity facts (§11). |
| Mem0 / Zep | Memory and retrieval for agents. The comparison here concerns the absence of a documented JM-style outcome-to-centroid learning loop in their memory interfaces. [Mem0](https://docs.mem0.ai/) · [Zep](https://help.getzep.com/) | An agent-memory adapter could supply context through an authorized snapshot. |
| LangSmith | Trace observability, datasets and offline/online evaluation. A trace evaluator measures behavior. JM also updates the action policy from verified outcomes. [Evaluation](https://docs.langchain.com/langsmith/evaluation-types) | Use trace evaluation to inspect behavior. JM verification owns checkpoint changes. |
| Salesforce Einstein Discovery | Trained models serve predictions on records. Batch model training and prediction serving are the relevant comparison. Its prediction API does not specify receipt-by-receipt centroid updates or a JM conservation gate. [Prediction API](https://developer.salesforce.com/docs/platform/einstein-discovery/guide/bi-edd-prediction-service-predict.html) | Compare operational feedback, evidence gates and issuance-time replay for a specific use case. |
| Databricks Feature Store | Governed features, lineage and online serving. [Feature Store](https://docs.databricks.com/aws/en/machine-learning/feature-store/) | An authoritative upstream source can supply versioned features and observation times. |
| **Glean Enterprise Graph** | Permission-aware organizational context connects people, projects, products and processes for agents. [Enterprise Graph](https://www.glean.com/enterprise-context/enterprise-graph) | Integrate authoritative context where useful. §15 already requires access checks on linked fields; the additional requirement is explicit behavior when a critical field becomes stale. |
| **Microsoft Agent 365 / OpenAI Frontier** | Microsoft documents agent inventory, identity-based access and ownership tracking. Frontier describes shared business context, agent evaluation and feedback across enterprise workflows. [Agent 365 integration](https://learn.microsoft.com/en-us/azure/foundry/agents/concepts/agent-365-integration) · [Frontier](https://openai.com/index/introducing-openai-frontier/) | Treat identity and execution platforms as integration partners. A future binding can map a tenant, external issuer and subject to the local registry after authentication. The §15 partition remains the unit of learning. |

### Graphon and the ingestion boundary

**Graphon supplies pre-model context. JM supplies post-decision learning.** A purchasing agent could retrieve a cited supplier notice from Graphon, admit its approved facts through a JM connector, and explicitly score whether to expedite a purchase order. Only after an authorized verifier reports the executed action and an eligible outcome can JM update the relevant partition. A later decision can use the resulting supplier history. That sequence makes the “agentic brain of the enterprise” claim testable. Integration with Graphon is a proposed use of the connector contract.

**HubSpot support pilot.** Graphon documents retrieval and cited answers over an inferred graph. JM’s proposed proof starts with a HubSpot CRM event, resolves a typed customer, and extracts scoped support factors. The support agent explicitly scores the eligible ticket. Once a verifier supplies a mature outcome and the gate permits learning, JM updates the issuing action centroid. Demonstrate the receipt and before/after checkpoint revision. A replay or an unrelated deal event produces no decision. The published Graphon retrieval API does not document this post-decision update. [Graphon API](https://docs.graphon.ai/api) · [Pilot configuration](#211-pilot-configuration)

| Capability | Graphon, public product and API | JM v3, proposed |
|---|---|---|
| Entity discovery | Upload multimodal objects without declaring an ontology. Graphon describes learning a corpus-wide schema. Industry coverage calls this schema-free, self-supervised ingestion. The public API documents storage and retrieval, without specifying its entity identity or training algorithm. | Owners enroll sources and admissible types. A scoped resolver creates or links identities and routes ambiguity to review (§21.4). |
| Relationship discovery | The indexer finds connections across files. Graph topology guides retrieval and cited answers. | Same-event mentions, time-ordered state changes and explicitly declared links carry distinct evidence (§21.5). |
| Learning from outcomes | The reviewed interfaces describe learning corpus structure. They do not document a receipt-bound business-action update. | A mature, eligible verification can update the issuing partition's action centroids (§§5 and 15). |
| Propagation | Search and answer use inferred relationships across the corpus. No verified-decision effect protocol was documented in the reviewed API. | Verified outcomes can change authorized fields along admitted links under a bounded rule with retractable lineage (§14). |
| Automation bound | Collection permissions control retrieval. A mathematical ceiling on business-action authorization was not documented. | Local evidence gates and an atomic tenant ACT budget bound authorizations (§16). |
| Factor importance | Cited sources explain an answer. The reviewed sources do not describe measuring which action factors moved with verified outcomes. | Rank mapped axes by displacement from the epoch prior with reported support (§6). Test candidate predictors separately on held-out outcomes (§21.6). |
| Benchmarks | ATM-Bench measures multimodal memory QA/recall, LoCoMo long-conversation memory, and DolphinBench memory-dependent tool tasks. Graphon's DolphinBench submission reports 504/600 on its own run. | The existing evals report decision accuracy. The v3 pilot measures paired accuracy over time, evidence coverage and ACT authorizations on the same decision stream. A cross-product accuracy ranking would require a common task and protocol. |

Graphon's engine documentation identifies a GPU blob indexer, query engine, metadata database and blob storage. The vendor describes automatic schema inference. The self-supervised characterization comes from reporting. The API does not publish a training objective. Sources reviewed 10 December 2026. [Industry reporting](https://onebn.club/en/article/graphon-secures-35-million-for-ai-memory-technology) · [Architecture](https://docs.graphon.ai/engine) · [Cloud API and storage](https://docs.graphon.ai/api) · [Graphon schema and benchmark descriptions](https://graphon.ai/) · [LoCoMo protocol](https://snap-research.github.io/locomo/) · [DolphinBench submission](https://github.com/mem0ai/dolphinbench/pull/12) · [JM evaluation source](../../../rgi-site/evals/index.html)

| Product | What the operator supplies | What the product creates or connects |
|---|---|---|
| Graphon | Choose a workspace/bucket and write files through S3-compatible storage, HTTP or the CLI. | Automatically indexes content, infers structure and uses cross-file connections at retrieval. Its public contract centers on files and queries. [Product](https://graphon.ai/) · [API](https://docs.graphon.ai/api) |
| Rowboat Labs | Connect selected work accounts and sources such as email, meetings or Slack. Users can inspect and edit notes. | Turns source material into a persistent local knowledge graph with backlinked Markdown notes. The documented setup demonstrates low-configuration work-source ingestion. A generic SAP entity-resolution contract is not specified. [Rowboat](https://www.rowboatlabs.com/) · [Project and integrations](https://github.com/rowboatlabs/rowboat) |
| Letta (formerly MemGPT) | Give an agent conversations or project files, initialize memory and choose its memory policy. Humans can also edit memory. | Agents write durable facts to a versioned memory filesystem. Background dreaming can reorganize memory. A person or project can be represented and referenced in those files; the cited contract does not prescribe canonical typed nodes or automatic enterprise edge resolution. [MemFS](https://docs.letta.com/concepts/memfs) · [Memory and dreaming](https://docs.letta.com/configuration/memory) |
| Zep / Graphiti | Submit messages or text/JSON episodes to a scoped graph, with source time and optional custom types. | Extracts and deduplicates entities, builds temporal fact edges, tracks validity and links derived material to its source episodes. This is direct overlap with JM's discovery goal. [Episodes](https://help.getzep.com/graphiti/core-concepts/adding-episodes) · [Entity resolution](https://help.getzep.com/entities) · [Graph model](https://help.getzep.com/graph-overview) |
| Mem0 Platform v3 | The app calls `add` with messages and a user scope. | Extracts entities on write and connects memories through shared entities for retrieval. Built-in Platform linking differs from configuring the external graph store in older releases. [Ingestion](https://docs.mem0.ai/platform/quickstart) · [Platform graph semantics](https://github.com/mem0ai/mem0/blob/main/docs/platform/features/graph-memory.mdx) · [Version change](https://github.com/mem0ai/mem0/blob/main/docs/migration/platform-v2-to-v3.mdx) |

### Additions recommended for pilot qualification

1. **Close the decision record.** The current verifier already receives `executed_action`. Extend the receipt view with separately sourced events for authorization, human acceptance/modification/rejection with an optional controlled reason code, downstream execution acknowledgement, and the mature business outcome. Store actor type, source, event time and ingestion time. Configure the KPI's unit, observation window, eligibility denominator and outcome source per decision type. Report missing acknowledgements and immature outcomes explicitly. Reuse existing verifier evidence where supplied; a reviewer click or executor ack alone cannot train the scorer. **Dealer proof:** of 100 issued recommendations, 25 receive ACT, 18 have confirmed unattended execution, four have a recorded human intervention and three are outstanding among those 25. Report all four figures. Link later 60-day recall completions to their eligible cohort. The hard ceiling continues to count 25 authorizations. Deduplicate callbacks and purge subject-linked records on restore.
2. **Preview a rule or policy change.** Extend the existing qualification harness into a read-only owner operation. Freeze an eligible receipt cohort, policy version, map epoch and the inputs actually available at issuance. Compare the installed and candidate versions for tier changes, tenant closures, affected graph targets and human-review volume. Report unsupported or erased snapshots and coverage. An action change makes the alternative business outcome unknown unless separately observed or estimated under a declared method. **Proof:** replaying a proposed referral rule or changing the ACT ceiling produces a reproducible difference report and writes zero live decisions, counters, tasks, hooks or centroids.
3. **Make field freshness an ACT precondition.** Generalize §11's source-revision check to map inputs explicitly marked critical. Configure the authoritative source, maximum age and conflict policy for each such field. Carry the source observation time through derived fields; overnight recomputation cannot make an old observation fresh. A stale, missing or disputed critical input routes an otherwise ACT-eligible receipt to human review with a reason code. Historical replay preserves the original disposition. **Dealer proof:** a parts feed stops updating while Dream continues to run. New parts orders require review until a newer authoritative stock observation arrives.

### Pilot design implications for §§13–18

| Addition | Storage and processing (§§13–15) | Admission and API (§§16–17) | Qualification (§18) |
|---|---|---|---|
| Execution and outcome record | Append scoped receipt events with external event ID, event kind, authorized source, occurred/received times, controlled reason and KPI schema version. Unique `(space_id,source,event_id)`; enforce receipt scope. Corrections supersede an event. Acks can arrive before an earlier business event. No ack, rejection or missing KPI can trigger centroid learning or propagation by itself. | Add scoped `POST /v1/spaces/{space}/receipts/{id}/events` for explicitly granted executors/verifiers and a permission-filtered event view. Return 201 for a new event, 200 for identical replay, 409 for conflicting reuse. Report authorizations, actual executions, interventions, immature and unknown outcomes separately. | Test retries, out-of-order acks, maturity and subject purge across live/restore stores. Strict ZDR excludes this interface. |
| Policy preview | Pin the rule/policy, original scoped inputs, epoch, time, receipt ordering and graph version where available. Simulate on isolated counters and state. GAE’s `AgentEvolver.evaluate()` compares existing base/candidate scorer statistics. It can supply an offline comparison, while preview still needs JM’s scoped receipt replay, graph snapshot and tenant budget simulation. Missing historical inputs reduce reported coverage. Preview never changes a live partition or sends an event. | Add owner/admin-scoped `POST /v1/tenants/{tenant}/policy-previews` (tenant policy) or `POST /v1/spaces/{space}/rule-previews` (space rule). Return pinned versions, eligible/replayed/unsupported counts, tier and target deltas. Activation remains a separate authorized CAS. | Repeated previews reproduce the same report for the same snapshot. Compare live budget, checkpoints, outbox, audit of actual decisions and entity state before/after; only a safe admin preview-access audit is permitted. Enforce erasure and current read rights at release. |
| Critical-field freshness | Store authority, observed time, revision and dispute flag for each declared critical source. Derivations carry the oldest required input timestamp and unresolved conflicts. Include the flags and policy revision on the issued receipt. | Evaluate authority, conflict and max age at score commit using server time. Missing, future-dated, disputed or expired evidence imposes a human-review ceiling, even if local/agent/tenant gates allow ACT. Report a safe reason code and leave the ACT counter untouched. | Cover exact expiry, time skew, a Dream recompute on stale stock, a newer authorized update, races with scoring and unchanged historic replay. |

### Next capability after the pilot

**Search verified precedents across permitted cases.** The current timeline supports one entity, and the importance route reports aggregate displacement. A supervisor also needs to answer “What happened on comparable cases where we overrode this recommendation?” Start with a bounded, space-scoped query over category, map epoch, action, override reason, outcome maturity and date. Return cited receipts, the selection criteria, support and outcome counts. Apply current row/field permissions and erasure before counts or pagination. Mark old-policy examples separately. An example is evidence for human inspection; it grants no permission to act. Test one denied case, one erased case, and one superseded policy before enabling agent access. Aera already describes examining policy and precedent behind decisions. [Aera Decision Governance](https://www.aeratechnology.com/technology/decision-governance/)

**Delivery decision.** Validate the first three additions with one CDK or ThetaRho pilot. The v3.0 and v3.1 estimates in §19 exclude these three pilot extensions. Size the incremental work against the pilot's actual execution acknowledgement and outcome feeds. Federated agent inventory remains a possible partner integration. The v3.1 connector contract in §21 can also accept scoped partner facts. The reviewed public sources did not establish an equivalent of JM's exact atomic, per-receipt tenant budget combined with receipt-bound learning. Demonstrating that property under concurrent issuance is a stronger product claim than claiming sole ownership of the enterprise-brain category.

## 21. Seamless Data Ingestion

**v3.1 contract.** An owner enables ingestion for one tenant, then enrolls individual connectors in a named space. Each grant names a source account, permitted collections, entity types, fields, readers, purpose and retention period. Default off at both levels. The explicit v2 entity and factor-map API remains the primary path. A tenant with zero connectors can use every qualified v3.0 capability. Ingestion has capabilities to stage facts, resolve entities and submit edge candidates. Only an explicit authorized `score()` issues a decision. A separate authorized `verify()` evaluates its receipt. Connector activity spends no scoring quota, opens no gate, creates no observations and trains no partition. Enforce this in grants, module dependencies and DB roles.

### 21.1 Pilot Configuration

| Founder decision | Status | Pilot contract |
|---|---|---|
| CRM and workflow | **DECIDED** | Use HubSpot Free for DLJ's SMB support workflow. Budget one engineering day within JM-V3-04 to connect one portal, exercise contact creation, a deal-stage change and a new ticket, and establish a read-only baseline. The full connector qualification and observation period have separate budgets. |
| Credential isolation | **DECIDED** | Co-host a dedicated ingestion worker on the JM Railway instance, following the SA-06 process model. Give the worker its own HubSpot credential and a scoped JM intake credential. Revisit at the second tenant or a security audit. |
| Resolution policy | **DECIDED** | Target false merges below 1% of automatic merges and false links below 5% of automatically created relationships. Use the bands below. At roughly ten support interactions per month, one wrong merge can contaminate a substantial share of a customer's history. |
| Calibration and review | **DECIDED** | Founder reviews the first 50 distinct HubSpot events in shadow mode. Measure and lock a versioned policy, then reassess at 200 events. Consider loosening only after 200 or more verified support interactions. |

**Support workflow.** When a DLJ ticket arrives, the support agent resolves the sender through the enrolled connector's scoped email HMAC. The connector binds the contact to a JM `customer` and supplies current CRM facts. These replace the static customers table as the source of the pilot's account factors. The support agent explicitly calls `score()` with the eligible ticket's factors or qualified entity map, preserving the support experiment's assignment and approval policy. The verifier later supplies the mature action label. A CRM change can update a future input without issuing any decision. [Support factor contract](rgi_support_agent_design_v2.html#factors)

**Same-instance deployment.** The worker receives `HUBSPOT_API_KEY` (a variable containing a scoped bearer token), the webhook signing secret where needed, and `JM_API_KEY` limited to the enrolled intake path. The support scorer/verifier has separate credentials. Launch each process with an explicit environment allowlist and separate OS access to secrets. Check with canaries that JM web, Dream, support drafting and child processes cannot read the worker's environment or logs. Separate variable names alone do not isolate processes. Co-hosting reduces deployment overhead at pilot volume. If process isolation cannot be demonstrated, keep real credentials out of the shared runtime. The adjacent-service design moves the same runner and its secrets to a private Railway service in the project, uses a scoped authenticated intake connection, and resumes the existing durable cursor after revoking the old worker lease. [SA-06 deployment plan](support_agent_execution_plan_v1.md)

| Score | Identity decision | Relationship decision |
|---|---|---|
| Upper band | **Auto-merge ≥0.95** with compatible type, corroboration and margin from §21.4. Attach the source identity to the winning customer. Conflicting stable IDs go to review. | **Auto-create ≥0.85** for an authorized typed relationship with resolved endpoints. Traversal and propagation also require §21.5 eligibility. |
| Middle band | **Founder review ≥0.70 and <0.95.** Hold disputed facts until adjudicated. | **Suggest ≥0.50 and <0.85.** Keep the suggestion outside the active graph. |
| Lower band | **New entity <0.70** when an admissible, unclaimed source ID and unambiguous type are present. Otherwise hold for review. A known portal/contact ID always reuses its existing binding. | **Discard <0.50.** Record the disposition in calibration evidence. |

**Calibration protocol.**

1. **Shadow the first 50 distinct HubSpot events in admission order.** Deduplicate retries. Log every proposed disposition, including no candidate, and every relationship proposal or discard. The founder labels each match and non-match against the authorized source record, identifies the correct existing target or confirms genuinely new, and checks relationships separately. A missed candidate must be recoverable from the founder's ground truth. Use explicit `not_applicable` for events with no identity or relationship to judge and report their count. Founder approval controls every live mutation during shadowing.
2. **Evaluate at event 50.** Replay the reviewed set at the default boundaries and candidate cutoffs. For both identities and typed links, report TP/FP/FN, precision = TP/(TP+FP) and recall = TP/(TP+FN). Count a wrong target as a false positive and its missed true target as a false negative. Report review load, duplicate new entities and coverage, by band. Compute false-merge and false-link rates on their respective automatic-action denominators. Show counts and uncertainty, with an empty denominator marked unavailable. Tune the two identity cutoffs that define the three dispositions against the strict error targets. Report before/after on the same cohort as calibration evidence. For example, even zero errors in 50 independent automatic merges gives a one-sided 95% upper error bound of about 5.8%. Keep unsupported or target-missing classes under founder review.
3. **Lock and monitor.** The founder signs off the threshold/normalizer version, judged event range and report before automatic resolution goes live. Score the next 150 distinct events prospectively with that version, obtain founder ground truth across all bands, and report their results separately at event 200. Event volume and verified support interactions have separate counters. Investigate errors immediately, suspend unsafe automatic decisions and use the audited correction path (§21.4). Any later relaxation requires 200+ verified interactions, founder approval and a new version.

**Calibration log.** One restricted row per evaluated candidate or no-candidate disposition: `event_id` (scoped opaque key), `candidate_entity_id` (nullable JM UUID), `match_confidence`, `resolution` (auto-merge/review/new), `founder_verdict` (match/non-match, correct scoped target or genuinely new, nullable until reviewed), `correct` (nullable until adjudication, then true/false). For no candidate record an empty candidate set and score 0. Add policy version, event sequence and opaque source cohort. Record edge candidates separately with typed endpoints, score and create/suggest/discard. Restrict access, apply the connector retention/erasure policy, and exclude emails, names, CRM payloads and credentials from logs. Founder identity labels are independent of JM action verification.

### 21.2 Connector Specification: HubSpot

**Installation and authentication.** Install a privately distributed, single-account project app on HubSpot Free. Request only the contact, ticket and, for the deal-stage demonstration, deal read scopes the portal grants. Use the scoped static access token in `Authorization: Bearer`. Legacy customer API keys are obsolete. Free and paid private integrations can use scoped credentials. A service key can support read-only polling but cannot itself register webhook subscriptions. Confirm ticket visibility and each allowed subscription in the installed portal. [Authentication and limits](https://developers.hubspot.com/docs/developer-tooling/platform/usage-guidelines) · [App creation transition](https://developers.hubspot.com/changelog/legacy-private-app-creation-sunset) · [Service keys](https://developers.hubspot.com/changelog/service-keys)

| CRM record | v3 read contract | Projection |
|---|---|---|
| Contact | Page `GET /crm/v3/objects/contacts` with requested properties to seed the email-HMAC index, then read changes by stable record ID. Native email lookup is `GET /crm/v3/objects/contacts/{email}?idProperty=email` and expects the actual URL-encoded email. | Resolve a JM `customer` by the portal-scoped contact ID. Match sender email HMACs locally. Do not send a hash as a HubSpot email or log a URL containing an email. On email change, retire the prior binding and reconcile ambiguity. |
| Deal | `GET /crm/v3/objects/deals` or by ID with `dealstage`. | Demonstrate the stage-change notification. Deal → `opportunity` is a future entity mapping. |
| Ticket | `GET /crm/v3/objects/tickets` or by ID. Read its contact association and page association IDs for prior tickets. | Map the ticket to a distinct DLJ support interaction. It does not create a JM ticket entity. Use the scoped ticket/thread crosswalk to deduplicate. |

[Contacts v3](https://developers.hubspot.com/docs/api-reference/legacy/crm/objects/contacts/guide) · [Deals v3](https://developers.hubspot.com/docs/api-reference/legacy/crm/objects/deals/guide) · [Tickets v3](https://developers.hubspot.com/docs/api-reference/legacy/crm/objects/tickets/guide). Pin the provider version in each fixture. HubSpot schedules v1–v3 to go out of support in September 2027. Qualify the date-based equivalent before that deadline. [Version schedule](https://developers.hubspot.com/changelog/legacy-apis-and-legacy-apps-whats-going-unsupported-and-when)

**Extract the three account factors.** Read `customer_tier` from a verified plan property or an owner-validated mapping of `lifecyclestage` to actual entitlement. A sales stage alone cannot establish a paid tier. Use the existing unknown/free/starter/pro/enterprise encoding. For `prior_ticket_count`, count distinct earlier support threads associated with that contact as of issuance, excluding the current ticket, later tickets and retries. Cap at ten and divide by ten. Map `product_area` from an allowlisted custom property or configured tag to the support vocabulary. Unknown/conflicting values use the support contract's unknown encoding. An incomplete ticket history goes to the support fallback for unresolved context, without recording a fabricated zero. Pin source time, authority and mapping version on the projection.

**Webhook delivery.** Configure contact creation, selected contact property changes (one per allowlisted property), deal property change for `dealstage`, and ticket creation. Classic subscription names are `contact.creation`, `contact.propertyChange`, `deal.propertyChange` and `ticket.creation`. Project apps declare subscriptions in `src/app/webhooks/*-hsmeta.json`, with classic names in `legacyCrmObjects` or the corresponding `object.*` event and object type in `crmObjects`. The legacy public-app subscription management API is a different configuration route. Verify the app's documented request signature on the original body, bind the installation/portal, then durably admit the batch before returning 2xx. A portal/contact ID deduplicates the **entity**. For **events**, key each batch item by a scoped digest of stable delivery fields (subscription, object, event type, source timestamp, event ID and relevant property/change), excluding retry attempt. Reconcile webhook and poll deliveries at source-record version so two deliveries of a change produce one state revision. Handle deletion, permission loss and replay under §21.3. [Webhook configuration](https://developers.hubspot.com/docs/apps/developer-platform/add-features/configure-webhooks) · [Subscription management options](https://developers.hubspot.com/blog/unlocking-the-power-of-webhooks-workflow-actions-in-hubspots-new-developer-platform)

**Polling and quotas.** If subscriptions cannot be activated, poll every **60 seconds** using `POST /crm/v3/objects/contacts/search` over overlapping `lastmodifieddate` windows. Page to completion and persist a committed high-water mark. Use a separate ticket change cursor and periodically re-read contact associations, including association-only changes. When required ticket access is missing, record that factor as unavailable. Polling requires the same read permission. Reconcile deals if stage events are enabled. Reconcile removals/archives separately because search omits archived records. Privately distributed apps have base limits of **100 requests/10 seconds/app** for Free and Starter and **190/10 seconds/app** for Professional and Enterprise. Daily account limits and the separate CRM Search limit of five requests/second/account also apply. Pace all workers together, honor 429 and Retry-After when supplied, and resume from the committed cursor. [Usage limits](https://developers.hubspot.com/docs/developer-tooling/platform/usage-guidelines) · [CRM Search](https://developers.hubspot.com/docs/api-reference/latest/crm/search-the-crm)

### 21.3 Connectors and event delivery

Each adapter implements authenticated push or bounded pull, checkpoint, replay and revocation. The enrollment binds tenant and space server-side. A credential reference resolves inside a connector runner with allowlisted egress. Configure source access read-only where supported. The Dream and scorer processes never receive source credentials. Use a source sandbox or a tenant-side runner for deployments that prohibit hosted egress.

| Source | Connector kind | Delivery identity and recovery |
|---|---|---|
| Email / IMAP | Polling | Scope to one mailbox and folder. Use UIDVALIDITY + UID, retain the last admitted UID, reconcile a UIDVALIDITY change against known source evidence before continuing. |
| CRM (HubSpot reference, §21.2) | Webhook or polling | Validate the provider signature, source account and replay window. Deduplicate delivery IDs and object versions. A configured read-only poll can reconcile missed changes. |
| ERP / SAP OData | API pull | Allowlist the entity set and selected fields. Use the provider's delta token when supported, otherwise page by change watermark plus stable key with overlap. Persist opaque continuation state on admission. |
| S3 / GCS file drops | File watch | Watch an enrolled bucket prefix through notifications or bounded listing. Identify bucket/key/version or generation inside the runner, checkpoint each admitted record by object version and row ordinal. Admit bounded, declared formats. |
| Slack / Teams | Webhook with reconciliation pull | Verify Slack signatures or the Microsoft Graph subscription and client state, as applicable. Scope channels and fetched resources to the grant. Deduplicate message versions and honor edits, deletions, revoked membership and expired subscriptions. |
| GitHub | Webhook | Verify installation/repository scope and signature, deduplicate provider delivery IDs, and map allowlisted issue, pull-request or deployment facts. Reconcile permission changes before releasing derived data. |

The runner streams raw events, extracts hints and projects fields **before** crossing the durable intake boundary. A logical envelope contains `source` (enrollment and adapter version), `timestamp` (source occurrence UTC), `entity_hints` (typed IDs, alias candidates and their roles), and `payload` (declared changes). Include schema version, source version, operation (upsert/delete), server receipt time, ACL revision and an opaque event key. For example, one authorized OData purchase-order update produces a system-record ID, supplier hint, observed status and source revision. It supplies no outcome label. Unknown or oversized fields, attachment bodies, raw message text and raw identifiers stay out of durable envelopes. Generate event keys from opaque provider IDs or scoped HMACs. Persist opaque or sealed cursors and never log provider paths or message IDs. Text adapters may identify mentions transiently inside the approved source boundary. Emit only scoped hint tokens and allowlisted values. Invalid records produce bounded reason codes and an owner-visible count.

Scope the unique event key to tenant, space, connector and upstream event/version. Commit the sealed projection, keyed digest, admission sequence and fetch cursor together before acknowledging a push or advancing a pull. Same key and digest replays harmlessly. Changed bytes under the same immutable key go to conflict review. A distinct update version can supersede earlier facts. Apply domain mutations, dedupe marker and processing cursor atomically in a later transaction. Retain a bounded deduplication horizon at least as long as the provider retry contract; require an explicit reconciled snapshot before resuming beyond it. Source adapters acknowledge a delete or ACL narrowing by fencing affected material first, then retracting dependent facts and links (§§7 and 21.4).

### 21.4 Entity resolution, review and correction

1. **Generate candidates privately.** The source runner normalizes allowed identifiers in memory. Produce domain-separated HMAC tokens for the tenant **and space**, identifier namespace, alias form and key version. For authorized person-name matching, emit bounded full-name and initial/surname variants. A directory mapping can corroborate a known work email or stable employee ID. A plain hash cannot do fuzzy distance matching. Compare overlaps of these keyed variants and independent authoritative attributes. Persist only keyed tokens, opaque entity IDs, provenance references and confidence in the resolution index. Exclude clear names, email, namelike embeddings and reversible dictionaries. Treat these tokens as restricted pseudonymous data. Rotate keys through versioned dual lookup, re-tokenization at source and deletion of old tokens.
2. **Infer type and identity separately.** The enrolled schema maps source roles such as project owner, project reference, portfolio item and application ID to allowed types (person, project, initiative, system). Evidence that disagrees on type goes to review. A new authoritative ID, unambiguous type and permission can create one scoped UUID through the v2 entity-write invariants under a unique source-identity claim. For an existing record prefer a unique authoritative ID; conflicting authoritative IDs always require review. Otherwise compare at most 32 candidates. Apply the three identity bands in §21.1. For a fuzzy auto-merge also require a runner-up margin of 0.10, two independent corroborators and no type or authority conflict. Insufficient corroboration or an untyped hint routes to review. A low-score contact with a new authoritative ID and compatible type can create a customer. Shadow proposals require founder adjudication before publication. Pending hints supply no factors or traversable edges.
3. **Example.** A CRM contact named “John Smith”, an email signature “J. Smith” and the address `jsmith@acme.com` may resolve together when a directory ID and account-scoped email corroborate the match. An initial/surname hit or a guessed email local part alone leaves the event in review. The reviewer inspects original records in the authorized source system using short-lived scoped access. The index and audit logs contain no display strings.
4. **Make correction recoverable.** A scoped reviewer submits a merge/split with expected identity revisions, source memberships, reason code and idempotency key. Take an affected-space barrier, append a versioned operation, preserve redirects for authorized explicit IDs and assign each source contribution to its corrected UUID. Recompute affected fields, edge support, propagated contributions and descendants using reverse provenance, cancel stale jobs and bump revisions before lifting the barrier. Ambiguous memberships stay quarantined. Historical receipts retain issuance identity/vector and carry a separate correction marker. A correction never synthesizes labels or runs inverse centroid updates. Withhold affected automation until the owner accepts residual historical influence or rebuilds a fresh epoch from eligible evidence under §7. Retry interrupted repairs from a durable cursor. Erasure dominates redirects and removes subject-linked tokens, reviews, correction membership and derived material on restore.

### 21.5 Relationship discovery and verified propagation

Keep candidates in a separate scoped relation. Key by typed endpoints, direction and relationship, with unique source contributions, source time, ACLs, method/version, confidence and status. Co-occurrence generates candidates from distinct resolved mentions within one event (cap eight mentions and 28 unordered pairs). Temporal discovery compares an allowlisted pair of state-change streams across a configured lag/window using event time, independent events and a held-out period. Cap the candidate neighbors examined per entity at 32. Co-occurrence and lag are evidence of association. A directional dependency also requires a typed authoritative reference or a reviewer's confirmation of the direction. Deduplicate mirrored copies of the same upstream event before counting support. Explicit owner-declared v2 links retain their independent authority.

For a discovered link, start with a versioned reliability score calibrated per source/type against reviewed examples. Until calibrated, require manual confirmation with evidence. Use the create/suggest/discard bands in §21.1. Propagation eligibility requires a created edge with confidence **≥0.85**, both endpoints resolved, three independent source observations, and owner-approved relationship type, direction, cardinality and access policy. Review can correct evidence or declare an explicit link through the ordinary API; it cannot waive a threshold on a discovered edge. Store the admission revision and effective interval. Project only admitted edges into typed traversal. An expired authorization, broken cardinality/cycle check, newer contradictory fact or confidence below the floor suspends eligibility immediately. Retract the corresponding derived contributions under a barrier and recompute descendants from surviving evidence. An explicit declaration with independent authority survives loss of discovered support.

**What travels through the graph.** Discovery by itself updates graph state. Only §14's newly accepted, eligible final verification can start a propagation chain. Freeze eligible edge IDs, revisions, rule version and allowed source/target fields at verify time, recheck at publish, and skip a superseded edge. §15 governs which agent can consume the result. The neighbor receives a provenance-bearing field update. Its checkpoint can change only after its own eligible verification. Replaying events, links, corrections or receipts cannot create a second effect.

### 21.6 Event fields, factors and suggested rules

An owner installs an immutable extractor per connector version and entity type. Declare source field path/type, target state field, units, enum mapping, authority, source clock and allowed readers. All transforms are bounded and declarative. For example, an SAP PO changing to `released` updates a declared `is_released` boolean on the PO entity. Its active category map can then extract 1.0 at the **next explicit score**. Use the §5 state revision, missing-value, axis-order and epoch rules. Within one source compare versions before timestamps, enforce configured authority across sources, retain unresolved equal-authority conflicts for review and prevent late changes from overwriting newer facts. A human write follows its own declared authority. Reprocessing an unchanged input never bumps a revision. Historical scores replay their original snapshots.

Allow owners to nominate additional **permitted** fields for shadow evaluation. Store a versioned, access-controlled snapshot of candidate values available at issuance for the evaluation cohort only. Join it to later mature finals in the same scope/epoch. A pilot suggestion requires **N = 100 distinct eligible verified decisions** per category/epoch with at least 20 in a later time-ordered holdout, adequate per-action support and a predeclared metric and minimum improvement. Group related subject histories to avoid leakage, compare the incumbent with the candidate on identical held-out decisions, report coverage, uncertainty, missingness and per-action results. If support or the preregistered improvement criterion is unmet, show the reason and issue no suggestion. Field association and §6 centroid displacement answer different questions. Suggestions carry evidence, rule version and review status. Only owner approval and an explicit version activation can change extraction semantics. Use §5 epoch reset for a changed mapping and a new configured space for a changed immutable factor axis. Remove evaluation snapshots under §7.

### 21.7 Dream scheduling, operations and release proof

Reuse §6.5's tenant lease, fairness, backoff and erasure fence. Dream schedules fetch, resolve, discover and apply as separate job kinds. Only the connector runner performs external I/O, outside any DB transaction. No-egress Dream instances can process already admitted work and schedule customer-side fetches. Disablement fences new claims and in-flight writes by grant revision. Ordinary v2 manual enrichment remains usable. Start with **120 admitted events/minute/tenant** across connectors and replicas, burst 20, up to 16 events per processing page, one active leased ingestion/Dream item per tenant, and **1,000 pending events or 16 MiB per tenant**, whichever fills first. Limit one projection to 64 KiB. Reserve capacity for existing enrichment/propagation with round-robin service classes. On saturation pause pulls at the committed cursor and reject unaccepted pushes with 429 and Retry-After. Expose oldest pending age, quarantine and dead-letter counts, source lag and lease loss without payloads. Five failed attempts exhaust retries under §6.5. Operator redrive reuses the original event identity.

Add tenant/space-scoped connector grants and checkpoints, intake/dedup and lease records, token/identity memberships and review operations, candidate-edge evidence, extractor versions and field-contribution lineage in successive hosted migrations (§19). Index claims by due time and lineage by subject, source, edge and target. Store secret references only. Keep subject-linked projections encrypted, expire pending/review material on the enrollment TTL, and retain minimum lineage while derivatives live. Enforce erasure at read, commit, restore and replay, including staged envelopes. If an unresolved source cannot be attributed safely during erasure, discard the affected enrollment backlog and resume only from a reconciled post-erasure source snapshot. Require source-side deletion/suppression and cursors before backfill can reintroduce erased subjects. Both retention-restricted ZDR profiles reject connector enrollment and ingestion before persistence.

**Pilot acceptance.** From an empty full-retention space, enroll a source, discover a typed subject, observe a versioned fact, score explicitly, verify an independently observed outcome and inspect one permitted downstream effect. Repeat with ingestion off, an ambiguous identity, an unqualified edge, permission revocation, duplicate deliveries, a corrected merge and a restored pre-erasure backup. Compare counts/checkpoint hashes before and after intake alone. Measure identity precision and review volume, edge precision and retractions, ingestion lag under a noisy neighbor, and the §18 score/verify latency budgets. Publish decision accuracy over time beside the frozen comparator with denominators, outcome maturity and gate coverage. Qualification is per adapter and granted source scope.

## 23. JM v3.3: Ingestion Sprint + Dream Enrichment

### 23.1 Thesis

The “brain of a firm” requires data flowing in from where the firm works. One connector (HubSpot) is a proof of concept; three connectors are a platform. The v3.3 ingestion sprint adds Calendar/Google Meet and Slack using the `ConnectorBase` scaffold from V3.1-01. Each connector remains tenant-scoped, source-attributed, reviewable and subject to the same admission, erasure and conservation boundaries as HubSpot.

### 23.2 Calendar/Google Meet Connector (V3.3-01a)

- Use Google Calendar API v3 to list events, attendees and recurring patterns.
- When available, process Google Meet transcripts to extract mentioned entities and decisions.
- Map an event to `entity(type=meeting)` and timeline events for `scheduled`, `completed` or `cancelled`.
- Map attendee associations to `link(rel=attended)`.
- Map decision mentions in transcripts to `entity(type=decision)` and `link(rel=discussed_in)`.
- Extract duration, participant count, recurrence and topic keywords from meeting metadata.
- Google Calendar’s 1M-query/day rate limit is not expected to constrain the initial deployment; cursors, backoff and tenant fairness still apply.

### 23.3 Slack Connector (V3.3-01b)

- Use the Slack Web API methods `conversations.history`, `conversations.list` and `users.list`.
- Map each message to a timeline event on its channel/thread entity.
- Treat 👍/👎 reactions as implicit feedback signals, aligned with V3.2-01 `implicit_accept`/`override`.
- Detect a thread that concludes with an action and create `entity(type=decision)` for the resolved decision.
- Extract message sentiment, thread length, participant count and response time as factors.
- Respect Slack Tier 2 limits (20 requests/minute) with batching and cursor pagination.
- Use an OAuth2 app-installation flow with tenant-scoped grants, revocation and source-side deletion handling.

### 23.4 Email Connector (V3.3-01c, deferred to v3.4)

Email remains deferred until Calendar and Slack prove the connector pattern at scale. Gmail API or IMAP integration has higher complexity because of PII exposure, threading and attachment handling. The deferred connector must inherit the same raw-data exclusion, retention, erasure and review controls before enrollment.

### 23.5 Dream Worker Enrichment (V3.3-02)

The current Dream worker (V2-09) performs batch replay of pending verifications. V3.3 adds two verified phases after replay:

- **Phase 2 — cross-entity pattern discovery.** Scan entities linked by two or more verified decisions, identify shared factor patterns across departments or teams, and surface statements such as “Entity A and Entity B share the same judgment pattern on category X.” This is the “one decision in procurement updates judgment across linked suppliers” story. Every surfaced pattern carries evidence, attribution and review state; discovery does not silently mutate scores.
- **Phase 3 — stale entity detection.** Flag entities with no timeline events in a configurable window, defaulting to 90 days. Surface them for review and do not auto-archive them: conservation means not losing knowledge merely because activity has stopped.

The design is inspired by GBrain’s eight-phase overnight cycle, but JM requires verification, lineage and applicable gates at every phase.

## 24. Temporal Query Surface (V3.2-02 addition)

### 24.1 Why

Temporal fact validity is near-table-stakes for an “enterprise brain.” CTOs ask what happens when a supplier changes ownership and why Q3 pricing differs from Q4. JM already stores epochs, timelines and revision history, but it needs a temporal query API that exposes those facts without requiring consumers to reconstruct them from internal tables.

### 24.2 API

- `GET /jm/v1/spaces/{space_id}/timeline?from={iso}&to={iso}` returns entities created, modified, linked or unlinked in the window. Each event carries `entity_id`, `event_type`, `timestamp`, `before_state` and `after_state`. The response is paginated and tenant-scoped.
- `GET /jm/v1/entities/{entity_id}/validity` returns the time ranges in which each relationship was active: `{ relationship_id, linked_entity_id, rel_type, valid_from, valid_to }`, where `valid_to: null` means current.
- `GET /jm/v1/spaces/{space_id}/diff?from={iso}&to={iso}` returns a summary of entities added/removed, relationships changed, accuracy shifts per category and gate-status changes. This is the “show me what the system learned this quarter” endpoint.

### 24.3 Implementation

Build these queries on the existing epoch system (V2-07) and entity timelines (V2-01). No new migration is required initially: use time filters over the existing tables, with tenant and space scope enforced before returning rows. Add `client.timeline()`, `client.entity_validity()` and `client.space_diff()` to the SDK. Preserve before/after snapshots and revision identifiers so a later correction cannot rewrite the historical explanation of a change.

## 25. Frontend Strategy

### 25.1 JM Dashboard (v3.3)

JM is an API-first product, but the “brain of a firm” vision needs a face. The JM Dashboard is a lightweight web app that surfaces:

- Space overview: categories, per-category gate status and accuracy trends.
- Entity explorer: entity search, timelines and linked entities.
- Feedback queue: pending merge candidates from resolution and pending corrections.
- Temporal view: what changed this week, month or quarter, visualizing the §24.2 diff endpoint.
- Connector status: sync health, event counts and error rates per connector.
- Conservation monitor: gate-status history, including when gates opened or closed and why.

### 25.2 Implementation approach

- Build a Vite + React SPA, using the same stack as the CDK and Trmeric demos.
- Serve it from the FastAPI hosted app at `/jm/dashboard/`.
- Authenticate with the same tenant API key.
- Keep v3.3 read-only initially; merge-candidate resolution is the first write action.
- Make it mobile-responsive and support dark mode.

### 25.3 Relationship to demos

- The CDK demo is domain-specific: automotive fixed operations, five fictional rooftops and replay-first workflows.
- The Trmeric demo is domain-specific: transformation management and three fictional companies.
- The JM Dashboard is domain-agnostic, works with any JM space and shows real data.
- The dashboard is the product; the demos are the sales tools.

### 25.4 Build sequence

- `V3.3-FE-01`: Space overview + gate status (one prompt).
- `V3.3-FE-02`: Entity explorer + temporal view (one prompt).
- `V3.3-FE-03`: Connector status + feedback queue (one prompt).

Total: three frontend prompts after the backend ingestion sprint.

## 26. Competitive Positioning

### 26.1 Positioning table

| Platform | What it does | What it can’t do |
|---|---|---|
| GBrain | Remembers what you said | Learn whether you were right |
| Mem0 | Extracts memories from conversations | Verify or propagate them |
| Zep/Graphiti | Temporal knowledge graph | Conservation-bound automation |
| Letta (MemGPT) | Tiered memory for LLM context | Learn from verified outcomes |
| Graphon.ai | Enterprise knowledge graph | Per-category safety gates |
| **JM** | **Learns from verified outcomes, propagates judgment, gates automation by evidence** | Needs more connectors (v3.3) |

### 26.2 The differentiator stack

1. **Conservation gate** — mathematically bounded automation risk; no competitor has this combination.
2. **Verified propagation** — one decision updates linked entities with attribution; no competitor provides this as a governed learning primitive.
3. **Expert feedback** — preference learning from corrections, not just logging (v3.2).
4. **Temporal validity** — query what changed and when (v3.2).
5. **Multi-source ingestion** — CRM + Calendar + Slack (v3.3).

### 26.3 One-line positioning

“GBrain remembers what you said. JM learns whether you were right — and propagates that judgment across every linked decision.”
