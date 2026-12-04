"""The native observation experiment changes only its stated controls."""

import importlib.util
import subprocess
import sys
import tempfile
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
    def test_times_only_first_retention_collection(self):
        source = (
            "      Bun.gc(true)\n"
            "      const firstReachable = probes.flatMap((probe, index) => [])\n"
            "      assert.equal(stillReachable.length, 0)\n"
        )
        result = CONTROL.time_first_gc(source)
        self.assertEqual(result.count("Bun.gc(true)"), 1)
        self.assertIn("firstRetentionGcMs", result)
        self.assertIn("assert.equal(stillReachable.length, 0)", result)
        with self.assertRaises(ValueError):
            CONTROL.time_first_gc(source + source)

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

    def test_empty_iteration_cli_dispatch(self):
        source = (
            "      const firstReachable = probes.flatMap((probe, index) =>\n"
            "        probe.deref() === undefined ? [] : [index]\n"
            "      )\n"
        )
        with tempfile.TemporaryDirectory() as root:
            src = Path(root) / "input.ts"
            dst = Path(root) / "output.ts"
            src.write_text(source, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SOURCE), "empty-iteration", str(src), str(dst)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("probes.flatMap(() => [])", dst.read_text(encoding="utf-8"))

    def test_additional_controls_dispatch_and_keep_final_assertion(self):
        source = (
            "      const firstReachable = probes.flatMap((probe, index) =>\n"
            "        probe.deref() === undefined ? [] : [index]\n"
            "      )\n"
            "assert.equal(stillReachable.length, 0)\n"
        )
        with tempfile.TemporaryDirectory() as root:
            src = Path(root) / "input.ts"
            dst = Path(root) / "output.ts"
            src.write_text(source, encoding="utf-8")
            for mode, expression in (
                ("visit-only", "probes.forEach"),
                ("allocate-only", "Array.from"),
            ):
                with self.subTest(mode=mode):
                    subprocess.run(
                        [sys.executable, str(SOURCE), mode, str(src), str(dst)],
                        check=True,
                    )
                    result = dst.read_text(encoding="utf-8")
                    self.assertIn(expression, result)
                    self.assertNotIn("probe.deref()", result)
                    self.assertIn("assert.equal(stillReachable.length, 0)", result)

    def test_solid_positive_control_pins_the_render_root(self):
        source = "  await view.ready\n  return { value: 1 }\n"
        result = CONTROL.pin_solid_root(source)
        self.assertIn("__retentionControlPin = view", result)
        with self.assertRaises(ValueError):
            CONTROL.pin_solid_root(source + source)

    def test_positive_control_pins_only_the_listener(self):
        source = "  if (!content.current) throw new Error('React content ref was not attached at native readiness')\n"
        result = CONTROL.pin_listener(source)
        self.assertIn("__retentionControlPin = listener", result)
        with self.assertRaises(ValueError):
            CONTROL.pin_listener("unrelated source")


if __name__ == "__main__":
    unittest.main()
