"""Bounded collector trace contracts; no runtime or collector claim."""

import importlib.util
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "instrument_collector", ROOT / "benchmarks/retention/instrument-collector.py"
)
INSTRUMENT = importlib.util.module_from_spec(spec)
spec.loader.exec_module(INSTRUMENT)


class CollectorTraceTests(unittest.TestCase):
    def test_weakref_trace_records_both_version_states_without_changing_the_mark(self):
        source = (
            b'#include "JSCInlines.h"\n'
            b"    if (thisObject->vm().currentWeakRefVersion() == thisObject->m_lastAccessVersion) {\n"
            b"        ASSERT(thisObject->m_value);\n"
            b"        visitor.append(thisObject->m_value);\n"
            b"    }\n"
        )
        result = INSTRUMENT.transform_weak_refs(source)
        self.assertIn(b"bnWeakRefCurrent ? 14 : 15", result)
        self.assertEqual(result.count(b"visitor.append(thisObject->m_value);"), 1)
        self.assertIn(b"if (bnWeakRefCurrent)", result)
        with self.assertRaises(ValueError):
            INSTRUMENT.transform_weak_refs(
                source.replace(b"m_lastAccessVersion", b"changed")
            )

    def test_null_parent_caller_trace_preserves_append_events(self):
        source = (
            b"    if (cell) BNCollectorTraceRecord(2, m_currentCell, cell);\n"
            b"    if (cell) BNCollectorTraceRecord(3, m_currentCell, cell);\n"
        )
        result = INSTRUMENT.transform_null_parent_callers(source)
        for event in (b"2", b"3"):
            self.assertIn(
                b"BNCollectorTraceRecord(" + event + b", m_currentCell, cell)", result
            )
        for event in (b"16", b"17"):
            self.assertIn(
                b"if (cell && !m_currentCell) BNCollectorTraceRecord("
                + event
                + b", __builtin_return_address(0), cell)",
                result,
            )
        with self.assertRaises(ValueError):
            INSTRUMENT.transform_null_parent_callers(source.replace(b"(3,", b"(4,"))

    def test_parent_stack_hook_only_follows_null_parent_events(self):
        roots = b'extern "C" void BNCollectorTraceRecord(uint32_t kind, const void* source, const void* target) { BNTrace::record(kind, source, target); }\n'
        visitor = (
            b'extern "C" void BNCollectorTraceRecord(uint32_t, const void*, const void*);\n'
            + b"".join(
                f"    if (cell && !m_currentCell) BNCollectorTraceRecord({kind}, __builtin_return_address(0), cell);\n".encode()
                for kind in (16, 17)
            )
        )
        traced_roots, traced_visitor = INSTRUMENT.transform_parent_stacks(
            roots, visitor
        )
        self.assertIn(b"BNCollectorTraceActive()", traced_roots)
        self.assertEqual(
            traced_visitor.count(
                b"if (cell && !m_currentCell) BNCollectorTraceParentStack(cell);"
            ),
            2,
        )
        with self.assertRaises(ValueError):
            INSTRUMENT.transform_parent_stacks(roots, visitor.replace(b"(17,", b"(18,"))

    def test_fast_edges_include_normal_and_precise_cells(self):
        source = (
            b"WTF_ALLOW_UNSAFE_BUFFER_USAGE_BEGIN\n"
            + b"ALWAYS_INLINE void FastMarkAppender::appendCell(JSCell* cell)\n{\n" * 2
            + b"    if (cell->isPreciseAllocation()) [[unlikely]] {\n        m_cursor.store();\n        appendOutOfLine(m_visitor, cell);\n"
            + b"        appendOutOfLine(m_visitor, value.asCell());\n"
        )
        traced = INSTRUMENT.transform_fast_edges(source)
        self.assertEqual(
            traced.count(b"BNCollectorTraceRecord(21, m_currentCell, cell);"), 3
        )
        self.assertIn(
            b"BNCollectorTraceRecord(21, m_currentCell, value.asCell());", traced
        )
        self.assertLess(
            traced.index(b"BNCollectorTraceRecord(21, m_currentCell, value.asCell());"),
            traced.index(b"appendOutOfLine(m_visitor, value.asCell());"),
        )
        with self.assertRaises(ValueError):
            INSTRUMENT.transform_fast_edges(
                source.replace(b"value.asCell()", b"missing")
            )

    def test_compiled_slots_track_narrow_words_and_frame_fields(self):
        # Reduced call-site shape from pinned WebKit ConservativeRoots.cpp.
        pointer = b"genericAddPointer<false>(pointer, markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook);"
        direct = b"genericAddPointer<lookForWasmCallees>(*it, markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook);"
        source = (
            b"\n".join(
                (
                    b"void ConservativeRoots::genericAddSpanOfCompiledProcess(void* begin, void* end, MarkHook& markHook)",
                    b"    RELEASE_ASSERT(isPointerAligned(end));",
                    b"const MarkedBlockCage::Indices& indices, uint32_t word) ALWAYS_INLINE_LAMBDA",
                    pointer,
                    pointer,
                    b"auto addNarrowReference = [&](uint32_t word) ALWAYS_INLINE_LAMBDA",
                    b"addNarrowReferenceAmong(narrow, word);",
                    b"auto addNarrowReferencesInHalves = [&](uint64_t word) ALWAYS_INLINE_LAMBDA",
                    b"addNarrowReference(static_cast<uint32_t>(word));",
                    b"addNarrowReference(static_cast<uint32_t>(word >> 32));",
                    b"auto addNarrowReferences = [&](char* bits) ALWAYS_INLINE_LAMBDA",
                    b"addNarrowReferencesInHalves(word);",
                    b"genericAddPointer<false>(std::bit_cast<char*>(static_cast<uintptr_t>(narrow.base + word)), markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook);",
                    b"genericAddPointer<false>(std::bit_cast<char*>(structure), markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook);",
                    b"addNarrowReferenceAmong(m_narrowReferencesInFrameCells, *reinterpret_cast<uint32_t*>(reinterpret_cast<char*>(header) + offset));",
                    b"addNarrowReferencesInHalves(addressableHalvesForConservativeScan(it));",
                    b"addNarrowReferencesInHalves(addressableHalvesForConservativeScan(it));",
                    b"addNarrowReferences(*it);",
                    b"addNarrowReferences(*it);",
                    direct,
                    direct,
                    direct,
                    b"void ConservativeRoots::genericAddSpan(void* begin, void* end, MarkHook& markHook)",
                )
            )
            + b"\n"
        )
        result = INSTRUMENT.transform_compiled_slots(source)
        self.assertEqual(result.count(b"markHook, it);"), 3)
        self.assertEqual(result.count(b"markHook, bnSlot);"), 3)
        self.assertIn(b"markHook, header);", result)
        self.assertIn(b"reinterpret_cast<char*>(header) + offset);", result)
        self.assertIn(b"BNCollectorTraceRecord(5, begin, end);", result)
        with self.assertRaises(ValueError):
            INSTRUMENT.transform_compiled_slots(source.replace(direct, b"missing", 1))

    def test_all_expected_collector_hooks_are_installed(self):
        roots = (
            b'#include "ConservativeRoots.h"\n'
            b"        if (isJSCellKind(cellKind))\n"
            b"            markHook.markKnownJSCell(static_cast<JSCell*>(p));\n"
        )
        visitor = (
            b"WTF_ALLOW_UNSAFE_BUFFER_USAGE_BEGIN\n"
            b"ALWAYS_INLINE void SlotVisitor::appendUnbarriered(JSCell* cell)\n{\n"
            b"ALWAYS_INLINE void SlotVisitor::appendHiddenUnbarriered(JSCell* cell)\n{\n"
        )
        bindings = (
            b"size_t JSC__VM__runGC(JSC::VM* vm, bool sync)\n{\n"
            b"    JSC::JSLockHolder lock(vm);\n"
            b"    return vm->heap.sizeAfterLastFullCollection();\n}\n"
        )
        updated_roots, updated_visitor, updated_bindings = INSTRUMENT.transform(
            roots, visitor, bindings
        )
        self.assertIn(b"BNCollectorTraceRecord(1, pointer, p)", updated_roots)
        self.assertIn(
            b"BNCollectorTraceRecord(2, m_currentCell, cell)", updated_visitor
        )
        self.assertNotIn(b"BNCollectorTraceRecord(3,", updated_visitor)
        _, normal_visitor, _ = INSTRUMENT.transform(
            roots, visitor, bindings, normal_edges=True
        )
        self.assertIn(b"BNCollectorTraceRecord(3, m_currentCell, cell)", normal_visitor)
        with self.assertRaises(ValueError):
            INSTRUMENT.transform(
                roots,
                visitor.replace(b"appendUnbarriered", b"missing"),
                bindings,
                normal_edges=True,
            )
        self.assertLess(
            updated_bindings.index(
                b"BNCollectorTraceBegin();\n", updated_bindings.index(b"lock(vm)")
            ),
            updated_bindings.index(b"BNCollectorTraceEnd(bnTraceEpoch)"),
        )
        with self.assertRaises(ValueError):
            INSTRUMENT.transform(updated_roots, visitor, bindings)

    def test_modern_slot_trace_preserves_array_pointer_untagging(self):
        call = b"genericAddPointer<lookForWasmCallees>(*it, markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook);"
        roots = (
            b'#include "ConservativeRoots.h"\n'
            b"TinyBloomFilter<uintptr_t> boxedWasmCalleeFilter, MarkHook& markHook)\n{\n    pointer = removeArrayPtrTag(pointer);\n"
            b"        if (isJSCellKind(cellKind))\n            markHook.markKnownJSCell(static_cast<JSCell*>(p));\n"
            b"void ConservativeRoots::genericAddSpan(void* begin, void* end, MarkHook& markHook)\n"
            b"    RELEASE_ASSERT(isPointerAligned(end));\n"
            + call
            + b"\n"
            + call
            + b"\n"
        )
        visitor = (
            b"WTF_ALLOW_UNSAFE_BUFFER_USAGE_BEGIN\n"
            b"ALWAYS_INLINE void SlotVisitor::appendUnbarriered(JSCell* cell)\n{\n"
            b"ALWAYS_INLINE void SlotVisitor::appendHiddenUnbarriered(JSCell* cell)\n{\n"
        )
        bindings = (
            b"size_t JSC__VM__runGC(JSC::VM* vm, bool sync)\n{\n"
            b"    JSC::JSLockHolder lock(vm);\n"
            b"    return vm->heap.sizeAfterLastFullCollection();\n}\n"
        )
        result, _, _ = INSTRUMENT.transform(
            roots, visitor, bindings, normal_edges=True, scan_slots=True, modern=True
        )
        self.assertEqual(result.count(b"pointer = removeArrayPtrTag(pointer);"), 1)
        self.assertEqual(result.count(b"markHook, it);"), 2)
        self.assertIn(b"BNCollectorTraceRecord(4, bnSlot, p)", result)
        with self.assertRaises(ValueError):
            INSTRUMENT.transform(
                roots.replace(b"removeArrayPtrTag", b"different"),
                visitor,
                bindings,
                normal_edges=True,
                scan_slots=True,
                modern=True,
            )

    def test_missing_source_marker_fails_closed(self):
        with self.assertRaises(ValueError):
            INSTRUMENT.transform(b"wrong", b"wrong", b"wrong")
        with self.assertRaises(ValueError):
            INSTRUMENT.replace_once(b"abcabc", b"abc", b"x")

    def test_slot_trace_only_instruments_development_scan_loops(self):
        call = b"genericAddPointer<lookForWasmCallees>(*it, markingVersion, newlyAllocatedVersion, jsGCFilter, boxedWasmCalleeFilter, markHook);"
        roots = (
            b'#include "ConservativeRoots.h"\n'
            b"TinyBloomFilter<uintptr_t> boxedWasmCalleeFilter, MarkHook& markHook)\n{\n    ASSERT(m_heap.worldIsStopped());\n"
            b"        if (isJSCellKind(cellKind))\n            markHook.markKnownJSCell(static_cast<JSCell*>(p));\n"
            + call
            + b"\nvoid ConservativeRoots::genericAddSpan(void* begin, void* end, MarkHook& markHook)\n"
            b"    RELEASE_ASSERT(isPointerAligned(end));\n"
            + call
            + b"\n"
            + call
            + b"\n"
        )
        visitor = (
            b"WTF_ALLOW_UNSAFE_BUFFER_USAGE_BEGIN\n"
            b"ALWAYS_INLINE void SlotVisitor::appendUnbarriered(JSCell* cell)\n{\n"
            b"ALWAYS_INLINE void SlotVisitor::appendHiddenUnbarriered(JSCell* cell)\n{\n"
        )
        bindings = (
            b"size_t JSC__VM__runGC(JSC::VM* vm, bool sync)\n{\n"
            b"    JSC::JSLockHolder lock(vm);\n"
            b"    return vm->heap.sizeAfterLastFullCollection();\n}\n"
        )
        adjusted, _, _ = INSTRUMENT.transform(
            roots, visitor, bindings, normal_edges=True, scan_slots=True
        )
        self.assertEqual(adjusted.count(b"markHook, it);"), 2)
        self.assertEqual(adjusted.count(call), 1)
        self.assertIn(b"BNCollectorTraceRecord(4, bnSlot, p)", adjusted)
        self.assertIn(b"BNCollectorTraceRecord(5, begin, end)", adjusted)
        with self.assertRaises(ValueError):
            INSTRUMENT.transform(roots, visitor, bindings, scan_slots=True)

    def test_machine_scan_origins_require_each_pinned_call_site(self):
        source = (
            b"WTF_ALLOW_UNSAFE_BUFFER_USAGE_BEGIN\n"
            b"    conservativeRoots.add(conductingMutatorState.stackTop, conductingMutatorState.stackOrigin, jitStubRoutines, codeBlocks);\n"
            b"        conservativeRoots.add(registersBegin, registersEnd, jitStubRoutines, codeBlocks);\n"
            b"    conservativeRoots.add(buffer, static_cast<char*>(buffer) + size, jitStubRoutines, codeBlocks);\n"
        )
        transformed = INSTRUMENT.transform_machine(source)
        for kind in (6, 7, 8):
            self.assertIn(f"BNCollectorTraceRecord({kind},".encode(), transformed)
        with self.assertRaises(ValueError):
            INSTRUMENT.transform_machine(transformed)

    def test_clear_bounds_adds_only_markers_and_preserves_zeroing(self):
        source = (
            b"static NEVER_INLINE SUPPRESS_ASAN void clearStackBelowCaller()\n"
            b"    for (size_t i = 0; i < size; ++i)\n        dead[i] = 0;\n"
            b"    const uint64_t bnTraceEpoch = BNCollectorTraceBegin();\n"
        )
        transformed = INSTRUMENT.transform_clear_bounds(source)
        self.assertIn(b"dead[i] = 0;\n    BNCollectorTraceRecord(9,", transformed)
        self.assertIn(
            b"BNCollectorTraceRecord(10, &bnTraceEpoch, &bnTraceEpoch + 1)", transformed
        )
        with self.assertRaises(ValueError):
            INSTRUMENT.transform_clear_bounds(transformed)

    def test_unwind_trace_is_limited_to_both_collection_paths(self):
        source = b'#include "root.h"\n        clearStackBelowCaller();\n        clearStackBelowCaller();\n'
        result = INSTRUMENT.transform_unwind(source)
        self.assertIn(b'#include "BNCollectorUnwind.h"', result)
        self.assertEqual(result.count(b"BNCollectorTraceFrames();"), 2)
        cleared = INSTRUMENT.transform_unwind(source, clear_after=True)
        self.assertEqual(
            cleared.count(
                b"BNCollectorTraceFrames();\n        clearStackBelowCaller();"
            ),
            2,
        )
        self.assertEqual(cleared.count(b"clearStackBelowCaller();"), 4)
        with self.assertRaises(ValueError):
            INSTRUMENT.transform_unwind(
                source.replace(b"clearStackBelowCaller();", b"missing();", 1)
            )

    @unittest.skipIf(
        os.name == "nt" or not shutil.which("clang++"),
        "requires clang++ and POSIX environment",
    )
    def test_concurrent_buffer_records_overflow_and_resets(self):
        source = r"""
#define BN_TRACE_CAPACITY 64
#include "collector-trace-buffer.h"
#include <cassert>
#include <thread>
#include <vector>
int main(int argc, char** argv) {
 assert(argc == 2);
 unsetenv("BN_COLLECTOR_TRACE_DIR"); assert(BNTrace::begin() == 0);
 setenv("BN_COLLECTOR_TRACE_DIR", argv[1], 1);
 auto epoch = BNTrace::begin(); assert(epoch != 0); assert(BNTrace::begin() == 0);
 std::vector<std::thread> threads;
 for (int t = 0; t < 8; ++t) threads.emplace_back([t] {
  for (int i = 0; i < 20; ++i)
   BNTrace::record(1, reinterpret_cast<void*>(static_cast<uintptr_t>(t + 1)), reinterpret_cast<void*>(static_cast<uintptr_t>(i + 1)));
 });
 for (auto& t : threads) t.join();
 assert(BNTrace::finish(epoch));
 auto next = BNTrace::begin(); assert(next > epoch);
 BNTrace::record(2, reinterpret_cast<void*>(1), reinterpret_cast<void*>(2));
 assert(BNTrace::finish(next)); assert(!BNTrace::finish(next));
}
"""
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            cpp = directory / "test.cpp"
            binary = directory / "test"
            cpp.write_text(source)
            subprocess.run(
                [
                    "clang++",
                    "-std=c++20",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-pthread",
                    "-I",
                    str(ROOT / "benchmarks/retention"),
                    str(cpp),
                    "-o",
                    str(binary),
                ],
                check=True,
                timeout=60,
            )
            subprocess.run([str(binary), str(directory)], check=True, timeout=30)
            traces = sorted(directory.glob("bn-gc-*.bin"))
            self.assertEqual(len(traces), 2)
            headers = []
            for trace in traces:
                data = trace.read_bytes()
                magic, version, stride, epoch, attempted, written = struct.unpack_from(
                    "<8sIIQQQ", data
                )
                self.assertEqual((magic, version, stride), (b"BNGCTRC1", 1, 24))
                self.assertEqual(len(data), 40 + written * stride)
                headers.append((epoch, attempted, written))
            self.assertEqual(headers, [(1, 160, 64), (2, 1, 1)])


if __name__ == "__main__":
    unittest.main()
