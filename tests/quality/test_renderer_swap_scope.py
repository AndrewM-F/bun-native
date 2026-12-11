import importlib.util
import unittest
from pathlib import Path

path = Path(__file__).resolve().parents[2] / "benchmarks/renderer/swap-scope.py"
spec = importlib.util.spec_from_file_location("swap_scope", path)
scope = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scope)


class SwapScopeTests(unittest.TestCase):
    def test_workflow_or_dependency_only_is_not_a_renderer_comparison(self):
        self.assertFalse(
            scope.affects_measurement(
                [".github/workflows/renderer-swap-pairs.yml", "Cargo.lock"]
            )
        )
        self.assertFalse(scope.affects_measurement([]))

    def test_every_measured_source_requires_a_comparison(self):
        for path in scope.MEASURED_PATHS:
            with self.subTest(path=path):
                self.assertTrue(scope.affects_measurement(["Cargo.lock", path]))


if __name__ == "__main__":
    unittest.main()
