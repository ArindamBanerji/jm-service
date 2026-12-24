# jm-service operations runbook

## Deploy

Railway uses `/hosted` as the source root. Set the API service start command to

```text
python -m jm_hosted.purge start-api
```

Run one migration at a time before rollout:

```text
alembic -c alembic.ini upgrade head
```

Set the single worker replica's start command to `python -m jm_hosted.purge start-worker`. Both launchers require the independent deletion journal and replay it before starting the service. The API launcher disables Uvicorn access logs and uses JM route-template telemetry. Set the deployment to restart on failure. Probe `/health` after the API starts and verify that the database is at migration head.

Revision 019 requires a single-version cutover. Drain old API replicas, callbacks and workers, migrate to head, enroll the existing independent journal, then replay erasures with the new binary before opening traffic. Keep old writers stopped throughout. Older billing receivers cannot populate the new erasure index. Before rollback, drain the new binaries and preserve the journal identity separately. Revision 019 refuses downgrade while tenant-bound webhook envelopes, versioned integrity records or unfinished registrations still require the new runtime. Restore a verified pre-cutover backup or reconcile these records before rollback. Run the older binary only after its matching migration has completed.

## Configuration and rotation

The hosted API refuses startup and reports every missing or invalid required setting together. Supply the following on every replica.

| Setting | Deployment requirement |
|---|---|
| `DATABASE_URL` | JM product database URL. Use PostgreSQL on Railway. |
| `JM_DB_SCHEMA` | Exactly `jm`. The shared database uses `jm.jm_alembic_version`. |
| `JM_PURGE_JOURNAL_URL` | Independent durable erasure database. Initialize and replay it before serving. |
| `OPERATOR_TOKEN` | Nonblank ASCII bearer credential for operator provisioning. |
| `KEY_PEPPER` | Stable secret of at least 16 UTF-8 bytes for existing API key hashes. |
| `ZDR_MASTER_KEY` | Stable secret of at least 32 UTF-8 bytes for checkpoints and commitments. |
| `CURSOR_SIGNING_KEY` | At least 32 UTF-8 bytes after trimming surrounding whitespace. |

For shared Railway cutover also set `JM_HOSTED_ENABLED=true` and `JM_ENV=production`. Apply `013_space_deletion` before starting the new version. The migration treats existing spaces as active. For a legacy standalone PostgreSQL installation with JM tables in another schema, migrate those tables and the Alembic revision into the configured JM schema and verify tenant counts on a restored copy before cutover. Downgrade is blocked once a space has been deleted because the previous version would expose it again. Readiness returns 503 for a configuration error, an unreachable product database, or a mismatched migration head. Set a stable Fernet `HOOK_ENCRYPTION_KEY` on the API and delivery worker to enable outbound webhooks.

Signed verification requires tenant and policy public keys in `JM_EVIDENCE_PUBLIC_KEYS`; unsigned reports on `reported` spaces do not. For Paddle-enabled deployments, provide `PADDLE_API_KEY`, `PADDLE_WEBHOOK_SECRET`, `PADDLE_ENVIRONMENT`, `PADDLE_FREE_PRICE_ID`, `PADDLE_STARTER_PRICE_ID`, `PADDLE_PRO_PRICE_ID`, `PADDLE_BUSINESS_PRICE_ID`, and `PADDLE_ENTERPRISE_PRICE_ID`. For disconnected enterprise deployments, set `ENTERPRISE_NO_EGRESS=true` on every replica. [Enterprise configuration](../../docs/enterprise-no-egress.md)

Self-serve Free signup requires migration 011, `RESEND_API_KEY`, and a verified sender in `JM_RESEND_FROM` (default `jm-service <label@dakshineshwari.net>`). The public registration and recovery routes use database-backed per-IP minute limits. Registration emails the owner key once; recovery emails a 15-minute token, and successful confirmation returns the replacement key once while revoking all prior keys. Keep `KEY_PEPPER` stable across replicas and protect the sender account.

Use at least 32 bytes for the cursor signing key and distribute it consistently to every replica. Coordinate replacement across replicas and have clients restart pagination. Migration 007 also requires existing cursor holders to restart. Drain ledger writers for the migration backfill.

