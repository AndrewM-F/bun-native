"""Correlate same-collection conditional plan values and cached code hashes.

The recorded plan visit is conditional; it does not prove a unique GC root.
"""

import json
import struct
import sys
from collections import defaultdict
from pathlib import Path

HEADER = struct.Struct("<8sIIQQQ")
RECORD = struct.Struct("<QQII")
ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def encode(value: int) -> str:
    output = ""
    for _ in range(6):
        value, digit = divmod(value, 62)
        output = ALPHABET[digit] + output
    return output


def analyze(path: Path) -> dict:
    data = path.read_bytes()
    if len(data) < HEADER.size:
        raise ValueError("truncated trace")
    magic, version, stride, epoch, attempted, written = HEADER.unpack_from(data)
    if (
        (magic, version, stride) != (b"BNGCTRC1", 1, RECORD.size)
        or epoch == 0
        or attempted != written
        or len(data) != HEADER.size + written * stride
    ):
        raise ValueError("invalid, overflowed or truncated trace")
    plans = defaultdict(set)
    values = defaultdict(set)
    hashes = defaultdict(set)
    for source, target, kind, reserved in RECORD.iter_unpack(
        memoryview(data)[HEADER.size :]
    ):
        if reserved:
            raise ValueError("invalid reserved field")
        if kind in (23, 24, 25) and (not source or not target):
            raise ValueError("invalid conditional marker")
        if kind == 23:
            plans[source].add(target)
        elif kind == 24:
            values[source].add(target)
        elif kind == 25:
            if target > 0xFFFFFFFF:
                raise ValueError("invalid numeric code hash")
            hashes[source].add(target)
    blocks = set().union(*plans.values()) if plans else set()
    if set(values) - set(plans) or set(hashes) - blocks:
        raise ValueError("conditional marker without its plan")
    if any(len(items) != 1 for items in hashes.values()):
        raise ValueError("code block reported conflicting hashes")
    return {
        "epoch": epoch,
        "plans": [
            {
                "plan": hex(plan),
                "values": sorted(hex(value) for value in values[plan]),
                "blocks": [
                    {
                        "address": hex(block),
                        "hashes": sorted(encode(value) for value in hashes[block]),
                    }
                    for block in sorted(plans[plan])
                ],
            }
            for plan in sorted(plans)
        ],
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: analyze-jit-hash.py TRACE")
    print(json.dumps(analyze(Path(sys.argv[1])), indent=2))
