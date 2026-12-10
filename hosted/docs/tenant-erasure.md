# Hosted JM tenant erasure

## Configure the journal and retry job

Set `DATABASE_URL` to the JM product database. Set `JM_PURGE_JOURNAL_URL` on **every API replica, billing receiver and erasure job** to the same independent, durable PostgreSQL database. Use a dedicated database and credentials per environment. A separate local SQLite file is supported for single-machine rehearsals with the hosted test dependencies installed. Keep the journal outside product snapshots, restrict access, replicate it, and verify its independent recovery. The API reads requests and bindings. Both service launchers additionally read and insert bindings during replay. The operator job writes requests and completion times. Initialize once when setting up the environment.

```sh
python -m jm_hosted.purge init-journal
```

Revision 019 records the journal identity in the product database. For the first upgrade, confirm the intended existing journal against the deployment’s independently retained erasure records before running `init-journal`. Save the printed UUID as `JM_ERASURE_JOURNAL_ID` in deployment configuration outside product backups. This lets replay authenticate a pre-enrollment restore against the expected identity. Production provisioning requires an explicit operator action. An empty, unadmitted SQLite development database retains its first-boot rehearsal behavior. An admitted database rejects a missing or mismatched journal.

After running migrations, set the deployed API and worker start commands to `python -m jm_hosted.purge start-api` and `python -m jm_hosted.purge start-worker`, respectively. These commands replay all journal entries on each start and replace the launcher process only after success. A missing journal, unavailable database or failed purge prevents the service from starting. Apply these commands to every replica, including restore environments.

Schedule the following command hourly using the production scheduler. For cron, from the installed hosted runtime with the two database URLs provided through the environment, the entry is

```cron
0 * * * * python -m jm_hosted.purge run-due
```

Monitor the job heartbeat and page on a nonzero exit. The job retries every incomplete request immediately, oldest first, and continues after a single tenant failure. Check `jm_erasure_requests` for the oldest `requested_at` with a null `live_completed_at`. Investigate any request still pending after one hour.

## Process an authorized request or termination

Confirm the tenant UUID with the authorized request or termination record. Send the command as soon as the request arrives. A paid subscription cancellation alone can leave a tenant on Free.

```sh
python -m jm_hosted.purge request TENANT_UUID
```

The command commits the original request time to the journal first. API authentication consults this journal and denies the tenant's keys while the product transaction runs or awaits retry. A repeated request preserves its original timestamp. The product transaction removes receipts, observations, ledger entries, model state, hooks, deliveries, keys, rate windows, audit, checkout, metering, billing and usage rows. The operator log records a committed row count for each table. A crash after the product commit leaves a safe retry, which can report zero rows.

For Paddle events, explicit tenant metadata takes precedence. Otherwise the purge matches known customer, subscription, transaction and batch identifiers against the tenant's stored associations. The journal retains typed identifier hashes for restore and late-event suppression. A callback that already holds the intake lock completes before the scan. A later callback checks the recorded hashes before storing its payload. Events lacking a usable association remain for operator review. Handle provider-held records through the provider's retention process.

Keep all API and worker processes drained if a live purge repeatedly fails. A worker may already have claimed a delivery, and an earlier external send cannot be recalled. Investigate the error, retry the job and check its committed counts before resuming.

## Restore before opening traffic

1. Restore the product backup or PITR target in isolation. Keep API reads, writes, workers and callbacks stopped. Run the product migrations to head.
2. Set `DATABASE_URL` to the restored copy. Use the **current production deletion journal** for `JM_PURGE_JOURNAL_URL`. Confirm the journal identity, continuity and latest request against the operator records. A missing or stale journal blocks cutover.
3. Run `python -m jm_hosted.purge replay`. The command reapplies every request, including requests already completed on the live database. Replay preserves live completion timestamps. Resolve every failure and repeat until the command exits zero.
4. Coordinate incoming requests with cutover. Hold the request intake transition while running a final replay and directing the live job to the new database. Verify the committed counts and surviving tenant reads before starting workers and admitting traffic.

## Verify the 30-day deadline

Record the original receipt or termination time, live purge completion and the latest expiry of every recoverable copy. Include snapshots, WAL, replicas, offline exports, test restores, and provider-held copies where applicable. Set a backup lifetime that leaves room for live purge delays. For example, a one-day live erasure target and a 14-day maximum lifetime for subsequent backup chains leave 15 days for remediation. Verify the actual last recovery point containing the tenant has expired or has been irreversibly erased by day 30. Retain journal entries through the entire recovery horizon. Restore replay protects access during recovery. Physical expiry or cryptographic erasure requires separate infrastructure evidence.
