# DLJ tenant erasure

The [DLJ DPA](dpa-template.md) gives the service 30 days from effective tenant termination or receipt of an authorized written request to erase project data and recoverable derivatives. Track both UTC timestamps when both apply. Use the earlier deadline, including any earlier expiry already applicable to retained text. A repeated request, delayed verification, billing notification, restore or retry does not restart a clock.

## Provision the deletion journal

Set `DLJ_JOURNAL_CHECKPOINT_DIR` to an absolute directory on independently retained durable storage. All DLJ replicas must share the same current directory and absolute journal paths. Preserve that directory across product and journal restores. Each checkpoint binds its journal identity to the last appended row. DLJ checks both values before replay and advances the checkpoint in the same SQLite transaction as each recorded intent. Both filesystems must support SQLite locking, rollback journals and durable sync.

For an existing installation, stop writers and reconcile each journal against independent authorization records. Obtain a trusted SHA-256 digest of its current, quiesced SQLite file. Enroll it once using `python -m db.tenant_erasure init-journal --trusted-sha256 DIGEST` or `python -m db.withdrawal /absolute/path/withdrawals.sqlite --trusted-sha256 DIGEST`. On a new installation, use the same commands without the digest and provision both journals before starting the app. Startup rejects missing journals and mismatched checkpoints.

Set `DLJ_TENANT_ERASURE_JOURNAL` to the absolute path of an independently durable SQLite file. Give only the service and authorized operators access. All processes for this installation must see the same current journal on storage supporting SQLite locking and durable commits. Keep its independent recovery copy current and reconcile it against the authorization and terminal billing cases after a disaster. Keep the ledger through the lifetime of every restore source it covers. Use separate journals per environment.

Before the first deployment, run `python -m db.tenant_erasure init-journal` once from the DLJ root. The command requires a new path. Production requires this journal. Self-hosted deployments enable the same startup gate by setting the variable. The product database, legacy SQLite volume, and project withdrawal journal have separate roles and restore lifecycles.

## Process an authorized request

1. Record receipt time and the exact DLJ tenant ID in a restricted case. Verify the written instruction against the customer's designated deletion contact and the account ownership record. Resolve ambiguous scope with that contact. A project member, possession of an API key, or a subscription cancellation alone cannot authorize deletion across a tenant's remaining subscriptions.
2. Block access immediately on authorization. Drain requests, exports, connectors, webhooks and background workers across replicas, including access through invited members. Use maintenance isolation if the deployment cannot isolate all these paths for one tenant. Capture the time access stopped.
3. With the intended installation's `DATABASE_URL` and external journal configured, run the command below. Substitute the verified immutable tenant ID, opaque case reference and actual receipt instant. Keep correspondence and identity evidence in the case. The journal stores only identifiers and the trigger time.

   ```sh
   python -m db.tenant_erasure request --tenant-id '<tenant-id>' --case-ref '<case-id>' --received-at '<ISO-8601-with-offset>'
   ```

4. The command durably records the authorization before committing live erasure. It terminalizes every tenant key, including siblings, then deletes the tenant's projects, retained text, revisions, annotations and aliases, engine state, predictions, idempotency receipts, export slots, connector configuration, invitations, memberships and webhooks. It preserves account and billing tombstones used to prevent reactivation. Record the basis and retention period for separately retained billing records. The printed timestamp covers journaled triggers. Compare it with the original case, termination and any earlier text expiry.
5. If the command fails, keep access blocked. Correct the failure and retry the same case, tenant and receipt time. Run `python -m db.tenant_erasure replay` to reapply all durable decisions before reopening. Remove tenant entries in old Label Studio configuration files and service-managed extracts, caches, staged exports or replicas outside the product DB. Preserve other tenants' entries. Verify live erasure and disabled credentials with a fresh connection.

## Termination and backup deadline

Track effective terminations independently of the product DB using the billing case and verified provider event history. Distinguish a terminated tenant from a single cancelled subscription. The hourly cleanup locks the tenant and checks all keys, outstanding purchases and repair holds. A legitimate remaining payer protects project data, including a paid key awaiting reproof. An individually cancelled key in a retained tenant follows its 30-day grace period. When the last protecting subscription has terminated, the live cleanup becomes due at day 22. A terminal decision is journaled under the tenant lock before commit.

The day-22 cutoff budgets **seven days for backup expiry and one day for scheduling and recovery**. Before relying on it, verify the maximum recoverability window with the backup provider. Include snapshots, base backups, replicas, PITR/WAL archives, offsite copies, manual exports and backup chains. Measure from the last copy that can reconstruct the tenant through destruction of its last usable restore path. An expired snapshot label alone is insufficient. If a system retains copies longer, arrange verified selective destruction, irreversible key destruction where available, or a shorter backup policy in time to meet the original deadline.

At day 22, check that terminal cleanup ran. Resolve pending purchases and historical repair holds against current billing evidence immediately. Investigate failed or delayed sweeps and journal writes. If final termination is confirmed, bring the installation offline and complete erasure on the original timetable, recording the verified termination authority and effective timestamp. Escalate before day 23 if live erasure or downstream cleanup is outstanding. A hold or backup schedule cannot extend the DPA deadline. For written requests, start this work at receipt. Record live commit time, last recoverable copy, actual expiry/destruction time and provider evidence. Confirm completion to the authorized contact only after all covered copies are irrecoverable.

## Restore before service

1. Restore into isolation with ingress, egress, schedulers, connectors and exports stopped. Migrate the restored DLJ schema. Reconcile the current independent tenant and project journals against the case records. A missing mount, stale ledger or uncertain coverage blocks release. Never initialize a replacement empty journal to get past startup.
2. Reconcile current billing decisions and sibling entitlements from authoritative records, including terminations after the snapshot and missed terminal sweeps. Run `python -m db.tenant_erasure cleanup-cancellations` to apply due cleanup under the usual tenant lock. Verify tenant-specific files, copied exports and backup expiry against every open case.
3. Start the application in isolation. Its lifespan replays **every** tenant erasure, including previously completed decisions, before project withdrawal reconciliation and before starting the scheduler or accepting requests. Replay is idempotent. Any replay failure must keep the restore offline. For an offline rehearsal, `python -m db.tenant_erasure replay` runs the same tenant helper.
4. Verify erased projects and retained derivatives are absent, old keys are unusable and unrelated tenants are intact. Verify the separate project withdrawal replay and expiry checks completed. Record restore source, journal currency, verification time and backup evidence before reopening traffic.
