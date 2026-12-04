import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "benchmarks/retention/analyze-jit-plan-count.py"
)
SPEC = importlib.util.spec_from_file_location("analyze_jit_plan_count", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class PlanCountAnalysisTests(unittest.TestCase):
    def test_maps_only_four_unambiguous_counts(self):
        log = "\n".join(
            f"BN_JIT_PLAN_COUNTS before={count} after={count + 1}" for count in range(4)
        )
        self.assertEqual(
            MODULE.checkpoint_counts(log), {"first": (2, 3), "second": (3, 4)}
        )
        self.assertIsNone(MODULE.checkpoint_counts(log + "\n" + log))
        self.assertIsNone(
            MODULE.checkpoint_counts("BN_JIT_PLAN_COUNTS before=1 after=2")
        )

    def test_analysis_preserves_pair_and_retention_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for phase in ("calibration", "original-pairs"):
                trial = root / phase / "ab-00-candidate"
                trial.mkdir(parents=True)
                (trial / "output.log").write_text(
                    "BN_JIT_PLAN_COUNTS before=0 after=1\n" * 4
                )
                (root / phase / "results.json").write_text(
                    json.dumps(
                        [
                            {"valid": True, "runtime": "baseline"},
                            {
                                "valid": True,
                                "runtime": "candidate",
                                "comparison": "ab",
                                "pair": 0,
                                "label": "candidate",
                                "retention": {
                                    "firstReachable": [3],
                                    "stillReachable": [3],
                                },
                            },
                        ]
                    )
                )
            result = MODULE.analyze(root)
            self.assertEqual(result["unmapped"], 0)
            self.assertEqual(len(result["observations"]), 2)
            self.assertEqual(result["observations"][0]["stillReachable"], [3])
            self.assertEqual(
                result["observations"][0]["activePlansBeforeAfter"]["second"],
                (0, 1),
            )


if __name__ == "__main__":
    unittest.main()
