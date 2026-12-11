import hashlib
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "benchmarks/retention"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


marker = load("instrument-jit-plan-markers")
analyzer = load("analyze-jit-plan-markers")
SOURCE = b"""#include "DFGCommon.h"
namespace JSC {
bool JITPlan::checkLivenessAndVisitChildren(AbstractSlotVisitor& visitor)
{
    if (!isKnownToBeLiveDuringGC(visitor))
        return false;

    visitor.appendUnbarriered(m_codeBlock);
"""


class JitPlanMarkersTests(unittest.TestCase):
    def test_must_handle_marker_preserves_original_append(self):
        source = b"""#include "DFGPlan.h"\n        if (value)\n            visitor.appendUnbarriered(value.value());\n"""
        result = marker.instrument_must_handle(
            source, hashlib.sha256(source).hexdigest()
        )
        self.assertLess(
            result.index(b"value->isCell()"),
            result.index(b"BNCollectorTraceRecord(24,"),
        )
        self.assertLess(
            result.index(b"BNCollectorTraceRecord(24,"),
            result.index(b"visitor.appendUnbarriered(value.value());"),
        )
        with self.assertRaises(ValueError):
            marker.instrument_must_handle(source)
        with self.assertRaises(ValueError):
            marker.instrument_must_handle(
                source * 2, hashlib.sha256(source * 2).hexdigest()
            )

    def test_conditional_markers_precede_append_after_live_check(self):
        result = marker.instrument(SOURCE, hashlib.sha256(SOURCE).hexdigest())
        self.assertLess(
            result.index(b"return false;"), result.index(b"BNCollectorTraceRecord(22,")
        )
        self.assertLess(
            result.index(b"BNCollectorTraceRecord(23,"),
            result.index(b"visitor.appendUnbarriered"),
        )
        self.assertEqual(result.count(b"BNCollectorTraceRecord(22,"), 1)
        self.assertEqual(result.count(b"BNCollectorTraceRecord(23,"), 1)
        with self.assertRaises(ValueError):
            marker.instrument(SOURCE)
        with self.assertRaises(ValueError):
            marker.instrument(SOURCE * 2, hashlib.sha256(SOURCE * 2).hexdigest())

    def test_trace_is_conditional_and_rejects_invalid_coverage(self):
        h, r = analyzer.HEADER, analyzer.RECORD
        valid = (
            h.pack(b"BNGCTRC1", 1, r.size, 7, 3, 3)
            + r.pack(0x10, 0x30, 22, 0)
            + r.pack(0x20, 0x30, 23, 0)
            + r.pack(0, 0x40, 1, 0)
        )
        result = analyzer.analyze(valid, True)
        self.assertEqual(
            result["blocks"],
            [{"codeBlock": "0x30", "owners": ["0x10"], "plans": ["0x20"]}],
        )
        self.assertIn("not a root", result["kind"])
        with_value = (
            h.pack(b"BNGCTRC1", 1, r.size, 7, 4, 4)
            + valid[h.size :]
            + r.pack(0x20, 0x40, 24, 0)
        )
        self.assertEqual(
            analyzer.analyze(with_value, True)["conditionalValues"],
            [{"plan": "0x20", "value": "0x40"}],
        )
        unmatched = with_value[: -r.size] + r.pack(0x21, 0x40, 24, 0)
        with self.assertRaisesRegex(ValueError, "lacks its plan marker"):
            analyzer.analyze(unmatched, True)
        invalid = [
            valid[:-1],
            h.pack(b"BNGCTRC1", 1, r.size, 7, 4, 3) + valid[h.size :],
            h.pack(b"BNGCTRC1", 1, r.size, 7, 1, 1) + r.pack(1, 2, 22, 0),
            h.pack(b"BNGCTRC1", 1, r.size, 7, 1, 1) + r.pack(1, 2, 99, 0),
            h.pack(b"BNGCTRC1", 1, r.size, 7, 3, 3)
            + r.pack(1, 2, 22, 0)
            + r.pack(1, 2, 22, 0)
            + r.pack(3, 2, 23, 0),
            h.pack(b"BNGCTRC1", 1, r.size, 7, 0, 0),
        ]
        for trace in invalid:
            with self.subTest(trace=trace), self.assertRaises(ValueError):
                analyzer.analyze(trace, True)


