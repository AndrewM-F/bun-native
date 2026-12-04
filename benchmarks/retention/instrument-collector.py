"""Install an opt-in trace into a source-pinned, isolated Windows runtime build.

The runtime is diagnostic only. Captured events are not necessarily complete:
concurrent VMs, deferred marking and uninstrumented paths can add roots or edges.
Missing events never establish absence; overflow invalidates the trace. This does
not modify the shipped runtime.
"""

import hashlib
import json
import os
import sys
from pathlib import Path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def replace_once(data, before, after):
    if data.count(before) != 1:
        raise ValueError("Expected exactly one pinned collector source marker")
    return data.replace(before, after)


def transform_machine(data):
    if b"BNCollectorTraceRecord(" in data:
        raise ValueError("Machine scanner is already instrumented")
    data = replace_once(
        data,
        b"WTF_ALLOW_UNSAFE_BUFFER_USAGE_BEGIN\n",
        b'extern "C" void BNCollectorTraceRecord(uint32_t, const void*, const void*);\n\nWTF_ALLOW_UNSAFE_BUFFER_USAGE_BEGIN\n',
    )
    for kind, call, begin, end in (
        (
            6,
            b"    conservativeRoots.add(conductingMutatorState.stackTop, conductingMutatorState.stackOrigin, jitStubRoutines, codeBlocks);\n",
            b"conductingMutatorState.stackTop",
            b"conductingMutatorState.stackOrigin",
        ),
        (
            7,
            b"        conservativeRoots.add(registersBegin, registersEnd, jitStubRoutines, codeBlocks);\n",
            b"registersBegin",
            b"registersEnd",
        ),
        (
            8,
            b"    conservativeRoots.add(buffer, static_cast<char*>(buffer) + size, jitStubRoutines, codeBlocks);\n",
            b"buffer",
            b"static_cast<char*>(buffer) + size",
        ),
    ):
        record = (
            b"    BNCollectorTraceRecord("
            + str(kind).encode()
            + b", "
            + begin
            + b", "
            + end
            + b");\n"
        )
        data = replace_once(data, call, record + call)
    return data


def transform_clear_bounds(data):
    if b"BNCollectorTraceRecord(9," in data:
        raise ValueError("Stack clear helper is already instrumented")
    marker = b"static NEVER_INLINE SUPPRESS_ASAN void clearStackBelowCaller()\n"
    data = replace_once(
        data,
        marker,
        b'extern "C" void BNCollectorTraceRecord(uint32_t, const void*, const void*);\n'
        + marker,
    )
    loop = b"    for (size_t i = 0; i < size; ++i)\n        dead[i] = 0;\n"
    data = replace_once(
        data,
        loop,
        loop
        + b"    BNCollectorTraceRecord(9, const_cast<const char*>(&dead[0]), const_cast<const char*>(&dead[size]));\n",
    )
    marker = b"    const uint64_t bnTraceEpoch = BNCollectorTraceBegin();\n"
    return replace_once(
        data,
        marker,
        marker + b"    BNCollectorTraceRecord(10, &bnTraceEpoch, &bnTraceEpoch + 1);\n",
    )


def transform_unwind(data, clear_after=False):
    data = replace_once(
        data,
        b'#include "root.h"\n',
        b'#include "root.h"\n#include "BNCollectorUnwind.h"\n',
    )
    marker = b"        clearStackBelowCaller();\n"
    if data.count(marker) != 2:
        raise ValueError("Expected both pinned full-collection paths")
    trace = marker + b"        BNCollectorTraceFrames();\n"
    if clear_after:
        # Unwinding itself uses stack space below the caller. Clear it again so
        # the diagnostic does not leave its CONTEXT in the scanned dead stack.
        trace += marker
    return data.replace(marker, trace)


