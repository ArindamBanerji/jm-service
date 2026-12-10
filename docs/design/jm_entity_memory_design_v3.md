# JM Entity Memory design v3

**2026-12-10 · Architecture decision for implementation · Supersedes v2 for new work.** The review used the working tree at Git HEAD `317a53e`, including the hosted 019 changes present there. This document proposes behavior. Existing services have no entity API. The companion [execution plan](entity_memory_execution_plan_v1.md) defines release checks.

## 1. Product and evidence boundary

A space can remember the subject of a decision across visits. An owner writes a typed fact such as a vehicle's odometer reading. A scorer supplies that vehicle's opaque JM ID and a case reference. JM issues a receipt recording exactly which revision, factor map and normalized values it used. Later verification learns only through the existing evidence resolver, oracle and conservation gate. A later odometer correction affects future receipts. It cannot rewrite the earlier decision.

Keep v2's two pilot cases. ThetaRho can test longitudinal vitals and prior visit counts with synthetic patients. CDK can map scheduling to a customer and recall to a vehicle. Both keep source records and any identity crosswalk in their own systems. A feature map is a measurement specification. Clinical ranges, ROI, and improvements over the reported NHAMCS ceiling require separate evaluation. Sub-200 ms is a latency acceptance target. An outcome change after a new fact is possible, never guaranteed.

### What to take from GBrain

Garry Tan's GBrain represents each entity as a durable Markdown page indexed in PGLite or PostgreSQL. An agent can fetch its current synthesis, inspect the dated evidence behind it and add a scoped timeline entry or typed relationship through MCP. Local clients use stdio. Remote clients can use HTTPS with OAuth 2.1 scopes. JM adopts the distinction between current state and historical evidence through structured HTTP and SDK writes. Its decision receipt binds a score to a particular state revision. [GBrain README](https://github.com/garrytan/gbrain/blob/master/README.md) · [Compiled truth and timeline](https://github.com/garrytan/gbrain/blob/master/docs/guides/compiled-truth.md) · [MCP transports and permissions](https://github.com/garrytan/gbrain/blob/master/docs/mcp/DEPLOY.md)

