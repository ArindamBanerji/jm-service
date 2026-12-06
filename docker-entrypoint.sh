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
  if [ "${JM_ENV:-}" != "production" ]; then
    echo "JM hosted requires JM_ENV=production for Railway cutover" >&2
    exit 1
  fi
  echo "DEBUG: JM_DB_SCHEMA=${JM_DB_SCHEMA:-UNSET} JM_PURGE_JOURNAL_URL=${JM_PURGE_JOURNAL_URL:-UNSET}" >&2
if [ "${JM_DB_SCHEMA:-}" != "jm" ] || [ -z "${JM_PURGE_JOURNAL_URL:-}" ]; then
    echo "JM hosted requires JM_DB_SCHEMA=jm and JM_PURGE_JOURNAL_URL" >&2
    exit 1
  fi
  (cd /app/hosted && python -m alembic upgrade head)
  echo "JM migration complete"
  python -m jm_hosted.purge replay
  echo "JM erasure replay complete"
  python3 -c 'import os, sqlite3; from db.tenant_erasure import _journal_path, _CREATE_JOURNAL_TABLE; p = _journal_path() if os.getenv("DLJ_TENANT_ERASURE_JOURNAL") else None; missing = p is not None and not p.exists(); p.parent.mkdir(parents=True, exist_ok=True) if missing else None; db = sqlite3.connect(p) if missing else None; db.execute(_CREATE_JOURNAL_TABLE) if db is not None else None; db.commit() if db is not None else None; db.close() if db is not None else None'
  exec uvicorn combined_app:app --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log
fi

# Existing DLJ deployments remain on their original app until the hosted
# schema and independent erasure journal are configured for cutover.
python3 -c 'import os, sqlite3; from db.tenant_erasure import _journal_path, _CREATE_JOURNAL_TABLE; p = _journal_path() if os.getenv("DLJ_TENANT_ERASURE_JOURNAL") else None; missing = p is not None and not p.exists(); p.parent.mkdir(parents=True, exist_ok=True) if missing else None; db = sqlite3.connect(p) if missing else None; db.execute(_CREATE_JOURNAL_TABLE) if db is not None else None; db.commit() if db is not None else None; db.close() if db is not None else None'
exec uvicorn jm_service:app --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log
