#!/bin/sh
# Daily PostgreSQL backup. Run on the server from the compose directory.
set -eu

APP_DIR="${APP_DIR:-/opt/synchro}"
BACKUP_DIR="${BACKUP_DIR:-$APP_DIR/backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
STAMP="$(date +%Y%m%d-%H%M%S)"

umask 077
mkdir -p "$BACKUP_DIR"

docker compose -f "$APP_DIR/docker-compose.yml" exec -T db \
  pg_dump -U synchro -d synchro --format=custom \
  | gzip > "$BACKUP_DIR/synchro-$STAMP.dump.gz"

find "$BACKUP_DIR" -type f -name 'synchro-*.dump.gz' -mtime "+$RETENTION_DAYS" -delete

echo "backup written: $BACKUP_DIR/synchro-$STAMP.dump.gz"
