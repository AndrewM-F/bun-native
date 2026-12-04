import hashlib
import importlib.util
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[2] / "benchmarks/retention/trace-jit-plan-count.py"
)
SPEC = importlib.util.spec_from_file_location("trace_jit_plan_count", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

SOURCE = b"""#include "JavaScriptCore/VM.h"
    if (sync) {
        vm->heap.deleteAllUnlinkedCodeBlocks(JSC::PreventCollectionAndDeleteAllCode);
        vm->heap.collectNow(JSC::Sync, JSC::CollectionScope::Full);
    }
"""


class PlanCountInstrumentationTests(unittest.TestCase):
    def test_counts_before_and_after_collection(self):
        digest = hashlib.sha256(SOURCE).hexdigest()
        result = MODULE.instrument(SOURCE, digest).decode()
        self.assertLess(
            result.index("bnPlansBefore ="), result.index("deleteAllUnlinkedCodeBlocks")
        )
        self.assertLess(result.index("collectNow"), result.index("BN_JIT_PLAN_COUNTS"))
        self.assertEqual(result.count("BN_JIT_PLAN_COUNTS"), 1)

    def test_rejects_source_or_shape_drift(self):
        with self.assertRaises(ValueError):
            MODULE.instrument(SOURCE)
        changed = SOURCE + SOURCE
        with self.assertRaises(ValueError):
            MODULE.instrument(changed, hashlib.sha256(changed).hexdigest())


if __name__ == "__main__":
    unittest.main()