def transform_compiled_slots(data):
    """Record the originating scanned word for the pinned compiled-image path.

    Both narrow halves of an eight-byte word use its aligned address. Frame-cell
    fields use their actual four-byte address. Events remain candidates, not
    proof that a particular slot is the unique root.
    """
    start = b"void ConservativeRoots::genericAddSpanOfCompiledProcess(void* begin, void* end, MarkHook& markHook)\n"
    end = b"void ConservativeRoots::genericAddSpan(void* begin, void* end, MarkHook& markHook)\n"
    prefix, rest = data.split(start, 1)
    compiled, suffix = rest.split(end, 1)
    compiled = replace_once(
        compiled,
        b"    RELEASE_ASSERT(isPointerAligned(end));\n",
        b"    RELEASE_ASSERT(isPointerAligned(end));\n    if (begin && end && begin != end) BNCollectorTraceRecord(5, begin, end);\n",
    )
    for before, after in (
        (
            b"const MarkedBlockCage::Indices& indices, uint32_t word) ALWAYS_INLINE_LAMBDA",
            b"const MarkedBlockCage::Indices& indices, uint32_t word, const void* bnSlot) ALWAYS_INLINE_LAMBDA",
        ),
        (
            b"auto addNarrowReference = [&](uint32_t word) ALWAYS_INLINE_LAMBDA",
            b"auto addNarrowReference = [&](uint32_t word, const void* bnSlot) ALWAYS_INLINE_LAMBDA",
        ),
        (
            b"addNarrowReferenceAmong(narrow, word);",
            b"addNarrowReferenceAmong(narrow, word, bnSlot);",
        ),
        (
            b"auto addNarrowReferencesInHalves = [&](uint64_t word) ALWAYS_INLINE_LAMBDA",
            b"auto addNarrowReferencesInHalves = [&](uint64_t word, const void* bnSlot) ALWAYS_INLINE_LAMBDA",
        ),
        (
            b"addNarrowReference(static_cast<uint32_t>(word));",
            b"addNarrowReference(static_cast<uint32_t>(word), bnSlot);",
        ),
        (
            b"addNarrowReference(static_cast<uint32_t>(word >> 32));",
            b"addNarrowReference(static_cast<uint32_t>(word >> 32), bnSlot);",
        ),
        (
            b"auto addNarrowReferences = [&](char* bits) ALWAYS_INLINE_LAMBDA",
            b"auto addNarrowReferences = [&](char* bits, const void* bnSlot) ALWAYS_INLINE_LAMBDA",
        ),
        (
            b"addNarrowReferencesInHalves(word);",
            b"addNarrowReferencesInHalves(word, bnSlot);",
        ),
        (
            b"genericAddPointer<false>(std::bit_cast<char*>(static_cast<uintptr_t>(narrow.base + word)), markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook);",
            b"genericAddPointer<false>(std::bit_cast<char*>(static_cast<uintptr_t>(narrow.base + word)), markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook, bnSlot);",
        ),
        (
            b"genericAddPointer<false>(std::bit_cast<char*>(structure), markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook);",
            b"genericAddPointer<false>(std::bit_cast<char*>(structure), markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook, header);",
        ),
        (
            b"addNarrowReferenceAmong(m_narrowReferencesInFrameCells, *reinterpret_cast<uint32_t*>(reinterpret_cast<char*>(header) + offset));",
            b"addNarrowReferenceAmong(m_narrowReferencesInFrameCells, *reinterpret_cast<uint32_t*>(reinterpret_cast<char*>(header) + offset), reinterpret_cast<char*>(header) + offset);",
        ),
    ):
        compiled = replace_once(compiled, before, after)
    for before, after, count in (
        (
            b"genericAddPointer<false>(pointer, markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook);",
            b"genericAddPointer<false>(pointer, markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook, bnSlot);",
            2,
        ),
        (
            b"addNarrowReferencesInHalves(addressableHalvesForConservativeScan(it));",
            b"addNarrowReferencesInHalves(addressableHalvesForConservativeScan(it), it);",
            2,
        ),
        (b"addNarrowReferences(*it);", b"addNarrowReferences(*it, it);", 2),
        (
            b"genericAddPointer<lookForWasmCallees>(*it, markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook);",
            b"genericAddPointer<lookForWasmCallees>(*it, markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook, it);",
            3,
        ),
    ):
        if compiled.count(before) != count:
            raise ValueError("Unexpected compiled-image scan call sites")
        compiled = compiled.replace(before, after)
    return prefix + start + compiled + end + suffix


