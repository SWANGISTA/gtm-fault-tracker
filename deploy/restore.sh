#!/bin/sh
# Restore the live database from a dump made by the backup service. REPLACES ALL CURRENT DATA.
# Run on the server, in the project folder:
#   sh deploy/restore.sh backups/db-2026-12-08_0300.dump
set -eu
FILE="${1:-}"
[ -f "$FILE" ] || { echo "Usage: sh deploy/restore.sh backups/db-<date>.dump"; exit 1; }
COMPOSE="docker compose -f compose.prod.yaml"

printf 'This replaces ALL data in the live database with %s.\nType RESTORE to continue: ' "$FILE"
read -r answer
[ "$answer" = "RESTORE" ] || { echo "Cancelled."; exit 1; }

$COMPOSE stop web worker
$COMPOSE exec -T db sh -c 'pg_restore --clean --if-exists --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < "$FILE"
$COMPOSE start web worker
echo "Restored from $FILE."
