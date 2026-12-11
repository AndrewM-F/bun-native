"""Apply a source-pinned diagnostic observation to the macOS drag fixture.

The optional observation may change timing; it never changes the assertion.
"""

import sys
from hashlib import sha256
from pathlib import Path

EXPECTED = "296b8fdb039e719ff0670df781c2446ecb40a201fd7f64a3d4fbc4297ac12a20"
ORIGINAL = b"""      console.log(
        'AppKit large-list active window stack:',
        JSON.stringify(await xdnd.send('inspect 130 150'))
      )
"""
OBSERVED = b"""      const before = log.length > mark
      const started = performance.now()
      const stack = await xdnd.send('inspect 130 150')
      console.log(
        'AppKit large-list active window stack:',
        JSON.stringify({
          sourceEntry: largeListEntry,
          entryBeforeInspection: before,
          entryAfterInspection: log.length > mark,
          inspectionMs: performance.now() - started,
          stack,
        })
      )
"""


def transform(source: bytes) -> bytes:
    if sha256(source).hexdigest() != EXPECTED or source.count(ORIGINAL) != 1:
        raise ValueError("unexpected pinned macOS drag fixture")
    return source.replace(ORIGINAL, OBSERVED, 1)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: macos-drag-window-control.py PINNED_FIXTURE")
    path = Path(sys.argv[1])
    adjusted = transform(path.read_bytes())
    path.write_bytes(adjusted)
    print(f"drag fixture sha256: {EXPECTED} -> {sha256(adjusted).hexdigest()}")