def transform(
    roots, visitor, bindings, normal_edges=False, scan_slots=False, modern=False
):
    if scan_slots and not normal_edges:
        raise ValueError("Slot tracing requires normal edges")
    roots = replace_once(
        roots,
        b'#include "ConservativeRoots.h"\n',
        b'#include "ConservativeRoots.h"\n#include "BNCollectorTraceBuffer.h"\n'
        b'extern "C" uint64_t BNCollectorTraceBegin() { return BNTrace::begin(); }\n'
        b'extern "C" void BNCollectorTraceEnd(uint64_t epoch) { BNTrace::finish(epoch); }\n'
        b'extern "C" void BNCollectorTraceRecord(uint32_t kind, const void* source, const void* target) { BNTrace::record(kind, source, target); }\n',
    )
    roots = replace_once(
        roots,
        b"        if (isJSCellKind(cellKind))\n            markHook.markKnownJSCell(static_cast<JSCell*>(p));\n",
        b"        if (isJSCellKind(cellKind)) {\n            BNCollectorTraceRecord(1, pointer, p);\n            markHook.markKnownJSCell(static_cast<JSCell*>(p));\n        }\n",
    )
    if scan_slots:
        suffix = (
            b"\n{\n    pointer = removeArrayPtrTag(pointer);"
            if modern
            else b"\n{\n    ASSERT(m_heap.worldIsStopped());"
        )
        roots = replace_once(
            roots,
            b"TinyBloomFilter<uintptr_t> boxedWasmCalleeFilter, MarkHook& markHook)"
            + suffix,
            b"TinyBloomFilter<uintptr_t> boxedWasmCalleeFilter, MarkHook& markHook, const void* bnSlot)"
            + suffix,
        )
        roots = replace_once(
            roots,
            b"            BNCollectorTraceRecord(1, pointer, p);\n",
            b"            BNCollectorTraceRecord(1, pointer, p);\n            if (bnSlot) BNCollectorTraceRecord(4, bnSlot, p);\n",
        )
        before, span = roots.split(
            b"void ConservativeRoots::genericAddSpan(void* begin, void* end, MarkHook& markHook)\n",
            1,
        )
        marker = b"    RELEASE_ASSERT(isPointerAligned(end));\n"
        span = replace_once(
            span,
            marker,
            marker
            + b"    if (begin && end && begin != end) BNCollectorTraceRecord(5, begin, end);\n",
        )
        call = b"genericAddPointer<lookForWasmCallees>(*it, markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook);"
        if span.count(call) != 2:
            raise ValueError("Expected two development conservative scan loops")
        span = span.replace(call, call.replace(b"markHook);", b"markHook, it);"))
        roots = (
            before
            + b"void ConservativeRoots::genericAddSpan(void* begin, void* end, MarkHook& markHook)\n"
            + span
        )
    visitor = replace_once(
        visitor,
        b"WTF_ALLOW_UNSAFE_BUFFER_USAGE_BEGIN\n",
        b'extern "C" void BNCollectorTraceRecord(uint32_t, const void*, const void*);\n\nWTF_ALLOW_UNSAFE_BUFFER_USAGE_BEGIN\n',
    )
    visitor = replace_once(
        visitor,
        b"ALWAYS_INLINE void SlotVisitor::appendHiddenUnbarriered(JSCell* cell)\n{\n",
        b"ALWAYS_INLINE void SlotVisitor::appendHiddenUnbarriered(JSCell* cell)\n{\n    if (cell) BNCollectorTraceRecord(2, m_currentCell, cell);\n",
    )
    if normal_edges:
        visitor = replace_once(
            visitor,
            b"ALWAYS_INLINE void SlotVisitor::appendUnbarriered(JSCell* cell)\n{\n",
            b"ALWAYS_INLINE void SlotVisitor::appendUnbarriered(JSCell* cell)\n{\n    if (cell) BNCollectorTraceRecord(3, m_currentCell, cell);\n",
        )
    bindings = replace_once(
        bindings,
        b"size_t JSC__VM__runGC(JSC::VM* vm, bool sync)\n{\n    JSC::JSLockHolder lock(vm);\n",
        b'extern "C" uint64_t BNCollectorTraceBegin();\nextern "C" void BNCollectorTraceEnd(uint64_t);\n\nsize_t JSC__VM__runGC(JSC::VM* vm, bool sync)\n{\n    JSC::JSLockHolder lock(vm);\n    const uint64_t bnTraceEpoch = BNCollectorTraceBegin();\n',
    )
    bindings = replace_once(
        bindings,
        b"    return vm->heap.sizeAfterLastFullCollection();\n}\n",
        b"    BNCollectorTraceEnd(bnTraceEpoch);\n    return vm->heap.sizeAfterLastFullCollection();\n}\n",
    )
    return roots, visitor, bindings


