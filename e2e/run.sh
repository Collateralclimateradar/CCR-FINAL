#!/usr/bin/env bash
# Start the API and web app on an empty database, then run the acceptance tests.
# Needs DATABASE_URL (a database whose name ends in "_e2e"), Node and Playwright.
set -euo pipefail
cd "$(dirname "$0")/.."

health=http://localhost:8700/api/v1/health
if curl --silent --output /dev/null "$health"; then
  echo "Port 8700 is already in use. Stop the other server first." >&2
  exit 1
fi

log="$(mktemp)"
python e2e/server.py >"$log" 2>&1 &
server=$!
trap 'kill "$server" 2>/dev/null || true; rm -f "$log"' EXIT

for _ in $(seq 60); do
  curl --silent --fail --output /dev/null "$health" && break
  if ! kill -0 "$server" 2>/dev/null; then cat "$log"; exit 1; fi
  sleep 0.5
done

status=0
node --test --test-reporter=spec "$@" e2e/acceptance.test.mjs || status=$?
if [ "$status" -ne 0 ]; then
  echo "--- API log ---"
  tail -n 40 "$log"
fi
exit "$status"
