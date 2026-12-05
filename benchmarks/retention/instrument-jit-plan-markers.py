"""Candidate diagnostic transform; not a production runtime or a qualified trace."""

import json
from hashlib import sha256
from pathlib import Path

EXPECTED = "e05d0f02cbbdfe50f36d2aa87702119a15257d2817ac22daabffbd53bfd690b0"


def instrument(source: bytes, expected: str = EXPECTED) -> bytes:
    if sha256(source).hexdigest() != expected:
        raise ValueError("unexpected pinned JITPlan.cpp")
    include = b'#include "DFGCommon.h"\n'
    declaration = b"namespace JSC {\n"
    target = b"""bool JITPlan::checkLivenessAndVisitChildren(AbstractSlotVisitor& visitor)
{
    if (!isKnownToBeLiveDuringGC(visitor))
        return false;

    visitor.appendUnbarriered(m_codeBlock);
"""
    replacement = target.replace(
        b"    visitor.appendUnbarriered(m_codeBlock);",
        b"    BNCollectorTraceRecord(22, m_codeBlock->ownerExecutable(), m_codeBlock);\n"
        b"    BNCollectorTraceRecord(23, this, m_codeBlock);\n"
        b"    visitor.appendUnbarriered(m_codeBlock);",
    )
    if (
        source.count(include) != 1
        or source.count(declaration) != 1
        or source.count(target) != 1
    ):
        raise ValueError("unexpected pinned source shape")
    source = source.replace(include, include + b"#include <cstdint>\n", 1)
    source = source.replace(
        declaration,
        b'extern "C" void BNCollectorTraceRecord(std::uint32_t, const void*, const void*);\n\n'
        + declaration,
        1,
    )
    return source.replace(target, replacement, 1)


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 3:
        raise SystemExit("usage: instrument-jit-plan-markers.py WEBKIT_SOURCE MANIFEST")
    root, manifest = map(Path, sys.argv[1:])
    source = root / "Source/JavaScriptCore/jit/JITPlan.cpp"
    original = source.read_bytes()
    adjusted = instrument(original)
    if manifest.exists():
        raise ValueError("manifest already exists")
    source.write_bytes(adjusted)
    with manifest.open("x") as file:
        json.dump(
            {
                "kind": "diagnostic conditional JIT plan visitation, not GC roots",
                "originalSha256": sha256(original).hexdigest(),
                "adjustedSha256": sha256(adjusted).hexdigest(),
            },
            file,
            indent=2,
        )
        file.write("\n")
