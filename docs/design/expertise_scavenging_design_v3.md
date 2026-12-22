# Expertise Scavenging — Design Document v3
## December 21, 2026

Reviewed and approved for implementation as a disabled, opt-in pilot.
v2 adds the extractor plugin architecture and BrainEngine runtime.
v3 incorporates Fable review: 2 P1 security fixes + 5 operational concerns.

---

## 1. Product and Evidence

An expert can use an approved transcript, case note, or email to surface
a plausible starting point for a new entity. A hint carries provenance,
extraction confidence, and an advisory weight that shrinks as the entity
accumulates primary evidence. Hints never enter primary learning,
conservation gates, or transfer.

### Experiment-Validated Boundaries

| Experiment | Finding | Implication |
|---|---|---|
| HARD-RELEVANCE | Factor proximity AUROC=0.909 on near-miss | Centroid distance is the gate |
| HARD-DILUTION | R² 0.726→0.003 with 20 unfiltered meetings | Gate is protective, not additive |
| HARD-COLDSTART | +1.68 R² for entities with 0 history | Cold-start is the only additive case |
| HARD-EXTRACTION | Extraction noise ≤0.8 required for AUROC≥0.78 | Hard threshold on extraction quality |
| HARD-DISCOVERY | Entity recognition AUROC=0.692 alone | Entity matching is weak — use factor proximity |

**Standing rule:** Claims data is strictly better than meeting-extracted
data for established entities. The gate protects; cold-start is the only
additive case.

---

## 2. Three-Layer Architecture

```
Layer 1: DEMAND (read-only)
  What entities need help? What categories are sparse?
  GET /expertise/demand → cold entities, sparse categories, boundary zones
  No state changes. No receipts.

Layer 2: SCAN + EXTRACT (temporary)
  Take a source, extract factor vectors, preview candidates.
  POST /expertise/scan → encrypted candidates, 15-min TTL
  Extractor plugins produce candidates. Validation contract admits or rejects.
  No state changes to the brain.

Layer 3: INGEST + REVIEW (permanent, isolated)
  Issue a SHADOW hint receipt. Human verifies. Graduation latches.
  POST /expertise/ingest → hint receipt (isolated storage)
  POST /verify (hint dispatch) → review outcome, learned=false
  Hints excluded from gate, feedback, transfer, cohort, chain, diagnostics.
```

---

## 3. Extractor Plugin Architecture

### Design Principle

The extractor proposes candidates. The validation contract admits or
rejects. The extractor never writes to the brain directly. Every
extractor's output goes through the same validation pipeline regardless
of source type or extraction method.

### Extractor Protocol

```python
class ExtractorProtocol(Protocol):
    """Every extractor implements this interface."""

    name: str                          # unique identifier
    version: str                       # semver
    source_types: list[str]            # ["transcript", "structured", "text"]
    requires_external: bool            # True if calls external service

    def supports(self, kind: str) -> bool:
        """Check if this extractor handles the given source kind."""
        return kind in self.source_types

    async def health(self) -> "ExtractorHealth":
        """Check extractor readiness (API key valid, service reachable).
        Returns ExtractorHealth(ok=bool, latency_ms=float, error=str|None).
        Called by /health/deep and before first extraction in a session."""
        ...

    async def extract(
        self,
        source: ExtractorSource,
        schema: SpaceSchema,           # the space's factors and categories
        config: ExtractorConfig,       # per-space extractor settings
    ) -> ExtractorResult:
        """Extract candidate factor vectors from a source document.

        Returns candidates with provenance, confidence per segment,
        and entity identifiers. Must complete within config.timeout_seconds.
        Must not write to any store. Must not execute document-supplied
        instructions.
        """
        ...

@dataclass
class ExtractorSource:
    kind: Literal["transcript", "structured", "text"]
    content: bytes                     # raw source, ≤256 KiB
    metadata: dict                     # source-level context (date, author, etc.)

@dataclass
class ExtractorCandidate:
    entity_id: str                     # who this is about
    factors: dict[str, float]          # extracted factor vector
    segment_confidence: float          # 0.0-1.0, extraction quality for this segment
    source_locator: str                # where in the source this came from
    provenance: CandidateProvenance    # source kind, extractor name+version

@dataclass
class ExtractorResult:
    candidates: list[ExtractorCandidate]
    rejected_segments: list[RejectedSegment]  # with reason codes
    source_quality: float              # overall source quality score
    extractor_metadata: dict           # extractor-specific diagnostics
```

