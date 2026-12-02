"""The ReFS diagnostic alters exactly the intended upstream branch."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "refs_fallback_control", ROOT / "benchmarks/retention/instrument-refs-fallback.py"
)
assert SPEC and SPEC.loader
CONTROL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTROL)


class RefsFallbackControlTests(unittest.TestCase):
    def test_single_guard_is_replaced_and_drift_is_rejected(self):
        original = b"before\n" + CONTROL.BEFORE + b"\nafter\n"
        self.assertEqual(
            CONTROL.transform(original), b"before\n" + CONTROL.AFTER + b"\nafter\n"
        )
        for invalid in (b"missing", original + CONTROL.BEFORE):
            with self.assertRaises(ValueError):
                CONTROL.transform(invalid)

    def test_readonly_recovery_requires_one_legacy_boundary(self):
        original = b"before\n" + CONTROL.BEFORE + b"\n" + CONTROL.LOG_MARKER
        adjusted = CONTROL.transform(original, readonly=True)
        self.assertIn(b"ReOpenFile(tmp_handle", adjusted)
        self.assertIn(b"GetFileInformationByHandle(attributes_handle", adjusted)
        self.assertIn(b"FILE_ATTRIBUTE_READONLY", adjusted)
        self.assertEqual(adjusted.count(CONTROL.LOG_MARKER), 1)
        for invalid in (CONTROL.BEFORE, original + CONTROL.LOG_MARKER):
            with self.assertRaises(ValueError):
                CONTROL.transform(invalid, readonly=True)


if __name__ == "__main__":
    unittest.main()
