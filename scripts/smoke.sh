#!/usr/bin/env bash
# Fast operational check after a deploy. Exits non-zero on the first failure.
set -euo pipefail

BASE="${BASE:-http://127.0.0.1:8392}"
JAR="$(mktemp)"
EMAIL="${SMOKE_EMAIL:-admin@example.com}"
PASSWORD="${SMOKE_PASSWORD:?cần SMOKE_PASSWORD}"

step() { printf '\n--- %s\n' "$*"; }

step "health"
curl -fsS "$BASE/api/health" | tee /dev/stderr | grep -q '"status"'

step "login"
curl -fsS -c "$JAR" -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EMAIL\",\"password\":\"$PASSWORD\"}" "$BASE/api/auth/login" >/dev/null
echo "ok"

step "me + csrf"
ME_JSON="$(curl -fsS -b "$JAR" "$BASE/api/auth/me")"
CSRF="$(python3 -c 'import json,sys; print(json.loads(sys.stdin.read())["csrf_token"])' <<<"$ME_JSON")"
echo "ok"

step "create session"
SID="$(curl -fsS -b "$JAR" -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"title":"smoke"}' "$BASE/api/sessions" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["session"]["id"])')"
echo "session=$SID"

step "list files (sandbox chưa tạo = lazy)"
curl -fsS -b "$JAR" "$BASE/api/sessions/$SID/files" | head -c 300; echo

step "sandbox status"
curl -fsS -b "$JAR" "$BASE/api/sessions/$SID/sandbox" | head -c 300; echo

step "chặn đọc file host qua path"
CODE="$(curl -s -o /dev/null -w '%{http_code}' -b "$JAR" \
  "$BASE/api/sessions/$SID/files/content?path=../../etc/passwd")"
echo "HTTP $CODE (mong đợi 403)"
[[ "$CODE" == "403" ]]

step "chặn truy cập phiên của người khác"
OTHER_CODE="$(curl -s -o /dev/null -w '%{http_code}' -b "$JAR" "$BASE/api/sessions/00000000000000000000000000000000")"
echo "HTTP $OTHER_CODE (mong đợi 404)"
[[ "$OTHER_CODE" == "404" ]]

step "admin overview"
curl -fsS -b "$JAR" "$BASE/api/admin/overview" | head -c 400; echo

step "đóng phiên"
curl -fsS -b "$JAR" -X DELETE -H "X-CSRF-Token: $CSRF" "$BASE/api/sessions/$SID" >/dev/null
echo "ok"

rm -f "$JAR"
echo
echo "SMOKE OK"