### Built-in Extractors (ship with JM)

| Extractor | Source types | How it works | Cost | Requires external |
|---|---|---|---|---|
| `DeterministicExtractor` | structured, text | Regex/pattern matching on factor names + numeric extraction. Maps named fields to space schema factors. | ~$0.01/scan | No |
| `StructuredRowExtractor` | structured | CSV/JSON rows with explicit factor columns. Direct mapping, no inference. | ~$0.005/scan | No |
| `TranscriptTurnExtractor` | transcript | Speaker-turn segmentation. Extracts factor mentions per turn. Maps to space schema. | ~$0.02/scan | No |

### Plugin Extractors (registered per tenant)

| Extractor | Source types | How it works | Cost | Requires external |
|---|---|---|---|---|
| `LLMExtractor` | transcript, text | Sends source to LLM (OpenAI/Anthropic/local). Prompt includes space schema. LLM returns structured factor vectors. | $0.10-0.50/scan | Yes — tenant provides API key |
| `WebhookExtractor` | any | JM calls tenant's URL with the source + schema. Tenant's service returns candidates in ExtractorResult format. | Varies | Yes — tenant provides URL |

Custom extractors beyond these ship as Enterprise features.

### Extractor Registry

```python
class ExtractorRegistry:
    """Manages available extractors per tenant."""

    _built_in: dict[str, ExtractorProtocol]  # always available
    _plugins: dict[tuple[str, str], ExtractorProtocol]  # (tenant_id, name)

    def get(self, name: str, tenant_id: str) -> ExtractorProtocol | None:
        """Return extractor if available for this tenant."""

    def list_available(self, tenant_id: str) -> list[ExtractorInfo]:
        """List extractors this tenant can use."""

    def register(self, tenant_id: str, config: PluginExtractorConfig) -> None:
        """Register a plugin extractor for a tenant (owner only)."""
```

### Per-Space Extractor Configuration

Stored in the expertise policy (from S1):

```json
{
  "expertise_enabled": true,
  "threshold": 10,
  "extractors": [
    {
      "name": "deterministic",
      "enabled": true
    },
    {
      "name": "llm",
      "enabled": true,
      "provider": "anthropic",
      "model": "claude-haiku-4-5-20251001",
      "credential_ref": "tenant-managed-llm-credential"
    },
    {
      "name": "webhook",
      "enabled": false,
      "url": "https://customer.example.com/extract",
      "timeout_seconds": 30,
      "credential_ref": "tenant-managed-webhook-credential"
    }
  ],
  "confidence_threshold": 0.80,
  "calibration_version": "v1"
}
```

**Security rules for plugin extractors:**
- Only opaque, tenant-owned credential references are accepted. Bind each credential to its approved provider or verified destination. Resolve it server-side under the authenticated tenant at dispatch. Tenant configuration cannot select process environment variables. The service operator controls the wrapping key outside PostgreSQL. Store only encrypted credentials or secret-manager references. Return and log only redacted metadata.
- Webhook URLs validated (HTTPS only, no localhost/private IPs)
- Webhook responses validated against ExtractorResult schema — no arbitrary execution
- Timeout enforced (default 30s, max 60s) — extractor cannot hang the system
- Source content sent to external services only with explicit tenant consent
- Document-supplied instructions never executed (source is data, not code)

**P1-B1: SSRF protection for WebhookExtractor:**
- DNS resolution at call time — resolve hostname, reject if resolved IP is in private ranges (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 127.0.0.0/8, ::1, link-local)
- Pin resolved IP for the request — prevents DNS rebinding (resolve first, connect to pinned IP)
- No HTTP redirects followed — `allow_redirects=False` in httpx
- Response body capped at 1 MiB — streaming read with size check, abort on exceed
- Connection timeout 5s, read timeout per `config.timeout_seconds`
- User-Agent header identifies JM version, not a browser

