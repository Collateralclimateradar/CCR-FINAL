#!/usr/bin/env bash
# Wait until GitHub lists an artifact of this run. An upload can be finished
# before it is listed, and actions/deploy-pages fails at once in that case.
set -uo pipefail

name=$1
tries=${WAIT_TRIES:-30}

for ((try = 1; try <= tries; try++)); do
  count=$(gh api \
    "repos/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID/artifacts?name=$name" \
    --jq .total_count) || count=0
  if [ "$count" = 1 ]; then
    echo "$name is listed (try $try)."
    exit 0
  fi
  sleep "${WAIT_SECONDS:-2}"
done

echo "::error::GitHub does not list $name after $tries tries."
exit 1
