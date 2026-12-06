# Shared Railway deployment: DLJ and hosted JM

The image contains both FastAPI applications. It continues to serve DLJ alone until `JM_HOSTED_ENABLED=true` is set. This keeps the existing DLJ routes and health probe unchanged while the hosted database and erasure journal are prepared.

## Prepare

1. Take and verify a DLJ PostgreSQL backup. The existing DLJ migration writes to `public`; it does not use Alembic or create `public.alembic_version`.
2. Give the application database role permission to create the `jm` schema in the same PostgreSQL database. JM's tables, triggers and `jm_alembic_version` will live in `jm`; DLJ remains in `public`.
3. Provision an **independent durable database** for JM's erasure journal. It may be on the same PostgreSQL server, but it must not be the DLJ/JM application database. Configure `JM_PURGE_JOURNAL_URL` and initialize it once with `python -m jm_hosted.purge init-journal`. The journal is required to replay deletion requests after a database restore.
4. Configure `JM_DB_SCHEMA=jm`, `JM_ENV=production`, `OPERATOR_TOKEN` (nonblank ASCII), `KEY_PEPPER` (16+ UTF-8 bytes), `ZDR_MASTER_KEY` (32+ UTF-8 bytes), and `CURSOR_SIGNING_KEY` (32+ UTF-8 bytes after trimming). Set a stable Fernet `HOOK_ENCRYPTION_KEY` to enable outbound webhooks. Configure `JM_EVIDENCE_PUBLIC_KEYS` for spaces that use `attested_only` or submit signed evidence. Keep the existing `DATABASE_URL` and DLJ variables. Do not enable Paddle billing until its separate provider-backed cancellation gate passes.
5. Deploy the image with `JM_HOSTED_ENABLED` unset. Confirm DLJ `/v1/health` and normal DLJ routes still work. Then set `JM_HOSTED_ENABLED=true` and redeploy. The entrypoint runs the DLJ migration, JM Alembic upgrade, and JM erasure replay before starting the combined app. Missing JM schema mode or journal configuration fails startup rather than sending hosted queries into `public`.

## Verify and roll back

- Check DLJ `GET /v1/health` and JM `GET /jm/health` both return 200. The Railway health probe remains `/v1/health`; monitor `/jm/health` separately.
- Check `jm.jm_alembic_version` has `013_space_deletion`; enumerate JM tables in `jm` and confirm DLJ's `public` tables and columns are unchanged. Both products have a table named `api_keys`, so the JM connection search path is required on every API, worker and purge connection.
- JM API routes are under `/jm/v1/...`. DLJ routes remain at their existing paths.
- To remove JM from traffic, set `JM_HOSTED_ENABLED=false` and redeploy the same image. This restores the original DLJ-only entrypoint without deleting JM data. Investigate JM migration or replay failures before re-enabling; do not bypass erasure replay.

The local C1 rehearsal used a disposable PostgreSQL database: DLJ created 30 tables in `public`, JM created 18 tables in `jm` including its version table, and the `public` schema fingerprint was unchanged after JM migration. Both health routes returned 200 through one Uvicorn process. This is not evidence of a Railway deployment or a live Paddle billing cutover.