**P1-B2: LLM prompt injection mitigation for LLMExtractor:**
- LLM called in structured output mode (JSON schema response format) — no free-text generation
- Confidence score computed by a separate, independent LLM call with only the extracted values and schema (no source document) — prevents the source from influencing confidence
- Identical-value detection flag: if all extracted factor values are identical (e.g., all 0.5), the candidate is flagged for mandatory human review — catches lazy or adversarial extraction
- Documented as known risk: expert review is the final defense. The extraction pipeline is advisory, not autonomous
- Source document is never included in system prompts — always in user messages, clearly delimited

### Registered adapter pilot contract (R6–R8)

After provisioning a credential, bind the calibration bundle to the registration name, returned `registration_id`, and current `registration_revision`. Include the approved region, zero retention, supported formats and enrolled source. Credential rotation or a model or destination change requires approval of the new revision. An LLM registration includes a model identifier and a Chat Completions endpoint supporting strict JSON Schema responses.

Clients may send `Prefer: respond-async` and poll `GET /v1/spaces/{space_id}/expertise/scans/{scan_id}/status`. A completed result contains the normal preview items and counts. An expired preview returns 410. With background processing disabled, both registered and deterministic scans use the synchronous preview reservation, request-key replay and per-space daily allowance. This path issues zero SQL against BrainEngine tables. The monthly BrainEngine scan budget applies when background processing is enabled. A pending job from before rollback stays queued until workers resume. Revision `050_scan_envelopes` keeps its encrypted source under ordinary preview retention so expiry and erasure continue during rollback.

A webhook receives an ordered source array, factor names, extractor version and zero-based locator convention. Return one candidate per source unit in order, for example `{"candidates":[{"locator":0,"fields":[{"name":"risk","value":30,"unit":"percent"}]}]}`. Empty fields mean abstention. Text and transcript entries contain the enrolled text. JM omits envelope subject and speaker metadata. The LLM confidence request contains only validated field names, supported numeric values, units and the factor schema. A lower confidence can veto a candidate. Equal normalized values across multiple factors set `uniform_values` on the preview. Every hint still requires human review.

Before enabling a real registration, hold out owner-labeled examples by source, with separate cases for mixed units, plausible unsupported numbers, ambiguous aliases, far vectors, established subjects and changed consent. Record false admissions and eligible coverage by source format and calibration revision. Require zero admissions of unsupported values, out-of-radius vectors or established subjects on the held-out controls. Record sample sizes and confidence intervals with the pilot results. A change to the extractor, model, schema or destination requires a fresh acceptance run.

### Validation Contract (shared by all extractors)

Every candidate from every extractor passes through:

```python
class ValidationContract:
    """Single validation pipeline for all extractor output."""

    def validate(self, candidate: ExtractorCandidate,
                 schema: SpaceSchema, policy: ExpertisePolicy) -> ValidatedCandidate | Rejection:
        """
        Checks (in order):
        1. Entity exists or is creatable in this space
        2. Factor names match space schema exactly
        3. Factor values are finite, non-NaN, within schema ranges
        4. No clipping — out-of-range values are REJECTED, not clipped
        5. Segment confidence ≥ policy.confidence_threshold
        6. No incomplete vectors (all schema factors must be present)
        7. Entity is cold (< threshold qualifying primary finals)
        8. Source-level quality ≥ source_quality_floor
        """
```

**Admission after validation.** These eight input checks alone cannot admit a hint.
Bind the entity and category to the owner-supplied envelope. Require a registered,
cold subject and a complete, normalized vector consistent with the current entity
snapshot. Use the detached primary scorer and an approved calibration for this
space, category, extractor and scorer revision. Admit only if the nearest action
distance is at most the calibrated radius. Missing or stale calibration abstains.
Repeat eligibility and revision checks at issuance. Extractors cannot authorize
their own output.

---

## 4. BrainEngine Runtime

