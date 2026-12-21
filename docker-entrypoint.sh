#!/bin/sh
set -eu

if [ "${JM_HOSTED_ENABLED:-false}" = "true" ]; then
  case "${JM_DB_SCHEMA+x}:${JM_DB_SCHEMA:-}" in
    :) schema_status=unset ;;
    x:) schema_status=empty ;;
    x:jm) schema_status=jm ;;
    *) schema_status='present but not exactly jm' ;;
  esac
  if [ -z "${JM_PURGE_JOURNAL_URL+x}" ]; then
    journal_status=unset
  elif [ -z "$JM_PURGE_JOURNAL_URL" ]; then
    journal_status=empty
  else
    journal_status=present
  fi
  printf 'JM startup: JM_DB_SCHEMA=%s, JM_PURGE_JOURNAL_URL=%s\n' "$schema_status" "$journal_status" >&2
  python -c "from jm_hosted.config import Settings; Settings().validate_startup(railway_cutover=True)"
fi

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
  (cd /app/hosted && python -m alembic upgrade head)
  echo "JM migration complete"
  python -m jm_hosted.purge init-journal
  python -m jm_hosted.purge replay
  echo "JM erasure replay complete"
  echo "JM startup scoring self-test"
  python -m jm_hosted.selftest
  exec uvicorn combined_app:app --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log --forwarded-allow-ips="${UVICORN_FORWARDED_ALLOW_IPS:-127.0.0.1}"
fi

# Existing DLJ deployments remain on their original app until the hosted
# schema and independent erasure journal are configured for cutover.
exec uvicorn jm_service:app --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log --forwarded-allow-ips="${UVICORN_FORWARDED_ALLOW_IPS:-127.0.0.1}"
