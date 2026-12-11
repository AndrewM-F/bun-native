"""Allow the source-pinned diagnostic parser to read numeric hash events."""

import sys
from hashlib import sha256
from pathlib import Path

EXPECTED = "5a245229e41b8f545cc7c7cce0088d810a9dbcc3e7444331ee6b02f2178e8a19"
replacements = (
    (b"allowed_kinds.update({22, 23, 24})", b"allowed_kinds.update({22, 23, 24, 25})"),
    (
        b"kind in (14, 15, 16, 17, 18, 19, 20, 22, 23, 24)",
        b"kind in (14, 15, 16, 17, 18, 19, 20, 22, 23, 24, 25)",
    ),
)

if len(sys.argv) != 2:
    raise SystemExit("usage: enable-jit-hash-validation.py PINNED_VALIDATOR")
path = Path(sys.argv[1])
original = path.read_bytes()
if sha256(original).hexdigest() != EXPECTED:
    raise ValueError("unexpected collector validator")
adjusted = original
for old, new in replacements:
    if adjusted.count(old) != 1:
        raise ValueError("unexpected collector validator structure")
    adjusted = adjusted.replace(old, new, 1)
path.write_bytes(adjusted)
print(f"validator sha256: {EXPECTED} -> {sha256(adjusted).hexdigest()}")
