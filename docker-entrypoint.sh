#!/bin/sh
set -eu

python -c "from jm_service import validate_production_config; validate_production_config()"

MAX_RETRIES=5
RETRY=0
until python -c "from db.migrate import run_migration; run_migration()"; do
  RETRY=$((RETRY + 1))
  if [ "$RETRY" -ge "$MAX_RETRIES" ]; then
    echo "Migration failed after $MAX_RETRIES attempts" >&2
    exit 1
  fi
  echo "Migration attempt $RETRY failed, retrying in 2s..." >&2
  sleep 2
done
echo "Migration complete"

if [ "${JM_HOSTED_ENABLED:-false}" = "true" ]; then
  if [ "${JM_ENV:-}" != "production" ]; then
    echo "JM hosted requires JM_ENV=production for Railway cutover" >&2
    exit 1
  fi
  if [ "${JM_DB_SCHEMA:-}" != "jm" ] || [ -z "${JM_PURGE_JOURNAL_URL:-}" ]; then
    echo "JM hosted requires JM_DB_SCHEMA=jm and JM_PURGE_JOURNAL_URL" >&2
    exit 1
  fi
  (cd /app/hosted && python -m alembic upgrade head)
  echo "JM migration complete"
  python -m jm_hosted.purge replay
  echo "JM erasure replay complete"
  exec uvicorn combined_app:app --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log
fi

# Existing DLJ deployments remain on their original app until the hosted
# schema and independent erasure journal are configured for cutover.
exec uvicorn jm_service:app --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log
