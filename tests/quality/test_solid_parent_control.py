"""The parent cleanup experiment must only alter its pinned renderer source."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "solid_parent_control", ROOT / "benchmarks/retention/solid-parent-control.py"
)
CONTROL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTROL)


class SolidParentControlTests(unittest.TestCase):
    def test_only_the_pinned_cleanup_is_changed(self):
        data = (ROOT / "packages/renderer/src/root.ts").read_bytes()
        modified = CONTROL.transform(data)
        self.assertEqual(modified.replace(CONTROL.AFTER, CONTROL.BEFORE), data)
        with self.assertRaises(ValueError):
            CONTROL.transform(data + b"\n")


if __name__ == "__main__":
    unittest.main()
