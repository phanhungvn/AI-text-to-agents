#!/usr/bin/env bash
# Run the mandatory test suite against the deployed stack.
#   scripts/test.sh                 # everything
#   scripts/test.sh unit            # policy/protocol unit tests only
#   scripts/test.sh integration/test_03_session_isolation.py
# Agent-level tests that need a live AI API are marked "agent"; add
# "-m agent" to run only those, or leave them included in the full run.
set -euo pipefail

APP_DIR="${APP_DIR:-/root/agentstudio}"
cd "$APP_DIR"

[[ -f .env ]] || { echo "Thiếu .env — chạy scripts/bootstrap-env.sh trước."; exit 1; }

echo "=== Build ảnh backend (nền tảng cho ảnh test) ==="
docker compose build migrate >/dev/null

echo "=== Build ảnh test ==="
docker compose --profile test build tests >/dev/null

echo "=== Chạy pytest ==="
docker compose --profile test run --rm --no-deps tests \
  python -m pytest -c pytest.ini -p no:cacheprovider -rA "$@"
