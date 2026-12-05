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
        invalid = [
            valid[:-1],
            h.pack(b"BNGCTRC1", 1, r.size, 7, 4, 3) + valid[h.size :],
            h.pack(b"BNGCTRC1", 1, r.size, 7, 1, 1) + r.pack(1, 2, 22, 0),
            h.pack(b"BNGCTRC1", 1, r.size, 7, 1, 1) + r.pack(1, 2, 99, 0),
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
            write(records[:-1])
            with self.assertRaises(ValueError):
                control.inspect_collector_traces(
                    Path(temp), jit_plan_markers=True, **options
                )
            with self.assertRaises(ValueError):
                control.inspect_collector_traces(Path(temp), jit_plan_markers=True)


if __name__ == "__main__":
    unittest.main()