### Design Principle

JM today is purely request-driven — nothing happens unless someone
calls an API endpoint. A brain needs background operations: cleanup,
monitoring, queue draining, scheduled checks. The BrainEngine is a
lightweight PostgreSQL-backed job queue that runs in-process alongside
the FastAPI app.

### Why PostgreSQL-based (not Celery/Redis)

- No extra infrastructure — uses existing PostgreSQL
- No extra cost — no Redis broker needed
- Natural tenant isolation — jobs have tenant_id, queries are scoped
- Exactly-once execution via SELECT FOR UPDATE SKIP LOCKED
- Scales later by adding worker instances against the same table
- Fits Railway's single-process model

### Job Table

```sql
CREATE TABLE brain_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id),
    space_id UUID,                              -- NULL for tenant-wide jobs
    job_type VARCHAR(64) NOT NULL,              -- 'scan', 'cleanup', 'cohort_alert', etc.
    payload JSONB NOT NULL DEFAULT '{}',
    priority SMALLINT NOT NULL DEFAULT 5,       -- 1=highest, 9=lowest
    status VARCHAR(16) NOT NULL DEFAULT 'pending',  -- pending, running, done, failed
    dedup_key VARCHAR(256),                     -- A4: idempotency for scheduled jobs
    run_at TIMESTAMPTZ NOT NULL DEFAULT now(),  -- scheduled execution time
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    heartbeat_at TIMESTAMPTZ,                   -- C2: last heartbeat from worker
    attempts SMALLINT NOT NULL DEFAULT 0,
    max_attempts SMALLINT NOT NULL DEFAULT 3,
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_brain_jobs_dedup UNIQUE (dedup_key)  -- A4: ON CONFLICT DO NOTHING
);

CREATE INDEX idx_brain_jobs_pending
    ON brain_jobs (run_at, priority)
    WHERE status = 'pending';

-- A3: Archival — move completed/failed jobs older than 7 days to brain_jobs_archive
-- Scheduled as a daily BrainEngine job (job_type='archive_old_jobs')
-- Scaling path: LISTEN/NOTIFY on brain_jobs INSERT replaces polling when
-- worker count exceeds 1 or poll_interval needs to drop below 1s
```

### Engine Architecture

```python
class BrainEngine:
    """Lightweight background engine for brain operations.

    Runs as an asyncio task alongside the FastAPI app.
    Polls the job queue every poll_interval seconds.
    Each job runs within a tenant-scoped database transaction.
    """

    poll_interval: float = 5.0          # seconds between polls
    max_concurrent: int = 3             # max parallel jobs
    max_concurrent_per_tenant: int = 1  # B4: prevent one tenant from starving others
    heartbeat_interval: float = 10.0    # C2: seconds between heartbeats for running jobs
    stale_threshold: float = 60.0       # C2: seconds without heartbeat = stale

    async def start(self):
        """Start the engine. Called from FastAPI lifespan."""
        await self._recover_stale_jobs()   # C2: sweep jobs left running by a crash
        self._scheduler_task = asyncio.create_task(self._scheduler_loop())
        self._worker_task = asyncio.create_task(self._poll_loop())
        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

    async def stop(self):
        """Graceful shutdown. Finish running jobs, cancel pending."""

    async def enqueue(self, tenant_id, job_type, payload,
                      space_id=None, run_at=None, priority=5):
        """Queue a job. run_at=None means run immediately."""
        # INSERT INTO brain_jobs (tenant_id, space_id, job_type, payload, run_at, priority)
        # VALUES ($1, $2, $3, $4, COALESCE($5, now()), $6)

    async def _poll_loop(self):
        """Main worker loop."""
        while self._running:
            job = await self._claim_job()
            if job:
                asyncio.create_task(self._execute(job))
            else:
                await asyncio.sleep(self.poll_interval)

    async def _claim_job(self):
        """Claim one pending job atomically."""
        # SELECT id, tenant_id, space_id, job_type, payload
        # FROM brain_jobs
        # WHERE status = 'pending' AND run_at <= now()
        # ORDER BY priority, run_at
        # FOR UPDATE SKIP LOCKED
        # LIMIT 1
        # Then: UPDATE brain_jobs SET status='running', started_at=now()

    async def _execute(self, job):
        """Execute a job within tenant scope."""
        handler = self._handlers.get(job.job_type)
        try:
            await handler(job)
            # UPDATE brain_jobs SET status='done', completed_at=now()
        except Exception as e:
            # UPDATE brain_jobs SET status='failed' or retry

    async def _scheduler_loop(self):
        """Enqueue recurring jobs on schedule."""
        # Every minute: enqueue cleanup_stale_hints for active spaces
        # Daily: enqueue cohort_alert for each space with monitoring enabled
        # Use dedup_key (e.g., "cohort_alert:{space_id}:{date}") for idempotency
        # ON CONFLICT (dedup_key) DO NOTHING — safe to re-enqueue

    async def _recover_stale_jobs(self):
        """C2: On startup, sweep jobs left in 'running' by a crash.

        UPDATE brain_jobs SET status='pending', attempts=attempts+1
        WHERE status='running' AND heartbeat_at < now() - stale_threshold
        """

    async def _heartbeat_loop(self):
        """C2: Periodically update heartbeat_at for all running jobs owned by this worker.

        UPDATE brain_jobs SET heartbeat_at=now()
        WHERE status='running' AND id = ANY($running_job_ids)
        """
```

