#!/usr/bin/env bash
# Roll forward to a known-good state, or restore a database dump.
#
#   scripts/rollback.sh                      # dựng lại từ ảnh hiện tại
#   scripts/rollback.sh /root/agentstudio-backups/db-XXXX.sql.gz
#   SRC_BACKUP=/root/agentstudio-backups/src-XXXX.tar.gz scripts/rollback.sh
set -euo pipefail

APP_DIR="${APP_DIR:-/root/agentstudio}"
DB_DUMP="${1:-}"
SRC_BACKUP="${SRC_BACKUP:-}"

cd "$APP_DIR"

if [[ -n "$SRC_BACKUP" ]]; then
  echo "Khôi phục mã nguồn từ $SRC_BACKUP"
  staging="$(mktemp -d)"
  tar -xzf "$SRC_BACKUP" -C "$staging"
  rsync -a --exclude '.env' --exclude 'node_modules' --exclude '.next' "$staging"/ "$APP_DIR"/
  rm -rf "$staging"
fi

echo "Dừng ứng dụng (volumes dữ liệu được giữ lại)"
docker compose down --remove-orphans

if [[ -n "$DB_DUMP" ]]; then
  echo "Khôi phục database từ $DB_DUMP"
  docker compose up -d db
  until docker compose exec -T db pg_isready -U studio >/dev/null 2>&1; do sleep 2; done
  docker compose exec -T db psql -U studio -d studio -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
  gunzip -c "$DB_DUMP" | docker compose exec -T db psql -U studio -d studio
fi

docker compose up -d --build
docker compose run --rm --no-deps migrate alembic upgrade head
docker compose ps
curl -fsS "http://127.0.0.1:${PUBLIC_PORT:-8392}/api/health" || true
