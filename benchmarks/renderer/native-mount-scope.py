"""Select native mount measurements and reject mismatched source changes."""

import argparse
from pathlib import Path

HARNESS = {
    ".github/workflows/native-mount-pairs.yml",
    "benchmarks/renderer/native-mount.ts",
    "benchmarks/renderer/native-mount-pairs.py",
    "benchmarks/renderer/native-mount-scope.py",
    "tests/quality/test_native_mount_pairs.py",
    "tests/quality/test_native_mount_scope.py",
}
DOCUMENTATION = {
    "benchmarks/renderer/README.md",
    "tests/quality/ci-event-coverage.test.ts",
}
PROTOCOL = {"native/protocol/src/tree.rs", "native/protocol/src/tree/tests.rs"}


def scope(changed):
    if changed - HARNESS - DOCUMENTATION - PROTOCOL:
        raise ValueError(
            f"Unexpected changes: {sorted(changed - HARNESS - DOCUMENTATION - PROTOCOL)}"
        )
    if changed & PROTOCOL:
        return "ab"
    if changed & HARNESS:
        return "aa"
    return "skip"


def select_mode(changed, requested=None):
    selected = scope(changed)
    if requested == "aa" and selected in ("skip", "aa"):
        return "aa"
    if requested and selected != requested:
        raise ValueError(
            f"Requested {requested} control, but source scope is {selected}"
        )
    return selected


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("changed", type=Path)
    parser.add_argument("--mode", choices=("ab", "aa"))
    args = parser.parse_args()
    print(select_mode(set(args.changed.read_text().splitlines()), args.mode))


if __name__ == "__main__":
    main()
