"""Summarize conditional plan markers; never infer a GC root or a survivor path."""

import json
import struct
from collections import Counter
from pathlib import Path

HEADER = struct.Struct("<8sIIQQQ")
RECORD = struct.Struct("<QQII")
ALLOWED_KINDS = frozenset(range(1, 18)) | {21, 22, 23, 24}


def analyze(data: bytes, require_marker: bool = False) -> dict:
    if len(data) < HEADER.size:
        raise ValueError("truncated header")
    magic, version, stride, epoch, attempted, written = HEADER.unpack_from(data)
    if (magic, version, stride) != (b"BNGCTRC1", 1, RECORD.size) or not epoch:
        raise ValueError("invalid trace identity")
    if attempted != written or len(data) != HEADER.size + written * stride:
        raise ValueError("overflowed or truncated trace")
    blocks = {}
    owner_counts = Counter()
    plan_counts = Counter()
    values = set()
    for source, target, kind, reserved in RECORD.iter_unpack(
        memoryview(data)[HEADER.size :]
    ):
        if reserved or not target or kind not in ALLOWED_KINDS:
            raise ValueError("invalid fast-edge trace record")
        if kind == 24:
            if not source:
                raise ValueError("invalid conditional value marker")
            values.add((source, target))
            continue
        if kind not in (22, 23):
            continue
        if not source or not target:
            raise ValueError("invalid conditional marker")
        entry = blocks.setdefault(target, {"owners": set(), "plans": set()})
        entry["owners" if kind == 22 else "plans"].add(source)
        (owner_counts if kind == 22 else plan_counts)[target] += 1
    if require_marker and not blocks:
        raise ValueError("positive marker control was not observed")
    if owner_counts != plan_counts:
        raise ValueError("incomplete conditional markers")
    if {plan for plan, _ in values} - {
        plan for info in blocks.values() for plan in info["plans"]
    }:
        raise ValueError("conditional value lacks its plan marker")
    return {
        "epoch": epoch,
        "kind": "conditional plan visitation; not a root or survivor path",
        "conditionalValues": [
            {"plan": hex(plan), "value": hex(value)} for plan, value in sorted(values)
        ],
        "blocks": [
            {
                "codeBlock": hex(block),
                "owners": sorted(map(hex, info["owners"])),
                "plans": sorted(map(hex, info["plans"])),
            }
            for block, info in sorted(blocks.items())
        ],
    }


if __name__ == "__main__":
    import sys

    if len(sys.argv) not in (2, 3) or (
        len(sys.argv) == 3 and sys.argv[2] != "--require-marker"
    ):
        raise SystemExit("usage: analyze.py trace.bin [--require-marker]")
    print(
        json.dumps(
            analyze(Path(sys.argv[1]).read_bytes(), len(sys.argv) == 3), indent=2
        )
    )
