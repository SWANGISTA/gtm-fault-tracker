#!/bin/sh
# Runs in the "backup" service: once a day, dump the database and pack the photos into
# /backups (the backups/ folder next to compose.prod.yaml). Keeps BACKUP_KEEP_DAYS days.
# Copy that folder off the server too (see docs/deploy.md): a backup on the same disk does not
# survive the server being lost.
set -u
KEEP="${BACKUP_KEEP_DAYS:-14}"

while true; do
  stamp=$(date +%Y-%m-%d_%H%M)
  if pg_dump --format=custom --file="/backups/db-$stamp.dump.part"; then
    mv "/backups/db-$stamp.dump.part" "/backups/db-$stamp.dump"
    echo "$(date) database backup ok: db-$stamp.dump"
  else
    rm -f "/backups/db-$stamp.dump.part"
    echo "$(date) database backup FAILED" >&2
  fi
  if tar -czf "/backups/photos-$stamp.tar.gz" -C /media .; then
    echo "$(date) photo backup ok: photos-$stamp.tar.gz"
  else
    echo "$(date) photo backup FAILED" >&2
  fi
  find /backups -name 'db-*.dump' -mtime +"$KEEP" -delete
  find /backups -name 'photos-*.tar.gz' -mtime +"$KEEP" -delete
  sleep 86400
done
