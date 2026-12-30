#!/usr/bin/env bash
# Nightly backup of Nextmille (Docker): database + attachments.
# Run by root's cron on the server. Keeps the last 14 days.
# Copy /var/backups/nextmille to another place too (your computer, cloud...).
set -euo pipefail

COMPOSE_DIR=${COMPOSE_DIR:-/opt/nextmille/app/deploy/docker}
DEST=${DEST:-/var/backups/nextmille}
KEEP_DAYS=14
STAMP=$(date +%Y-%m-%d_%H%M)

cd "$COMPOSE_DIR"
mkdir -p "$DEST/$STAMP"
chmod 700 "$DEST"

# Database (custom format, restorable with pg_restore)
docker compose exec -T db pg_dump -U odoo -Fc nextmille > "$DEST/$STAMP/nextmille.dump"

# Attachments (filestore) from the odoo-data volume
docker compose exec -T odoo tar -czf - -C /var/lib/odoo/filestore nextmille > "$DEST/$STAMP/filestore.tar.gz"

# Refuse to keep an empty or broken backup
docker compose exec -T db pg_restore -l < "$DEST/$STAMP/nextmille.dump" > /dev/null
tar -tzf "$DEST/$STAMP/filestore.tar.gz" > /dev/null

find "$DEST" -mindepth 1 -maxdepth 1 -type d -mtime +"$KEEP_DAYS" -exec rm -rf {} +
echo "Backup OK: $DEST/$STAMP"
