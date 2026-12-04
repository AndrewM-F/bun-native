"""The native observation experiment changes only its stated controls."""

import importlib.util
import unittest
from pathlib import Path

SOURCE = (
    Path(__file__).resolve().parents[2]
    / "benchmarks/retention/native-first-observation.py"
)
SPEC = importlib.util.spec_from_file_location("first_observation", SOURCE)
CONTROL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTROL)


class NativeFirstObservationTest(unittest.TestCase):
    def test_omits_only_first_dereference_and_keeps_original_assertion(self):
        source = (
            "      const firstReachable = probes.flatMap((probe, index) =>\n"
            "        probe.deref() === undefined ? [] : [index]\n"
            "      )\n"
            "assert.equal(stillReachable.length, 0)\n"
        )
        result = CONTROL.omit_first(source)
        self.assertIn("const firstReachable: number[] = []", result)
        self.assertIn("assert.equal(stillReachable.length, 0)", result)
        with self.assertRaises(ValueError):
            CONTROL.omit_first(source + source)

    def test_empty_iteration_retains_iteration_without_dereferencing(self):
        source = (
            "      const firstReachable = probes.flatMap((probe, index) =>\n"
            "        probe.deref() === undefined ? [] : [index]\n"
            "      )\n"
            "assert.equal(stillReachable.length, 0)\n"
        )
        result = CONTROL.empty_iteration(source)
        self.assertIn("probes.flatMap(() => [])", result)
        self.assertNotIn("probe.deref()", result)
        self.assertIn("assert.equal(stillReachable.length, 0)", result)
        with self.assertRaises(ValueError):
            CONTROL.empty_iteration(source + source)

    def test_positive_control_pins_only_the_listener(self):
        source = "  if (!content.current) throw new Error('React content ref was not attached at native readiness')\n"
        result = CONTROL.pin_listener(source)
        self.assertIn("__retentionControlPin = listener", result)
        with self.assertRaises(ValueError):
            CONTROL.pin_listener("unrelated source")


if __name__ == "__main__":
    unittest.main()
