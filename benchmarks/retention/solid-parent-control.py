"""Prepare a bounded, diagnostic-only disposed-parent control on pinned source."""

import hashlib
import json
import sys
from pathlib import Path

EXPECTED = "0a58f9d95198386079663393bf71f30f28454578500135b313a6aea63e507553"
BEFORE = b"    release(this.root)\n    this.nodes = 0\n"
AFTER = (
    b"    release(this.root)\n"
    b"    visit(this.root, (node) => { node.parent = undefined })\n"
    b"    this.nodes = 0\n"
)


def transform(data):
    if hashlib.sha256(data).hexdigest() != EXPECTED or data.count(BEFORE) != 1:
        raise ValueError("Unexpected renderer source for parent control")
    return data.replace(BEFORE, AFTER)


def main():
    source = Path(sys.argv[1])
    output = Path(sys.argv[2])
    before = source.read_bytes()
    after = transform(before)
    source.write_bytes(after)
    output.write_text(
        json.dumps(
            {
                "sourceSha256": EXPECTED,
                "candidateSha256": hashlib.sha256(after).hexdigest(),
                "scope": "Diagnostic parent-link cleanup only; unchanged workload and retention assertions",
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
