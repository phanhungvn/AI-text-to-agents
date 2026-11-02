#!/usr/bin/env bash
# Build and start Agent Studio on the VPS without touching other services.
set -euo pipefail

APP_DIR="${APP_DIR:-/root/agentstudio}"
ENV_FILE="$APP_DIR/.env"
WORKSPACES="${WORKSPACES:-/var/lib/agentstudio/workspaces}"
SANDBOX_IMAGE="${SANDBOX_IMAGE:-agentstudio-sandbox:latest}"
STAMP="$(date +%Y%m%d-%H%M%S)"

log() { printf '\n=== %s ===\n' "$*"; }

cd "$APP_DIR"
[[ -f "$ENV_FILE" ]] || { echo "Thiếu $ENV_FILE. Chạy scripts/bootstrap-env.sh trước."; exit 1; }
chmod 600 "$ENV_FILE"

log "Kiểm tra môi trường"
docker --version
if ! docker info --format '{{json .Runtimes}}' | grep -q '"runsc"'; then
  echo "Runtime runsc (gVisor) chưa được đăng ký trong Docker."
  echo "Chạy: apt-get install -y runsc  rồi thêm vào /etc/docker/daemon.json và restart docker."
  exit 1
fi
free -m | awk 'NR==2{printf "RAM khả dụng: %d MB\n", $7}'
df -h "$WORKSPACES" 2>/dev/null | tail -1 || df -h / | tail -1

log "Thư mục workspace phiên"
# The Sandbox Manager creates one 0700 directory per session here and hands each one
# to that session's private uid. The root stays invisible to every other host account.
mkdir -p "$WORKSPACES"
chmod 700 "$WORKSPACES"

log "Build ảnh sandbox (python + node + libreoffice + công cụ tài liệu)"
docker build -t "$SANDBOX_IMAGE" "$APP_DIR/sandbox-image"

log "Backup database hiện có (nếu tồn tại)"
if docker compose -f docker-compose.yml ps --format '{{.Name}}' 2>/dev/null | grep -q "db"; then
  mkdir -p /root/agentstudio-backups
  docker compose exec -T db pg_dump -U studio studio > "/root/agentstudio-backups/pre-deploy-$STAMP.sql" || true
fi

log "Build và khởi động"
docker compose build
docker compose up -d

log "Chạy migration"
docker compose run --rm --no-deps migrate alembic upgrade head

log "Chờ service sẵn sàng"
for _ in $(seq 1 40); do
  if curl -fsS http://127.0.0.1:"${PUBLIC_PORT:-8392}"/api/health >/dev/null 2>&1; then break; fi
  sleep 2
done

log "Trạng thái"
docker compose ps
curl -fsS http://127.0.0.1:"${PUBLIC_PORT:-8392}"/api/health || true
echo
# No image pruning here: cleaning up the host belongs to the operator, not a deploy.
log "Hoàn tất. Truy cập: http://<IP>:${PUBLIC_PORT:-8392}"
