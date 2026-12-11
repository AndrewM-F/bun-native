"""Enable candidate-only JSC compilation logs in a pinned diagnostic driver.

This changes diagnostic timing and is not a performance or production control.
"""

import sys
from hashlib import sha256
from pathlib import Path

EXPECTED = "696e9dda0a3f4a6f7a2e2069024d81f9a0956b193b823422a12476983bfb0d85"
needle = b"        env = dict(os.environ)\n"
replacement = needle + (
    b'        if name == "candidate":\n'
    b'            env["BUN_JSC_logCompilationChanges"] = "1"\n'
)
metadata = b"""                "candidateJscOptions": (
                    {"useConcurrentJIT": "1", jsc_control: "0"}
                    if jsc_control == "useOSREntryToDFG"
                    else {jsc_control: "0"}
                )
                if concurrent_control
                else {},"""
logged_metadata = b"""                "candidateJscOptions": {
                    **((
                        {"useConcurrentJIT": "1", jsc_control: "0"}
                        if jsc_control == "useOSREntryToDFG"
                        else {jsc_control: "0"}
                    ) if concurrent_control else {}),
                    "logCompilationChanges": "1",
                },"""

if len(sys.argv) != 2:
    raise SystemExit("usage: enable-jit-identity.py PINNED_DRIVER")
driver = Path(sys.argv[1])
original = driver.read_bytes()
if (
    sha256(original).hexdigest() != EXPECTED
    or original.count(needle) != 1
    or original.count(metadata) != 1
):
    raise ValueError("unexpected native runtime driver")
adjusted = original.replace(needle, replacement, 1).replace(
    metadata, logged_metadata, 1
)
driver.write_bytes(adjusted)
print(f"driver sha256: {EXPECTED} -> {sha256(adjusted).hexdigest()}")
