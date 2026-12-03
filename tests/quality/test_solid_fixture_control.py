"""The fixture control must preserve its original WeakRef probes."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "solid_fixture_control", ROOT / "benchmarks/retention/solid-fixture-control.py"
)
CONTROL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTROL)


class SolidFixtureControlTests(unittest.TestCase):
    def test_fixture_control_preserves_probe_creation(self):
        data = (ROOT / "benchmarks/solid/reactive.tsx").read_bytes()
        modified = CONTROL.transform(data)
        for before, after in reversed(CONTROL.CHANGES):
            modified = modified.replace(after, before)
        self.assertEqual(modified, data)
        self.assertIn(
            b"probes: [new WeakRef(view), new WeakRef(content), new WeakRef(listener)]",
            CONTROL.transform(data),
        )
        with self.assertRaises(ValueError):
            CONTROL.transform(data + b"\n")


if __name__ == "__main__":
    unittest.main()
