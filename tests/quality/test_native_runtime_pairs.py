"""Guard the ordering and native evidence used by the runtime comparison."""

import importlib.util
import json
import struct
import tempfile
import unittest
from pathlib import Path

SOURCE = (
    Path(__file__).resolve().parents[2] / "benchmarks/retention/native-runtime-pairs.py"
)
SPEC = importlib.util.spec_from_file_location("native_runtime_pairs", SOURCE)
PAIRS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PAIRS)


def report(nonce="same"):
    def stage():
        return {
            "paint": {
                "stage": "native-paint",
                "nonce": nonce,
                "nodes": [{"node_id": 1}],
            },
            "renderer": {"nonce": nonce, "backend": "directx", "time_ms": 12},
        }

    return {"initialNativePaint": stage(), "finalNativePaint": stage()}


class NativeRuntimePairsTest(unittest.TestCase):
    def test_runtime_revisions_are_bound_separately_and_must_be_complete(self):
        baseline, candidate = "a" * 40, "b" * 40
        self.assertEqual(
            PAIRS.runtime_revisions(baseline),
            {"baseline": baseline, "candidate": baseline},
        )
        self.assertEqual(
            PAIRS.runtime_revisions(baseline, candidate),
            {"baseline": baseline, "candidate": candidate},
        )
        self.assertEqual(
            PAIRS.runtime_revisions(baseline, candidate, candidate),
            {"baseline": candidate, "candidate": candidate},
        )
        for bad in ("c" * 39, "F" * 40, "z" * 40):
            with self.assertRaises(ValueError):
                PAIRS.runtime_revisions(baseline, bad)
            with self.assertRaises(ValueError):
                PAIRS.runtime_revisions(baseline, candidate, bad)

    def test_development_control_runs_the_selected_module(self):
        self.assertEqual(
            PAIRS.mode_settings(["--react-first-calibration"]),
            (False, True, False, 2, 20),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--react-concurrent-calibration-extended"]),
            (False, True, False, 2, 20),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--solid-concurrent-calibration-extended"]),
            (False, True, False, 2, 20),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--react-concurrent-calibration"]),
            (False, True, False, 2, 20),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--solid-concurrent-calibration"]),
            (False, True, False, 2, 20),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--react-concurrent-jit"]),
            (False, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--solid-concurrent-jit"]),
            (False, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.adapter_settings(["--solid-concurrent-jit", "--adapter=solid"]),
            ("solid", ["--solid-concurrent-jit"]),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--solid-canary-caller-calibration"]),
            (False, True, False, 2, 20),
        )
        self.assertEqual(
            PAIRS.adapter_settings(
                ["--solid-canary-caller-calibration", "--adapter=solid"]
            ),
            ("solid", ["--solid-canary-caller-calibration"]),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--solid-canary-fast"]),
            (False, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.adapter_settings(["--solid-canary-fast", "--adapter=solid"]),
            ("solid", ["--solid-canary-fast"]),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--solid-canary-callers"]),
            (False, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.adapter_settings(["--solid-canary-callers", "--adapter=solid"]),
            ("solid", ["--solid-canary-callers"]),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--solid-canary-trace"]),
            (False, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.adapter_settings(["--solid-canary-trace", "--adapter=solid"]),
            ("solid", ["--solid-canary-trace"]),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--solid-original-calibration"]),
            (False, True, False, 2, 20),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--solid-original-extended"]),
            (False, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.adapter_settings(["--solid-original-extended", "--adapter=solid"]),
            ("solid", ["--solid-original-extended"]),
        )
        with self.assertRaises(ValueError):
            PAIRS.adapter_settings(["--solid-original-extended"])
        self.assertEqual(
            PAIRS.mode_settings(["--react-original-extended"]),
            (False, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--react-canary-extended"]),
            (False, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--react-canary-fast"]),
            (False, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--react-canary-callers"]),
            (False, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--react-canary-trace"]),
            (False, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--react-first-observation"]),
            (False, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--solid-development-calibration"]),
            (False, True, False, 2, 20),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--solid-development-extended"]),
            (False, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.adapter_settings(["--solid-development-extended", "--adapter=solid"]),
            ("solid", ["--solid-development-extended"]),
        )
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory) / "baseline.js"
            candidate = Path(directory) / "candidate.js"
            base.touch()
            candidate.touch()
            self.assertEqual(
                PAIRS.launch_module(base, str(candidate), "baseline"), base
            )
            self.assertEqual(
                PAIRS.launch_module(base, str(candidate), "candidate"),
                candidate.resolve(),
            )

    def test_monitor_evidence_requires_one_positive_sample_count(self):
        self.assertEqual(
            PAIRS.monitored_samples('noise\n{"monitoredSamples": 42}\n'), 42
        )
        for invalid in ("", '{"monitoredSamples":0}', '{"monitoredSamples":2}' * 2):
            with self.assertRaises(ValueError):
                PAIRS.monitored_samples(invalid)

    def test_monitored_memory_requires_positive_consistent_unique_peaks(self):
        self.assertEqual(
            PAIRS.monitored_peaks('{"peakTreeBytes":100,"peakApplicationBytes":70}'),
            {"peakTreeBytes": 100, "peakApplicationBytes": 70},
        )
        for invalid in (
            "{}",
            '{"peakTreeBytes":0,"peakApplicationBytes":1}',
            '{"peakTreeBytes":1,"peakApplicationBytes":2}',
            '{"peakTreeBytes":2,"peakTreeBytes":2,"peakApplicationBytes":1}',
        ):
            with self.assertRaises(ValueError):
                PAIRS.monitored_peaks(invalid)

    def test_non_react_adapters_require_jit_present_aot(self):
        self.assertEqual(
            PAIRS.adapter_settings(["--aot-jit-present", "--adapter=core"]),
            ("core", ["--aot-jit-present"]),
        )
        self.assertEqual(
            PAIRS.adapter_settings(
                ["--aot-jit-present-calibration", "--adapter=solid"]
            ),
            ("solid", ["--aot-jit-present-calibration"]),
        )
        self.assertEqual(
            PAIRS.adapter_settings(["--aot-jit-present-extended", "--adapter=solid"]),
            ("solid", ["--aot-jit-present-extended"]),
        )
        for mode in (
            "--aot-trimmed-fast-edges",
            "--aot-trimmed-calibration",
            "--aot-trimmed-extended",
        ):
            self.assertEqual(
                PAIRS.adapter_settings([mode, "--adapter=solid"]), ("solid", [mode])
            )
            self.assertEqual(
                PAIRS.adapter_settings([mode, "--adapter", "solid"]), ("solid", [mode])
            )
        for args in (
            ["--adapter=core"],
            ["--aot-trimmed-fast-edges", "--adapter=core"],
            ["--performance", "--adapter=solid"],
            ["--aot-jit-present", "--adapter=unknown"],
        ):
            with self.assertRaises(ValueError):
                PAIRS.adapter_settings(args)

    def test_trimmed_aot_modes_keep_original_workloads(self):
        self.assertEqual(
            PAIRS.mode_settings(["--aot-trimmed"]), (True, False, False, 100, 1000)
        )
        self.assertEqual(
            PAIRS.mode_settings(["--aot-trimmed-extended"]),
            (True, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--aot-trimmed-performance"]),
            (True, False, True, 100, 1000),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--aot-trimmed-trace"]),
            (True, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--aot-trimmed-root-callers"]),
            (True, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--aot-trimmed-parent-stacks"]),
            (True, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--aot-trimmed-fast-edges"]),
            (True, False, False, 100, 1000),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--aot-trimmed-calibration"]),
            (True, True, False, 2, 20),
        )
        with self.assertRaises(ValueError):
            PAIRS.mode_settings(["--aot-trimmed", "--aot-jit-present"])

    def test_jit_present_aot_modes_are_explicit_and_separate(self):
        self.assertEqual(PAIRS.mode_settings([]), (False, False, False, 100, 20))
        self.assertEqual(
            PAIRS.mode_settings(["--aot-jit-present"]), (True, False, False, 100, 1000)
        )
        self.assertEqual(
            PAIRS.mode_settings(["--aot-jit-present-calibration"]),
            (True, True, False, 2, 20),
        )
        self.assertEqual(
            PAIRS.mode_settings(["--aot-jit-present-extended"]),
            (True, False, False, 100, 1000),
        )
        with self.assertRaises(ValueError):
            PAIRS.mode_settings(["--aot-jit-present", "--performance"])

    def test_schedule_alternates_and_interleaves_independent_aa_pairs(self):
        schedule = PAIRS.build_schedule(12, True)
        self.assertEqual(len(schedule), 36)
        for pair in range(12):
            order = [x[2] for x in schedule if x[0] == pair and x[1] == "ab"]
            self.assertEqual(
                order,
                ["baseline", "candidate"]
                if pair % 2 == 0
                else ["candidate", "baseline"],
            )
        for pair in range(6):
            control = [x for x in schedule if x[0] == pair and x[1] == "aa"]
            self.assertEqual(
                [(x[2], x[3]) for x in control],
                [("baseline", "first"), ("baseline", "second")],
            )

    def test_native_trace_requires_bound_complete_collection_epochs(self):
        labels = [
            "mounted view after 20 warmup updates",
            "view disposed; timing arrays retained",
            "first retention checkpoint",
            "all views disposed; collection after a core queue fence and timer turn; timing/WeakRef instrumentation retained",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            markers = []
            names = []
            records = b"".join(
                struct.pack("<QQII", 1, 1, kind, 0)
                for kind in (1, 2, 3, 4, 5, 6, 9, 10, 12, 14)
            )
            for epoch, label in enumerate(labels, 1):
                name = f"bn-gc-99-{epoch}.bin"
                names.append(name)
                (root / name).write_bytes(
                    struct.pack("<8sIIQQQ", b"BNGCTRC1", 1, 24, epoch, 10, 10) + records
                )
                markers.append({"phase": label, "files": names[:]})
            phases = root / "phases.jsonl"
            phases.write_text("".join(json.dumps(m) + "\n" for m in markers))
            self.assertEqual(len(PAIRS.inspect_native_trace(root)), 4)
            (root / "bn-gc-99-5.bin").write_bytes(
                struct.pack("<8sIIQQQ", b"BNGCTRC1", 1, 24, 5, 10, 10) + records
            )
            self.assertEqual(len(PAIRS.inspect_native_trace(root)), 5)
            extra = root / "bn-gc-99-5.bin"
            extra.write_bytes(
                struct.pack("<8sIIQQQ", b"BNGCTRC1", 1, 24, 6, 10, 10) + records
            )
            with self.assertRaises(ValueError):
                PAIRS.inspect_native_trace(root)
            extra.unlink()
            markers[-1]["files"] = names[:-1]
            phases.write_text("".join(json.dumps(m) + "\n" for m in markers))
            with self.assertRaises(ValueError):
                PAIRS.inspect_native_trace(root)

    def test_canary_trace_rejects_missing_or_overflowed_collection(self):
        labels = [
            "mounted view after 20 warmup updates",
            "view disposed; timing arrays retained",
            "first retention checkpoint",
            "all views disposed; collection after a core queue fence and timer turn; timing/WeakRef instrumentation retained",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            records = b"".join(
                struct.pack("<QQII", 1, 1, kind, 0) for kind in (1, 2, 3, 4, 5, 6)
            )
            names = []
            markers = []
            for epoch, label in enumerate(labels, 1):
                name = f"bn-gc-99-{epoch}.bin"
                names.append(name)
                (root / name).write_bytes(
                    struct.pack("<8sIIQQQ", b"BNGCTRC1", 1, 24, epoch, 6, 6) + records
                )
                markers.append({"phase": label, "files": names[:]})
            (root / "phases.jsonl").write_text(
                "".join(json.dumps(m) + "\n" for m in markers)
            )
            self.assertEqual(len(PAIRS.inspect_native_trace(root, canary=True)), 4)
            (root / names[-1]).write_bytes(
                struct.pack("<8sIIQQQ", b"BNGCTRC1", 1, 24, 4, 7, 6) + records
            )
            with self.assertRaises(ValueError):
                PAIRS.inspect_native_trace(root, canary=True)

    def test_native_paint_requires_nonce_and_stable_renderer(self):
        data = report()
        self.assertEqual(len(PAIRS.paint_identity(data, "same")), 2)
        with self.assertRaises(ValueError):
            PAIRS.paint_identity(data, "foreign")
        data["finalNativePaint"]["renderer"]["backend"] = "other"
        with self.assertRaises(ValueError):
            PAIRS.paint_identity(data, "same")


if __name__ == "__main__":
    unittest.main()
