#!/usr/bin/env bash
# Fetch one GitHub API response, retrying bounded transient failures.
set -euo pipefail

endpoint=$1
output=$2
temporary="${output}.tmp"
trap 'rm -f "$temporary"' EXIT

for attempt in 1 2 3; do
  if gh api "$endpoint" > "$temporary"; then
    mv "$temporary" "$output"
    exit 0
  fi
  if [ "$attempt" -eq 3 ]; then
    echo 'GitHub API request failed after three attempts' >&2
    exit 1
  fi
  sleep "$attempt"
done
