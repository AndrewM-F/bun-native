"""Identify system library files read by one verbose Windows LLD link."""

import hashlib
import json
import re
import sys
from pathlib import Path

READING = re.compile(
    r'^\s*rust-lld:\s+Reading\s+"?(.+?\.lib)"?\s*$', re.IGNORECASE | re.MULTILINE
)
MAX_LIBRARIES = 512
MAX_LIBRARY_BYTES = 256 * 1024 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
MAX_TRACE_BYTES = 256 * 1024 * 1024


def collect(trace: str, roots: list[Path]) -> list[dict]:
    roots = [root.resolve(strict=True) for root in roots]
    files = set()
    for match in READING.finditer(trace):
        path = Path(match.group(1).strip().strip('"'))
        if not path.is_absolute() or not path.is_file():
            continue
        resolved = path.resolve(strict=True)
        if any(resolved.is_relative_to(root) for root in roots):
            files.add(resolved)
    if not files or len(files) > MAX_LIBRARIES:
        raise ValueError(
            f"Expected 1..{MAX_LIBRARIES} system libraries, found {len(files)}"
        )
    if sum(path.stat().st_size for path in files) > MAX_TOTAL_BYTES:
        raise ValueError("System library inputs exceed the diagnostic byte budget")
    result = []
    for path in sorted(files):
        size = path.stat().st_size
        if size <= 0 or size > MAX_LIBRARY_BYTES:
            raise ValueError(f"Invalid library size for {path.name}")
        digest = hashlib.sha256()
        with path.open("rb") as source:
            while block := source.read(1024 * 1024):
                digest.update(block)
        result.append(
            {
                "name": path.name,
                "path": str(path),
                "bytes": size,
                "sha256": digest.hexdigest(),
            }
        )
    return result


if __name__ == "__main__":
    if len(sys.argv) < 4:
        raise SystemExit(
            "usage: windows-lld-library-inputs.py TRACE OUTPUT ALLOWED_ROOT..."
        )
    trace_path = Path(sys.argv[1])
    if trace_path.stat().st_size > MAX_TRACE_BYTES:
        raise ValueError("Linker trace exceeds the diagnostic byte budget")
    data = collect(
        trace_path.read_text(encoding="utf-8-sig"),
        [Path(root) for root in sys.argv[3:]],
    )
    Path(sys.argv[2]).write_text(
        json.dumps(
            {
                "kind": "system libraries read by LLD; not proof individual archive members were used",
                "libraries": data,
            },
            indent=2,
        )
        + "\n"
    )