Rotate API keys by issuing a replacement owner/scorer/verifier key, deploy it to consumers, verify traffic, then revoke the old key. Keep both evidence key IDs registered through the adapter retry window. Coordinate Paddle rotation with the provider. Drain webhook dispatch before re-encrypting stored secrets and installing the matching key on every replica. Re-encrypt checkpoint material during its key rotation and verify recovery before retiring the old key. Never log a key, factor vector, receipt payload, or webhook body.

Choose PostgreSQL connection limits per replica using `JM_API_POOL_SIZE`, `JM_WORKER_POOL_SIZE` and `JM_JOURNAL_POOL_SIZE`. Each prefix accepts `OVERFLOW` and `TIMEOUT` (seconds) in place of `SIZE`. The API defaults to 20 pooled plus 5 overflow connections and honors the existing `DATABASE_POOL_SIZE` setting. Worker and journal defaults are 4 and 2 respectively, with zero overflow. Acquisition defaults to 10 seconds. For the product database, budget the sum of each role's size and overflow multiplied by its peak replica count. Add one connection per active log writer, plus headroom for concurrent launcher locks, migrations, DLJ and maintenance. Budget journal pools against the independent database for every process that accesses it.

For master-secret rotation, drain old binaries, advance `ZDR_KEY_VERSION` from its initial value of 1, set `ZDR_MASTER_KEY` and supply retained versions in the JSON object `ZDR_PREVIOUS_KEYS`, keyed by previous version number. Run `python -m jm_hosted.rotate_keys checkpoints` with these settings. This authenticates and re-signs retained checkpoints in batches. Old decision and verification retries require their original secret for as long as those records remain eligible. For webhook rotation, set the new Fernet key in `HOOK_ENCRYPTION_KEY` and provide the previous Fernet keys in the comma-separated `JM_PREVIOUS_HOOK_KEYS`. Run `python -m jm_hosted.rotate_keys hooks` before retiring previous keys. Each command can resume after interruption. Keep the matching keys available for recoverable backups.

## Database and restore

For the v3.3.0 upgrade, drain old API and worker processes before enabling new writers. Entity ciphertext written by v3.3.0 binds the usage context cryptographically. Deploy the matching readers together. A rollback that encounters new envelopes requires compatible readers or a verified pre-upgrade restore.

With the normal hosted database configuration, current `ZDR_MASTER_KEY` and rotation keys, run `python -m jm_hosted.storage.seal_legacy` from `hosted/` during the maintenance window. It rewrites historical numeric entity receipt vectors and plaintext expert feedback contexts in transactions of up to 128 records. A second run should report zero rewrites. Test this on an isolated restore first. Existing numeric non-entity receipts keep the legacy representation. Expire historical backups under the retention policy and repeat the conversion after restoring an older backup.

Set `JM_CONNECTOR_TENANT_ID` to the tenant UUID authorized to use the deployment's HubSpot, Slack or Google Calendar credentials. Other tenants use fixtures. Zero-data-retention tenants also use fixtures. Restart API and worker processes when changing the tenant binding or provider credentials. The sync endpoints require an owner key. Trigger sync before Dream enrichment to supply normalized live events.

During upgrade rehearsal, check whether an older writer admitted persistent entities for a zero-data-retention tenant. Run the following aggregate in the hosted schema with read-only access. A positive count requires remediation through the existing entity erasure and backup replay procedure before restoring traffic. Review connector credential bindings and historical ingestion with the affected operator. [Erasure and restore procedure](tenant-erasure.md)

```sql
SELECT COUNT(*)
FROM entities
JOIN tenants ON tenants.id = entities.tenant_id
WHERE tenants.zdr;
```

Take encrypted daily backups plus point-in-time WAL retention. Before migration, record the current revision and test a restore into an isolated database. Restore to a fresh database, run `alembic upgrade head`, then run the erasure replay before enabling API reads, worker jobs or external callbacks. Compare surviving tenant and space counts, checkpoint tensor digests, revisions, ledger totals and outbox states before cutover. [Restore and erasure procedure](tenant-erasure.md)

## Monitoring and incidents

Collect the application’s route-template telemetry. Unmatched requests use the fixed label `unmatched`. Configure any ingress proxy and log collector to drop raw request targets, query strings, headers and bodies. Check a synthetic unmatched route through the deployed ingress and verify its marker is absent from stored logs. Review retention and expiry separately for archives created before this change.

