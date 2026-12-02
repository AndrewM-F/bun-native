"""Bind explicit GC calls to complete trace files; does not identify roots."""

import json
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
output = Path(sys.argv[2])
if len(sys.argv) not in (3, 4):
    raise ValueError("Expected pairs directory, output and optional pair count")
count = int(sys.argv[3]) if len(sys.argv) == 4 else 3
if not 1 <= count <= 20:
    raise ValueError("Pair count must be between 1 and 20")
labels = [
    "mounted view after 20 warmup updates",
    "view disposed; timing arrays retained",
    "first retention checkpoint",
    "all views disposed; collection after a core queue fence and timer turn; timing/WeakRef instrumentation retained",
]
results = []
for trial in range(count):
    for variant in ("baseline", "clear", "pin"):
        for mode in ("development", "aot"):
            directory = (
                root
                / f"{trial:02}-candidate"
                / f"00-{variant}"
                / f"00-{mode}-collector-trace"
            )
            markers = [
                json.loads(line)
                for line in (directory / "phases.jsonl").read_text().splitlines()
            ]
            if [marker["phase"] for marker in markers] != labels:
                raise ValueError(f"Unexpected GC phase sequence: {directory}")
            previous = set()
            phases = []
            pid = None
            for index, marker in enumerate(markers, start=1):
                files = set(marker["files"])
                new = files - previous
                if not previous <= files or len(new) != 1:
                    raise ValueError(
                        f"Expected exactly one new trace for {marker['phase']}: {directory}"
                    )
                filename = new.pop()
                match = re.fullmatch(r"bn-gc-(\d+)-(\d+)\.bin", filename)
                if (
                    not match
                    or int(match[2]) != index
                    or (pid is not None and pid != match[1])
                ):
                    raise ValueError(f"Unexpected trace identity: {filename}")
                pid = match[1]
                phases.append({"phase": marker["phase"], "trace": filename})
                previous = files
            results.append(
                {"trial": trial, "variant": variant, "mode": mode, "phases": phases}
            )
output.write_text(
    json.dumps(
        {
            "scope": "Explicit GC phase to completed trace filename; not root attribution",
            "results": results,
        },
        indent=2,
    )
    + "\n"
)
