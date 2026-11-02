#!/usr/bin/env bash
# Dump the database and archive session-independent config. Workspaces are
# intentionally NOT backed up: they are ephemeral by design and expire in 24h.
set -euo pipefail

APP_DIR="${APP_DIR:-/root/agentstudio}"
BACKUP_DIR="${BACKUP_DIR:-/root/agentstudio-backups}"
STAMP="$(date +%Y%m%d-%H%M%S)"

mkdir -p "$BACKUP_DIR"
cd "$APP_DIR"

docker compose exec -T db pg_dump -U studio studio | gzip > "$BACKUP_DIR/db-$STAMP.sql.gz"
tar --exclude='node_modules' --exclude='.next' -cf - . | gzip > "$BACKUP_DIR/src-$STAMP.tar.gz"

ls -1 "$BACKUP_DIR" | tail -5
echo "Backup xong tại $BACKUP_DIR"
