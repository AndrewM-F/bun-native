"""Require an observed edge from the deliberately pinned owner in one GC epoch.

This diagnostic changes liveness and does not identify a production retaining root.
The caller must separately validate trace completeness and executable identity.
"""

import json
import struct
import sys
from pathlib import Path

if len(sys.argv) != 3:
    raise SystemExit("Expected positive fixture result and trace directory")
result = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))
if (
    result.get("mode") != "compiled-jit-diagnostic"
    or result.get("revision") != "eb788fcfeac80f6e701a25086672237775e02fe3"
):
    raise ValueError("Unexpected fixture identity")
owner = int(result["edgeOwnerAddress"], 16)
targets = {int(value, 16) for value in result["edgeTargets"]}
if not owner or len(targets) != 64 or 0 in targets:
    raise ValueError("Invalid positive edge identities")
matches = []
for path in sorted(Path(sys.argv[2]).glob("bn-gc-*.bin")):
    with path.open("rb") as trace:
        header = trace.read(40)
        if len(header) != 40:
            raise ValueError("Truncated trace header")
        magic, version, stride, epoch, attempted, written = struct.unpack(
            "<8sIIQQQ", header
        )
        if (
            magic != b"BNGCTRC1"
            or version != 1
            or stride != 24
            or not epoch
            or attempted != written
            or path.stat().st_size != 40 + written * stride
        ):
            raise ValueError("Invalid or overflowed trace")
        for block in iter(lambda: trace.read(24 * 4096), b""):
            for source, target, kind, reserved in struct.iter_unpack("<QQII", block):
                if not target or kind not in set(range(1, 18)) | {21} or reserved:
                    raise ValueError("Malformed collector event")
                if kind == 21 and source == owner and target in targets:
                    matches.append({"epoch": epoch, "target": hex(target)})
if not matches:
    raise ValueError("No fast edge from the positive owner to a pinned target")
print(
    json.dumps(
        {"scope": "positive diagnostic only", "owner": hex(owner), "matches": matches}
    )
)
