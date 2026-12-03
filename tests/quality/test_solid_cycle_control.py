import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "solid_cycle_control", ROOT / "benchmarks/retention/solid-cycle-control.py"
)
CONTROL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTROL)


class SolidCycleControlTests(unittest.TestCase):
    def test_only_the_explicit_lifecycle_reference_changes(self):
        source = (ROOT / "benchmarks/solid/workload.ts").read_bytes()
        changed = CONTROL.transform(source)
        self.assertIn(b"view = undefined!", changed)
        for before, after in reversed(CONTROL.CHANGES):
            changed = changed.replace(after, before)
        self.assertEqual(changed, source)
        with self.assertRaises(ValueError):
            CONTROL.transform(source + b"\n")
