"""Protect the unchanged drag-entry assertion and pinned diagnostic source."""

import importlib.util
import subprocess
import unittest
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/quality/macos-drag-window-control.py"
SPEC = importlib.util.spec_from_file_location("macos_drag_window_control", SCRIPT)
CONTROL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTROL)
REVISION = "26d0e9d66876f424f190c0ddab9405f3d5dcd831"


class WindowControlTests(unittest.TestCase):
    def test_changes_only_the_optional_observation(self):
        original = subprocess.check_output(
            ["git", "show", f"{REVISION}:tests/native/drag-drop.ts"], cwd=ROOT
        )
        adjusted = CONTROL.transform(original)
        self.assertEqual(
            sha256(adjusted).hexdigest(),
            "ec79885db81f9dfa639527ac9f83949385b12fe8ffb5ddda9338ce09de32dacf",
        )
        self.assertIn(b"await until('list entry', () => log.length > mark)", adjusted)
        self.assertIn(
            b"{ target: 'left', type: 'drop_rejected', detail: 'limit_exceeded' }",
            adjusted,
        )
        with self.assertRaisesRegex(ValueError, "unexpected pinned"):
            CONTROL.transform(original + b" ")
        with self.assertRaisesRegex(ValueError, "unexpected pinned"):
            CONTROL.transform(adjusted)


if __name__ == "__main__":
    unittest.main()