def transform_weak_refs(data):
    """Record whether a visited WeakRef's target is marked by its access version."""
    data = replace_once(
        data,
        b'#include "JSCInlines.h"\n',
        b'#include "JSCInlines.h"\n\nextern "C" void BNCollectorTraceRecord(uint32_t, const void*, const void*);\n',
    )
    before = b"    if (thisObject->vm().currentWeakRefVersion() == thisObject->m_lastAccessVersion) {\n"
    after = (
        b"    const bool bnWeakRefCurrent = thisObject->vm().currentWeakRefVersion() == thisObject->m_lastAccessVersion;\n"
        b"    if (thisObject->m_value)\n"
        b"        BNCollectorTraceRecord(bnWeakRefCurrent ? 14 : 15, thisObject, thisObject->m_value.get());\n"
        b"    if (bnWeakRefCurrent) {\n"
    )
    return replace_once(data, before, after)


def transform_null_parent_callers(visitor):
    """Capture the enclosing native return PC for appends without a current cell.

    This is diagnostic attribution, not proof that an append is a GC root.
    The compiler may inline the visitor into the enclosing function.
    """
    for event, caller_event in ((2, 16), (3, 17)):
        before = f"    if (cell) BNCollectorTraceRecord({event}, m_currentCell, cell);\n".encode()
        after = before + (
            f"    if (cell && !m_currentCell) BNCollectorTraceRecord({caller_event}, __builtin_return_address(0), cell);\n".encode()
        )
        visitor = replace_once(visitor, before, after)
    return visitor


def transform_parent_stacks(roots, visitor):
    """Record bounded Windows unwind frames for parentless appends."""
    marker = b'extern "C" void BNCollectorTraceRecord(uint32_t kind, const void* source, const void* target) { BNTrace::record(kind, source, target); }\n'
    roots = replace_once(
        roots,
        marker,
        marker
        + b'extern "C" bool BNCollectorTraceActive() { return BNTrace::epoch.load(std::memory_order_acquire) != 0; }\n',
    )
    marker = (
        b'extern "C" void BNCollectorTraceRecord(uint32_t, const void*, const void*);\n'
    )
    visitor = replace_once(
        visitor,
        marker,
        marker + b'extern "C" void BNCollectorTraceParentStack(const void*);\n',
    )
    for event in (16, 17):
        marker = f"    if (cell && !m_currentCell) BNCollectorTraceRecord({event}, __builtin_return_address(0), cell);\n".encode()
        visitor = replace_once(
            visitor,
            marker,
            marker
            + b"    if (cell && !m_currentCell) BNCollectorTraceParentStack(cell);\n",
        )
    return roots, visitor


