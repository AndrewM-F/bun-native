"""Instrument a disposable pinned Bun source to count plans around explicit GC.

Diagnostic only: logging and the extra locals change timing and stack layout.
The trace is not a fix or proof that a plan retains a particular object.
"""

import hashlib
import json
import sys
from pathlib import Path

PINNED_BINDINGS = "03f34e487785f3434fea6bd1cb96a2ec56422205d0987537a2094b2d83f0c032"


def instrument(source: bytes, expected: str = PINNED_BINDINGS) -> bytes:
    if hashlib.sha256(source).hexdigest() != expected:
        raise ValueError("Unexpected pinned Bun bindings")
    code = source.decode("utf-8")
    include = '#include "JavaScriptCore/VM.h"'
    start = """    if (sync) {
        vm->heap.deleteAllUnlinkedCodeBlocks(JSC::PreventCollectionAndDeleteAllCode);
"""
    collection = "        vm->heap.collectNow(JSC::Sync, JSC::CollectionScope::Full);\n"
    if (
        code.count(include) != 1
        or code.count(start) != 1
        or code.count(collection) != 1
    ):
        raise ValueError("Unexpected pinned Bun source shape")
    code = code.replace(include, include + "\n#include <cstdio>", 1)
    code = code.replace(
        start,
        """    if (sync) {
        const auto bnPlansBefore = vm->numberOfActiveJITPlans();
        vm->heap.deleteAllUnlinkedCodeBlocks(JSC::PreventCollectionAndDeleteAllCode);
""",
        1,
    )
    code = code.replace(
        collection,
        collection
        + '        std::fprintf(stderr, "BN_JIT_PLAN_COUNTS before=%lld after=%lld\\n",\n'
        + "            static_cast<long long>(bnPlansBefore), static_cast<long long>(vm->numberOfActiveJITPlans()));\n",
        1,
    )
    return code.encode("utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: trace-jit-plan-count.py BUN_SOURCE MANIFEST")
    path = Path(sys.argv[1]) / "src/jsc/bindings/bindings.cpp"
    original = path.read_bytes()
    adjusted = instrument(original)
    path.write_bytes(adjusted)
    Path(sys.argv[2]).write_text(
        json.dumps(
            {
                "kind": "diagnostic-only: count JIT plans around explicit synchronous GC",
                "originalSha256": hashlib.sha256(original).hexdigest(),
                "adjustedSha256": hashlib.sha256(adjusted).hexdigest(),
            },
            indent=2,
        )
        + "\n"
    )
