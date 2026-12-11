"""Add diagnostic cached JSC code hashes to a source-pinned trace build.

Hashing occurs before enqueueing compilation, never in a collector callback.
The extra hashing can perturb timing; compare it with an uninstrumented runtime.
"""

import json
import sys
from hashlib import sha256
from pathlib import Path

DRIVER_SHA = "e157861110d0788e02d6880f6ccfb407d8f47693e32cf2e95cc75a6a9f7ea782"
PLAN_SHA = "4b9c4e8c69a7c24ddda76fdb11c980ae3ded50f427b257780de819c67767cd94"


def change(source: bytes, expected: str, old: bytes, new: bytes) -> bytes:
    if sha256(source).hexdigest() != expected or source.count(old) != 1:
        raise ValueError("unexpected pinned WebKit source")
    return source.replace(old, new, 1)


def instrument(root: Path, manifest: Path) -> None:
    driver = root / "Source/JavaScriptCore/dfg/DFGDriver.cpp"
    plan = root / "Source/JavaScriptCore/jit/JITPlan.cpp"
    driver_original = driver.read_bytes()
    plan_original = plan.read_bytes()
    marker = b"    prepareLazyStateOfInlineCandidates(vm, codeBlock, profiledDFGCodeBlock, mode);\n"
    driver_adjusted = change(
        driver_original,
        DRIVER_SHA,
        marker,
        b"    static_cast<void>(codeBlock->hash()); // Diagnostic: cache outside GC.\n"
        + marker,
    )
    marker = b"    BNCollectorTraceRecord(23, this, m_codeBlock);\n"
    plan_adjusted = change(
        plan_original,
        PLAN_SHA,
        marker,
        marker
        + b"    if (m_codeBlock->hasHash()) {\n"
        + b"        auto hash = m_codeBlock->hash().hash();\n"
        + b"        if (hash)\n"
        + b"            BNCollectorTraceRecord(25, m_codeBlock, reinterpret_cast<const void*>(static_cast<uintptr_t>(hash)));\n"
        + b"    }\n",
    )
    if manifest.exists():
        raise ValueError("manifest already exists")
    driver.write_bytes(driver_adjusted)
    plan.write_bytes(plan_adjusted)
    manifest.write_text(
        json.dumps(
            {
                "scope": "cached code hashes; diagnostic timing may differ",
                "driverOriginal": DRIVER_SHA,
                "driverAdjusted": sha256(driver_adjusted).hexdigest(),
                "planOriginal": PLAN_SHA,
                "planAdjusted": sha256(plan_adjusted).hexdigest(),
                "eventKind": 25,
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: instrument-jit-hash.py WEBKIT_SOURCE MANIFEST")
    instrument(Path(sys.argv[1]), Path(sys.argv[2]))
