"""The error-handler experiment must only alter its pinned Solid source."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "solid_error_control", ROOT / "benchmarks/retention/solid-error-control.py"
)
CONTROL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTROL)


class SolidErrorControlTests(unittest.TestCase):
    def test_only_the_pinned_error_handler_is_changed(self):
        data = (ROOT / "packages/solid/src/mount.ts").read_bytes()
        modified = CONTROL.transform(data)
        self.assertEqual(
            modified.replace(CONTROL.AFTER, CONTROL.BEFORE).replace(
                CONTROL.NEW_CALL, CONTROL.OLD_CALL
            ),
            data,
        )
        with self.assertRaises(ValueError):
            CONTROL.transform(data + b"\n")


if __name__ == "__main__":
    unittest.main()
