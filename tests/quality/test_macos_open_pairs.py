"""The paired diagnostic must keep failed original smoke runs."""

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/quality/macos-open-pairs.py"
SPEC = importlib.util.spec_from_file_location("macos_open_pairs", SCRIPT)
PAIRS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PAIRS)


class PairTests(unittest.TestCase):
    def test_retains_both_arms_when_first_smoke_fails(self):
        calls = []

        class FakeProcess:
            pid = 123

            def __init__(self, command, **kwargs):
                output = Path(command[command.index("--output") + 1])
                output.mkdir()
                failed = not calls
                calls.append(kwargs["env"]["BUN_NATIVE_MACOS_OPEN_SAMPLE"])
                self.returncode = 1 if failed else 0
                (output / "result.json").write_text(
                    json.dumps({"status": "failed" if failed else "passed"})
                )
                events = [
                    {
                        "source": "native",
                        "request_id": 2,
                        "phase": "open_window_enter",
                        "elapsed_ns": "100",
                    },
                    {
                        "source": "native",
                        "request_id": 2,
                        "phase": "open_window_returned",
                        "elapsed_ns": "200",
                    },
                ]
                (output / "native.jsonl").write_text(
                    "\n".join(json.dumps(x) for x in events)
                )

            def communicate(self, timeout=None):
                return b"", b""

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "pairs"
            with (
                patch.object(
                    sys, "argv", [str(SCRIPT), "--output", str(output), "--pairs", "1"]
                ),
                patch.object(PAIRS.subprocess, "Popen", FakeProcess),
                self.assertRaises(SystemExit),
            ):
                PAIRS.main()
            data = json.loads((output / "results.json").read_text())
            self.assertEqual(calls, ["0", "1"])
            self.assertEqual([item["status"] for item in data], ["failed", "passed"])
            self.assertEqual([item["openMs"] for item in data], [0.0001, 0.0001])


if __name__ == "__main__":
    unittest.main()
