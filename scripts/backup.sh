#!/usr/bin/env bash
# Back up the Mardana database to a single file.
#   scripts/backup.sh [output-directory]
# Reads the connection from DATABASE_URL (the same value the API uses).
set -euo pipefail
: "${DATABASE_URL:?Set DATABASE_URL, e.g. postgresql+asyncpg://insani:insani@localhost:5432/insani}"
out_dir="${1:-backups}"
mkdir -p "$out_dir"
url="${DATABASE_URL/+asyncpg/}"          # pg_dump wants a plain postgresql:// URL
file="$out_dir/insani-$(date -u +%Y%m%dT%H%M%SZ).dump"
pg_dump --format=custom --no-owner --no-privileges --file="$file" "$url"
echo "Backup written: $file ($(du -h "$file" | cut -f1))"
