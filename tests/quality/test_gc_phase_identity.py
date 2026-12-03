"""The GC phase control rejects missing, reordered or extra trace files."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "benchmarks/retention/verify-gc-phases.py"
LABELS = [
    "mounted view after 20 warmup updates",
    "view disposed; timing arrays retained",
    "first retention checkpoint",
    "all views disposed; collection after a core queue fence and timer turn; timing/WeakRef instrumentation retained",
]


class GcPhaseIdentityTests(unittest.TestCase):
    def test_requires_one_ordered_trace_per_phase(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "pairs"
            for trial in range(5):
                for variant in ("baseline", "clear", "pin"):
                    for mode in ("development", "aot"):
                        directory = (
                            root
                            / f"{trial:02}-candidate"
                            / f"00-{variant}"
                            / f"00-{mode}-collector-trace"
                        )
                        directory.mkdir(parents=True)
                        markers = [
                            {
                                "phase": label,
                                "files": [f"bn-gc-42-{n}.bin" for n in range(1, i + 1)],
                            }
                            for i, label in enumerate(LABELS, 1)
                        ]
                        (directory / "phases.jsonl").write_text(
                            "\n".join(map(json.dumps, markers))
                        )
            output = Path(temporary) / "report.json"
            command = [sys.executable, str(SCRIPT), str(root), str(output)]
            subprocess.run(command, check=True, capture_output=True)
            self.assertEqual(len(json.loads(output.read_text())["results"]), 18)
            subprocess.run([*command, "5"], check=True, capture_output=True)
            self.assertEqual(len(json.loads(output.read_text())["results"]), 30)
            extra = (
                root / "04-candidate/00-baseline/00-aot-collector-trace/phases.jsonl"
            )
            extra.unlink()
            self.assertNotEqual(
                subprocess.run(
                    [*command, "5"], check=False, capture_output=True
                ).returncode,
                0,
            )
            marker = (
                root / "00-candidate/00-baseline/00-aot-collector-trace/phases.jsonl"
            )
            lines = marker.read_text().splitlines()
            lines[2] = lines[1]
            marker.write_text("\n".join(lines))
            self.assertNotEqual(
                subprocess.run(command, check=False, capture_output=True).returncode, 0
            )


if __name__ == "__main__":
    unittest.main()