Probe `/health` every minute. Page on three failed one-minute probes, 5xx above 2% for five minutes with at least 100 requests, or the oldest due delivery exceeding 15 minutes. Notify a tenant when 429s exceed 5% for 10 minutes. Alert the oracle owner when every previously open category closes for 30 minutes with at least 20 new labels. Inspect structured request metrics by route, plan and status; telemetry excludes payloads and secrets.

## Dream worker operations

Apply migration `025_entity_dream` and confirm `python -m alembic heads` reports one head before enabling the worker. Dream rules are typed `stale_field_decay` or `recompute`; rule definitions are validated at installation and never execute arbitrary code. Free tenants may submit manual runs and receive `202 Accepted`. Scheduled runs require an enabled Pro, Business or Enterprise entitlement; a downgrade disables future schedule claims and coalesces missed intervals into one catch-up run after the entitlement is restored.

The hosted worker polls Dream every 15 seconds, claims at most two runs per process, serves tenants in least-recently-served order, and never holds a database connection while evaluating a page. Each page contains at most 32 entity IDs. Run and item leases last 45 seconds and are fenced by a token; renew slow work at 15 seconds or let it requeue. Retry transient failures with full jitter capped at 60 seconds; the fifth failed attempt is terminal. Do not put entity IDs or rule payloads in alerts. Page on terminal Dream failures or oldest eligible work above 60 seconds for three polls.

On shutdown stop admitting new Dream claims, allow up to 15 seconds for the current atomic commit, then cancel in-flight work. Partial pages roll back and resume from the last committed entity cursor. Before and during publication, check the entity erasure barrier and active epoch. `start-worker` continues to replay the independent erasure journal before starting both webhook/billing and Dream polling branches.

For an incident, keep the last committed scorer active, pause model updates if the gate or database is suspect, preserve receipts and outbox rows, capture request IDs, and do not replay external callbacks until delivery IDs and signatures are reconciled. Disabled hooks cancel pending sends; dead letters are retained for investigation.

The worker prunes 30-day-old logs in bounded transactions even during idle ingestion. Monitor the oldest retained time with `SELECT min(received_at) FROM log_entries`. The application log handler exposes `dropped` and `last_successful_flush` for in-process monitoring. Await `aclose()` during graceful shutdown. Synchronous `close()` schedules a drain on the owning event loop.

## Billing reconciliation

Free includes 10,000 decisions and one space. Starter includes 50,000 decisions and five spaces. Pro includes 200,000 decisions and 15 spaces. Business includes 500,000 decisions and 25 spaces. Enterprise allowances follow the tenant contract. See [subscription entitlements](billing-entitlements.md) for the full matrix and Paddle configuration. Compare each month's decision counter with immutable receipts and investigate any mismatch. At the cap, scoring returns `429` until the next UTC month; there are no overage or usage-charge batches. Past-due billing returns `402` on new scores while reads and verification remain available. Check that paid checkout intents and signed Paddle activation events carry the configured plan price ID.

Before a live cutover, migrate existing paid Paddle subscriptions to the matching Pro or Business catalog price and reconcile provider subscription IDs with local accounts. The database migration converts persisted legacy plan rows to Business, but does not change subscriptions at Paddle. Validate activation, past-due recovery, cancellation, and plan changes in Paddle Sandbox before enabling billing. [Paddle cancellation event](https://developer.paddle.com/webhooks/subscriptions/subscription-canceled/)

## Tenant lifecycle

Provision a tenant through the operator route, show the random owner key once, and store only its peppered hash. Suspend by moving billing/account state to past due. Reads and verification remain available while new scores receive `402`. On termination or an authorized written erasure request, confirm the tenant UUID, record the request immediately, and track backup expiry against its original deadline. [Operator commands and recovery procedure](tenant-erasure.md)

## ZDR checkpoint recovery

Restore the authenticated checkpoint into a fresh database, verify the MAC, engine version, shape, tensor digest, revision and tenant binding, then resupply score-time factors only through the authenticated verifier path. Apply the next update in a staging clone and compare tensor, counters, gate, JEV and next-update output with the source before enabling writes. Never reconstruct ZDR factors from stored request data.
