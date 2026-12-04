#!/usr/bin/env bash
# Use the same source and native host with two independently pinned Bun versions.
set -u
if [[ $# -ne 4 ]]; then
  echo 'usage: linux-input-runtime.sh OLD_SOURCE CURRENT_SOURCE HOST OUTPUT' >&2
  exit 2
fi
old=$1
current=$2
host=$3
output=$4
mkdir -p "$output"
failures=0
for item in old:0 current:1 current:2 old:3; do
  variant=${item%:*}
  index=${item#*:}
  source=$old
  runtime_dir=$BUN_NATIVE_HISTORY_BASE_BUN_DIR
  [[ $variant == current ]] && source=$current
  [[ $variant == current ]] && runtime_dir=$BUN_NATIVE_HISTORY_SUSPECT_BUN_DIR
  printf '%s %s\n' "$index" "$variant" >> "$output/order.txt"
  (
    cd "$source" || exit 1
    PATH="$runtime_dir:$PATH" bun benchmarks/comparison/run.ts \
      --host "$host" --host-profile release --output "$output/block-$index" \
      --adapters core --trials 3 --input-trials 15
  ) > "$output/block-$index.stdout" 2> "$output/block-$index.stderr"
  status=$?
  printf '%s\n' "$status" > "$output/block-$index.exit"
  (( status == 0 )) || failures=$((failures + 1))
done
if (( failures != 0 )); then
  printf '%s runtime blocks failed; all four were attempted\n' "$failures" >&2
  exit 1
fi
