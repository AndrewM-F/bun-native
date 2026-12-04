#!/usr/bin/env bash
# Run unchanged historical controllers in one isolated X11 session (#675).
set -u

if [[ $# -ne 4 ]]; then
  echo 'usage: linux-input-history.sh BASE_SOURCE SUSPECT_SOURCE HOST_DIRECTORY OUTPUT' >&2
  exit 2
fi
base=$1
suspect=$2
hosts=$3
output=$4
mkdir -p "$output"
failures=0

# Each block runs the revision's own development and AOT clients, validations,
# XTest driver and paint observer. Each client uses its own compatible host;
# changed protocol versions make cross-version host/client pairs invalid.
# Keep all blocks even when one fails.
index=0
for item in base:base suspect:suspect suspect:suspect base:base; do
  variant=${item%:*}
  host_variant=${item#*:}
  source=$base
  runtime_dir=${BUN_NATIVE_HISTORY_BASE_BUN_DIR:-}
  [[ $variant == suspect ]] && source=$suspect
  [[ $variant == suspect ]] && runtime_dir=${BUN_NATIVE_HISTORY_SUSPECT_BUN_DIR:-}
  printf '%s %s %s\n' "$index" "$variant" "$host_variant" >> "$output/order.txt"
  (
    cd "$source" || exit 1
    PATH="${runtime_dir:+$runtime_dir:}$PATH" bun benchmarks/comparison/run.ts \
      --host "$hosts/$host_variant" --host-profile release \
      --output "$output/block-$index" --adapters core --trials 3 --input-trials 15
  ) > "$output/block-$index.stdout" 2> "$output/block-$index.stderr"
  status=$?
  printf '%s\n' "$status" > "$output/block-$index.exit"
  (( status == 0 )) || failures=$((failures + 1))
  index=$((index + 1))
done

if (( failures != 0 )); then
  printf '%s historical blocks failed; all four were attempted\n' "$failures" >&2
  exit 1
fi
