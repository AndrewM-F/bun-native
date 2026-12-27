"""The opt-in open-stall sampler must target only the fixture's own host."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.quality.native_harness import macos_open_sample as sample


class OpenSampleTests(unittest.TestCase):
    def test_matches_native_enter_and_return_by_host_and_request(self):
        enter = {
            "source": "native",
            "phase": "open_window_enter",
            "pid": 12,
            "request_id": 2,
        }
        done = {**enter, "phase": "open_window_returned"}
        self.assertEqual(sample.pending_request([enter]), (12, 2, "open"))
        self.assertIsNone(sample.pending_request([enter, done]))
        self.assertEqual(
            sample.pending_request([enter, {**done, "request_id": 3}]), (12, 2, "open")
        )
        self.assertIsNone(sample.pending_request([{**enter, "source": "transport"}]))

    def test_flushed_open_remains_pending_until_matching_response(self):
        flush = {
            "source": "transport",
            "phase": "stdin_flushed",
            "command": "open",
            "host_pid": 12,
            "request_id": 6,
        }
        enter = {
            "source": "native",
            "phase": "open_window_enter",
            "pid": 12,
            "request_id": 6,
        }
        returned = {**enter, "phase": "open_window_returned"}
        response = {
            "source": "transport",
            "phase": "response_received",
            "host_pid": 12,
            "request_id": 6,
        }
        self.assertEqual(sample.pending_request([flush]), (12, 6, "open"))
        self.assertEqual(
            sample.pending_request([flush, enter, returned]), (12, 6, "open")
        )
        self.assertEqual(
            sample.pending_request([flush, {**response, "request_id": 7}]),
            (12, 6, "open"),
        )
        self.assertIsNone(sample.pending_request([flush, enter, returned, response]))
        self.assertIsNone(
            sample.pending_request(
                [flush, {"source": "transport", "phase": "transport_failed"}]
            )
        )
        for terminal in ("transport_failed", "transport_finished"):
            self.assertIsNone(
                sample.pending_request(
                    [flush, {"source": "transport", "phase": terminal}, enter]
                )
            )
        self.assertIsNone(sample.pending_request([{**flush, "host_pid": True}]))
        self.assertIsNone(sample.pending_request([{**flush, "command": "close"}]))

    def test_batch_needs_its_own_response_and_never_replaces_an_older_open(self):
        flush = {
            "source": "transport",
            "phase": "stdin_flushed",
            "command": "open",
            "host_pid": 12,
            "request_id": 2,
        }
        batch = {**flush, "command": "batch", "request_id": 3}
        events = [flush, batch]
        self.assertEqual(sample.pending_request(events), (12, 2, "open"))
        events.append({**flush, "phase": "response_received"})
        events.append({**batch, "phase": "response_received", "host_pid": 13})
        self.assertEqual(sample.pending_request(events), (12, 3, "batch"))
        events.append({**batch, "phase": "response_received"})
        self.assertIsNone(sample.pending_request(events))

    def test_completed_open_is_rechecked_before_sampling(self):
        flush = {
            "source": "transport",
            "phase": "stdin_flushed",
            "command": "open",
            "host_pid": 12,
            "request_id": 6,
        }
        response = {
            "source": "transport",
            "phase": "response_received",
            "host_pid": 12,
            "request_id": 6,
        }
        row = {"pid": 12, "started": "start", "executable": "/host"}
        app = SimpleNamespace(pid=11, poll=lambda: None)
        stop = SimpleNamespace(wait=unittest.mock.Mock(side_effect=[False, True]))
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    sample.diagnostics.DRIVER,
                    "read_events",
                    side_effect=[[flush], [flush, response]],
                ),
                patch.object(sample.time, "monotonic", side_effect=[0.0, 3.0]),
                patch.object(sample.fault, "host_row", side_effect=[row, row]),
                patch.object(sample.subprocess, "run") as run,
            ):
                sample.watch(app, Path("/host"), directory, "nonce", stop)
            run.assert_not_called()
            coverage = json.loads(
                (Path(directory) / "request-sampler.json").read_text()
            )
            self.assertEqual(coverage["completedDuringRecheck"], 1)
            self.assertEqual(
                coverage["longestObservedMs"], {"open": 3000, "batch": None}
            )
            self.assertEqual(coverage["sampleAttempts"], 0)

    def test_samples_each_slow_request_once_with_separate_evidence(self):
        first = {
            "source": "transport",
            "phase": "stdin_flushed",
            "command": "open",
            "host_pid": 12,
            "request_id": 2,
        }
        response = {
            "source": "transport",
            "phase": "response_received",
            "host_pid": 12,
            "request_id": 2,
        }
        second = {**first, "request_id": 6, "command": "batch"}
        row = {"pid": 12, "started": "start", "executable": "/host"}
        app = SimpleNamespace(pid=11, poll=lambda: None)
        stop = SimpleNamespace(
            wait=unittest.mock.Mock(side_effect=[False, False, True])
        )
        events = [
            [first],
            [first],
            [first, response, second],
            [first, response, second],
        ]
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    sample.diagnostics.DRIVER, "read_events", side_effect=events
                ),
                patch.object(
                    sample.time, "monotonic", side_effect=[0.0, 3.0, 4.0, 7.0]
                ),
                patch.object(sample.fault, "host_row", return_value=row),
                patch.object(
                    sample.subprocess,
                    "run",
                    return_value=SimpleNamespace(
                        returncode=0,
                        stdout=b"Call graph:\n  1 Thread_1\nBinary Images:\n",
                        stderr=b"",
                    ),
                ) as run,
            ):
                sample.watch(app, Path("/host"), directory, "nonce", stop)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(
                json.loads((Path(directory) / "open-stall-sample.json").read_text())[
                    "requestId"
                ],
                2,
            )
            self.assertEqual(
                json.loads((Path(directory) / "batch-stall-sample-6.json").read_text())[
                    "requestId"
                ],
                6,
            )

    def test_sample_count_is_bounded_to_three_requests(self):
        events, history = [], []
        for request in (2, 3, 4):
            flush = {
                "source": "transport",
                "phase": "stdin_flushed",
                "command": "open",
                "host_pid": 12,
                "request_id": request,
            }
            history = [*history, flush]
            events.extend([history, history])
            history = [
                *history,
                {
                    "source": "transport",
                    "phase": "response_received",
                    "host_pid": 12,
                    "request_id": request,
                },
            ]
        row = {"pid": 12, "started": "start", "executable": "/host"}
        app = SimpleNamespace(pid=11, poll=lambda: None)
        stop = SimpleNamespace(wait=lambda _: False)
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    sample.diagnostics.DRIVER, "read_events", side_effect=events
                ),
                patch.object(
                    sample.time,
                    "monotonic",
                    side_effect=[0.0, 3.0, 4.0, 7.0, 8.0, 11.0],
                ),
                patch.object(sample.fault, "host_row", return_value=row),
                patch.object(
                    sample.subprocess,
                    "run",
                    return_value=SimpleNamespace(
                        returncode=0,
                        stdout=b"Call graph:\n  1 Thread_1\nBinary Images:\n",
                        stderr=b"",
                    ),
                ) as run,
            ):
                sample.watch(app, Path("/host"), directory, "nonce", stop)
            self.assertEqual(run.call_count, 3)
            self.assertTrue((Path(directory) / "open-stall-sample-4.json").is_file())

    def exercise(
        self,
        owned_pid,
        exit_code=0,
        changed_start=False,
        sample_timeout=False,
        sample_output=b"Call graph:\n  1 Thread_123\nBinary Images:\n",
        sample_stderr=b"",
        event=None,
    ):
        enter = {
            "source": "native",
            "phase": "open_window_enter",
            "pid": 12,
            "request_id": 2,
        }
        row = {
            "pid": owned_pid,
            "ppid": 11,
            "state": "S",
            "started": "start",
            "executable": "/host",
        }
        app = SimpleNamespace(pid=11, poll=lambda: None)
        stop = SimpleNamespace(wait=unittest.mock.Mock(side_effect=[False, True]))
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    sample.diagnostics.DRIVER,
                    "read_events",
                    return_value=[event or enter],
                ),
                patch.object(sample.time, "monotonic", side_effect=[0.0, 3.0]),
                patch.object(
                    sample.fault,
                    "host_row",
                    side_effect=[
                        row,
                        {
                            **row,
                            "state": "R",
                            "started": "other" if changed_start else "start",
                        },
                    ],
                ),
                patch.object(
                    sample.subprocess,
                    "run",
                    side_effect=subprocess.TimeoutExpired(
                        "sample", 8, output=b"partial stack", stderr=sample_stderr
                    )
                    if sample_timeout
                    else None,
                    return_value=SimpleNamespace(
                        returncode=exit_code, stdout=sample_output, stderr=sample_stderr
                    ),
                ) as run,
            ):
                sample.watch(app, Path("/host"), directory, "nonce", stop)
            metadata = json.loads(
                (Path(directory) / "open-stall-sample.json").read_text()
            )
            output = Path(directory) / "open-stall-sample.txt"
            stderr = Path(directory) / "open-stall-sample.stderr.txt"
            if sample_stderr and owned_pid == 12 and not changed_start:
                self.assertEqual(stderr.read_bytes(), sample_stderr[:4096])
            return metadata, output.read_bytes() if output.exists() else None, run

    def test_samples_only_matching_owned_host(self):
        metadata, output, run = self.exercise(12)
        self.assertEqual(metadata["status"], "sampled")
        self.assertEqual(output, b"Call graph:\n  1 Thread_123\nBinary Images:\n")
        self.assertEqual(run.call_args.args[0], ["/usr/bin/sample", "12", "1"])
        self.assertEqual(run.call_args.kwargs["timeout"], 8)

    def test_flushed_request_samples_only_its_owned_host(self):
        event = {
            "source": "transport",
            "phase": "stdin_flushed",
            "command": "open",
            "host_pid": 12,
            "request_id": 6,
        }
        metadata, _, run = self.exercise(12, event=event)
        self.assertEqual(metadata["requestId"], 6)
        self.assertEqual(metadata["status"], "sampled")
        run.assert_called_once()
        metadata, _, run = self.exercise(13, event=event)
        self.assertEqual(metadata["status"], "unavailable")
        run.assert_not_called()

    def test_reports_successful_command_with_empty_call_graph(self):
        output = b"Call graph:\n\nBinary Images:\n"
        metadata, saved, _ = self.exercise(12, sample_output=output)
        self.assertEqual(metadata["status"], "sample_empty")
        self.assertEqual(saved, output)

    def test_preserves_bounded_stderr_for_empty_and_timed_out_samples(self):
        stderr = b"diagnostic" * 1000
        empty, _, _ = self.exercise(
            12, sample_output=b"Call graph:\n", sample_stderr=stderr
        )
        timed_out, _, _ = self.exercise(12, sample_timeout=True, sample_stderr=stderr)
        self.assertEqual(empty["stderrBytes"], len(stderr))
        self.assertEqual(timed_out["stderrBytes"], len(stderr))

    def test_preserves_bounded_partial_sample_on_timeout(self):
        metadata, output, _ = self.exercise(12, sample_timeout=True)
        self.assertEqual(
            metadata,
            {
                "status": "unavailable",
                "phase": "sample",
                "errorType": "TimeoutExpired",
                "partialBytes": 13,
            },
        )
        self.assertEqual(output, b"partial stack")

    def test_refuses_a_different_owned_host(self):
        metadata, output, run = self.exercise(13)
        self.assertEqual(
            metadata,
            {
                "status": "unavailable",
                "phase": "find_owned_host",
                "errorType": "RuntimeError",
            },
        )
        self.assertIsNone(output)
        run.assert_not_called()

    def test_records_sample_command_failure(self):
        metadata, output, _ = self.exercise(12, exit_code=1)
        self.assertEqual(metadata["status"], "sample_failed")
        self.assertEqual(metadata["exitCode"], 1)
        self.assertEqual(output, b"Call graph:\n  1 Thread_123\nBinary Images:\n")

    def test_refuses_reused_host_identity(self):
        metadata, output, run = self.exercise(12, changed_start=True)
        self.assertEqual(
            metadata,
            {
                "status": "unavailable",
                "phase": "recheck_owned_host",
                "errorType": "RuntimeError",
            },
        )
        self.assertIsNone(output)
        run.assert_not_called()

    def test_reports_which_subprocess_timed_out(self):
        enter = {
            "source": "native",
            "phase": "open_window_enter",
            "pid": 12,
            "request_id": 2,
        }
        row = {"pid": 12, "started": "start", "executable": "/host"}
        app = SimpleNamespace(pid=11, poll=lambda: None)
        stop = SimpleNamespace(wait=lambda _: False)
        for phase in ("find_owned_host", "recheck_owned_host", "sample"):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as directory:
                timeout = subprocess.TimeoutExpired("test", 1)
                rows = {
                    "find_owned_host": [timeout],
                    "recheck_owned_host": [row, timeout],
                    "sample": [row, row],
                }[phase]
                with (
                    patch.object(
                        sample.diagnostics.DRIVER, "read_events", return_value=[enter]
                    ),
                    patch.object(sample.time, "monotonic", side_effect=[0.0, 3.0]),
                    patch.object(sample.fault, "host_row", side_effect=rows),
                    patch.object(sample.subprocess, "run", side_effect=timeout),
                ):
                    sample.watch(app, Path("/host"), directory, "nonce", stop)
                metadata = json.loads(
                    (Path(directory) / "open-stall-sample.json").read_text()
                )
                self.assertEqual(
                    metadata,
                    {
                        "status": "unavailable",
                        "phase": phase,
                        "errorType": "TimeoutExpired",
                    },
                )

    def test_shutdown_stops_watcher_without_sampling(self):
        app = SimpleNamespace(pid=11, poll=lambda: None)
        stop = SimpleNamespace(wait=lambda _: True)
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(sample.subprocess, "run") as run:
                sample.watch(app, Path("/host"), directory, "nonce", stop)
            coverage = json.loads(
                (Path(directory) / "request-sampler.json").read_text()
            )
            self.assertEqual(coverage["polls"], 0)
            self.assertEqual(coverage["sampleAttempts"], 0)
            run.assert_not_called()

    def test_reports_failed_process_listing(self):
        enter = {
            "source": "native",
            "phase": "open_window_enter",
            "pid": 12,
            "request_id": 2,
        }
        app = SimpleNamespace(pid=11, poll=lambda: None)
        stop = SimpleNamespace(wait=lambda _: False)
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    sample.diagnostics.DRIVER, "read_events", return_value=[enter]
                ),
                patch.object(sample.time, "monotonic", side_effect=[0.0, 3.0]),
                patch.object(
                    sample.fault,
                    "host_row",
                    side_effect=subprocess.CalledProcessError(1, "ps"),
                ),
            ):
                sample.watch(app, Path("/host"), directory, "nonce", stop)
            metadata = json.loads(
                (Path(directory) / "open-stall-sample.json").read_text()
            )
            self.assertEqual(
                metadata,
                {
                    "status": "unavailable",
                    "phase": "find_owned_host",
                    "errorType": "CalledProcessError",
                },
            )


if __name__ == "__main__":
    unittest.main()
