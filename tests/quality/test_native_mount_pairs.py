"""Reject incomplete or invalid native mount measurements."""

import importlib.util
import unittest
from pathlib import Path

path = Path(__file__).resolve().parents[2] / "benchmarks/renderer/native-mount-pairs.py"
spec = importlib.util.spec_from_file_location("native_mount_pairs", path)
assert spec and spec.loader
pairs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pairs)


class NativeMountPairsTests(unittest.TestCase):
    def test_identical_hosts_cannot_be_reported_as_a_comparison(self):
        with self.assertRaises(ValueError):
            pairs.require_distinct_hosts(
                {"base_host": "same", "candidate_host": "same"}
            )
        pairs.require_distinct_hosts(
            {"base_host": "base", "candidate_host": "candidate"}
        )

    def test_same_source_control_requires_matching_binaries_and_has_no_candidate_stage(
        self,
    ):
        frozen = {
            "base_host": "host",
            "candidate_host": "host",
            "base_aot": "app",
            "candidate_aot": "app",
        }
        pairs.require_same_binaries(frozen)
        for key in ("candidate_host", "candidate_aot"):
            with self.assertRaises(ValueError):
                pairs.require_same_binaries({**frozen, key: "different"})
        plan = pairs.comparison_plan(same_source=True)
        self.assertEqual(len(plan), 61)
        self.assertEqual(sum(row[0] == "aa" for row in plan), 60)
        self.assertTrue(all(row[3] == "base" for row in plan))
        self.assertNotIn("paired", {row[0] for row in plan})

    def test_controls_are_interleaved_and_keep_alternating_pair_order(self):
        plan = pairs.comparison_plan()
        self.assertEqual(len(plan), 92)
        self.assertEqual(
            plan[:2],
            [("warmup", 0, "base", "base"), ("warmup", 0, "candidate", "candidate")],
        )
        controls = [row for row in plan if row[0] == "aa"]
        measured = [row for row in plan if row[0] == "paired"]
        self.assertEqual(len(controls), 30)
        self.assertEqual(len(measured), 60)
        self.assertTrue(all(row[3] == "base" for row in controls))
        for stage, rows in (("aa", controls), ("paired", measured)):
            for index in range(0, len(rows), 2):
                pair = rows[index : index + 2]
                self.assertEqual(pair[0][1], pair[1][1])
                expected = (
                    ["base", "candidate"]
                    if pair[0][1] % 2 == 0
                    else ["candidate", "base"]
                )
                self.assertEqual([row[2] for row in pair], expected, stage)
        aa_positions = [i for i, row in enumerate(plan) if row[0] == "aa"]
        self.assertGreater(aa_positions[-1], len(plan) // 2)

    def test_requires_exact_host_runtime_and_samples(self):
        host = Path("/example/native-host")
        result = {
            "status": "passed",
            "host": str(host),
            "bunRevision": "pinned",
            "samples": {case: [1.0] * 50 for case in pairs.CASES},
        }
        self.assertEqual(
            pairs.validate(result, host, "pinned"), {case: 1.0 for case in pairs.CASES}
        )
        for invalid in (
            {**result, "status": "failed"},
            {**result, "host": "/other"},
            {**result, "bunRevision": "other"},
            {**result, "samples": {}},
            {**result, "samples": {**result["samples"], "mount-42": [1.0] * 49}},
            {
                **result,
                "samples": {**result["samples"], "mount-128": [float("nan")] * 50},
            },
        ):
            with self.assertRaises(ValueError):
                pairs.validate(invalid, host, "pinned")


if __name__ == "__main__":
    unittest.main()