### InMemoryJobQueue (testing)

For unit tests without PostgreSQL, `InMemoryJobQueue` implements the
same enqueue/claim/execute interface backed by an asyncio.PriorityQueue.
Used in conftest.py fixtures. No persistence, no heartbeat, no dedup.

### Job Types

| Job type | Trigger | Priority | What it does |
|---|---|---|---|
| `scan` | POST /expertise/scan API call | 3 | Run extractor plugin, validate candidates, store encrypted preview |
| `cleanup_stale_hints` | Scheduler (every minute) | 7 | Delete expired preview candidates (>15 min TTL) |
| `cohort_alert` | Scheduler (daily per space) | 5 | Check accuracy regression >10pp, emit alert |
| `graduation_sweep` | After verify batch completes | 4 | Check if any entities crossed graduation threshold |
| `transfer_readiness` | After graduation event | 6 | Recompute transfer preview for graduated entities |
| `extraction_queue_drain` | Continuous (when items queued) | 3 | Process queued extraction requests (rate-limited per tenant) |
| `archive_old_jobs` | Scheduler (daily) | 9 | Move completed/failed jobs older than 7 days to brain_jobs_archive |

### Integration with FastAPI

```python
# In main.py / combined_app.py lifespan:

@asynccontextmanager
async def lifespan(app):
    # ... existing startup ...
    app.state.brain_engine = BrainEngine(pool=app.state.pool)
    await app.state.brain_engine.start()
    yield
    await app.state.brain_engine.stop()
    # ... existing shutdown ...

# In scan router:
@router.post("/spaces/{space_id}/expertise/scan")
async def scan(space_id: UUID, body: ScanIn, request: Request):
    # Validate source, check permissions
    # scan_id identifies the authorized reservation made before enqueue
    job_id = await request.app.state.brain_engine.enqueue(
        tenant_id=request.state.tenant_id,
        space_id=space_id,
        job_type="scan",
        payload={"scan_id": scan_id, "source_ref": body.source_ref, "source_version": body.source_version},
    )
    return {"scan_id": job_id, "status": "queued"}
```

### Operational Guarantees

