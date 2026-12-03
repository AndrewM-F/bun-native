"""Controls must reject invalid or ineffective narrow-scan settings."""

import contextlib
import importlib.util
import io
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

PATH = (
    Path(__file__).resolve().parents[2]
    / "benchmarks/retention/headless-adapter-control.py"
)
SPEC = importlib.util.spec_from_file_location("retention_scan_diagnostic", PATH)
assert SPEC and SPEC.loader
CONTROL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTROL)


class RetentionScanDiagnosticTests(unittest.TestCase):
    def test_aot_trace_is_required_from_compiled_process(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            peer, module, binary = (root / name for name in ("peer", "module", "aot"))
            for file in (peer, module, binary):
                file.write_bytes(b"fixture")
            seen = []

            def child(command, *, env, **_):
                mode = command[command.index("--mode") + 1]
                seen.append((mode, env.get("BN_COLLECTOR_TRACE_DIR")))
                report = Path(command[command.index("--output") + 1])
                report.write_text(
                    json.dumps(
                        {"status": "passed", "retentionObservation": {}, "cleanup": {}}
                    )
                )
                if mode == "development" or emit_aot:
                    trace = Path(env["BN_COLLECTOR_TRACE_DIR"]) / "bn-gc-42-1.bin"
                    trace.write_bytes(
                        struct.pack("<8sIIQQQ", b"BNGCTRC1", 1, 24, 1, 2, 2)
                        + b"".join(
                            struct.pack("<QQII", 1, 2, kind, 0) for kind in (1, 2)
                        )
                    )
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            for emit_aot in (True, False):
                output = root / str(emit_aot)
                args = [
                    "control",
                    "react",
                    str(peer),
                    str(module),
                    str(binary),
                    str(output),
                    "1",
                ]
                environment = {
                    "CONTROL_EXPECTED_REVISION": "pinned",
                    "BN_COLLECTOR_TRACE_REQUESTED": "1",
                    "BN_COLLECTOR_TRACE_AOT": "1",
                }
                with (
                    self.subTest(emit_aot=emit_aot),
                    patch("sys.argv", args),
                    patch.dict(os.environ, environment, clear=True),
                    patch.object(CONTROL.platform, "platform", return_value="test"),
                    patch.object(CONTROL, "resolve_runtime", return_value=peer),
                    patch.object(CONTROL, "valid_report", return_value=True),
                    patch.object(CONTROL.subprocess, "run", side_effect=child),
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    if emit_aot:
                        CONTROL.main()
                    else:
                        with self.assertRaises(SystemExit):
                            CONTROL.main()
                results = json.loads((output / "results.json").read_text())
                self.assertEqual([item["valid"] for item in results], [True, emit_aot])
            self.assertTrue(all(directory for _, directory in seen))

    def test_aot_traces_require_explicit_opt_in(self):
        self.assertTrue(CONTROL.should_trace_mode(True, False, "development"))
        self.assertFalse(CONTROL.should_trace_mode(True, False, "aot"))
        self.assertTrue(CONTROL.should_trace_mode(True, True, "aot"))
        self.assertFalse(CONTROL.should_trace_mode(False, True, "aot"))

    def test_stack_limits_are_bound_to_trace_process(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            traces = [{"file": "bn-gc-42-3.bin"}, {"file": "bn-gc-42-4.bin"}]
            limits = directory / "stack-limits-42.json"
            limits.write_text(
                json.dumps(
                    {
                        "pid": 42,
                        "threadId": 7,
                        "low": "100",
                        "high": "200",
                        "executableModuleBase": "300",
                    }
                )
            )
            self.assertEqual(
                CONTROL.inspect_stack_limits(directory, traces)["threadId"], 7
            )
            for record in (
                {
                    "pid": 43,
                    "threadId": 7,
                    "low": "100",
                    "high": "200",
                    "executableModuleBase": "300",
                },
                {
                    "pid": 42,
                    "threadId": 7,
                    "low": "200",
                    "high": "100",
                    "executableModuleBase": "300",
                },
                {
                    "pid": 42,
                    "threadId": 0,
                    "low": "100",
                    "high": "200",
                    "executableModuleBase": "300",
                },
                {
                    "pid": 42,
                    "threadId": 7,
                    "low": "100",
                    "high": "200",
                    "executableModuleBase": "0",
                },
            ):
                limits.write_text(json.dumps(record))
                with self.assertRaises(ValueError):
                    CONTROL.inspect_stack_limits(directory, traces)
            with self.assertRaises(ValueError):
                CONTROL.inspect_stack_limits(
                    directory, traces + [{"file": "bn-gc-43-4.bin"}]
                )

    def test_collector_trace_rejects_missing_overflow_and_truncation(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(directory)
            trace = directory / "bn-gc-1-1.bin"
            header = lambda attempted, written: struct.pack(
                "<8sIIQQQ", b"BNGCTRC1", 1, 24, 1, attempted, written
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(
                    directory, normal_edges=True, scan_slots=True
                )
            trace.write_bytes(
                header(5, 5)
                + b"".join(struct.pack("<QQII", 1, 2, kind, 0) for kind in range(1, 6))
            )
            self.assertEqual(
                CONTROL.inspect_collector_traces(
                    directory, normal_edges=True, scan_slots=True
                )[0]["records"],
                5,
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(directory, normal_edges=True)
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(
                    directory, normal_edges=True, scan_slots=True, scan_origins=True
                )
            trace.write_bytes(
                header(6, 6)
                + b"".join(struct.pack("<QQII", 1, 2, kind, 0) for kind in range(1, 7))
            )
            self.assertEqual(
                CONTROL.inspect_collector_traces(
                    directory, normal_edges=True, scan_slots=True, scan_origins=True
                )[0]["records"],
                6,
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(
                    directory,
                    normal_edges=True,
                    scan_slots=True,
                    scan_origins=True,
                    clear_bounds=True,
                )
            trace.write_bytes(
                header(8, 8)
                + b"".join(
                    struct.pack("<QQII", 1, 2, kind, 0)
                    for kind in (1, 2, 3, 4, 5, 6, 9, 10)
                )
            )
            self.assertEqual(
                CONTROL.inspect_collector_traces(
                    directory,
                    normal_edges=True,
                    scan_slots=True,
                    scan_origins=True,
                    clear_bounds=True,
                )[0]["records"],
                8,
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(
                    directory,
                    normal_edges=True,
                    scan_slots=True,
                    scan_origins=True,
                    clear_bounds=True,
                    unwind=True,
                )
            trace.write_bytes(
                header(11, 11)
                + b"".join(
                    struct.pack("<QQII", 1, 2, kind, 0)
                    for kind in (1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 13)
                )
            )
            self.assertEqual(
                CONTROL.inspect_collector_traces(
                    directory,
                    normal_edges=True,
                    scan_slots=True,
                    scan_origins=True,
                    clear_bounds=True,
                    unwind=True,
                )[0]["records"],
                11,
            )
            options = {
                "normal_edges": True,
                "scan_slots": True,
                "scan_origins": True,
                "clear_bounds": True,
                "unwind": True,
            }
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(directory, weak_refs=True, **options)
            trace.write_bytes(
                header(12, 12)
                + b"".join(
                    struct.pack("<QQII", 1, 2, kind, 0)
                    for kind in (1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 15)
                )
            )
            self.assertEqual(
                CONTROL.inspect_collector_traces(directory, weak_refs=True, **options)[
                    0
                ]["records"],
                12,
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(directory, **options)
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(
                    directory, weak_refs=True, root_callers=True, **options
                )
            trace.write_bytes(
                header(16, 16)
                + b"".join(
                    struct.pack("<QQII", 1, 2, kind, 0)
                    for kind in (1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 15, 16, 17)
                )
                + struct.pack("<QQII", 0, 2, 2, 0)
                + struct.pack("<QQII", 0, 2, 3, 0)
            )
            self.assertEqual(
                CONTROL.inspect_collector_traces(
                    directory, weak_refs=True, root_callers=True, **options
                )[0]["records"],
                16,
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(directory, weak_refs=True, **options)
            # Some modes never perform a hidden parentless append. Require at
            # least one caller kind and account for each observed append.
            trace.write_bytes(
                header(14, 14)
                + b"".join(
                    struct.pack("<QQII", 1, 2, kind, 0)
                    for kind in (1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 15, 17)
                )
                + struct.pack("<QQII", 0, 2, 3, 0)
            )
            self.assertEqual(
                CONTROL.inspect_collector_traces(
                    directory, weak_refs=True, root_callers=True, **options
                )[0]["records"],
                14,
            )
            # Development may not exercise the compiled-image fast appender.
            self.assertEqual(
                CONTROL.inspect_collector_traces(
                    directory,
                    weak_refs=True,
                    root_callers=True,
                    fast_edges=True,
                    require_fast_parent=False,
                    **options,
                )[0]["records"],
                14,
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(
                    directory,
                    weak_refs=True,
                    root_callers=True,
                    fast_edges=True,
                    **options,
                )
            fast_rows = [
                (1, 2, kind, 0)
                for kind in (1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 15, 17)
            ] + [(0, 2, 3, 0), (0, 5, 21, 0), (7, 5, 21, 0)]
            trace.write_bytes(
                header(len(fast_rows), len(fast_rows))
                + b"".join(struct.pack("<QQII", *row) for row in fast_rows)
            )
            self.assertEqual(
                CONTROL.inspect_collector_traces(
                    directory,
                    weak_refs=True,
                    root_callers=True,
                    fast_edges=True,
                    **options,
                )[0]["records"],
                len(fast_rows),
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(
                    directory, weak_refs=True, root_callers=True, **options
                )
            stack_rows = [
                (1, 2, kind, 0)
                for kind in (1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 15, 17)
            ] + [(0, 2, 3, 0), (99, 2, 18, 0), (99, 200, 19, 0), (200, 100, 20, 0)]
            trace.write_bytes(
                header(len(stack_rows), len(stack_rows))
                + b"".join(struct.pack("<QQII", *row) for row in stack_rows)
            )
            self.assertEqual(
                CONTROL.inspect_collector_traces(
                    directory,
                    weak_refs=True,
                    root_callers=True,
                    parent_stacks=True,
                    **options,
                )[0]["records"],
                len(stack_rows),
            )
            stack_rows.pop()
            trace.write_bytes(
                header(len(stack_rows), len(stack_rows))
                + b"".join(struct.pack("<QQII", *row) for row in stack_rows)
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(
                    directory,
                    weak_refs=True,
                    root_callers=True,
                    parent_stacks=True,
                    **options,
                )
            trace.write_bytes(header(2, 1) + bytes(24))
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(directory)
            trace.write_bytes(header(1, 1) + bytes(23))
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(directory)
            trace.write_bytes(header(1, 1) + bytes(24))
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(directory)
            trace.write_bytes(
                header(2, 2)
                + struct.pack("<QQII", 1, 2, 1, 0)
                + struct.pack("<QQII", 2, 3, 2, 0)
            )
            self.assertEqual(
                CONTROL.inspect_collector_traces(directory)[0]["records"], 2
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(directory, normal_edges=True)
            trace.write_bytes(
                header(3, 3)
                + struct.pack("<QQII", 1, 2, 1, 0)
                + struct.pack("<QQII", 2, 3, 2, 0)
                + struct.pack("<QQII", 3, 4, 3, 0)
            )
            self.assertEqual(
                CONTROL.inspect_collector_traces(directory, normal_edges=True)[0][
                    "records"
                ],
                3,
            )
            with self.assertRaises(ValueError):
                CONTROL.inspect_collector_traces(directory)

    def test_setting_and_effective_dump(self):
        self.assertIsNone(CONTROL.narrow_scan_setting({}))
        self.assertEqual(
            CONTROL.narrow_scan_setting({"BUN_JSC_useNarrowReferenceScan": "0"}), "0"
        )
        self.assertFalse(
            CONTROL.effective_narrow_scan(" useNarrowReferenceScan=false\n")
        )
        self.assertTrue(CONTROL.effective_narrow_scan(" useNarrowReferenceScan=true\n"))
        for value in ("", "2", "true"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                CONTROL.narrow_scan_setting({"BUN_JSC_useNarrowReferenceScan": value})
        for dump in ("", "useNarrowReferenceScan=false\nuseNarrowReferenceScan=true\n"):
            with self.subTest(dump=dump), self.assertRaises(ValueError):
                CONTROL.effective_narrow_scan(dump)


if __name__ == "__main__":
    unittest.main()