def transform_fast_edges(source):
    """Record the fast appender's own current cell on every visited JS edge."""
    source = replace_once(
        source,
        b"WTF_ALLOW_UNSAFE_BUFFER_USAGE_BEGIN\n",
        b'extern "C" void BNCollectorTraceRecord(uint32_t, const void*, const void*);\n\nWTF_ALLOW_UNSAFE_BUFFER_USAGE_BEGIN\n',
    )
    marker = b"ALWAYS_INLINE void FastMarkAppender::appendCell(JSCell* cell)\n{\n"
    if source.count(marker) != 2:
        raise ValueError("Unexpected fast appender implementations")
    source = source.replace(
        marker, marker + b"    BNCollectorTraceRecord(21, m_currentCell, cell);\n"
    )
    for value in (b"cell", b"value.asCell()"):
        marker = b"        appendOutOfLine(m_visitor, " + value + b");\n"
        # The cell form also appears in markAndPush; only the precise branch
        # is preceded by this cursor save.
        if value == b"cell":
            marker = (
                b"    if (cell->isPreciseAllocation()) [[unlikely]] {\n        m_cursor.store();\n"
                + marker
            )
        call = b"        appendOutOfLine(m_visitor, " + value + b");\n"
        record = b"        BNCollectorTraceRecord(21, m_currentCell, " + value + b");\n"
        source = replace_once(source, marker, marker.replace(call, record + call))
    return source


