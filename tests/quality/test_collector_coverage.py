"""Positive-control traces are process-bound and cannot hide incomplete files."""

import importlib.util
import struct
import tempfile
import unittest
from pathlib import Path

SOURCE = (
    Path(__file__).resolve().parents[2] / "benchmarks/retention/collector-coverage.py"
)
SPEC = importlib.util.spec_from_file_location("collector_coverage", SOURCE)
assert SPEC and SPEC.loader
CONTROL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTROL)


class CollectorCoverageTests(unittest.TestCase):
    def test_weakref_positive_control_requires_the_exact_reference_and_target(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            report = {
                "mode": "aot",
                "revision": "pinned",
                "pid": 42,
                "before": "0x123",
                "after": "0x123",
                "weakAddress": "0x456",
            }
            trace = directory / "bn-gc-42-1.bin"
            records = [(10, 0x123, 1, 0), (0x456, 0x123, 15, 0)]
            trace.write_bytes(
                struct.pack("<8sIIQQQ", b"BNGCTRC1", 1, 24, 1, 2, 2)
                + b"".join(struct.pack("<QQII", *row) for row in records)
            )
            self.assertTrue(
                CONTROL.inspect(report, directory, "aot", "pinned", True)[
                    "weakRefObserved"
                ]
            )
            report["weakAddress"] = "0x457"
            self.assertFalse(
                CONTROL.inspect(report, directory, "aot", "pinned", True)[
                    "weakRefObserved"
                ]
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect(report, directory, "aot", "pinned")

    def test_caller_records_require_explicit_mode(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            report = {
                "mode": "aot",
                "revision": "pinned",
                "pid": 42,
                "before": "0x123",
                "after": "0x123",
                "weakAddress": "0x456",
            }
            records = [(10, 0x123, 1, 0), (0x456, 0x123, 15, 0), (0x999, 0x123, 16, 0)]
            (directory / "bn-gc-42-1.bin").write_bytes(
                struct.pack("<8sIIQQQ", b"BNGCTRC1", 1, 24, 1, 3, 3)
                + b"".join(struct.pack("<QQII", *row) for row in records)
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect(report, directory, "aot", "pinned", True)
            self.assertTrue(
                CONTROL.inspect(report, directory, "aot", "pinned", True, True)[
                    "weakRefObserved"
                ]
            )

    def test_fast_edge_records_require_explicit_mode(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            report = {
                "mode": "aot",
                "revision": "pinned",
                "pid": 42,
                "before": "0x123",
                "after": "0x123",
                "weakAddress": "0x456",
                "edgeOwnerAddress": "0x999",
                "edgeTargets": [hex(0x1000 + x) for x in range(64)],
            }
            records = [
                (10, 0x123, 1, 0),
                (0x456, 0x123, 15, 0),
                (0, 0x123, 21, 0),
                (0x999, 0x1000, 21, 0),
                (0x998, 0x1001, 21, 0),
            ]
            (directory / "bn-gc-42-1.bin").write_bytes(
                struct.pack(
                    "<8sIIQQQ", b"BNGCTRC1", 1, 24, 1, len(records), len(records)
                )
                + b"".join(struct.pack("<QQII", *row) for row in records)
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect(report, directory, "aot", "pinned", True, True)
            result = CONTROL.inspect(
                report, directory, "aot", "pinned", True, True, False, True
            )
            self.assertTrue(result["weakRefObserved"])
            self.assertTrue(result["fastEdgeObserved"])
            self.assertEqual(result["ownedFastEdgeTargetsObserved"], 1)
            report["edgeTargets"][0] = report["edgeTargets"][1]
            with self.assertRaises(ValueError):
                CONTROL.inspect(
                    report, directory, "aot", "pinned", True, True, False, True
                )
            report["edgeTargets"][0] = "0x1000"
            only_fast = [(0x456, 0x123, 15, 0), (0, 0x123, 21, 0)]
            (directory / "bn-gc-42-1.bin").write_bytes(
                struct.pack("<8sIIQQQ", b"BNGCTRC1", 1, 24, 1, 2, 2)
                + b"".join(struct.pack("<QQII", *row) for row in only_fast)
            )
            self.assertTrue(
                CONTROL.inspect(
                    report, directory, "aot", "pinned", True, True, False, True
                )["observed"]
            )

    def test_mentions_are_reported_without_requiring_a_path(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            report = {
                "mode": "aot",
                "revision": "pinned",
                "pid": 42,
                "before": "0x123",
                "after": "0x123",
            }
            trace = directory / "bn-gc-42-1.bin"
            records = [(10, 0x123, 1, 0), (0x123, 20, 3, 0)]
            trace.write_bytes(
                struct.pack("<8sIIQQQ", b"BNGCTRC1", 1, 24, 1, 2, 2)
                + b"".join(struct.pack("<QQII", *row) for row in records)
            )
            result = CONTROL.inspect(report, directory, "aot", "pinned")
            self.assertTrue(result["observed"])
            self.assertEqual(
                result["epochs"][0]["addressMentions"],
                [
                    {"position": "source", "kind": 3, "count": 1},
                    {"position": "target", "kind": 1, "count": 1},
                ],
            )
            report["pid"] = 43
            with self.assertRaises(ValueError):
                CONTROL.inspect(report, directory, "aot", "pinned")

    def test_unobserved_is_explicit_and_overflow_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            report = {
                "mode": "development",
                "revision": "pinned",
                "pid": 42,
                "before": "0x123",
                "after": "0x123",
            }
            trace = directory / "bn-gc-42-1.bin"
            record = struct.pack("<QQII", 10, 20, 1, 0)
            trace.write_bytes(
                struct.pack("<8sIIQQQ", b"BNGCTRC1", 1, 24, 1, 1, 1) + record
            )
            self.assertFalse(
                CONTROL.inspect(report, directory, "development", "pinned")["observed"]
            )
            metadata = struct.pack("<QQII", 10, 0x123, 12, 0)
            trace.write_bytes(
                struct.pack("<8sIIQQQ", b"BNGCTRC1", 1, 24, 1, 1, 1) + metadata
            )
            self.assertFalse(
                CONTROL.inspect(report, directory, "development", "pinned")["observed"]
            )
            trace.write_bytes(
                struct.pack("<8sIIQQQ", b"BNGCTRC1", 1, 24, 1, 2, 1) + record
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect(report, directory, "development", "pinned")


if __name__ == "__main__":
    unittest.main()
