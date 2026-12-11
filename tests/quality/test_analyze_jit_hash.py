"""Check that numeric hashes remain separate from collector edges."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[2] / "benchmarks/retention/analyze-jit-hash.py"
)
spec = importlib.util.spec_from_file_location("analyze_jit_hash", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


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


if __name__ == "__main__":
    unittest.main()
