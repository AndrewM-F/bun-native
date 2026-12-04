"""The late AX diagnostic never changes the original failing assertion."""

import importlib.util
import unittest
from pathlib import Path

SOURCE = (
    Path(__file__).resolve().parents[2]
    / "benchmarks/retention/native-accessibility-frame.py"
)
SPEC = importlib.util.spec_from_file_location("accessibility_frame", SOURCE)
CONTROL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTROL)


class NativeAccessibilityFrameTest(unittest.TestCase):
    def test_late_check_runs_only_after_the_original_assertion_and_rethrows(self):
        result = CONTROL.transform(CONTROL.BEFORE)
        self.assertIn(CONTROL.BEFORE.strip().splitlines()[0].strip(), result)
        self.assertIn("throw original", result)
        self.assertIn("late-divider-diagnostic", result)
        with self.assertRaises(ValueError):
            CONTROL.transform(CONTROL.BEFORE * 2)


if __name__ == "__main__":
    unittest.main()
