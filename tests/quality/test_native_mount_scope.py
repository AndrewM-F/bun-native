"""Keep costly mount jobs scoped and same-source controls honest."""

import importlib.util
import subprocess
import sys
import tempfile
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

    def test_manual_control_accepts_unchanged_or_harness_only_source(self):
        self.assertEqual(scope.select_mode(set(), "aa"), "aa")
        self.assertEqual(
            scope.select_mode({"benchmarks/renderer/native-mount-pairs.py"}, "aa"), "aa"
        )
        self.assertEqual(
            scope.select_mode({"benchmarks/renderer/README.md"}, "aa"), "aa"
        )
        with self.assertRaises(ValueError):
            scope.select_mode({"native/protocol/src/tree.rs"}, "aa")
        with self.assertRaises(ValueError):
            scope.select_mode({"Cargo.lock"}, "aa")
        with self.assertRaises(ValueError):
            scope.select_mode(set(), "ab")

    def test_manual_control_command_accepts_unchanged_source(self):
        with tempfile.TemporaryDirectory() as directory:
            changed = Path(directory) / "changed.txt"
            changed.write_text("")
            result = subprocess.run(
                [sys.executable, str(path), str(changed), "--mode", "aa"],
                capture_output=True,
                text=True,
                check=True,
            )
        self.assertEqual(result.stdout.strip(), "aa")

    def test_rejects_unrelated_or_hidden_production_changes(self):
        with self.assertRaises(ValueError):
            scope.scope({"benchmarks/renderer/native-mount.ts", "Cargo.lock"})


if __name__ == "__main__":
    unittest.main()
