# jm-service load tests

Live tests use the synchronous `jm-sdk` through worker threads. Run them only against a disposable tenant set. The harness writes UTC request receipts to `results/`; it never writes API keys there.

```powershell
pip install -r load_tests/requirements.txt
$env:JM_LOAD_TEST_URL = 'http://localhost:8000'
$env:JM_LOAD_TEST_KEY = '<operator token>'
$env:JM_LOAD_TEST_DURATION = '2'  # 30 for the full sustained run
python load_tests/harness.py sustained
python load_tests/harness.py stress --scenarios S1,S2,S3,S8,S11,S12
python load_tests/analysis.py load_tests/results/sustained_....csv
```

`JM_LOAD_TEST_URL` defaults to localhost:8000. `JM_LOAD_TEST_DURATION` is in minutes and defaults to 30. `JM_LOAD_TEST_WEBHOOK_PORT` defaults to 9999. `JM_LOAD_TEST_WEBHOOK_URL` must be a **public HTTPS** URL forwarding to the local mock receiver for delivery scenarios; hosted rejects localhost and private destinations. `JM_LOAD_TEST_EVIDENCE_FILE` must name the same operator-managed sandbox fixture file configured in the API as `JM_SANDBOX_EVIDENCE_FILE` with `JM_ENV=sandbox`. Production verification instead needs a customer adapter and registered Ed25519 public keys. The sandbox file should start as `[]` and be isolated to this run.

Set `JM_LOAD_TEST_BUILDER_TENANTS` to a JSON object containing **two different, already activated** Builder tenants, for example `{"T4":{"tenant_id":"<uuid>","api_key":"<owner-key>"},"T5":{"tenant_id":"<uuid>","api_key":"<owner-key>"}}`. Provisioning through `/v1/tenants` makes Explorer tenants; requesting a Builder plan leaves billing pending until a signed Paddle activation arrives. The harness cannot turn an Explorer tenant into a paid tenant by assertion. Builder scoring also has a $50 monthly spend cap by default. Do not commit this environment value or any output containing keys.

For S1, provide a separate `S1` record with an Explorer `tenant_id`, its writable `space_id`, and owner key, preseeded to exactly **990 current-month scores**. S3, S4, and S5 each need an activated Builder record under that scenario ID. S11 needs an activated Builder `S11` record with `tenant_id`, `owner_key`, and six distinct scorer keys in comma-separated `scorer_keys`. These are operator-provisioned test tenants, never upgraded by the harness. An automated stress scenario with missing prerequisites reports `BLOCKED` and the CLI exits 2.

The actual Explorer contract is **1,000 scores per UTC month**, **one writable space**, and **60 authenticated requests per minute per key**. S1 targets the 1,000/1,001 boundary; a 4,990/5,000 setup would test an outdated quota. A single key cannot reach the boundary in two minutes without preseeded usage. The sustained target of ten requests per second across five tenants may therefore generate policy `429` responses on Explorer keys; the analysis reports them as errors. Verification requires receipt-bound evidence, and an initially closed conservation gate does not yield 20 centroid updates from only 20 total verifications.

The CSV includes request start time, tenant, space, method class, client-side latency, status, receipt ID and error. Its sidecar includes usage snapshots and a cleanup manifest. The sustained runner removes its own sandbox evidence records at shutdown and records any cleanup error in the sidecar. `GET /v1/usage` exposes `monthly_usage.scored` but **not meter outbox rows**; exact paid meter reconciliation is `UNVERIFIED` unless `JM_LOAD_TEST_AUDIT_DATABASE_URL` points to a read-only PostgreSQL account that can count `meter_outbox` rows. Successful new score receipts, not failed requests or idempotent replays, form the comparison base.

Hosted has no tenant-delete HTTP route. After reviewing results, run the authorized erasure command for each disposable tenant in the manifest with the independent purge journal configured:

```text
python -m jm_hosted.purge request <tenant-uuid>
```

Keep pre-existing Builder tenants under their owner's lifecycle procedure. Disable created hooks and purge only tenants provisioned for this run. Railway runs need a customer evidence adapter, an activated Builder pair, and a public HTTPS callback endpoint.

## Manual scenarios

- **S6 deploy during traffic:** Start the 30-minute workload, record the image and migration revision, deploy the candidate API and worker on Railway, then check the CSV for 5xx, receipt replay consistency, and a gap in score/verify throughput. Restore the prior image if the readiness gate fails.
- **S7 worker crash recovery:** Queue a signed verdict delivery, stop the worker after it claims the row, wait for the lease to expire, restart the worker, then verify the stable event ID is delivered once or remains retryable. Check the delivery row and receiver headers.
- **S9 duplicate Paddle webhooks:** In Paddle sandbox, send the same signed provider event twice. Confirm one billing transition, one retained provider event, and no duplicate charge or meter row.
- **S10 out-of-order Paddle webhooks:** In Paddle sandbox, deliver a valid cancellation/past-due event before an earlier activation event, then replay each. Confirm the terminal billing state and receipts follow the stored state/version rules; inspect quarantine records before any manual repair.

Webhook retries are scheduled at 1m, 5m, 30m, 2h, and 12h. A complete five-retry dead-letter check cannot finish inside a two-minute scenario window; S5 must report that long-tail outcome as unverified unless observed later. The mock receiver can accept concurrent callbacks and delay each reply by 4.5 seconds.

On 2026-12-05, an isolated localhost sandbox on PostgreSQL passed S2, S8, and S12. S12's observed maxima were 62 ms per score and 47 ms per verification. The local database and sandbox evidence file were removed after the run. A full sustained rehearsal remains unrun because this environment has no activated Builder tenant pair or public HTTPS webhook tunnel. The CSV webhook lag field stays empty and analysis reports `null` until delivery timing is supplied; the load run must not be presented as proving delivery lag or paid meter reconciliation without the optional read-only database audit.
