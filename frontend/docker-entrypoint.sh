#!/bin/sh
# Resolves the runtime BACKEND_URL for the /api proxy, then starts Next.js.
set -e

if [ -f ./scripts/patch-backend-url.mjs ]; then
  node ./scripts/patch-backend-url.mjs || echo "[frontend] warning: proxy config not patched"
fi

exec "$@"
