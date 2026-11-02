#!/usr/bin/env bash
# Prepare /root/agentstudio/.env on the VPS. Refuses to overwrite an existing file.
set -euo pipefail

APP_DIR="${APP_DIR:-/root/agentstudio}"
ENV_FILE="$APP_DIR/.env"
CRED_FILE="${CRED_FILE:-$APP_DIR/admin-credentials.txt}"

if [[ -f "$ENV_FILE" ]]; then
  echo "Tồn tại sẵn $ENV_FILE — không ghi đè."
  exit 0
fi

rand() { openssl rand -hex 32; }
DB_PASS="$(rand | cut -c1-24)"
ADMIN_PASS="$(rand | cut -c1-20)"

cp "$APP_DIR/.env.example" "$ENV_FILE"
tmp="$(mktemp)"
python3 - "$ENV_FILE" "$tmp" "$DB_PASS" "$ADMIN_PASS" <<'PY'
import secrets
import sys

src, dst, db_pass, admin_pass = sys.argv[1:5]
# Matched by setting name so a value already present in the sample is replaced too.
replacements = {
    "SECRET_KEY": secrets.token_hex(32),
    "POSTGRES_PASSWORD": db_pass,
    "DATABASE_URL": f"postgresql+asyncpg://studio:{db_pass}@db:5432/studio",
    "SANDBOX_MANAGER_TOKEN": secrets.token_hex(32),
    "ADMIN_PASSWORD": admin_pass,
}
with open(src) as handle:
    lines = handle.read().splitlines()
out = []
for line in lines:
    name, sep, _ = line.partition("=")
    if sep and name in replacements:
        out.append(f"{name}={replacements[name]}")
    else:
        out.append(line)
with open(dst, "w") as handle:
    handle.write("\n".join(out) + "\n")
PY
mv "$tmp" "$ENV_FILE"
chmod 600 "$ENV_FILE"

# Credentials go to a file readable only by root instead of the console or logs.
{
  echo "Agent Studio admin login ($(date -Is))"
  grep '^ADMIN_EMAIL=' "$ENV_FILE"
  echo "ADMIN_PASSWORD=$ADMIN_PASS"
} > "$CRED_FILE"
chmod 600 "$CRED_FILE"

echo "Đã tạo $ENV_FILE (chmod 600)."
echo "Đăng nhập quản trị: xem $CRED_FILE (chmod 600)."
echo "Cấu hình AI (AI_BASE_URL/AI_API_KEY/AI_MODEL) vẫn trống — điền trước khi bật agent."
