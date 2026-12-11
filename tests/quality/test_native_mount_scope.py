"""Keep costly mount jobs scoped and same-source controls honest."""

import importlib.util
import unittest
from pathlib import Path

path = Path(__file__).resolve().parents[2] / "benchmarks/renderer/native-mount-scope.py"
spec = importlib.util.spec_from_file_location("native_mount_scope", path)
assert spec and spec.loader
scope = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scope)


class NativeMountScopeTests(unittest.TestCase):
    def test_selects_actual_measurement_scope(self):
        self.assertEqual(scope.scope(set()), "skip")
        self.assertEqual(scope.scope({"benchmarks/renderer/README.md"}), "skip")
        self.assertEqual(
            scope.scope({"benchmarks/renderer/native-mount-pairs.py"}), "aa"
        )
        self.assertEqual(scope.scope({"native/protocol/src/tree.rs"}), "ab")
        self.assertEqual(
            scope.scope(
                {"native/protocol/src/tree.rs", "benchmarks/renderer/native-mount.ts"}
            ),
            "ab",
        )

    def test_rejects_unrelated_or_hidden_production_changes(self):
        with self.assertRaises(ValueError):
            scope.scope({"benchmarks/renderer/native-mount.ts", "Cargo.lock"})


if __name__ == "__main__":
    unittest.main()
