#!/usr/bin/env bash
# Nightly backup of the Nextmille database + attachments.
# Run by the "nextmille" user's cron. Keeps the last 14 days.
# Copy /var/backups/nextmille to another place too (your computer, cloud...).
set -euo pipefail

DB=nextmille
FILESTORE=/var/lib/nextmille/filestore/$DB
DEST=/var/backups/nextmille
KEEP_DAYS=14
STAMP=$(date +%Y-%m-%d_%H%M)

mkdir -p "$DEST/$STAMP"
pg_dump -Fc -d "$DB" -f "$DEST/$STAMP/$DB.dump"
tar -czf "$DEST/$STAMP/filestore.tar.gz" -C "$(dirname "$FILESTORE")" "$DB"

# Refuse to keep an empty or broken dump
pg_restore -l "$DEST/$STAMP/$DB.dump" > /dev/null

find "$DEST" -mindepth 1 -maxdepth 1 -type d -mtime +"$KEEP_DAYS" -exec rm -rf {} +
echo "Backup OK: $DEST/$STAMP"
