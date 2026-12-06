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

Signed verification requires tenant and policy public keys in `JM_EVIDENCE_PUBLIC_KEYS`; unsigned reports on `reported` spaces do not. For Paddle-enabled deployments, provide `PADDLE_API_KEY`, `PADDLE_WEBHOOK_SECRET`, `PADDLE_ENVIRONMENT`, `PADDLE_FREE_PRICE_ID`, `PADDLE_PRO_PRICE_ID`, and `PADDLE_SCALE_PRICE_ID`. For disconnected enterprise deployments, set `ENTERPRISE_NO_EGRESS=true` on every replica. [Enterprise configuration](../../docs/enterprise-no-egress.md)

Self-serve Free signup requires migration 011, `RESEND_API_KEY`, and a verified sender in `JM_RESEND_FROM` (default `jm-service <label@dakshineshwari.net>`). The public registration and recovery routes use database-backed per-IP minute limits. Registration emails the owner key once; recovery emails a 15-minute token, and successful confirmation returns the replacement key once while revoking all prior keys. Keep `KEY_PEPPER` stable across replicas and protect the sender account.

Use at least 32 bytes for the cursor signing key and distribute it consistently to every replica. Coordinate replacement across replicas and have clients restart pagination. Migration 007 also requires existing cursor holders to restart. Drain ledger writers for the migration backfill.

Rotate API keys by issuing a replacement owner/scorer/verifier key, deploy it to consumers, verify traffic, then revoke the old key. Keep both evidence key IDs registered through the adapter retry window. Coordinate Paddle rotation with the provider. Drain webhook dispatch before re-encrypting stored secrets and installing the matching key on every replica. Re-encrypt checkpoint material during its key rotation and verify recovery before retiring the old key. Never log a key, factor vector, receipt payload, or webhook body.

## Database and restore

Take encrypted daily backups plus point-in-time WAL retention. Before migration, record the current revision and test a restore into an isolated database. Restore to a fresh database, run `alembic upgrade head`, then run the erasure replay before enabling API reads, worker jobs or external callbacks. Compare surviving tenant and space counts, checkpoint tensor digests, revisions, ledger totals and outbox states before cutover. [Restore and erasure procedure](tenant-erasure.md)

## Monitoring and incidents

Collect the application’s route-template telemetry. Unmatched requests use the fixed label `unmatched`. Configure any ingress proxy and log collector to drop raw request targets, query strings, headers and bodies. Check a synthetic unmatched route through the deployed ingress and verify its marker is absent from stored logs. Review retention and expiry separately for archives created before this change.

Probe `/health` every minute. Page on three failed one-minute probes, 5xx above 2% for five minutes with at least 100 requests, or the oldest due delivery exceeding 15 minutes. Notify a tenant when 429s exceed 5% for 10 minutes. Alert the oracle owner when every previously open category closes for 30 minutes with at least 20 new labels. Inspect structured request metrics by route, plan and status; telemetry excludes payloads and secrets.

For an incident, keep the last committed scorer active, pause model updates if the gate or database is suspect, preserve receipts and outbox rows, capture request IDs, and do not replay external callbacks until delivery IDs and signatures are reconciled. Disabled hooks cancel pending sends; dead letters are retained for investigation.

## Billing reconciliation

The current billing model is Free ($0/month, 10,000 decisions, 1 space), Pro ($19/month, 50,000 decisions, 5 spaces), and Scale ($49/month, 250,000 decisions, 25 spaces). Compare each month's decision counter with immutable receipts and investigate any mismatch. At the cap, scoring returns `429` until the next UTC month; there are no overage or usage-charge batches. Past-due billing returns `402` on new scores while reads and verification remain available. Check that paid checkout intents and signed Paddle activation events carry the configured plan price ID.

Before a live cutover, migrate existing paid Paddle subscriptions to the matching Pro or Scale catalog price and reconcile provider subscription IDs with local accounts. The database migration maps legacy plan names, but does not change subscriptions at Paddle. Validate activation, past-due recovery, cancellation, and plan changes in Paddle Sandbox before enabling billing. [Paddle cancellation event](https://developer.paddle.com/webhooks/subscriptions/subscription-canceled/)

## Tenant lifecycle

Provision a tenant through the operator route, show the random owner key once, and store only its peppered hash. Suspend by moving billing/account state to past due. Reads and verification remain available while new scores receive `402`. On termination or an authorized written erasure request, confirm the tenant UUID, record the request immediately, and track backup expiry against its original deadline. [Operator commands and recovery procedure](tenant-erasure.md)

## ZDR checkpoint recovery

Restore the authenticated checkpoint into a fresh database, verify the MAC, engine version, shape, tensor digest, revision and tenant binding, then resupply score-time factors only through the authenticated verifier path. Apply the next update in a staging clone and compare tensor, counters, gate, JEV and next-update output with the source before enabling writes. Never reconstruct ZDR factors from stored request data.