def main():
    if os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true":
        raise ValueError(
            "Collector instrumentation requires an isolated Windows Actions checkout"
        )
    if len(sys.argv) not in (4, 5) or (
        len(sys.argv) == 5
        and sys.argv[4]
        not in (
            "--normal-edges",
            "--scan-slots",
            "--scan-origin",
            "--clear-range",
            "--unwind",
            "--compiled-unwind",
            "--compiled-weakrefs",
            "--compiled-root-callers",
            "--compiled-parent-stacks",
            "--compiled-fast-edges",
        )
    ):
        raise ValueError(
            "Expected bun, webkit, manifest and a known optional trace mode"
        )
    bun, webkit, manifest = (Path(x).resolve() for x in sys.argv[1:4])
    normal_edges = len(sys.argv) == 5
    scan_slots = len(sys.argv) == 5 and sys.argv[4] in (
        "--scan-slots",
        "--scan-origin",
        "--clear-range",
        "--unwind",
        "--compiled-unwind",
        "--compiled-weakrefs",
        "--compiled-root-callers",
        "--compiled-parent-stacks",
        "--compiled-fast-edges",
    )
    scan_origin = len(sys.argv) == 5 and sys.argv[4] in (
        "--scan-origin",
        "--clear-range",
        "--unwind",
        "--compiled-unwind",
        "--compiled-weakrefs",
        "--compiled-root-callers",
        "--compiled-parent-stacks",
        "--compiled-fast-edges",
    )
    parent_stacks = len(sys.argv) == 5 and sys.argv[4] == "--compiled-parent-stacks"
    fast_edges = len(sys.argv) == 5 and sys.argv[4] == "--compiled-fast-edges"
    root_callers = len(sys.argv) == 5 and sys.argv[4] in (
        "--compiled-root-callers",
        "--compiled-parent-stacks",
        "--compiled-fast-edges",
    )
    weak_refs = len(sys.argv) == 5 and sys.argv[4] in (
        "--compiled-weakrefs",
        "--compiled-root-callers",
        "--compiled-parent-stacks",
        "--compiled-fast-edges",
    )
    compiled_unwind = len(sys.argv) == 5 and sys.argv[4] in (
        "--compiled-unwind",
        "--compiled-weakrefs",
        "--compiled-root-callers",
        "--compiled-parent-stacks",
        "--compiled-fast-edges",
    )
    unwind = len(sys.argv) == 5 and sys.argv[4] in (
        "--unwind",
        "--compiled-unwind",
        "--compiled-weakrefs",
        "--compiled-root-callers",
        "--compiled-parent-stacks",
        "--compiled-fast-edges",
    )
    clear_range = len(sys.argv) == 5 and sys.argv[4] in (
        "--clear-range",
        "--unwind",
        "--compiled-unwind",
        "--compiled-weakrefs",
        "--compiled-root-callers",
        "--compiled-parent-stacks",
        "--compiled-fast-edges",
    )
    workspace = Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
    runner_temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if bun != workspace / "bun-source" or webkit != workspace / "webkit-source":
        raise ValueError("Unexpected source checkout paths")
    if manifest.parent != runner_temp:
        raise ValueError("Trace manifest must be in RUNNER_TEMP")
    paths = (
        webkit / "Source/JavaScriptCore/heap/ConservativeRoots.cpp",
        webkit / "Source/JavaScriptCore/heap/SlotVisitorInlines.h",
        bun / "src/jsc/bindings/bindings.cpp",
    )
    expected = (
        "22102e605c012f0134a35c1191f7f4ebb159836fcc8dd078103abcf5de26ff3f",
        "4d8bff93828c52d141a631f2c261a349b0c122b0aab81290262566d339ff901b",
        "691b8688cc95a88ae35832dd9b58b368914ad12c89ea8532977ea33e6226d45e",
    )
    original = tuple(path.read_bytes() for path in paths)
    if tuple(map(sha, original)) != expected:
        raise ValueError("Upstream collector sources differ from pinned revisions")
    fast_path = webkit / "Source/JavaScriptCore/heap/FastMarkAppender.h"
    fast_original = fast_path.read_bytes() if fast_edges else None
    if (
        fast_edges
        and sha(fast_original)
        != "4673d0889a83e84ff37808c552f71ca3e507638254ebf8b57fdc759f4291d1b7"
    ):
        raise ValueError("Fast appender source differs from pinned revision")
    fast_adjusted = transform_fast_edges(fast_original) if fast_edges else None
    weak_path = webkit / "Source/JavaScriptCore/runtime/JSWeakObjectRef.cpp"
    weak_original = weak_path.read_bytes() if weak_refs else None
    if (
        weak_refs
        and sha(weak_original)
        != "75cf87f1f6986795288992a3e38ce152b658d91ff4d09137504414d031affad2"
    ):
        raise ValueError("WeakRef source differs from pinned revision")
    weak_adjusted = transform_weak_refs(weak_original) if weak_refs else None
    adjusted = transform(*original, normal_edges=normal_edges, scan_slots=scan_slots)
    if compiled_unwind:
        adjusted = (transform_compiled_slots(adjusted[0]), adjusted[1], adjusted[2])
    if root_callers:
        adjusted = (
            adjusted[0],
            transform_null_parent_callers(adjusted[1]),
            adjusted[2],
        )
    if parent_stacks:
        new_roots, new_visitor = transform_parent_stacks(adjusted[0], adjusted[1])
        adjusted = (new_roots, new_visitor, adjusted[2])
    if clear_range:
        adjusted = (adjusted[0], adjusted[1], transform_clear_bounds(adjusted[2]))
    if unwind:
        adjusted = (
            adjusted[0],
            adjusted[1],
            transform_unwind(adjusted[2], clear_after=fast_edges),
        )
    declaration_path = paths[0].with_suffix(".h")
    declaration = None
    machine_path = paths[0].parent / "MachineStackMarker.cpp"
    machine = None
    if scan_origin:
        machine = machine_path.read_bytes()
        if (
            sha(machine)
            != "6964da97f8619aad952de9c76a207df5ca1e88f467c74fe7d297986b0676ed6a"
        ):
            raise ValueError("Machine stack marker differs from pinned revision")
        machine = transform_machine(machine)
    if scan_slots:
        declaration = declaration_path.read_bytes()
        if (
            sha(declaration)
            != "199fd588a3891126536dbbb11445ee972154fbaabf22057d7c16e67704cf50e9"
        ):
            raise ValueError("Conservative roots header differs from pinned revision")
        declaration = replace_once(
            declaration,
            b"TinyBloomFilter<uintptr_t> boxedWasmCalleeFilter, MarkHook&);",
            b"TinyBloomFilter<uintptr_t> boxedWasmCalleeFilter, MarkHook&, const void* = nullptr);",
        )
    header = paths[0].parent / "BNCollectorTraceBuffer.h"
    if header.exists() or manifest.exists():
        raise ValueError("Trace header or manifest already exists")
    content = Path("benchmarks/retention/collector-trace-buffer.h").read_bytes()
    if fast_edges:
        content = replace_once(
            content,
            b"#define BN_TRACE_CAPACITY 2097152u",
            b"#define BN_TRACE_CAPACITY 4194304u",
        )
    unwind_path = paths[2].parent / "BNCollectorUnwind.h"
    unwind_content = (
        Path("benchmarks/retention/collector-unwind.h").read_bytes() if unwind else None
    )
    if parent_stacks:
        unwind_content += (
            b"\n" + Path("benchmarks/retention/collector-parent-unwind.h").read_bytes()
        )
    if unwind and unwind_path.exists():
        raise ValueError("Unwind trace header already exists")
    plan = {
        "originalSha256": list(map(sha, original)),
        "instrumentedSha256": list(map(sha, adjusted)),
        "headerSha256": sha(content),
        "eventKinds": list(range(1, 18)) + [21]
        if fast_edges
        else list(range(1, 21))
        if parent_stacks
        else list(range(1, 18))
        if root_callers
        else [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]
        if weak_refs
        else [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]
        if unwind
        else [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        if clear_range
        else [1, 2, 3, 4, 5, 6, 7, 8]
        if scan_origin
        else [1, 2, 3, 4, 5]
        if scan_slots
        else [1, 2, 3]
        if normal_edges
        else [1, 2],
        "conservativeHeaderSha256": sha(declaration)
        if declaration is not None
        else None,
        "machineStackSha256": sha(machine) if machine is not None else None,
        "unwindHeaderSha256": sha(unwind_content)
        if unwind_content is not None
        else None,
        "compiledSlots": compiled_unwind,
        **(
            {
                "fastOriginalSha256": sha(fast_original),
                "fastInstrumentedSha256": sha(fast_adjusted),
            }
            if fast_edges
            else {}
        ),
        **(
            {
                "weakRefOriginalSha256": sha(weak_original),
                "weakRefInstrumentedSha256": sha(weak_adjusted),
            }
            if weak_refs
            else {}
        ),
        "scope": "Opt-in diagnostic runtime; eventKinds lists recorded collector paths around explicit Bun.gc. Concurrent VMs and uninstrumented paths are not attributed; missing events never prove absence and overflow invalidates the trace.",
    }
    # The checkout is ephemeral; fail on any mismatch before changing any file.
    for path, data in zip(paths, adjusted, strict=True):
        path.write_bytes(data)
    if weak_refs:
        weak_path.write_bytes(weak_adjusted)
    if fast_edges:
        fast_path.write_bytes(fast_adjusted)
    if declaration is not None:
        declaration_path.write_bytes(declaration)
    if machine is not None:
        machine_path.write_bytes(machine)
    header.write_bytes(content)
    if unwind_content is not None:
        unwind_path.write_bytes(unwind_content)
    manifest.write_text(json.dumps(plan, indent=2) + "\n")


if __name__ == "__main__":
    main()
