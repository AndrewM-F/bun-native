import copy
import importlib.util
import json
import math
import os
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path

MODULE = (
    Path(__file__).resolve().parents[2] / "scripts/quality/macos-drag-crash-evidence.py"
)
spec = importlib.util.spec_from_file_location("crash_evidence", MODULE)
crash = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crash)


class CrashEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.host = self.root / "bun-native-host"
        self.host.write_text("host")
        self.journal = self.root / "journal.jsonl"
        self.journal.write_text(
            "\n".join(
                json.dumps(x)
                for x in [
                    {"source": "transport", "host_pid": 123},
                    {"source": "native", "pid": 123},
                ]
            )
        )
        self.now = time.time()
        stamp = datetime.fromtimestamp(self.now, UTC).isoformat()
        self.body = {
            "pid": 123,
            "procPath": str(self.host),
            "procLaunch": stamp,
            "captureTime": stamp,
            "exception": {
                "type": "EXC_BREAKPOINT",
                "signal": "SIGTRAP",
                "extraSecret": "do-not-copy",
            },
            "termination": {"namespace": "SIGNAL", "code": 5, "reason": "do-not-copy"},
            "faultingThread": 0,
            "threads": [
                {
                    "frames": [
                        {
                            "symbol": "window_open",
                            "imageIndex": 0,
                            "path": "do-not-copy",
                        }
                    ]
                }
            ],
            "usedImages": [
                {"name": "/secret/path/host", "uuid": "abc", "path": "do-not-copy"}
            ],
            "secret": "do-not-copy",
        }
        self.report = self.root / "bun-native-host-1.ips"
        self.write_report()

    def write_report(self):
        self.report.write_text("{}\n" + json.dumps(self.body))

    def test_pid_journal_must_be_unique_and_consistent(self):
        self.assertEqual(crash.host_pid(self.journal), 123)
        self.journal.write_text(
            self.journal.read_text()
            + "\n"
            + json.dumps({"source": "native", "pid": 124})
        )
        with self.assertRaises(ValueError):
            crash.host_pid(self.journal)

    def test_matching_report_is_sanitized(self):
        result = crash.read_candidate(self.report, 123, self.host, self.now - 1)
        self.assertIsNotNone(result)
        encoded = json.dumps(result)
        self.assertNotIn("do-not-copy", encoded)
        self.assertNotIn(str(self.root), encoded)
        self.assertEqual(result["images"][0]["name"], "host")
        self.assertEqual(result["frames"][0]["symbol"], "window_open")
        self.assertEqual(result["exception"]["signal"], "SIGTRAP")

    def test_expected_host_is_normalized_through_symlinked_parent(self):
        alias = self.root / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        self.assertIsNotNone(
            crash.read_candidate(self.report, 123, alias / self.host.name, self.now - 1)
        )

    def test_candidate_scan_limit_is_explicit(self):
        entries, limited = crash.bounded_candidates(
            iter(range(crash.MAX_CANDIDATES + 1))
        )
        self.assertTrue(limited)
        self.assertEqual(len(entries), crash.MAX_CANDIDATES)
        entries, limited = crash.bounded_candidates(iter(range(3)))
        self.assertFalse(limited)
        self.assertEqual(entries, [0, 1, 2])

    def test_pid_matched_path_rejection_reports_only_shape(self):
        self.body["procPath"] = "/redacted/*/bun-native-host"
        self.write_report()
        reasons = {}
        self.assertIsNone(
            crash.read_candidate(self.report, 123, self.host, self.now - 1, reasons)
        )
        self.assertEqual(reasons["path_mismatch"], 1)
        self.assertEqual(reasons["path_basename_matches"], 1)
        self.assertEqual(reasons["path_has_redaction"], 1)
        self.assertEqual(reasons["path_suffix_components_1"], 1)
        self.assertNotIn("redacted", json.dumps(reasons))
        self.assertNotIn(str(self.root), json.dumps(reasons))

    def test_macos_timestamp_with_spaced_utc_offset_matches(self):
        stamp = datetime.fromtimestamp(self.now, UTC).strftime(
            "%Y-%m-%d %H:%M:%S.%f %z"
        )
        self.body["procLaunch"] = stamp
        self.body["captureTime"] = stamp
        self.write_report()
        self.assertIsNotNone(
            crash.read_candidate(self.report, 123, self.host, self.now - 1)
        )
        self.assertIsNone(crash.parse_time("2026-12-11 22:57:09.1234"))

    def test_mismatched_pid_path_or_time_are_rejected(self):
        self.assertIsNone(
            crash.read_candidate(self.report, 124, self.host, self.now - 1)
        )
        self.assertIsNone(
            crash.read_candidate(self.report, 123, self.root / "other", self.now - 1)
        )
        self.assertIsNone(
            crash.read_candidate(self.report, 123, self.host, self.now + 30)
        )

    def test_symlink_and_oversized_reports_are_rejected(self):
        link = self.root / "link.ips"
        os.symlink(self.report, link)
        self.assertIsNone(crash.read_candidate(link, 123, self.host, self.now - 1))
        self.report.write_bytes(b"x" * (crash.MAX_REPORT + 1))
        self.assertIsNone(
            crash.read_candidate(self.report, 123, self.host, self.now - 1)
        )

    def test_rejection_diagnostics_are_aggregate_only(self):
        counts = {}
        self.assertIsNone(
            crash.read_candidate(self.report, 124, self.host, self.now - 1, counts)
        )
        self.assertEqual(counts, {"pid_mismatch": 1})
        self.assertNotIn(str(self.root), json.dumps(counts))
        self.assertIsNone(
            crash.read_candidate(
                self.report, 123, self.root / "wrong", self.now - 1, counts
            )
        )
        self.assertEqual(counts["path_mismatch"], 1)
        self.report.write_text("{}\n{")
        self.assertIsNone(
            crash.read_candidate(self.report, 123, self.host, self.now - 1, counts)
        )
        self.assertEqual(counts["malformed_report"], 1)

    def test_malformed_and_truncated_reports_are_rejected(self):
        self.report.write_text("{}\n{")
        self.assertIsNone(
            crash.read_candidate(self.report, 123, self.host, self.now - 1)
        )


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.start = 1_800_000_000.123456
        self.uuid = "12345678-1234-1234-1234-123456789abc"
        self.body = {
            "procStartAbsTime": 10,
            "procExitAbsTime": 30,
            "procLaunch": datetime.fromtimestamp(self.start, UTC).isoformat(),
            "captureTime": datetime.fromtimestamp(self.start + 2, UTC).isoformat(),
            "usedImages": [{"uuid": self.uuid, "arch": "arm64"}],
        }
        self.receipt = {
            "status": "verified",
            "pid": 123,
            "parent": 99,
            "exactPathVerified": True,
            "canonicalPathSha256": "pathhash",
            "binarySha256": "binaryhash",
            "startSec": 1800000000,
            "startUsec": 123456,
            "machTicks": 20,
            "capturedAt": self.start + 1,
            "machUuid": self.uuid,
            "architecture": "arm64",
        }

    def matches(self):
        return crash.receipt_matches(
            self.body, self.receipt, 123, 99, "pathhash", "binaryhash"
        )

    def test_absolute_ticks_do_not_replace_the_launch_timestamp(self):
        self.body["procStart"] = self.body.pop("procLaunch")
        self.assertFalse(self.matches())

    def test_positive(self):
        self.assertTrue(self.matches())

    def test_lifetime_must_contain_the_live_sample(self):
        self.body["procLaunch"] = datetime.fromtimestamp(self.start, UTC).isoformat(
            timespec="milliseconds"
        )
        self.assertTrue(self.matches())
        for ticks in (None, True, 9, 10, 30, 31):
            with self.subTest(ticks=ticks):
                self.receipt["machTicks"] = ticks
                self.assertFalse(self.matches())

    def test_missing_receipt(self):
        self.receipt = None
        self.assertFalse(self.matches())

    def test_reused_pid(self):
        self.receipt["startSec"] -= 1
        self.assertFalse(self.matches())

    def test_rejection_counts_do_not_retain_report_values(self):
        self.body["procLaunch"] = "2027-01-15T08:00:00+00:00"
        reasons = {}
        self.assertFalse(
            crash.receipt_matches(
                self.body, self.receipt, 123, 99, "pathhash", "binaryhash", reasons
            )
        )
        self.assertEqual(reasons, {"receipt_time_mismatch": 1})

    def test_uuid_mismatch(self):
        self.body["usedImages"][0]["uuid"] = "abcdefab-1234-1234-1234-123456789abc"
        self.assertFalse(self.matches())

    def test_ambiguous_timestamp(self):
        self.body["procLaunch"] = "2027-01-15T08:00:00+00:00"
        self.assertFalse(self.matches())

    def test_late_receipt(self):
        self.receipt["capturedAt"] = self.start + 3
        self.assertFalse(self.matches())

    def test_nonfinite_receipt(self):
        self.receipt["capturedAt"] = math.nan
        self.assertFalse(self.matches())

    def test_identity_mismatch(self):
        for key, value in [
            ("pid", 124),
            ("parent", 98),
            ("binarySha256", "other"),
            ("canonicalPathSha256", "other"),
            ("exactPathVerified", False),
        ]:
            with self.subTest(key=key):
                saved = copy.deepcopy(self.receipt)
                self.receipt[key] = value
                self.assertFalse(self.matches())
                self.receipt = saved


if __name__ == "__main__":
    unittest.main()
