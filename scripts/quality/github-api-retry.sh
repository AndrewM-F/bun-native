#!/usr/bin/env bash
# Fetch and verify this attempt's CodeQL jobs, retrying incomplete API reads.
set -euo pipefail

endpoint=$1
output=$2
temporary="${output}.tmp"
trap 'rm -f "$temporary"' EXIT

verified() {
  for spec in 'Actions:Analyze' 'TypeScript:Analyze' 'Python:Analyze' 'Rust:Analyze Rust'; do
    language="${spec%%:*}"
    step="${spec#*:}"
    if ! jq -e --arg language "$language" --arg step "$step" '
      [.jobs[]
        | select(.name | endswith("CodeQL / Analyze (" + $language + ")"))
        | select(.status == "completed" and .conclusion == "success")
        | select(any(.steps[]?; .name == $step and .conclusion == "success"))
      ] | length == 1
    ' "$temporary" > /dev/null 2>&1; then
      return 1
    fi
  done
}

for attempt in 1 2 3; do
  if gh api "$endpoint" > "$temporary" && verified; then
    mv "$temporary" "$output"
    exit 0
  fi
  if [ "$attempt" -eq 3 ]; then
    echo 'Unable to verify all CodeQL analyses after three attempts' >&2
    exit 1
  fi
  sleep "$attempt"
done
