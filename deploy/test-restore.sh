#!/bin/sh
# Proves the newest backup can be restored, without touching live data: restores it into a
# scratch database, compares the number of faults with the live database, then deletes it.
# Run on the server, in the project folder:  sh deploy/test-restore.sh
set -eu
COMPOSE="docker compose -f compose.prod.yaml"
LATEST=$(ls -1t backups/db-*.dump 2>/dev/null | head -n 1)
[ -n "$LATEST" ] || { echo "No backups in backups/ yet."; exit 1; }

psql_count() {
  $COMPOSE exec -T db sh -c "psql -U \"\$POSTGRES_USER\" -d $1 -tAc 'select count(*) from faults_fault'"
}

$COMPOSE exec -T db sh -c 'dropdb -U "$POSTGRES_USER" --if-exists gtm_restore_test; createdb -U "$POSTGRES_USER" gtm_restore_test'
$COMPOSE exec -T db sh -c 'pg_restore --no-owner -U "$POSTGRES_USER" -d gtm_restore_test' < "$LATEST"
copy=$(psql_count gtm_restore_test)
live=$(psql_count '"$POSTGRES_DB"')
$COMPOSE exec -T db sh -c 'dropdb -U "$POSTGRES_USER" gtm_restore_test'

echo "Backup: $LATEST"
echo "Faults in the restored copy: $copy (live database now: $live; the live number may be higher"
echo "if faults were logged since the backup)."
