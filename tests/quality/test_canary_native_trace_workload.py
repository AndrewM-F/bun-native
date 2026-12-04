"""The trace experiment preserves the workload's final retention assertion."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "canary_trace_workload",
    ROOT / "benchmarks/retention/canary-native-trace-workload.py",
)
WORKLOAD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(WORKLOAD)


class CanaryTraceWorkloadTest(unittest.TestCase):
    def test_both_variants_preserve_assertion_and_mark_collection_phases(self):
        source = (ROOT / "benchmarks/solid/workload.ts").read_text(encoding="utf-8")
        for omit in (False, True):
            with self.subTest(omit=omit):
                result = WORKLOAD.prepare(source, omit)
                self.assertIn("assert.equal(stillReachable.length, 0", result)
                self.assertEqual(
                    result.count("markGcPhase('first retention checkpoint')"), 1
                )
                self.assertEqual("const firstReachable: number[] = []" in result, omit)
        with self.assertRaises(ValueError):
            WORKLOAD.prepare("unexpected source", False)


if __name__ == "__main__":
    unittest.main()