GBrain's Dream workflow revisits stale pages, reconciles links and consolidates timeline entries. Its scheduled recipes and optional model-assisted synthesis have explicit provenance and access boundaries. JM's corresponding job computes allowlisted derived fields from the tenant's recorded events. None of the reviewed GBrain interfaces supplies JM's ordered per-category feature vector, executed-action verification, centroid update and conservation test. [Operational disciplines](https://github.com/garrytan/gbrain/blob/master/docs/guides/operational-disciplines.md) · [Scheduled maintenance](https://github.com/garrytan/gbrain/blob/master/docs/guides/cron-schedule.md)

| System | Relevant comparison |
|---|---|
| GBrain | Shared agent recall, typed relationships, synthesis, citations and permission controls. Its retrieval rankings serve a different purpose from JM's action rankings. [Architecture](https://github.com/garrytan/gbrain#architecture) |
| Mem0 / Zep | Conversational memory and retrieval are comparison points. This review makes no claim about all of either vendor's safety controls. [GBrain's comparison](https://github.com/garrytan/gbrain#how-it-compares) |
| LangSmith | Offline dataset evaluation and online evaluation of traces. [Evaluation types](https://docs.langchain.com/langsmith/evaluation-types) |
| Salesforce Einstein Discovery | Supports predictions from Salesforce records, raw inputs and record overrides. [Prediction service](https://developer.salesforce.com/docs/platform/einstein-discovery/guide/bi-edd-prediction-service-predict.html) |
| Databricks Feature Store | Governed feature definitions, point-in-time joins, lineage and online serving. [Feature Store](https://docs.databricks.com/aws/en/machine-learning/feature-store/) |
| Hosted JM + proposed entity memory | Versioned extraction feeds the issued action ranking. A receipt-scoped observed outcome can update the live checkpoint under the existing gate. The same score has an immutable cold-policy comparator. |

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

## 3. Persistence and migration contract

Reserve `020_entity_memory`, down-revision `019_hosted_operations`. Recheck the live Alembic graph before claiming the number. Use frozen revision-local Alembic operations and `db/models.py` metadata, update `HEAD` and head assertions in `tests/test_operations.py` and `tests/test_space_lifecycle.py` under `hosted/`. Do not import a later mutable table definition into a historical revision. The SQL below is the PostgreSQL product-schema form inside the existing migration transaction. Generate IDs via Python `uuid4()` on both backends. No extension or server-generated UUID is needed.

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
  created_at timestamptz NOT NULL DEFAULT now(), archived_at timestamptz,
  UNIQUE(entity_id, event_seq), UNIQUE(entity_id, event_type, source_id),
  CHECK (event_type IN ('fact','decision','outcome','enrichment','link')),
  CHECK (jsonb_typeof(event_data) = 'object')
);
CREATE INDEX timeline_recent ON entity_timeline(entity_id, created_at DESC, id DESC)
  WHERE archived_at IS NULL;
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

Use the existing UUID/JSON/timestamp variants, SQLite `CURRENT_TIMESTAMP`, `json_type(...)= 'object'`, FK enforcement and UTC decoding. Add columns/defaults in place. Avoid a parent table rebuild over 007's ledger triggers and cascading children. For equal-space edges, v3 keeps both endpoint FKs and derives space from the endpoints, as Fable requested. Install **before insert and endpoint update** triggers comparing both parents' space. PostgreSQL uses a trigger function and `IS DISTINCT FROM`; SQLite uses `WHEN ... IS NOT ...` and `RAISE(ABORT,...)`. Forbid updating entity `space_id`, `id`, `entity_type` and `external_id` at both API and DB boundaries. Apply the same equal-space check to non-null timeline peers/receipts. There is no link API until phase 4. This prevents direct SQL writes from breaking the invariant.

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

**Review probe.** All three SQL blocks executed against temporary parent tables in PostgreSQL 17.11 and the transaction was rolled back. The server catalog confirmed that `state` is not reserved. Direct writes attempting to reparent an entity, link across spaces or add a foreign timeline peer were rejected. With 10,000 hot events for one subject sharing a timestamp, a middle-page `EXPLAIN (ANALYZE, BUFFERS)` returned `Limit → Index Scan using timeline_recent`, 51 actual rows at each node (0.150 ms on the local test instance). This verifies the seek under timestamp ties. HTTP latency, migration locking, SQLite parity and concurrent traffic have their own acceptance tests.

A second probe migrated a fresh SQLite 3.42 database through the repository's real Alembic 019 chain. Applying the proposed product tables, columns and indexes with the documented SQLite type/default substitutions preserved all three existing triggers and returned no rows from `PRAGMA foreign_key_check`. The journal DDL executed in a separate empty SQLite database. Populated upgrade/downgrade, SQLite guard installation and crash recovery remain EM-01/03 acceptance cases.

## 4. Wire contracts and admission

Keep the current `ScoreIn` intact for raw clients, ZDR canonicalization and `CompatIn.state`. Adding `Optional[UUID]` alone would leave `factors` required and change serialized hashes. Native score accepts a union of two strict models. Unknown fields are forbidden on both, so both inputs, neither input, and explicit null are 422. OpenAPI must show both shapes. Keep `Score` untouched and return its extended sibling only on entity requests. Store the original `Score` JSON in `score_response` so ledger, `_decision` and historical replays can still decode it. The extra fields are reconstructed from the receipt sidecar. Example definitions below use the existing hosted `Wire`, `Reference`, `Name`, `Unit`, `Page`, `Score` and `ScoreIn`.

```python
from typing import Annotated, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, FiniteFloat, JsonValue

Code = Annotated[str, Field(strict=True, pattern=r"^[a-z][a-z0-9_]{0,63}$")]
Rev = Annotated[int, Field(strict=True, ge=1)]
State = dict[str, JsonValue]

class EntityScoreIn(Wire):
    reference: Reference
    category: Name
    entity_id: UUID

class EntityScore(Score):
    entity_id: UUID
    entity_revision: Rev
    factor_map_revision: Rev
    extracted_factors: dict[Name, Unit]
    defaulted_factors: list[Name]

NativeScoreIn = ScoreIn | EntityScoreIn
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
    revision: Rev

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
| `PUT /entity-config`, `GET /entity-config` | Owner. First install uses `If-Revision: 0`, returns `MapView` 201. Validate before persisting. Equal existing definition returns 200, conflicting replacement is 409 in MVP. Absence on GET is 404. Phase 2 replacement requires the current revision. Keep config in its own resource so strict `SpaceCreate`, `Space` and SDK consumers receive the usual shape. |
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

The model block was executed with this checkout's Pydantic and hosted wire types. Its native union accepted raw-only and entity-only requests and rejected both, neither and either explicit null. Input/output, map, timeline, batch and job schemas generated successfully. Runtime request-size, role and commit checks remain implementation tests.

## 5. Extraction, score and verify

1. **Compile once at configuration time.** Validate nonempty distinct schema types, declared path specs, well-formed mappings and exact configured factor key sets. Key each mapping by `(category,entity_type)` so a category can support more than one type. Accept only declared space categories. Factor names and their order remain the space's immutable axis. MVP data paths are `state.` followed by 1–8 field segments matching `[a-z][a-z0-9_]{0,63}`. Walk mappings by key only. Private attributes, methods, wildcards and implicit array indexing are invalid.
2. **Freeze normalization.** Simple path strings refer to field specs with fixed bounds, e.g. `{"path":"state.vitals_latest.bp_sys","kind":"number","minimum":80,"maximum":200}`. Require finite `lo < hi`. Normalize with `clip((x-lo)/(hi-lo),0,1)` using a finite result. `[0,1]` is an explicit identity scale. A caller may estimate extrema offline on a pre-evaluation cohort and publish those bounds as one map revision. No `MIN/MAX` scans, online refitting, or future/outcome data in normalization. Document units and sensitivity to bounds per pilot. A supplied `"72"` converts only for a declared numeric field using a bounded ASCII decimal grammar and finite conversion. Booleans, objects, empty strings and overflow in numeric fields are invalid (422). Null/absent map inputs alone use 0.5 and record `defaulted_factors`. This midpoint matches v2's missing-data convention and the default prior; the raw scorer still rejects missing keys. It is an imputation, not a calibrated neutral clinical finding.
3. **Pass one exact vector.** For `config.factors=["urgency","load"]` and mappings written in reverse order, `.5` for extracted urgency and `.2` for load must become `np.asarray([.5,.2],dtype=np.float64)`. Build the name/value dictionary iterating `config.factors`; pass it through `scorer_wrapper.vector` and then the existing cold/live `_score_pair(config.categories.index(category))` path. The scorer's dimensions are categories × actions × factors; ties retain action ordering. Return the named normalized values, not raw state. Never infer axes from JSONB iteration.
4. **Historical request identity.** At `storage.flows.score`, perform scoped replay lookup before mutable extraction. A raw request uses precisely today's `ScoreIn` serialization, including the database and fixture digest conventions. A raw ZDR request uses existing versioned HMAC bytes and ordered factor commitment. Entity requests use a domain-separated canonical hash of mode, tenant, space, category, opaque entity UUID and reference including ordered tags. Use the same UUID request key constraint. Keep current state revision, current map revision and newly extracted numbers **out** of this request identity. For all three replay branches share one response builder. A matching replay after a PATCH/map edit returns the historical entity revision, map, missing flags, ranks and vector. Different input or mode with the same key yields 409. Erasure takes precedence over replay. Keep raw byte-level regression fixtures for pre-020 rows and historical keys.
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

`jm-service/sdk` is the hosted HTTP client. Keep `JMClient.score(space_id,category,factors,reference,*,idempotency_key)` positional compatibility. Add `score_entity(space_id,category,entity_id,reference,*,idempotency_key)` and typed CRUD/page methods; both call the same native route. Match strict `extra="forbid"` responses, including existing hosted evidence-policy/provenance fields currently missing on some SDK wire types. Test against a mounted and standalone real response, not just mocked JSON. Preserve raw, compat, ledger and ZDR golden payloads.

GAE local storage is a separate deliverable in sibling `graph-attention-engine-v50` (verify the target package/release before changes). Implement pure extraction golden fixtures shared with hosted and an in-memory `EntityStore` scoped to a logical space. An adapter calls the existing `ProfileScorer` with the ordered vector. Add local SQLite persistence and optional LangChain callback wiring in Phase 2, preserving existing `factor_fn` users. Local-only custom code must never enter hosted map serialization. No hosted deployment depends on an unpinned sibling checkout. Both pilot examples must run with synthetic data against the same normalized vectors.

Five-day MVP covers schema, durable erasure, CRUD/batch, simple extraction, receipt-aware score/verify and the SDK minimum. Enable feature by deployment flag only after the migration, restoration, privacy, dual-dialect, concurrency and latency tests pass. A five-day target does not waive those conditions. Phase 2 adds version switching and expression parity, Phase 3 adds importance and Dream, Phase 4 releases relationship traversal. No external GBrain service, Redis, vector database, LLM or new broker is needed for the MVP.

## 9. Astra Review Findings

Each blocker below has a design decision and an implementation proof. “Resolved” here means the specification makes the choice; runtime evidence belongs to the execution prompts.

| ID | Conflict in v2 | Resolution and impact | Proof |
|---|---|---|---|
| B01 | Raw PostgreSQL DDL misses SQLite, head checks and deployment namespace | §3 reserves hosted 020, variants, head/readiness/downgrade; separate journal upgrade | EM-01 migration round trip |
| B02 | Two valid edge FKs can connect unrelated spaces | §3 immutable parents, same-space DB guards, indexed directions; §6 provenance | EM-01/12 direct SQL and foreign-scope tests |
| B03 | Timestamp-only cursor loses ties; archival never defined | §3 stable UUID tie, sequence watermark, bounded hot/archived retention | EM-02 equal-time rollover |
| B04 | Optional field alone breaks strict DTOs, old replay hashes and consumers | §4 union, unchanged raw model/base response; §8 SDK parity | EM-04/05 old raw receipts and compat |
| B05 | Live entity changes can alter idempotent replay, snapshot or charge | §5 input identity separate from immutable extraction, ordered locks and transactional tail | EM-04 patch/replay race |
| B06 | State and vectors contradict ZDR and some clinical data claims | §4 ZDR denial, bounded typed operational data, §7 accountable residual policy | EM-02/03 ZDR/privacy matrix |
| B07 | Live observed extrema drift, leak future inputs and have no cold-start rule | §5 frozen declared/calibrated bounds, typed conversion, exact axis order and missing flags | EM-04/05 golden vectors |
| B08 | Merely bumping a map counter preserves stale gates and global GAE state | §5 immutable epochs, MAC-bound checkpoint, late-evidence fence and Jev scope | EM-07 epoch races |
| B09 | Local TTL invalidation assumes one process | §6 authoritative revision reads, post-commit recheck, bounded cache and cache-off deployment | EM-04/05 multi-process probe |
| B10 | Space FK alone confers no authority; combined router is explicitly wired | §2/4 role+scope+status checks on each path, both apps and fixture parity | EM-02/04 mount matrix |
| B11 | Entity micro-budgets confused with HTTP and billing units | §4 one tenant request per call, atomic mutation units and per-space admission | EM-02/04 last-slot race |
| B12 | Unconditional upserts lose parallel edits; 500×64 KiB too large | §4 streamed outer bound, CAS rows, identical-state retries and all-or-none batch | EM-02 partial failure and concurrency |
| B13 | Nullifying one column violates checks, leaves personal material and breaks verification | §7 physical receipt purge, dependency ordering and retired keys | EM-03 live purge/restore |
| B14 | Tenant-only journal, table whitelist and missing indirect purge predicates | §7 scoped durable tombstones, explicit enrollment/barriers, replay before admission | EM-01/03 crash matrix |
| B15 | Timeline/hook side effects can double-apply or outlive a failed verify | §3/5 observation ID deduplication, transactional events, watermark and trusted evidence | EM-04/08 provisional/final replay |
| B16 | Scheduled enrichment has no ownership, lease, retry or concurrency boundary | §6 tenant-owned jobs, fenced completion and bounded scheduling on both worker branches | EM-10/11 worker takeover |

**Four warnings retained for deployment evidence.** W1: p95 <200 ms and the cache's benefit require a representative workload. W2: a sparse or default-heavy cohort can make displacement or pilot improvement uninterpretable. W3: one Uvicorn process per default launch does not establish the deployed worker/replica count or connection capacity. W4: privacy review of re-identification, external recipients, backups and model retention remains deployment-specific. Owners respectively are performance, pilot evaluation, operations and data governance. These are release measurements or reviews, not unresolved schema decisions.

## 10. Fable findings carried forward

| Fable finding | Disposition in v3 |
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
| Salesforce/Databricks comparison | Incorporated §1 with product-specific sources |
| Replace special length accessor with count | Incorporated §6, declarative bounded method |
| Drop redundant space column from links | Incorporated §3, same-space constraint remains mandatory |
