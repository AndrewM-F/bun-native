"""Positive and negative controls for native startup evidence."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "startup_trace", ROOT / "scripts/quality/verify-startup-trace.py"
)
assert SPEC and SPEC.loader
VERIFY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VERIFY)


class StartupTraceTests(unittest.TestCase):
    def test_requires_correlated_native_open_and_logger_records(self):
        identity = {"nonce": "fixture", "pid": 123}
        rows = [
            {**identity, "stage": "startup-log", "phase": "logger_installed"},
            {
                **identity,
                "stage": "startup-diagnostic",
                "source": "native",
                "phase": "open_window_enter",
                "request_id": 2,
                "window_id": 1,
            },
            {
                **identity,
                "stage": "startup-diagnostic",
                "source": "native",
                "phase": "open_window_returned",
                "request_id": 2,
                "window_id": 1,
            },
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "native.jsonl"

            def write(records):
                path.write_text("".join(json.dumps(row) + "\n" for row in records))

            write(rows)
            VERIFY.verify(path)
            for broken in (
                rows[1:],
                rows[:-1],
                [*rows[:-1], {**rows[-1], "pid": 456}],
                [rows[0], rows[2], rows[1]],
            ):
                write(broken)
                with self.assertRaises(ValueError):
                    VERIFY.verify(path)

    def test_all_batch_requests_match_the_host_and_complete_in_both_thread_orders(self):
        host = {"nonce": "fixture", "pid": 123}
        native = [{**host, "stage": "startup-log", "phase": "logger_installed"}]
        batches = []
        for window in range(1, 4):
            for phase in ("open_window_enter", "open_window_returned"):
                native.append(
                    {
                        **host,
                        "stage": "startup-diagnostic",
                        "source": "native",
                        "window_id": window,
                        "request_id": window * 4 - 2,
                        "phase": phase,
                    }
                )
            for phase in (
                "reader_received",
                "open_dispatch",
                "writer_enter",
                "writer_flushed",
            ):
                batches.append(
                    {
                        **host,
                        "stage": "batch-diagnostic",
                        "clock": "host_monotonic_relative",
                        "index": len(batches) + 1,
                        "elapsed_ns": str(len(batches)),
                        "window_id": window,
                        "request_id": window * 4 - 2,
                        "phase": phase,
                    }
                )
            for update in (0, 1):
                phases = [
                    "reader_received",
                    "batch_dispatch",
                    "batch_prepared",
                    "batch_applied",
                    "writer_enter",
                    "writer_flushed",
                ]
                phases.insert(4 if update else 6, "batch_reply_send_returned")
                for phase in phases:
                    batches.append(
                        {
                            **host,
                            "stage": "batch-diagnostic",
                            "clock": "host_monotonic_relative",
                            "index": len(batches) + 1,
                            "elapsed_ns": str(len(batches)),
                            "window_id": window,
                            "request_id": window * 4 - 1 + update,
                            "phase": phase,
                        }
                    )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "native.jsonl"
            trace = Path(directory) / "batch.jsonl"
            path.write_text("".join(json.dumps(row) + "\n" for row in native))

            def check(rows):
                trace.write_text("".join(json.dumps(row) + "\n" for row in rows))
                VERIFY.verify(path, trace)

            check(batches)
            for change in (
                {"phase": "batch_dispatch"},
                {"request_id": 3},
                {"window_id": 2},
            ):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    check([batches[0], {**batches[1], **change}, *batches[2:]])
            with self.assertRaises(ValueError):
                check([{**r, "request_id": 42} for r in batches[:4]] + batches[4:])
            for change in (
                {"pid": 999},
                {"nonce": "wrong"},
                {"window_id": 4},
                {"request_id": 3},
                {"index": 1},
                {"elapsed_ns": "0"},
                {"phase": "writer_failed"},
                {"phase": "record_limit"},
                {"phase": "writer_enter"},
            ):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    check([*batches[:-1], {**batches[-1], **change}])
            with self.assertRaises(ValueError):
                check(batches[:-7])


if __name__ == "__main__":
    unittest.main()
