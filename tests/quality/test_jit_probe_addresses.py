import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "benchmarks/retention"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


transform = load("instrument-jit-probe-addresses")
validator = load("validate-jit-probe-addresses")
prepare = load("canary-native-trace-workload")


class ProbeAddressTests(unittest.TestCase):
    def test_existing_observations_and_collection_count_are_preserved(self):
        source = (ROOT.parent / "solid/workload.ts").read_text()
        for omit in (False, True):
            original = prepare.prepare(source, omit)
            adjusted = transform.instrument(original, omit)
            self.assertEqual(
                adjusted.count("probe.deref()"), original.count("probe.deref()")
            )
            self.assertEqual(
                adjusted.count("Bun.gc(true)"), original.count("Bun.gc(true)")
            )
            self.assertEqual(
                adjusted.count("cellAddress(value).address"), 1 if omit else 2
            )
            self.assertIn("firstObservationOmitted: " + str(omit).lower(), adjusted)
            with self.assertRaises(ValueError):
                transform.instrument(adjusted, omit)

    def test_validates_addresses_and_explicit_checkpoint_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            phases = [
                {"phase": "mounted view after 20 warmup updates", "files": ["a"]},
                {"phase": "view disposed; timing arrays retained", "files": ["a", "b"]},
                {"phase": "first retention checkpoint", "files": ["a", "b", "c"]},
                {
                    "phase": "all views disposed; collection after a core queue fence and timer turn; timing/WeakRef instrumentation retained",
                    "files": ["a", "b", "c", "d"],
                },
            ]
            (root / "phases.jsonl").write_text(
                "".join(json.dumps(x) + "\n" for x in phases)
            )
            observation = {
                "firstReachable": [3],
                "stillReachable": [3, 5],
                "firstAddresses": {"3": "0xabc"},
                "stillAddresses": {"3": "0xabc", "5": "0xdef"},
                "firstObservationOmitted": False,
                "firstObservationTraceFiles": phases[2]["files"],
                "secondObservationTraceFiles": phases[3]["files"],
            }
            validator.validate(observation, root)
            for patch in (
                {"firstAddresses": {}},
                {"stillAddresses": {"3": "0xabc", "5": "bad"}},
                {"secondObservationTraceFiles": ["extra"]},
                {"firstObservationOmitted": True},
            ):
                with (
                    self.subTest(patch=patch),
                    self.assertRaises((ValueError, TypeError)),
                ):
                    validator.validate(observation | patch, root)
            omitted = observation | {
                "firstReachable": [],
                "firstAddresses": {},
                "firstObservationOmitted": True,
                "firstObservationTraceFiles": [],
            }
            validator.validate(omitted, root)
            validator.validate(omitted | {"secondObservationTraceFiles": []}, None)


if __name__ == "__main__":
    unittest.main()
