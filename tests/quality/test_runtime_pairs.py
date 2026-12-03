"""A runtime comparison is valid only with every mode and positive control."""

import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "runtime_pairs", ROOT / "benchmarks/retention/runtime-pairs.py"
)
assert SPEC and SPEC.loader
PAIRS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PAIRS)


class RuntimePairsTests(unittest.TestCase):
    def test_aot_trace_requires_tracing_and_disallows_development_preload(self):
        for options in (
            ["--collector-aot"],
            ["--collector-aot", "--collector-trace", "--development-controls-only"],
            ["--collector-aot", "--collector-trace", "--collector-stack-limits"],
        ):
            with (
                self.subTest(options=options),
                patch(
                    "sys.argv",
                    ["runtime-pairs", "peer", "baseline", "candidate", "out", *options],
                ),
                self.assertRaises(ValueError),
            ):
                PAIRS.main()

    def test_root_callers_require_weakref_trace(self):
        options = [
            "--collector-trace",
            "--collector-aot",
            "--collector-normal-edges",
            "--collector-scan-slots",
            "--collector-scan-origins",
            "--collector-clear-bounds",
            "--collector-unwind",
            "--collector-root-callers",
        ]
        with (
            patch(
                "sys.argv",
                ["runtime-pairs", "peer", "baseline", "candidate", "out", *options],
            ),
            self.assertRaisesRegex(
                ValueError, "Root caller tracing requires WeakRef tracing"
            ),
        ):
            PAIRS.main()

    def test_parent_stacks_require_root_caller_trace(self):
        options = [
            "--collector-trace",
            "--collector-aot",
            "--collector-normal-edges",
            "--collector-scan-slots",
            "--collector-scan-origins",
            "--collector-clear-bounds",
            "--collector-unwind",
            "--collector-weakrefs",
            "--collector-parent-stacks",
        ]
        with (
            patch(
                "sys.argv",
                ["runtime-pairs", "peer", "baseline", "candidate", "out", *options],
            ),
            self.assertRaisesRegex(
                ValueError, "Parent stack tracing requires root caller tracing"
            ),
        ):
            PAIRS.main()

    def test_fast_edges_require_root_caller_trace(self):
        options = [
            "--collector-trace",
            "--collector-aot",
            "--collector-normal-edges",
            "--collector-scan-slots",
            "--collector-scan-origins",
            "--collector-clear-bounds",
            "--collector-unwind",
            "--collector-weakrefs",
            "--collector-fast-edges",
        ]
        with (
            patch(
                "sys.argv",
                ["runtime-pairs", "peer", "baseline", "candidate", "out", *options],
            ),
            self.assertRaisesRegex(
                ValueError, "Fast edge tracing requires root caller tracing"
            ),
        ):
            PAIRS.main()

    def test_aot_reference_override_is_explicit_and_not_inherited(self):
        inherited = {
            "CONTROL_AOT_REFERENCE_COMPILER": "unexpected",
            "CONTROL_AOT_EXPECT_JIT_PRESENT": "1",
            "KEEP": "yes",
        }
        normal = PAIRS.control_environment(inherited, "pinned")
        self.assertNotIn("CONTROL_AOT_REFERENCE_COMPILER", normal)
        self.assertNotIn("CONTROL_AOT_EXPECT_JIT_PRESENT", normal)
        diagnostic = PAIRS.control_environment(inherited, "pinned", jit_present=True)
        self.assertEqual(diagnostic["CONTROL_AOT_EXPECT_JIT_PRESENT"], "1")
        self.assertEqual(normal["KEEP"], "yes")
        self.assertEqual(normal["CONTROL_EXPECTED_REVISION"], "pinned")
        development = PAIRS.control_environment(inherited, "pinned", "distributed")
        self.assertEqual(development["CONTROL_AOT_REFERENCE_COMPILER"], "distributed")

    def test_requires_each_valid_control_in_both_execution_modes(self):
        records = [
            {
                "variant": variant,
                "valid": True,
                "records": [
                    {"mode": "development", "valid": True},
                    {"mode": "aot", "valid": True},
                ],
            }
            for variant in ("baseline", "clear", "pin")
        ]
        self.assertTrue(PAIRS.observations_valid(records))
        records[2]["valid"] = False
        self.assertFalse(PAIRS.observations_valid(records))
        records[2]["valid"] = True
        records[2]["records"][0]["valid"] = False
        self.assertFalse(PAIRS.observations_valid(records))
        records[2]["records"][0]["valid"] = True
        records[1]["records"] = [
            {"mode": "development", "valid": True},
            {"mode": "development", "valid": True},
        ]
        self.assertFalse(PAIRS.observations_valid(records))
        self.assertFalse(PAIRS.observations_valid([None, None, None]))

    def test_first_observation_requires_both_pinned_controls(self):
        records = [
            {
                "variant": variant,
                "valid": True,
                "records": [
                    {"mode": "development", "valid": True},
                    {"mode": "aot", "valid": True},
                ],
            }
            for variant in ("baseline", "omit-first", "pin-baseline", "pin-omit-first")
        ]
        self.assertTrue(PAIRS.observations_valid(records, "first-observation"))
        self.assertFalse(PAIRS.observations_valid(records[:-1], "first-observation"))
        self.assertFalse(PAIRS.observations_valid(records, "unknown"))


if __name__ == "__main__":
    unittest.main()
