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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("changed", type=Path)
    parser.add_argument("--mode", choices=("ab", "aa"))
    args = parser.parse_args()
    selected = scope(set(args.changed.read_text().splitlines()))
    if args.mode and selected != args.mode:
        raise ValueError(
            f"Requested {args.mode} control, but source scope is {selected}"
        )
    print(selected)


if __name__ == "__main__":
    main()
