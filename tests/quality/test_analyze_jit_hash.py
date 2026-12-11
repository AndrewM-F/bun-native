"""Check that numeric hashes remain separate from collector edges."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[2] / "benchmarks/retention/analyze-jit-hash.py"
)
spec = importlib.util.spec_from_file_location("analyze_jit_hash", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
CORRELATE = SCRIPT.with_name("correlate-jit-hashes.py")
correlate_spec = importlib.util.spec_from_file_location(
    "correlate_jit_hashes", CORRELATE
)
correlate_module = importlib.util.module_from_spec(correlate_spec)
correlate_spec.loader.exec_module(correlate_module)


def trace(records):
    header = module.HEADER.pack(
        b"BNGCTRC1", 1, module.RECORD.size, 1, len(records), len(records)
    )
    return header + b"".join(module.RECORD.pack(*record, 0) for record in records)


class HashTraceTests(unittest.TestCase):
    def test_conditional_values_match_their_code_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.bin"
            path.write_bytes(trace([(1, 2, 23), (1, 3, 24), (2, 62, 25)]))
            self.assertEqual(
                module.analyze(path)["plans"],
                [
                    {
                        "plan": "0x1",
                        "values": ["0x3"],
                        "blocks": [{"address": "0x2", "hashes": ["AAAABA"]}],
                    }
                ],
            )

    def test_rejects_hash_for_unrecorded_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.bin"
            path.write_bytes(trace([(9, 62, 25)]))
            with self.assertRaisesRegex(ValueError, "without its plan"):
                module.analyze(path)

    def test_rejects_mismatched_fixture_hashes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            left, right = root / "left", root / "right"
            left.mkdir()
            right.mkdir()
            for folder, digest in ((left, "a" * 64), (right, "b" * 64)):
                (folder / "original-hashes.json").write_text(
                    json.dumps([{"Hash": digest}] * 3)
                )
            with self.assertRaisesRegex(ValueError, "source differs"):
                correlate_module.correlate(left, right, "original")

    def test_joins_hashes_without_assuming_trace_file_order(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            logged, hashed = root / "logged", root / "hashed"
            for folder in (logged, hashed):
                folder.mkdir()
                (folder / "original-hashes.json").write_text(
                    json.dumps([{"Hash": "a" * 64}] * 3)
                )
            log = logged / "original-baseline-vs-trace/ab-00-candidate"
            log.mkdir(parents=True)
            (log / "output.log").write_text(
                "DFG(Driver) compiling render#AAAABA:[0x2->0x4]\n"
            )
            trial = hashed / "original-baseline-vs-trace/ab-00-candidate"
            trace_dir = trial / "collector-trace"
            trace_dir.mkdir(parents=True)
            trace_data = bytearray(trace([(1, 2, 23), (1, 3, 24), (2, 62, 25)]))
            trace_data[: module.HEADER.size] = module.HEADER.pack(
                b"BNGCTRC1", 1, module.RECORD.size, 4, 3, 3
            )
            (trace_dir / "bn-gc-7-4.bin").write_bytes(trace_data)
            (trial / "result.json").write_text(
                json.dumps(
                    {
                        "status": "failed",
                        "retentionObservation": {
                            "stillAddresses": {"297": "0x3"},
                            "secondObservationTraceFiles": [
                                "bn-gc-7-4.bin",
                                "bn-gc-7-1.bin",
                            ],
                        },
                    }
                )
            )
            result = correlate_module.correlate(logged, hashed, "original")
            self.assertEqual(result["matches"][0]["namesFromSeparateLog"], ["render"])


if __name__ == "__main__":
    unittest.main()
