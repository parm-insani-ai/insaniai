#!/usr/bin/env bash
# Restore a backup into an EMPTY database, then check it.
#   scripts/restore.sh <backup-file> <target-database-url>
# Refuses to run if the target already has Mardana tables, so it cannot overwrite live data.
set -euo pipefail
file="${1:?Usage: scripts/restore.sh <backup-file> <target-database-url>}"
url="${2:?Usage: scripts/restore.sh <backup-file> <target-database-url>}"
url="${url/+asyncpg/}"
existing=$(psql "$url" -Atc "select count(*) from information_schema.tables where table_schema='public' and table_name='organizations'")
if [ "$existing" != "0" ]; then
  echo "Refusing to restore: the target database is not empty." >&2
  exit 1
fi
pg_restore --no-owner --no-privileges --exit-on-error --dbname="$url" "$file"
echo "Restored. Row counts:"
psql "$url" -Atc "select 'organizations', count(*) from organizations union all select 'companies', count(*) from companies union all select 'developments', count(*) from developments union all select 'opportunities', count(*) from opportunities union all select 'evidence', count(*) from evidence union all select 'audit_log', count(*) from audit_log" | sed 's/|/: /; s/^/  /'
echo "Schema version: $(psql "$url" -Atc 'select version_num from alembic_version')"
