import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "benchmarks/retention/analyze-first-gc-duration.py"
)
SPEC = importlib.util.spec_from_file_location("analyze_first_gc_duration", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class FirstGcAnalysisTests(unittest.TestCase):
    def test_includes_failures_and_rejects_missing_arms(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            records = []
            for pair in range(2):
                for label, duration in (("baseline", 2), ("candidate", 3)):
                    trial = root / f"ab-{pair:02d}-{label}"
                    trial.mkdir()
                    (trial / "result.json").write_text(
                        json.dumps(
                            {
                                "status": "failed" if pair == 0 else "passed",
                                "firstRetentionGcMs": duration,
                            }
                        )
                    )
                    records.append(
                        {
                            "valid": True,
                            "comparison": "ab",
                            "pair": pair,
                            "label": label,
                        }
                    )
            (root / "results.json").write_text(json.dumps(records))
            result = MODULE.summarize(root, 2)
            self.assertEqual(result["medianDifferenceMs"], 1)
            self.assertEqual(result["pairs"][0]["baseline"]["status"], "failed")
            (root / "results.json").write_text(json.dumps(records[:-1]))
            with self.assertRaises(ValueError):
                MODULE.summarize(root, 2)


if __name__ == "__main__":
    unittest.main()
