"""Patch pinned, disposable sources to finish JIT plans before explicit GC.

Diagnostic only: this changes synchronous GC latency and is not a release
runtime or evidence about JIT-free AOT.
"""

import hashlib
import json
import sys
from pathlib import Path

if len(sys.argv) != 4:
    raise SystemExit(
        "usage: sync-jit-plan-control.py BUN_SOURCE WEBKIT_SOURCE MANIFEST"
    )

bun_path = Path(sys.argv[1]) / "src/jsc/bindings/bindings.cpp"
webkit_path = Path(sys.argv[2]) / "Source/JavaScriptCore/jit/JITWorklist.cpp"
originals = {"bun": bun_path.read_bytes(), "webkit": webkit_path.read_bytes()}
expected = {
    "bun": "03f34e487785f3434fea6bd1cb96a2ec56422205d0987537a2094b2d83f0c032",
    "webkit": "a64c0b1f921b068e21e529ad104d5c24e4a1f220dd3a2486cbc475d5d043aeb9",
}
if {
    key: hashlib.sha256(data).hexdigest() for key, data in originals.items()
} != expected:
    raise ValueError("Unexpected pinned Bun or JavaScriptCore source")

bun = originals["bun"].decode("utf-8")
webkit = originals["webkit"].decode("utf-8")
include = '#include "JavaScriptCore/VM.h"'
needle = """    if (sync) {
        vm->heap.deleteAllUnlinkedCodeBlocks(JSC::PreventCollectionAndDeleteAllCode);
"""
ending = "\n} // namespace JSC\n\n#endif // ENABLE(JIT)\n"
if bun.count(include) != 1 or bun.count(needle) != 1 or webkit.count(ending) != 1:
    raise ValueError("Unexpected pinned source shape")
bun = bun.replace(
    include,
    include
    + '\n#if ENABLE(JIT)\nextern "C" void BNCompleteJITPlans(JSC::VM*);\n#endif',
    1,
)
bun = bun.replace(
    needle,
    """    if (sync) {
#if ENABLE(JIT)
        BNCompleteJITPlans(vm);
#endif
        vm->heap.deleteAllUnlinkedCodeBlocks(JSC::PreventCollectionAndDeleteAllCode);
""",
    1,
)
webkit = webkit.replace(
    ending,
    """
} // namespace JSC

extern "C" void BNCompleteJITPlans(JSC::VM* vm)
{
    if (auto* worklist = JSC::JITWorklist::existingGlobalWorklistOrNull())
        worklist->completeAllPlansForVM(*vm);
}

#endif // ENABLE(JIT)
""",
    1,
)
adjusted = {"bun": bun.encode("utf-8"), "webkit": webkit.encode("utf-8")}
bun_path.write_bytes(adjusted["bun"])
webkit_path.write_bytes(adjusted["webkit"])
Path(sys.argv[3]).write_text(
    json.dumps(
        {
            "kind": "diagnostic-only: complete active JIT plans before explicit synchronous full GC",
            "originalSha256": expected,
            "adjustedSha256": {
                key: hashlib.sha256(data).hexdigest() for key, data in adjusted.items()
            },
        },
        indent=2,
    )
    + "\n"
)
