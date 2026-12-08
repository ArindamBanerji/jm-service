# DLJ consent withdrawal and backup recovery

The application records the project UUID and withdrawal time in a separate SQLite journal before committing a withdrawal. Startup replays these records and scrubs projects already marked withdrawn in the live database. Exports retain span geometry and eligible retained text. Historical free-form notes have no per-item consent or expiry provenance and are omitted. The hourly scheduler physically purges expired retained text.

## Provisioning

Set `DLJ_WITHDRAWAL_JOURNAL` to an absolute path on a persistent control volume that remains current when the project database is restored. Provision it once with `python -m db.withdrawal /absolute/control-volume/withdrawals.sqlite` before first deployment. Give only the service and recovery operator access. All API processes for the database must see the same journal and the volume must support SQLite file locking and durable commits. Development uses a sibling of the legacy database. Keep a current independently recoverable copy of the journal. During a restore, attach the existing control volume before accepting traffic. A configured missing or unreadable journal prevents startup.

## Restore drill

1. Back up the consented project database, withdraw consent through the API, and confirm the live read and export omit the former source.
2. Restore the older database into an isolated target with the **current** withdrawal journal. Start the normal application, then check the consent endpoint, retained-text rows, label detail and export. Replay must finish before routing traffic to the target.
3. Retain withdrawal tombstones until all potentially affected snapshots, WAL archives, replicas and copies have expired or been irreversibly erased. Preserve the journal independently across key and volume changes. When the journal is unavailable, recover its latest durable copy and reconcile completed withdrawals against operator receipts before resuming traffic.

## Thirty-day erasure evidence

Use the product-specific commands and verify their completion records. [DLJ erasure and recovery](../legal/dlj-tenant-erasure.md) · [Hosted JM erasure and recovery](../../hosted/docs/tenant-erasure.md)

On termination or an authorized deletion request, record the receipt time, tenant scope and due date in the operator deletion register. Disable further processing, run the product tenant-erasure procedure, and record per-table counts. Restore rehearsal evidence must include audits, deliveries, billing queues, models and retained text. Inventory managed backup retention and PITR windows, exported snapshots, object versions, replicas and log archives. Configure maximum recoverability below 30 days with margin for job latency. If a retained copy would remain recoverable after the deadline, expire the copy or irreversibly destroy its dedicated recovery key by the deadline. Record provider completion receipts and verification time. Startup filtering protects reads while recoverable backups age out. Actual backup expiry requires evidence from the infrastructure operator.

In production, provision the independent checkpoint directory before startup. Follow the [journal provisioning and legacy enrollment instructions](../legal/dlj-tenant-erasure.md#provision-the-deletion-journal) for both journals.