class CollectorIntegrationTests(unittest.TestCase):
    def test_opt_in_marker_pairs_do_not_change_root_events(self):
        import struct
        import tempfile

        control = load("headless-adapter-control")
        records = [
            (1, 2, 1),
            (0, 42, 2),
            (1, 2, 3),
            (1, 2, 4),
            (1, 2, 5),
            (1, 2, 6),
            (1, 2, 9),
            (1, 2, 10),
            (1, 2, 12),
            (1, 2, 14),
            (7, 42, 16),
            (1, 2, 21),
            (22, 101, 24),
            (11, 99, 22),
            (22, 99, 23),
        ]
        header = analyzer.HEADER
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "bn-gc-1-1.bin"

            def write(items):
                path.write_bytes(
                    header.pack(b"BNGCTRC1", 1, 24, 1, len(items), len(items))
                    + b"".join(
                        struct.pack("<QQII", source, target, kind, 0)
                        for source, target, kind in items
                    )
                )

            options = {
                "normal_edges": True,
                "scan_slots": True,
                "scan_origins": True,
                "clear_bounds": True,
                "unwind": True,
                "weak_refs": True,
                "root_callers": True,
                "fast_edges": True,
            }
            write(records)
            with self.assertRaises(ValueError):
                control.inspect_collector_traces(Path(temp), **options)
            entry = control.inspect_collector_traces(
                Path(temp), jit_plan_markers=True, **options
            )[0]
            self.assertEqual(
                entry["conditionalJitPlans"],
                [{"codeBlock": "0x63", "owners": ["0xb"], "plans": ["0x16"]}],
            )
            graph = load("analyze-collector-trace").trace_paths(
                path,
                [99, 101],
                scan_slots=True,
                scan_origins=True,
                clear_bounds=True,
                unwind=True,
                weak_refs=True,
                root_callers=True,
                fast_edges=True,
                jit_plan_markers=True,
            )
            self.assertEqual(graph["conditionalJitPlans"][0]["codeBlock"], "0x63")
            self.assertEqual(
                graph["conditionalJitValues"], [{"plan": "0x16", "value": "0x65"}]
            )
            self.assertIsNone(graph["paths"][0]["path"])
            self.assertIsNone(graph["paths"][1]["path"])
            write(records[:-1])
            with self.assertRaises(ValueError):
                control.inspect_collector_traces(
                    Path(temp), jit_plan_markers=True, **options
                )
            with self.assertRaises(ValueError):
                control.inspect_collector_traces(Path(temp), jit_plan_markers=True)


class CheckpointBindingTests(unittest.TestCase):
    def test_positive_plan_marker_is_bound_to_its_collection_epoch(self):
        import json
        import struct
        import tempfile

        pairs = load("native-runtime-pairs")
        labels = [
            "mounted view after 20 warmup updates",
            "view disposed; timing arrays retained",
            "first retention checkpoint",
            "all views disposed; collection after a core queue fence and timer turn; timing/WeakRef instrumentation retained",
        ]
        common = [
            (1, 2, 1),
            (0, 42, 2),
            (1, 2, 3),
            (1, 2, 4),
            (1, 2, 5),
            (1, 2, 6),
            (1, 2, 9),
            (1, 2, 10),
            (1, 2, 12),
            (1, 2, 14),
            (7, 42, 16),
        ]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            names = []
            phases = []
            for epoch, label in enumerate(labels, 1):
                name = f"bn-gc-99-{epoch}.bin"
                names.append(name)
                data = b"".join(struct.pack("<QQII", *item, 0) for item in common)
                (root / name).write_bytes(
                    analyzer.HEADER.pack(
                        b"BNGCTRC1", 1, 24, epoch, len(common), len(common)
                    )
                    + data
                )
                phases.append({"phase": label, "files": names[:]})
            (root / "phases.jsonl").write_text(
                "".join(json.dumps(item) + "\n" for item in phases)
            )
            options = {
                "root_callers": True,
                "fast_edges": True,
                "jit_plan_markers": True,
                "require_jit_marker": True,
            }
            with self.assertRaisesRegex(ValueError, "Positive JIT plan marker"):
                pairs.inspect_native_trace(root, **options)
            marked = common + [(11, 99, 22), (22, 99, 23)]
            data = b"".join(struct.pack("<QQII", *item, 0) for item in marked)
            (root / names[2]).write_bytes(
                analyzer.HEADER.pack(b"BNGCTRC1", 1, 24, 3, len(marked), len(marked))
                + data
            )
            with self.assertRaisesRegex(ValueError, "Positive JIT value marker"):
                pairs.inspect_native_trace(root, **options)
            marked += [(22, 101, 24)]
            data = b"".join(struct.pack("<QQII", *item, 0) for item in marked)
            (root / names[2]).write_bytes(
                analyzer.HEADER.pack(b"BNGCTRC1", 1, 24, 3, len(marked), len(marked))
                + data
            )
            result = pairs.inspect_native_trace(root, **options)
            self.assertEqual(result[2]["epoch"], 3)
            self.assertFalse(result[2]["fastParentObserved"])
            self.assertEqual(result[2]["conditionalJitPlans"][0]["codeBlock"], "0x63")
            self.assertEqual(
                result[2]["conditionalJitValues"], [{"plan": "0x16", "value": "0x65"}]
            )
            self.assertFalse(result[3]["conditionalJitPlans"])


if __name__ == "__main__":
    unittest.main()
