"""Diagnostic: finish active JIT plans before explicit synchronous collection.

This patches only a disposable, source-pinned Bun build. It is not a release
runtime or evidence about JIT-free AOT, and can make explicit GC slower.
"""

import hashlib
import json
import sys
from pathlib import Path

if len(sys.argv) != 3:
    raise SystemExit("usage: sync-jit-plan-control.py BUN_SOURCE MANIFEST")

source = Path(sys.argv[1]) / "src/jsc/bindings/bindings.cpp"
original = source.read_bytes()
expected = "03f34e487785f3434fea6bd1cb96a2ec56422205d0987537a2094b2d83f0c032"
if hashlib.sha256(original).hexdigest() != expected:
    raise ValueError("Unexpected pinned Bun bindings source")
text = original.decode("utf-8")
include = '#include "JavaScriptCore/VM.h"'
needle = """    if (sync) {
        vm->heap.deleteAllUnlinkedCodeBlocks(JSC::PreventCollectionAndDeleteAllCode);
"""
replacement = """    if (sync) {
#if ENABLE(JIT)
        if (auto* worklist = JSC::JITWorklist::existingGlobalWorklistOrNull())
            worklist->completeAllPlansForVM(*vm);
#endif
        vm->heap.deleteAllUnlinkedCodeBlocks(JSC::PreventCollectionAndDeleteAllCode);
"""
if text.count(include) != 1 or text.count(needle) != 1:
    raise ValueError("Unexpected pinned source shape")
text = text.replace(
    include,
    include + '\n#if ENABLE(JIT)\n#include "JavaScriptCore/JITWorklist.h"\n#endif',
    1,
)
text = text.replace(needle, replacement, 1)
adjusted = text.encode("utf-8")
source.write_bytes(adjusted)
Path(sys.argv[2]).write_text(
    json.dumps(
        {
            "kind": "diagnostic-only: complete active JIT plans before explicit synchronous full GC",
            "originalSha256": hashlib.sha256(original).hexdigest(),
            "adjustedSha256": hashlib.sha256(adjusted).hexdigest(),
        },
        indent=2,
    )
    + "\n"
)
