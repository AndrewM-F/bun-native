#!/usr/bin/env bash
# Rustup can install the pinned toolchain on first use. Retry transient network
# failures without accepting a missing toolchain or hiding the original error.
set -euo pipefail

diagnostic=$(mktemp)
trap 'rm -f "$diagnostic"' EXIT

for attempt in 1 2 3; do
  if rustup show active-toolchain 2>"$diagnostic"; then
    cat "$diagnostic" >&2
    exit 0
  else
    status=$?
  fi
  cat "$diagnostic" >&2
  if [ "$attempt" -eq 3 ] || ! grep -Eiq 'dns error|error \(Connect\)|timed out' "$diagnostic"; then
    exit "$status"
  fi
  echo "Rust toolchain network failure; retrying after attempt $attempt" >&2
  sleep "$attempt"
done
