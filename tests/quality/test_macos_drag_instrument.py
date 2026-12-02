"""The disposable drag diagnostic must only adjust the pinned source once."""

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "drag_instrument", ROOT / "benchmarks/diagnostics/instrument-macos-drag.py"
)
assert SPEC and SPEC.loader
INSTRUMENT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTRUMENT)


class MacosDragInstrumentTests(unittest.TestCase):
    def test_pinned_source_gets_bounded_non_path_trace(self):
        source = (ROOT / "native/vendor/gpui_macos/src/window.rs").read_text()
        result = INSTRUMENT.transform(source)
        self.assertEqual(result.count('bn_drag_trace("entered", 0)'), 1)
        self.assertEqual(result.count('bn_drag_trace("filenames_count", filenames.len())'), 1)
        self.assertEqual(result.count('bn_drag_trace("forced_unavailable", 0)'), 1)
        self.assertIn('if count == 512 { "trace_overflow" }', result)
        with self.assertRaises(ValueError):
            INSTRUMENT.transform(result)

    def test_unexpected_source_is_not_modified(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "window.rs"
            target.write_text("unexpected source")
            with patch("sys.argv", ["instrument", str(target)]), self.assertRaises(SystemExit):
                INSTRUMENT.main()
            self.assertEqual(target.read_text(), "unexpected source")


if __name__ == "__main__":
    unittest.main()