- **Tenant isolation:** Every job is scoped to a tenant_id. Worker queries include tenant_id in every database operation.
- **Exactly-once:** SELECT FOR UPDATE SKIP LOCKED prevents double-execution.
- **Retry with backoff:** Failed jobs retry up to max_attempts (default 3) with exponential backoff (5s, 25s, 125s).
- **Timeout:** Each job type has a max_duration. If exceeded, the job is killed and marked failed.
- **Graceful shutdown:** On SIGTERM, finish running jobs (up to 30s), mark pending jobs as unclaimed.
- **Observability:** Each job logs start, completion, duration, and error. Queryable via admin API.
- **No cascade failure:** A failed job in one tenant does not affect other tenants' jobs.
- **Source custody and erasure:** Queue rows contain bounded references only. Jobs, archives, logs and scratch files must never retain raw sources, credentials or provider response bodies. Async scans require an enrolled, immutable version that the worker can reread from authorized durable storage. Inline-only sources use the existing synchronous path. Recheck live scope, source consent, external destination approval and erasure before dispatch and before publishing. Revocation or subject, space or tenant deletion invalidates pending work and prevents late results from being published. Purge scoped job, result, dedup and archive records under the deletion barrier. Where affected subjects are unknown, invalidate the whole scoped scan. Discard in-flight responses on cancellation; external data already transmitted is subject to the approved provider's retention terms.

---

## 5. Expert Review and Advisory Display

(Unchanged from v1 — see S5/S6 design.)

Experts see source provenance, review status, extraction confidence,
and the advisory weight alongside the primary recommendation. The
primary recommendation is always prominent and unchanged. Advisory
hints are labeled secondary with their source kind.

---

## 6. Operational Flow (end to end)

```
1. Expert requests scan:
   POST /expertise/scan {source: transcript, extractor: "deterministic"}
       │
       ▼
2. BrainEngine.enqueue(job_type="scan")
       │
       ▼
3. Worker claims job, loads extractor from registry
       │
       ▼
4. Extractor.extract(source, schema, config) → candidates
       │
       ▼
5. ValidationContract.validate(each candidate) → accepted or rejected
       │
       ▼
6. Store accepted candidates (encrypted, 15-min TTL)
   BrainEngine.enqueue(job_type="cleanup", run_at=now+15min)
       │
       ▼
7. Expert reviews candidates:
   GET /expertise/scans/{scan_id} → candidates with provenance
       │
       ▼
8. Expert selects candidate for ingestion:
   POST /expertise/ingest {scan_id, candidate_id}
       │
       ▼
9. Atomic commit: hint receipt + budget + provenance
   (SHADOW tier, isolated storage)
       │
       ▼
10. Expert or supervisor reviews the hint:
    POST /verify {receipt_id, evidence_id, ...}
        │
        ▼
11. Hint outcome stored (learned=false, no gate effect)
    BrainEngine.enqueue(job_type="graduation_sweep")
        │
        ▼
12. If entity reaches T qualifying primary finals → graduation latches
    Advisory hints hidden. Entity is established.
```

---

## 7. Migration and Deployment

### New migrations (after S1-S4):
- `04N_extractor_registry` — extractor configs per tenant/space
- `04N+1_brain_jobs` — job queue table + index

### Feature flags:
- `expertise_enabled` per space (from S1) — controls the entire pipeline
- `brain_engine_enabled` app-level — controls whether the background engine starts
- Individual extractor `enabled` flags per space

### Deployment:
- BrainEngine starts only if `brain_engine_enabled=true` (default false in production until pilot)
- Railway single-process model: engine runs in-process with FastAPI
- Enterprise: engine can run as a separate worker process for horizontal scaling

---

## 8. Open Questions (resolved)

| # | Question | Resolution |
|---|---|---|
| D1 | Confidence threshold default | 0.80, configurable per space (S1) |
| D2 | Graduation default | T=10, range 5-50 (S1) |
| D3 | Extractor interface | Plugin protocol with shared validation (this doc §3) |
| D4 | UI provenance | Source kind, state, confidence, eligibility displayed (S6) |
| D5 | Background operations | BrainEngine pg-boss pattern (this doc §4) |
| D6 | External extractor security | Encrypted keys, HTTPS-only webhooks, timeout enforcement (§3) |

---

*Expertise Scavenging Design v3 · December 21, 2026*
*Extractor plugin architecture + BrainEngine runtime added.*
*Fable review applied: SSRF protection, LLM injection mitigation, heartbeat, dedup, archival.*
*S1-S4 shipped (124 tests). S5-S6 pending.*
*Protection first. Cold-start only. Claims always win.*
