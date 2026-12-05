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

Configure `DATABASE_URL`, `JM_PURGE_JOURNAL_URL`, `JM_ENV`, `JM_VERSION`, `KEY_PEPPER`, `CURSOR_SIGNING_KEY`, `HOOK_ENCRYPTION_KEY` and `PUBLIC_BASE_URL` on the deployed service. Production verification also needs the tenant and policy public keys in `JM_EVIDENCE_PUBLIC_KEYS`. For Paddle-enabled deployments, provide `PADDLE_API_KEY`, `PADDLE_WEBHOOK_SECRET` and the Paddle environment and product IDs. For disconnected enterprise deployments, set `ENTERPRISE_NO_EGRESS=true` on every replica. [Enterprise configuration](../../docs/enterprise-no-egress.md)

Self-serve Explorer signup requires migration 010, `RESEND_API_KEY`, and a verified sender in `JM_RESEND_FROM` (default `jm-service <label@dakshineshwari.net>`). The public registration and recovery routes use database-backed per-IP minute limits. Registration emails the owner key once; recovery emails a 15-minute token, and successful confirmation returns the replacement key once while revoking all prior keys. Keep `KEY_PEPPER` stable across replicas and protect the sender account.

Use at least 32 bytes for the cursor signing key and distribute it consistently to every replica. Coordinate replacement across replicas and have clients restart pagination. Migration 007 also requires existing cursor holders to restart. Drain ledger writers for the migration backfill.

Rotate API keys by issuing a replacement owner/scorer/verifier key, deploy it to consumers, verify traffic, then revoke the old key. Keep both evidence key IDs registered through the adapter retry window. Coordinate Paddle rotation with the provider. Drain webhook dispatch before re-encrypting stored secrets and installing the matching key on every replica. Re-encrypt checkpoint material during its key rotation and verify recovery before retiring the old key. Never log a key, factor vector, receipt payload, or webhook body.

## Database and restore

Take encrypted daily backups plus point-in-time WAL retention. Before migration, record the current revision and test a restore into an isolated database. Restore to a fresh database, run `alembic upgrade head`, then run the erasure replay before enabling API reads, worker jobs or external callbacks. Compare surviving tenant and space counts, checkpoint tensor digests, revisions, ledger totals and outbox states before cutover. [Restore and erasure procedure](tenant-erasure.md)

## Monitoring and incidents

Collect the application’s route-template telemetry. Unmatched requests use the fixed label `unmatched`. Configure any ingress proxy and log collector to drop raw request targets, query strings, headers and bodies. Check a synthetic unmatched route through the deployed ingress and verify its marker is absent from stored logs. Review retention and expiry separately for archives created before this change.

Probe `/health` every minute. Page on three failed one-minute probes, 5xx above 2% for five minutes with at least 100 requests, or the oldest due delivery exceeding 15 minutes. Notify a tenant when 429s exceed 5% for 10 minutes. Alert the oracle owner when every previously open category closes for 30 minutes with at least 20 new labels. Inspect structured request metrics by route, plan and status; telemetry excludes payloads and secrets.

For an incident, keep the last committed scorer active, pause model updates if the gate or database is suspect, preserve receipts and outbox rows, capture request IDs, and do not replay external callbacks until delivery IDs and signatures are reconciled. Disabled hooks cancel pending sends; dead letters are retained for investigation.

## Billing reconciliation

For each closed month, compare the sealed usage batch to immutable score receipts, exact decimal subtotal, cent carry and the signed Paddle transaction/invoice line. A timeout is quarantined and matched by subscription, batch ID and amount before retry. Do not create a second charge until reconciliation proves the first was absent.

Set `MIN_CHARGE_CENTS` to the minimum collectible whole-cent amount (default `1000`, or $10). Smaller closed-month batches remain deferred and carry their full value into a later month. Cancellation bypasses this threshold: the worker blocks new paid scores, submits any collectible final batch, and only then moves the tenant to Explorer. A lost charge reply leaves the batch quarantined and the account past due until the provider transaction is matched. Sub-cent cancellation residuals are recorded as write-offs, with no carry into a later subscription.

Owner keys can change a tenant's monthly spend cap with `PATCH /v1/tenants/{tenant_id}/spend-cap` (`spend_cap_usd` as a decimal or `null` for no cap, and optional `spend_cap_alert_pct`). The default is $50 with an 80% warning threshold. A paid score that would exceed the cap receives `402`; existing receipts, reads, and verification remain available. Deploy migration 008 before enabling this policy; `/health` checks the current migration head.

Before live cancellation cutover, exercise the final-charge path against Paddle Sandbox for active, past-due, and already-canceled subscriptions. Paddle emits `subscription.canceled` after the provider status changes and documents that one-time charges are unavailable for `past_due` subscriptions. If the provider rejects a final charge, the batch stays quarantined and the local account stays past due for manual settlement; do not treat the webhook ACK as a successful final bill. [Paddle cancellation event](https://developer.paddle.com/webhooks/subscriptions/subscription-canceled/) · [Paddle charge restrictions](https://developer.paddle.com/api-reference/subscriptions/create-subscription-charge/)

## Tenant lifecycle

Provision a tenant through the operator route, show the random owner key once, and store only its peppered hash. Suspend by moving billing/account state to past due. Reads and verification remain available while new scores receive `402`. On termination or an authorized written erasure request, confirm the tenant UUID, record the request immediately, and track backup expiry against its original deadline. [Operator commands and recovery procedure](tenant-erasure.md)

## ZDR checkpoint recovery

Restore the authenticated checkpoint into a fresh database, verify the MAC, engine version, shape, tensor digest, revision and tenant binding, then resupply score-time factors only through the authenticated verifier path. Apply the next update in a staging clone and compare tensor, counters, gate, JEV and next-update output with the source before enabling writes. Never reconstruct ZDR factors from stored request data.
