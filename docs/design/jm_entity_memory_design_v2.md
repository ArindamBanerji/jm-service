# JM Entity Memory — Design Document v2
**Date:** December 10, 2026
**Author:** Arindam Banerji
**Status:** Draft v2 — incorporates Fable architecture review
**Repo:** jm-service
**Inspired by:** GBrain (MIT, Garry Tan / YC S26) entity memory model

---

## 1. Problem Statement

JM today remembers decisions — score, verify, centroid updates. It does NOT
remember the entities those decisions are about. A clinical triage system
scores a patient's vitals but doesn't know this is their third ED visit this
month, that their PCP referred them late, or that their medication changed
last week. A dealer operations system scores a service appointment but
doesn't know the customer no-showed twice for morning slots.

The factor extraction problem (the 48% NHAMCS ceiling) exists because JM
receives 6 pre-computed floats with no entity context. The caller must
extract and normalize factors before every score call. This pushes
intelligence OUT of JM and into the caller — Jev, a rules engine, or
manual feature engineering.

**The fix:** JM stores entity state and extracts factors from it. The
caller updates the entity with new facts. JM handles the rest.

---

## 2. Design Goals

| Goal | Measure |
|---|---|
| Entity-aware scoring | `score()` accepts `entity_id`, factors extracted from entity state |
| Longitudinal context | Entity accumulates facts across decisions — second visit scores differently from first |
| Factor discovery | JM reports which entity fields predict outcomes after N verified decisions |
| Cross-entity patterns | Relationship links between entities (patient→PCP, customer→vehicle) inform scoring |
| Zero migration for existing callers | Raw-factor `score()` still works — entity mode is opt-in |
| Two-customer fit | Same schema serves clinical triage (ThetaRho) and dealer operations (CDK) |
| Open source | Entity memory ships in GAE (Apache 2.0), hosted in JM |
| Sub-200ms score latency | Entity-aware scoring stays within ThetaRho's latency budget |

---

## 3. Data Model

### 3.1 Entity

An entity is a thing decisions are made about: a patient, a customer, a
vehicle, a supplier, a ticket.

```sql
CREATE TABLE entities (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    space_id        UUID NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    entity_type     TEXT NOT NULL,          -- 'patient', 'customer', 'vehicle'
    external_id     TEXT,                   -- caller's ID (MRN, customer #)
    state           JSONB NOT NULL DEFAULT '{}',
    revision        INTEGER NOT NULL DEFAULT 1,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

    UNIQUE (space_id, entity_type, external_id)
);

CREATE INDEX idx_entities_space ON entities(space_id);
CREATE INDEX idx_entities_external ON entities(space_id, entity_type, external_id);
```

**state** (renamed from `compiled_truth` per Fable review — API-facing name
should be conventional) is the structured entity context. Schema is defined
per entity_type in the space config. Example for a patient:

```json
{
  "age": 72,
  "sex": "M",
  "vitals_latest": {"bp_sys": 160, "bp_dia": 95, "hr": 112, "spo2": 94, "temp": 98.6},
  "medication_count": 7,
  "prior_visits_90d": 3,
  "prior_escalations": 1,
  "comorbidities": ["hypertension", "type_2_diabetes"],
  "pcp": "entity:dr-chen-456",
  "last_disposition": "monitor",
  "last_visit_days_ago": 12
}
```

**Size limit:** 64KB per entity `state`. Enforced from day 1 (retroactive
limits cause customer pain).

**Optimistic concurrency:** `revision` column incremented on every PATCH.
Client passes `if_revision` on update — rejected with 409 Conflict if stale.
Prevents silent data loss from concurrent updates (nurse and doctor updating
simultaneously).

### 3.2 Entity Timeline

Append-only evidence log — the historical record beneath the current state.

```sql
CREATE TABLE entity_timeline (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_id   UUID NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    event_type  TEXT NOT NULL,              -- 'decision', 'fact', 'link', 'enrichment', 'outcome'
    event_data  JSONB NOT NULL,
    source      TEXT,                       -- 'score', 'verify', 'update', 'dream'
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_timeline_entity ON entity_timeline(entity_id, created_at DESC);
```

**Size limit:** 10,000 events per entity before archival.

