"""Decide whether a PR changes the renderer comparison's measured workload."""

import sys

MEASURED_PATHS = frozenset(
    {
        "benchmarks/renderer/commit.ts",
        "benchmarks/renderer/swap-native.ts",
        "benchmarks/renderer/swap-native-pairs.py",
        "benchmarks/renderer/swap-renderer-pairs.py",
        "packages/renderer/src/native-tree.ts",
    }
)


def affects_measurement(paths):
    return not MEASURED_PATHS.isdisjoint(paths)


if __name__ == "__main__":
    print(str(affects_measurement(line.rstrip("\n") for line in sys.stdin)).lower())