Events:
- `decision`: JM scored this entity → {receipt_id, action, confidence, extracted_factors}
- `fact`: caller updated a field → {field, old_value, new_value}
- `link`: relationship added → {target_entity_id, relationship}
- `enrichment`: Dream Cycle updated → {fields_changed, reason}
- `outcome`: verified → {receipt_id, executed_action, verdict}

**Extracted factors stored on decision events** (Fable fix #4): When JM
scores with entity_id, the factors extracted at score-time are recorded in
the timeline event AND on the decision record itself. Clinical audit needs
to see what factors were used at score-time, not what the entity looks like
now (state may have changed).

### 3.3 Entity Links

Typed relationships between entities.

```sql
CREATE TABLE entity_links (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    from_entity_id  UUID NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    to_entity_id    UUID NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    relationship    TEXT NOT NULL,          -- 'pcp_of', 'owns_vehicle', 'referred_by'
    metadata        JSONB DEFAULT '{}',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

    UNIQUE (from_entity_id, to_entity_id, relationship)
);

CREATE INDEX idx_links_from ON entity_links(from_entity_id);
CREATE INDEX idx_links_to ON entity_links(to_entity_id);
```

Note: `space_id` omitted (denormalization removed per Fable review —
derivable from `entities.space_id` via FK). Queries by space join through
`entities`.

### 3.4 Factor Schema (per space)

Extends the existing space config with entity-to-factor mapping rules.
Two tiers:

**Tier 1 — Simple mode (Phase 1):** Flat field→factor mapping with
auto-normalization. Covers 80% of cases.

```json
{
  "entity_config": {
    "types": ["patient"],
    "factor_map": {
      "chest_pain": {
        "entity_type": "patient",
        "factors": {
          "vitals_stability": "state.vitals_latest.bp_sys",
          "lab_trend": "state.lab_trend_score",
          "comorbidity_load": "state.age",
          "prior_response": "state.prior_escalations",
          "time_since_onset": "state.esi_level",
          "escalation_signal": "state.prior_visits_90d"
        }
      },
      "respiratory": {
        "entity_type": "patient",
        "factors": { ... }
      }
    }
  }
}
```

Simple mode: each factor maps to one `state` field. JM auto-normalizes
to [0, 1] using observed min/max from the space's entities.

**Factor map is per (category, entity_type)** (Fable fix #2): A CDK space
has both customer and vehicle entities. Service scheduling extracts from
customer. Recall outreach extracts from vehicle. The factor_map specifies
which entity_type each category uses.

**Tier 2 — Expression mode (Phase 2+):** Full `{source, method, params}`
syntax for power users:

```json
{
  "vitals_stability": {
    "source": "state.vitals_latest",
    "method": "vitals_composite",
    "params": {"fields": ["bp_sys", "bp_dia", "hr", "spo2", "temp"],
               "normal_ranges": {"bp_sys": [90, 140], ...}}
  },
  "comorbidity_load": {
    "source": "state",
    "method": "weighted_sum",
    "params": {"fields": {"age": 0.4, "medication_count": 0.3,
                           "comorbidities_count": 0.3},
               "normalize": [0, 100]}
  }
}
```

Built-in extraction methods (Phase 2):
- `passthrough` — direct normalized value
- `inverse_normalize` — 1 - (value - min) / (max - min)
- `weighted_sum` — weighted combination of fields, normalized to [0, 1]
- `vitals_composite` — per-vital deviation from normal range, averaged
- `recency_decay` — exponential decay based on days elapsed
- `count_normalize` — count / max, capped at 1.0
- `count` — array/list length (replaces `__len__` accessor — Fable fix)
- `binary` — 1.0 if present, 0.0 if absent
- `linked_entity` — extract field from a linked entity (Phase 4)

Custom methods: register a Python callable in the SDK. Hosted JM supports
the built-in set only.

### 3.5 Entity Cache (Fable fix #1)

Score-path latency budget: <200ms including entity load.

```python
class EntityCache:
    """In-process LRU cache for entity state.
    TTL: 30 seconds. Invalidated on PATCH.
    Sized for ~1,000 active entities per process."""

    def get(self, entity_id: UUID) -> Optional[dict]: ...
    def invalidate(self, entity_id: UUID) -> None: ...
```

Cache lives in the API process. PATCH invalidates by entity_id. No
distributed cache needed at current scale (single-process JM). When
multi-process, invalidation via PostgreSQL NOTIFY or a short TTL (5s).

### 3.6 Factor Map Versioning (Fable blocker #5)

When factor_map changes, centroids trained under the old map are invalid.

**Design:** Each factor_map change creates a new `factor_map_revision`.
Centroids are tagged with the revision they were learned under.

```sql
ALTER TABLE spaces ADD COLUMN factor_map_revision INTEGER NOT NULL DEFAULT 1;
```

On factor_map change:
1. Increment `factor_map_revision`
2. Mark existing centroids as `prior_revision = current - 1`
3. New scoring uses the new factor_map
4. Old centroids are soft-deprecated — available as `prior` for warm start
5. Conservation gate resets for affected categories (accuracy unknown under new map)

**Simple rule:** changing factor_map is treated like creating a new space
with the old centroids as an optional warm-start prior. The gate closes,
the system re-learns, and the caller decides whether to pass the old
centroids as prior.

---

## 4. API Changes

### 4.1 Entity CRUD

```
POST   /v1/spaces/{space}/entities                              -- create
POST   /v1/spaces/{space}/entities/batch                        -- batch upsert (Fable addition)
GET    /v1/spaces/{space}/entities/{id}
PATCH  /v1/spaces/{space}/entities/{id}                         -- update state
       Header: If-Revision: N                                   -- optimistic concurrency
DELETE /v1/spaces/{space}/entities/{id}
GET    /v1/spaces/{space}/entities?type=patient&external_id=MRN-1234

POST   /v1/spaces/{space}/entities/{id}/links
GET    /v1/spaces/{space}/entities/{id}/links
DELETE /v1/spaces/{space}/entities/{id}/links/{link_id}

GET    /v1/spaces/{space}/entities/{id}/timeline?limit=50&cursor=<id>
```

**Batch upsert:** Matches on (entity_type, external_id). Creates if absent,
updates state if present. Returns created/updated counts. Max 500 per call.

**Entity size limits:** 64KB state, 10K timeline events. Free tier: 1,000
entities per space, 100 updates/minute. Pro tier: 100K entities, 10K
updates/minute.

### 4.2 Enhanced Score

Existing raw-factor path unchanged (backward compatible):

```python
# Existing — still works, no changes
scored = client.score(space_id, category="chest_pain",
                      factors={"vitals_stability": 0.2, ...},
                      reference={"reference_id": "case-1"})

# New — entity-aware
scored = client.score(space_id, category="chest_pain",
                      entity_id="patient-uuid-123",
                      reference={"reference_id": "case-1"})
# Response includes: extracted_factors={...} for transparency
# Factors also stored on the decision record for audit
```

When `entity_id` is passed:
1. Load entity state (from cache if fresh, else DB)
2. Look up factor_map for this (category, entity_type)
3. Apply factor_map rules to extract factors
4. Score against centroids (existing path, unchanged)
5. Store extracted_factors on the decision record
6. Append `decision` event to entity timeline (with extracted_factors)
7. Return score + extracted_factors

Error cases:
- Entity not found → 404
- Entity type doesn't match category's factor_map → 422
- Missing state field referenced by factor_map → use default (0.5), log warning
- Both `entity_id` and `factors` passed → 422 (pick one)

### 4.3 Enhanced Verify

```python
# Existing — still works
client.verify(space_id, receipt_id, evidence_id="ev-1",
              observed_at=now, executed_action="escalate")

# If the original score used entity_id:
# → appends 'outcome' event to entity timeline automatically
# → updates entity state: last_disposition, last_visit_days_ago, etc.
#   (via post-verify hooks defined in entity_config)
```

### 4.4 Factor Importance (Phase 3)

```
GET /v1/spaces/{space}/factors/importance

Response:
{
  "decisions_analyzed": 1247,
  "factor_map_revision": 3,
  "importance": [
    {"factor": "prior_response", "importance": 0.31, "rank": 1},
    {"factor": "comorbidity_load", "importance": 0.24, "rank": 2},
    ...
  ],
  "method": "centroid_displacement"
}
```

### 4.5 Dream Cycle (Phase 3)

```
POST /v1/spaces/{space}/dream          -- trigger manually
GET  /v1/spaces/{space}/dream/status   -- last run, entities updated
```

Free tier: manual trigger only. Pro tier: scheduled (configurable).

### 4.6 Erasure (GDPR/HIPAA)

```
DELETE /v1/spaces/{space}/entities/{id}
```

Cascades to:
1. entity_timeline (all events) — via FK CASCADE
2. entity_links (all relationships) — via FK CASCADE
3. Decision records referencing this entity — extracted_factors nullified
4. Centroid contribution — NOT reversed (centroids are aggregated; individual
   contribution is not separable after learning). Documented: "Erasure
   removes the entity record and audit trail. Learned centroid geometry
   retains the statistical contribution but cannot be traced to the
   individual entity."

This matches GDPR's right-to-erasure scope — the statistical aggregate
does not constitute personal data.

---

## 5. SDK Changes (GAE)

### 5.1 Local Entity Store

```python
from gae.entity import EntityStore, Entity

store = EntityStore()  # in-memory, or SQLite for persistence

# Create
patient = store.create("patient", external_id="MRN-1234",
                        state={"age": 72, "medication_count": 7, ...})

# Update (with optimistic concurrency)
store.update(patient.id, {"vitals_latest": {"bp_sys": 160, ...}},
             if_revision=patient.revision)

# Link
store.link(patient.id, dr_chen.id, "pcp_of")

# Score with entity
scorer = build_profile_scorer(categories, actions, centroids, n_factors=6,
                               entity_store=store,
                               factor_map=factor_map_config)
result = scorer.score_entity(patient.id, category_index=0)
# → result.action_index, result.extracted_factors (transparency)
```

### 5.2 LangChain Callback (Enhanced, Phase 2+)

```python
jm = JudgmentMemoryCallback(
    categories=[...], actions=[...], factors=[...],
    entity_store=store,          # NEW — entity-aware scoring
    factor_map=factor_map_config, # NEW — auto-extraction
    state_path="./jm_state.json",
)
# factor_fn is now optional when entity_store + factor_map provided
```

---

## 6. Two-Customer Fit

### 6.1 ThetaRho (Clinical Triage)

| Aspect | Detail |
|---|---|
| Entity types | patient |
| State fields | age, sex, vitals, medications, comorbidities, prior_visits, prior_escalations, PCP link |
| Links | patient→PCP, patient→specialist, patient→prior_visit_entity |
| Factor map (per category) | chest_pain: vitals_composite + comorbidity + escalation_history. respiratory: vitals_composite + spo2_weight + medication_count |
| Dream Cycle | Nightly: recompute vitals trend, flag >3 visits in 30 days, aggregate PCP referral patterns |

Value over raw JM: factor extraction from structured EHR, longitudinal
context, PCP pattern learning, stale vitals detection.

### 6.2 CDK (Dealer Operations)

| Aspect | Detail |
|---|---|
| Entity types | customer, vehicle |
| State fields (customer) | tier, service_frequency, prior_noshow_count, preferred_time, spend_12mo, vehicles_owned |
| State fields (vehicle) | vin, make, model, year, mileage, service_history, recall_status, warranty_expiry |
| Links | customer→vehicle(s), vehicle→service_records, customer→advisor_preference |
| Factor map | service category→customer entity, recall category→vehicle entity |
| Dream Cycle | Nightly: update loyalty tier, flag recall-eligible vehicles, recompute advisor performance |

Value over raw JM: auto-extracted factors from DMS records, cross-entity
(customer×vehicle), advisor learning, vehicle lifecycle adaptation.

---

## 7. Build Plan

### 5-Day MVP (Phase 1 + Simple Factor Extraction)

| Day | What ships | Tests |
|---|---|---|
| 1 | Migration: 3 tables + indexes. Entity CRUD endpoints. | +8 (CRUD + constraints) |
| 2 | Timeline append on score/verify. Batch upsert. Optimistic concurrency. | +7 (timeline + batch + concurrency) |
| 3 | Simple factor_map: `{factor: "state.field"}` + auto-normalize. `score()` with entity_id. | +6 (extraction + scoring) |
| 4 | Extracted factors stored on decision record. SDK EntityStore (in-memory). | +4 (audit trail + SDK) |
| 5 | Tests (+25 total), mypy, entity size limits, rate limits, erasure cascade. | verification pass |

**MVP cuts:** Dream Cycle, factor importance, cross-entity patterns,
complex extraction methods (Tier 2), LangChain callback changes,
linked_entity method. All deferred.

### Full Build (Phases 1-4, ~15-17 days realistic)

| Phase | Days | What | Tests |
|---|---|---|---|
| 1: Schema + CRUD | 3 | Tables, CRUD, timeline, batch, concurrency, erasure | +15 |
| 2: Factor extraction | 4-5 | 8 extraction methods, Tier 2 factor_map, factor_map versioning, edge cases | +20 |
| 3: Importance + Dream | 5 | Factor importance endpoint, Dream Cycle framework, manual + scheduled | +12 |
| 4: Relationships | 3 | linked_entity method, cross-entity factors, cycle detection | +8 |
| **Total** | **15-17** | | **+55** |

---

## 8. What This Is NOT

- NOT a full EHR or DMS replacement — JM stores entity context for scoring, not medical records
- NOT a vector database — state is structured JSONB, not embeddings
- NOT an LLM — factor extraction is deterministic rules, not text generation
- NOT GBrain — inspired by GBrain's entity page model, but purpose-built for decision scoring
- NOT a HIPAA-covered entity itself — state stores operational context (age, medication_count), not diagnostic notes or PHI

---

## 9. Open Questions

| # | Question | Status |
|---|---|---|
| 1 | Factor map validation at creation | **Deferred.** Validate at score-time. |
| 2 | Dream Cycle hosting (free vs pro) | **Deferred.** Manual trigger only at launch. |
| 3 | Entity size limits | **Decided.** 64KB state, 10K timeline. Enforced day 1. |
| 4 | Cross-space entities | **Deferred hard.** Each space gets own copies. v2. |
| 5 | Factor map versioning | **Designed.** See §3.6. Revision counter + gate reset. |

---

## 10. Competitive Position

| System | Memory | Decision | Learning | Safety bound |
|---|---|---|---|---|
| GBrain | ✅ Entity pages + relationships | ❌ No scoring | ❌ No learning | ❌ None |
| Mem0 | ✅ User memory | ❌ No scoring | ❌ No learning | ❌ None |
| Zep | ✅ Session memory | ❌ No scoring | ❌ No learning | ❌ None |
| LangSmith | ❌ Trace logs only | ✅ Eval scoring | ❌ Static rubrics | ❌ None |
| Salesforce Einstein / Databricks Feature Store | ✅ Entity features | ✅ ML scoring | ❌ Batch retrain | ❌ None |
| **JM + Entity Memory** | **✅ Entity pages + links** | **✅ Centroid scoring** | **✅ Online from outcomes** | **✅ Conservation gate** |

No system combines entity memory + online decision learning + conservation
bound. The closest (Salesforce/Databricks) requires batch retraining
pipelines and has no safety gate.

---

## 11. Fable Review Findings (incorporated)

| Finding | Status |
|---|---|
| Cache compiled_truth in score path | ✅ §3.5 EntityCache |
| Factor map per (entity_type, category) | ✅ §3.4 revised |
| Optimistic concurrency on entity updates | ✅ §3.1 revision column |
| Store extracted factors on decision record | ✅ §3.2 + §4.2 |
| Factor map versioning before Phase 2 | ✅ §3.6 designed |
| Batch entity upsert | ✅ §4.1 |
| Timeline cursor pagination | ✅ §4.1 |
| Rename compiled_truth → state | ✅ §3.1 |
| Entity size limits from day 1 | ✅ §3.1 |
| GDPR erasure cascade | ✅ §4.6 |
| Rate limits on entity CRUD | ✅ §4.1 |
| Test count targets | ✅ §7 |
| Salesforce/Databricks in competitive table | ✅ §10 |
| `__len__` → `count` method | ✅ §3.4 |
| Remove redundant space_id from entity_links | ✅ §3.3 |

---

*JM Entity Memory Design v2 · December 10, 2026*
*Fable review incorporated. 5 architectural fixes, 4 missing items added.*
*5-day MVP ships usable product. Full build 15-17 days.*
*Two customers: ThetaRho (clinical triage) + CDK (dealer operations).*
