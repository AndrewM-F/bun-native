"""Baseline provenance and subprocess safety; no fixture is claimed as AOT/native."""

import io
import json
import os
import platform
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.quality.native_harness import native_baseline as BASELINE

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "benchmarks/native-baseline.py"


def cancellation_process_evidence(observed):
    """Capture bounded wait-channel data for identity-matched owned PIDs."""
    table = BASELINE.NATIVE_INPUT.process_table()
    result = []
    for pid, started in observed.items():
        row = table.get(pid)
        if row is None or row["start_ticks"] != started:
            result.append({"pid": pid, "identity": "gone-or-changed"})
            continue
        entry = {
            "pid": pid,
            "identity": "matched",
            "state": row["state"],
            "threads": [],
        }
        try:
            tasks = sorted(
                (Path("/proc") / str(pid) / "task").iterdir(), key=lambda p: p.name
            )
            entry["threads_truncated"] = len(tasks) > 16
            for task in tasks[:16]:
                try:
                    with (task / "wchan").open() as stream:
                        wait = stream.read(256).strip()
                except OSError as error:
                    wait = type(error).__name__
                entry["threads"].append({"tid": task.name, "wchan": wait})
        except OSError as error:
            entry["task_error"] = type(error).__name__
        result.append(entry)
    return result


def supervisor_stack(supervisor, stack):
    """Request a single Python stack only after the cancellation deadline."""
    if supervisor.poll() is not None:
        return "supervisor exited"
    supervisor.send_signal(signal.SIGUSR1)
    deadline = time.monotonic() + 0.25
    with stack.open("rb") as stream:
        data = bytearray()
        while len(data) < 8192 and time.monotonic() < deadline:
            data.extend(stream.read(8192 - len(data)))
            if b"in <module>\n" in data:
                break
            time.sleep(0.005)
    return data.decode(errors="replace") or "no stack received"


class ProvenanceTests(unittest.TestCase):
    def setUp(self):
        # Inert Linux metadata fixtures must not inherit the test host's CPU
        # spelling (macOS reports arm64 rather than Linux's aarch64).
        self.enterContext(
            patch.object(BASELINE.platform, "machine", return_value="x86_64")
        )
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.repository = root / "repository"
        self.package = root / "package"
        self.repository.mkdir()
        self.package.mkdir()
        for directory in ["core", "protocol", "runtime"]:
            path = self.repository / f"packages/{directory}/src/index.ts"
            path.parent.mkdir(parents=True)
            path.write_text("source fixture\n")
        for relative in BASELINE.expected_sources(self.repository):
            path = self.repository / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("source fixture\n")
        pins = {"bun": {"cliRevision": "fixture"}}
        (self.repository / "toolchain.json").write_text(json.dumps(pins))
        self.manifest = {
            "schemaVersion": 1,
            "entrypoint": "examples/native-window/main.ts",
            "verification": {"aotCompiledProgram": "passed", "jitOmission": "passed"},
            "target": {
                "os": "linux",
                "architecture": {"x86_64": "x64", "aarch64": "arm64"}.get(
                    platform.machine()
                ),
            },
            "toolchain": pins,
            "source": {
                "files": [
                    {"path": path, **BASELINE.fingerprint(self.repository / path)}
                    for path in sorted(BASELINE.expected_sources(self.repository))
                ]
            },
        }
        for key, name in [
            ("application", "native-window"),
            ("host", "bun-native-host"),
        ]:
            path = self.package / name
            path.write_text("inert provenance fixture; never executed\n")
            os.chmod(path, 0o700)
            self.manifest[key] = {"file": name, **BASELINE.fingerprint(path)}
        self.manifest["host"]["profile"] = "release"
        self.manifest["host"]["placement"] = "bundled"
        self.manifest["application"]["inspection"] = {"hasCompiledProgram": True}
        self.save_manifest()

    def save_manifest(self):
        (self.package / "manifest.json").write_text(json.dumps(self.manifest))

    def test_added_native_crate_is_bound_and_cannot_be_omitted_or_changed(self):
        manifest = self.repository / "native/macos-surface/Cargo.toml"
        source = manifest.parent / "src/lib.rs"
        source.parent.mkdir(parents=True)
        manifest.write_text("inert native-source manifest fixture\n")
        source.write_text("inert native-source fixture; never compiled\n")
        paths = BASELINE.expected_sources(self.repository)
        self.assertIn("native/macos-surface/Cargo.toml", paths)
        self.assertIn("native/macos-surface/src/lib.rs", paths)
        with self.assertRaisesRegex(ValueError, "every current"):
            BASELINE.verify_sources(self.repository, self.manifest)
        self.manifest["source"]["files"] = [
            {"path": path, **BASELINE.fingerprint(self.repository / path)}
            for path in sorted(paths)
        ]
        BASELINE.verify_sources(self.repository, self.manifest)
        source.write_text("changed native-source fixture\n")
        with self.assertRaises(ValueError):
            BASELINE.verify_sources(self.repository, self.manifest)

    def add_vendor_sources(self):
        # Define the fixture independently of the inventory under test. Assets
        # and build scripts affect native binaries just as Rust source does.
        required = {
            "native/vendor/with-build/Cargo.toml",
            "native/vendor/with-build/build.rs",
            "native/vendor/with-build/src/lib.rs",
            "native/vendor/with-build/src/nested/module.rs",
            "native/vendor/with-build/src/shaders/clear.frag",
            "native/vendor/with-build/src/assets/data.bin",
            "native/vendor/without-build/Cargo.toml",
            "native/vendor/without-build/src/lib.rs",
        }
        excluded = {
            "native/vendor/with-build/README.md",
            "native/vendor/with-build/examples/standalone.rs",
            "native/vendor/with-build/target/generated.rs",
        }
        for name in required | excluded:
            path = self.repository / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"inert fixture for {name}\n")
        self.manifest["source"]["files"].extend(
            {"path": name, **BASELINE.fingerprint(self.repository / name)}
            for name in sorted(required)
        )
        return required, excluded

    def test_vendor_compile_inputs_are_complete_without_build_outputs_or_examples(self):
        required, excluded = self.add_vendor_sources()
        BASELINE.verify_sources(self.repository, self.manifest)
        expected = BASELINE.expected_sources(self.repository)
        self.assertTrue(required <= expected)
        self.assertFalse(excluded & expected)
        self.assertNotIn("native/vendor/without-build/build.rs", expected)

    def test_vendor_missing_changed_duplicate_and_unexpected_sources_are_rejected(self):
        required, excluded = self.add_vendor_sources()
        records = list(self.manifest["source"]["files"])
        BASELINE.verify_sources(self.repository, self.manifest)
        for name in sorted(required):
            with self.subTest(path=name, change="omitted"):
                self.manifest["source"]["files"] = [
                    record for record in records if record["path"] != name
                ]
                with self.assertRaisesRegex(ValueError, "every current"):
                    BASELINE.verify_sources(self.repository, self.manifest)
            self.manifest["source"]["files"] = records
            path = self.repository / name
            original = path.read_bytes()
            with self.subTest(path=name, change="tampered"):
                path.write_bytes(original + b"changed after the build\n")
                with self.assertRaisesRegex(
                    ValueError, "Source differs from the AOT build"
                ):
                    BASELINE.verify_sources(self.repository, self.manifest)
                path.write_bytes(original)
        vendor_record = next(record for record in records if record["path"] in required)
        additions = [vendor_record] + [
            {"path": name, **BASELINE.fingerprint(self.repository / name)}
            for name in sorted(excluded)
        ]
        for added in additions:
            with self.subTest(extra=added["path"]):
                self.manifest["source"]["files"] = [*records, added]
                with self.assertRaisesRegex(ValueError, "every current"):
                    BASELINE.verify_sources(self.repository, self.manifest)

    def test_native_inventory_helper_identity_is_required_and_cannot_change(self):
        name = "experiments/aot-gpui/native-sources.ts"
        self.assertIn(name, BASELINE.expected_sources(self.repository))
        BASELINE.verify_sources(self.repository, self.manifest)
        records = self.manifest["source"]["files"]
        self.manifest["source"]["files"] = [
            record for record in records if record["path"] != name
        ]
        with self.assertRaisesRegex(ValueError, "every current"):
            BASELINE.verify_sources(self.repository, self.manifest)
        self.manifest["source"]["files"] = records
        (self.repository / name).write_text("changed inventory implementation\n")
        with self.assertRaisesRegex(ValueError, "Source differs from the AOT build"):
            BASELINE.verify_sources(self.repository, self.manifest)

    def test_duplicate_and_unexpected_source_records_are_rejected(self):
        records = list(self.manifest["source"]["files"])
        for added in (
            records[0],
            {"path": "unexpected.ts", "bytes": 0, "sha256": "0" * 64},
        ):
            with self.subTest(path=added["path"]):
                self.manifest["source"]["files"] = [*records, added]
                with self.assertRaisesRegex(ValueError, "every current"):
                    BASELINE.verify_sources(self.repository, self.manifest)

    def commit_fixture(self):
        def git(*arguments):
            return subprocess.check_output(
                ["git", *arguments],
                cwd=self.repository,
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()

        git("init", "--quiet")
        git("add", ".")
        git(
            "-c",
            "user.name=Source contract fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "--quiet",
            "-m",
            "fixture",
        )
        return git("rev-parse", "HEAD")

    def test_revision_bound_inventory_preserves_current_helper_requirements(self):
        commit = self.commit_fixture()
        self.manifest["source"].update(commit=commit, dirty=False)
        BASELINE.verify_sources(self.repository, self.manifest, source_commit=commit)
        records = list(self.manifest["source"]["files"])
        self.manifest["source"]["files"] = [
            record
            for record in records
            if record["path"] != "experiments/aot-gpui/native-sources.ts"
        ]
        with self.assertRaisesRegex(ValueError, "every current"):
            BASELINE.verify_sources(
                self.repository, self.manifest, source_commit=commit
            )
        self.manifest["source"]["files"] = records
        (self.repository / "experiments/aot-gpui/native-sources.ts").unlink()
        with self.assertRaisesRegex(ValueError, "clean checkout"):
            BASELINE.verify_sources(
                self.repository, self.manifest, source_commit=commit
            )

    def test_historical_contract_is_explicit_clean_and_bound_to_real_commit(self):
        helper = "experiments/aot-gpui/native-sources.ts"
        (self.repository / helper).unlink()
        self.manifest["source"]["files"] = [
            record
            for record in self.manifest["source"]["files"]
            if record["path"] != helper
        ]
        commit = self.commit_fixture()
        self.manifest["source"].update(commit=commit, dirty=False)
        BASELINE.verify_sources(self.repository, self.manifest, source_commit=commit)
        with self.assertRaisesRegex(ValueError, "every current"):
            BASELINE.verify_sources(self.repository, self.manifest)
        for invalid in ("main", "0" * 40):
            with self.subTest(commit=invalid), self.assertRaises(ValueError):
                BASELINE.verify_sources(
                    self.repository, self.manifest, source_commit=invalid
                )
        for name, value in (("commit", "0" * 40), ("dirty", True)):
            original = self.manifest["source"][name]
            self.manifest["source"][name] = value
            with self.assertRaisesRegex(ValueError, "clean source inventory commit"):
                BASELINE.verify_sources(
                    self.repository, self.manifest, source_commit=commit
                )
            self.manifest["source"][name] = original
        self.manifest["source"]["files"].append(
            {"path": helper, "bytes": 0, "sha256": "0" * 64}
        )
        with self.assertRaisesRegex(ValueError, "every current"):
            BASELINE.verify_sources(
                self.repository, self.manifest, source_commit=commit
            )

    def test_matching_linux_architectures_validate_without_executing_artifacts(self):
        for machine, architecture in (("x86_64", "x64"), ("aarch64", "arm64")):
            with (
                self.subTest(machine=machine),
                patch.object(BASELINE.platform, "machine", return_value=machine),
            ):
                self.manifest["target"]["architecture"] = architecture
                self.save_manifest()
                self.assertEqual(
                    BASELINE.verify_package(self.package, self.repository),
                    self.manifest,
                )

    def test_wrong_target_or_unknown_architecture_is_rejected(self):
        for operating_system, architecture, machine in (
            ("darwin", "x64", "x86_64"),
            ("linux", "arm64", "x86_64"),
            ("linux", "x64", "unknown"),
        ):
            with (
                self.subTest(
                    os=operating_system, architecture=architecture, machine=machine
                ),
                patch.object(BASELINE.platform, "machine", return_value=machine),
                self.assertRaisesRegex(
                    ValueError, "does not target this Linux architecture"
                ),
            ):
                self.manifest["target"] = {
                    "os": operating_system,
                    "architecture": architecture,
                }
                self.save_manifest()
                BASELINE.verify_package(self.package, self.repository)

    def test_changed_binary_is_rejected_before_any_trial(self):
        (self.package / "native-window").write_text("changed after inspection\n")
        with self.assertRaisesRegex(ValueError, "differs from its inspected build"):
            BASELINE.verify_package(self.package, self.repository)

    def test_changed_development_source_cannot_be_compared_to_old_aot(self):
        (self.repository / "examples/native-window/main.ts").write_text(
            "different workload\n"
        )
        with self.assertRaisesRegex(ValueError, "Source differs from the AOT build"):
            BASELINE.verify_package(self.package, self.repository)

    def test_changed_package_resolution_cannot_be_compared_to_old_aot(self):
        (self.repository / "packages/runtime/package.json").write_text(
            '{"exports":"./different.ts"}\n'
        )
        with self.assertRaisesRegex(ValueError, "Source differs from the AOT build"):
            BASELINE.verify_package(self.package, self.repository)

    def test_core_source_changes_cannot_be_compared_to_old_aot(self):
        (self.repository / "packages/core/src/index.ts").write_text(
            "changed public application behavior\n"
        )
        with self.assertRaisesRegex(ValueError, "Source differs from the AOT build"):
            BASELINE.verify_package(self.package, self.repository)

    def test_manifest_must_include_shared_fixture_content(self):
        self.manifest["source"]["files"] = [
            record
            for record in self.manifest["source"]["files"]
            if record["path"] != "examples/native-window/content.ts"
        ]
        self.save_manifest()
        with self.assertRaisesRegex(
            ValueError, "every current application/host source"
        ):
            BASELINE.verify_package(self.package, self.repository)

    def test_another_compiled_fixture_cannot_be_a_window_baseline(self):
        self.manifest["entrypoint"] = "tests/native/input-race.ts"
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "native-window fixture"):
            BASELINE.verify_package(self.package, self.repository)

    def test_external_host_cannot_be_mistaken_for_the_bundled_baseline(self):
        self.manifest["host"]["placement"] = "external"
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "matching bundled native host"):
            BASELINE.verify_package(self.package, self.repository)

    def test_debug_host_cannot_be_presented_as_production_baseline(self):
        self.manifest["host"]["profile"] = "dev"
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "release-profile host"):
            BASELINE.verify_package(self.package, self.repository)

    def test_unverified_jit_omission_cannot_qualify_as_aot(self):
        self.manifest["verification"]["jitOmission"] = "not-tested"
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "JIT-omission inspection"):
            BASELINE.verify_package(self.package, self.repository)

    def test_manifest_cannot_select_source_paths_outside_repository(self):
        self.manifest["source"]["files"][0]["path"] = "../private.txt"
        self.save_manifest()
        with self.assertRaisesRegex(
            ValueError, "every current application/host source"
        ):
            BASELINE.verify_package(self.package, self.repository)

    def test_missing_display_reports_unsupported_without_executing_artifacts(self):
        output = Path(self.temporary.name) / "unsupported"
        environment = dict(os.environ)
        environment.pop("DISPLAY", None)
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--output",
                str(output),
                "--package",
                str(self.package),
                "--bun",
                str(self.package / "does-not-exist"),
            ],
            check=False,
            env=environment,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads((output / "summary.json").read_text())
        self.assertEqual(report["status"], "unsupported")
        self.assertEqual(report["trials"], [])

    @unittest.skipUnless(
        sys.platform == "linux" and BASELINE.NATIVE_INPUT.proc_identity_matches(),
        "Linux process IDs and /proc must share a PID namespace",
    )
    def test_timeout_evidence_only_reads_identity_matched_processes(self):
        pid = os.getpid()
        started = BASELINE.NATIVE_INPUT.process_table()[pid]["start_ticks"]
        evidence = cancellation_process_evidence({pid: started, -1: 0})
        self.assertEqual(evidence[0]["pid"], pid)
        self.assertEqual(evidence[0]["identity"], "matched")
        self.assertLessEqual(len(evidence[0]["threads"]), 16)
        self.assertEqual(evidence[1], {"pid": -1, "identity": "gone-or-changed"})
        self.assertEqual(
            cancellation_process_evidence({pid: started + 1}),
            [{"pid": pid, "identity": "gone-or-changed"}],
        )

    @unittest.skipUnless(
        sys.platform == "linux" and BASELINE.NATIVE_INPUT.proc_identity_matches(),
        "Linux process IDs and /proc must share a PID namespace",
    )
    def test_sigterm_after_wait_lock_acquisition_does_not_strand_child(self):
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts/quality/baseline-signal-lock-control.py"),
                "--current-only",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        current = json.loads(result.stdout)["cases"]["current"]
        self.assertFalse(current["timeout"])
        self.assertEqual(current["exit"], 42)

    @unittest.skipUnless(sys.platform != "win32", "POSIX SIGTERM semantics required")
    def test_sigterm_does_not_escape_the_subprocess_wait(self):
        class Trial:
            pid = 12345
            wait_calls = 0
            signal_returned = False

            def wait(self, timeout):
                self.wait_calls += 1
                if self.wait_calls == 1:
                    signal.raise_signal(signal.SIGTERM)
                    self.signal_returned = True
                    raise subprocess.TimeoutExpired("trial", timeout)
                return 0

            def poll(self):
                return None

        trial = Trial()
        with (
            patch.object(BASELINE.subprocess, "Popen", return_value=trial),
            patch.object(BASELINE.os, "killpg") as kill,
            self.assertRaises(InterruptedError),
        ):
            BASELINE.run_trial(
                [], os.environ, Path(self.temporary.name) / "wait.log", 5
            )
        self.assertTrue(trial.signal_returned, "Signal handler escaped inside wait")
        self.assertEqual(trial.wait_calls, 2)
        kill.assert_called_once_with(trial.pid, signal.SIGTERM)

    @unittest.skipUnless(sys.platform != "win32", "POSIX process groups required")
    def test_trial_timeout_still_raises_and_reaps(self):
        log = Path(self.temporary.name) / "timeout.log"
        with self.assertRaises(subprocess.TimeoutExpired):
            BASELINE.run_trial(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                os.environ,
                log,
                0.05,
            )

    @unittest.skipUnless(
        sys.platform == "linux" and BASELINE.NATIVE_INPUT.proc_identity_matches(),
        "Linux process IDs and /proc must share a PID namespace",
    )
    def test_sigterm_during_spawn_reaps_the_started_trial(self):
        BASELINE.NATIVE_INPUT.enable_subreaper()
        directory = Path(self.temporary.name)
        log = directory / "trial.log"
        received = directory / "signal-received"
        release = directory / "release-launch"
        code = """
import os, signal, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from scripts.quality.native_harness import native_baseline as baseline
log, received, release = map(Path, sys.argv[2:])
real_popen = baseline.subprocess.Popen
real_signal = signal.signal
def delayed_popen(*args, **kwargs):
    process = real_popen(*args, **kwargs)
    while not release.exists():
        time.sleep(0.01)
    return process
def traced_signal(signum, handler):
    if signum == signal.SIGTERM and callable(handler):
        def traced(signum, frame):
            try:
                handler(signum, frame)
            finally:
                received.write_text('received')
        return real_signal(signum, traced)
    return real_signal(signum, handler)
baseline.subprocess.Popen = delayed_popen
signal.signal = traced_signal
try:
    baseline.run_trial(
        [sys.executable, '-c', 'import os,time; print(os.getpid(),flush=True); time.sleep(30)'],
        os.environ, log, 20,
    )
except InterruptedError:
    raise SystemExit(42)
raise SystemExit('Cancellation did not interrupt the trial')
"""
        supervisor = subprocess.Popen(
            [
                sys.executable,
                "-c",
                code,
                str(ROOT),
                str(log),
                str(received),
                str(release),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        observed = {}
        try:
            deadline = time.monotonic() + 5
            while not log.exists() or not log.read_text().strip():
                self.assertIsNone(supervisor.poll(), "Supervisor exited before trial")
                if time.monotonic() >= deadline:
                    self.fail("Supervised child did not report its PID")
                time.sleep(0.01)
            child = int(log.read_text().strip())
            table = BASELINE.NATIVE_INPUT.process_table()
            for pid in [supervisor.pid, child]:
                observed[pid] = table[pid]["start_ticks"]
            supervisor.send_signal(signal.SIGTERM)
            deadline = time.monotonic() + 5
            while not received.exists():
                self.assertIsNone(supervisor.poll(), "Supervisor exited before signal")
                if time.monotonic() >= deadline:
                    self.fail("Supervisor did not receive SIGTERM during launch")
                time.sleep(0.01)
            release.touch()
            _, stderr = supervisor.communicate(timeout=5)
            self.assertEqual(supervisor.returncode, 42, stderr)
            remaining = BASELINE.NATIVE_INPUT.process_table().get(child)
            self.assertTrue(
                remaining is None or remaining["start_ticks"] != observed[child],
                "Cancellation during launch retained the running trial or a zombie",
            )
        finally:
            release.touch()
            if not observed:
                observed = {
                    row["pid"]: row["start_ticks"]
                    for row in BASELINE.NATIVE_INPUT.owned_processes(
                        supervisor.pid, BASELINE.NATIVE_INPUT.process_table()
                    )
                }
            BASELINE.NATIVE_INPUT.cleanup(supervisor, observed)
            supervisor.stdout.close()
            supervisor.stderr.close()

    @unittest.skipUnless(
        sys.platform == "linux" and BASELINE.NATIVE_INPUT.proc_identity_matches(),
        "Linux process IDs and /proc must share a PID namespace",
    )
    def test_supervisor_sigterm_stops_and_reaps_the_running_trial(self):
        self.run_cancellation_trial(cancel=True)

    @unittest.skipUnless(
        sys.platform == "linux" and BASELINE.NATIVE_INPUT.proc_identity_matches(),
        "Linux process IDs and /proc must share a PID namespace",
    )
    def test_timeout_reports_live_trial_stack_and_preserves_deadline(self):
        # Withhold SIGTERM to exercise the real timeout path without a five-second delay.
        with (
            patch.object(sys, "stderr", new_callable=io.StringIO) as diagnostics,
            self.assertRaises(subprocess.TimeoutExpired) as raised,
        ):
            self.run_cancellation_trial(cancel=False)
        self.assertEqual(raised.exception.timeout, 0)
        self.assertIn("in run_trial", diagnostics.getvalue())

    def run_cancellation_trial(self, *, cancel):
        BASELINE.NATIVE_INPUT.enable_subreaper()
        log = Path(self.temporary.name) / "trial.log"
        stack = log.with_suffix(".stack")
        code = """
import faulthandler
import os
import signal
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
from scripts.quality.native_harness import native_baseline as baseline

trace = open(sys.argv[3], "wb")
faulthandler.register(signal.SIGUSR1, file=trace, all_threads=False)
try:
    baseline.run_trial(
        [sys.executable, "-c", "import os,time; print(os.getpid(),flush=True); time.sleep(30)"],
        os.environ, Path(sys.argv[2]), 20,
    )
except InterruptedError as error:
    print(str(error), flush=True)
    raise SystemExit(42)
raise SystemExit("Cancellation did not interrupt the running trial")
"""
        supervisor = subprocess.Popen(
            [sys.executable, "-c", code, str(ROOT), str(log), str(stack)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        observed = {}
        try:
            deadline = time.monotonic() + 3
            while not log.exists() or not log.read_text().strip():
                self.assertIsNone(supervisor.poll(), "Supervisor exited before trial")
                if time.monotonic() >= deadline:
                    self.fail(
                        "Supervised child did not report its PID within 3 seconds"
                    )
                time.sleep(0.01)
            child = int(log.read_text().strip())
            table = BASELINE.NATIVE_INPUT.process_table()
            for pid in [supervisor.pid, child]:
                observed[pid] = table[pid]["start_ticks"]
            if cancel:
                supervisor.send_signal(signal.SIGTERM)
            try:
                stdout, stderr = supervisor.communicate(timeout=5 if cancel else 0)
            except subprocess.TimeoutExpired:
                try:
                    print(
                        "Cancellation timeout process evidence:",
                        json.dumps(cancellation_process_evidence(observed)),
                        file=sys.stderr,
                        flush=True,
                    )
                    print(
                        "Cancellation timeout supervisor stack:",
                        supervisor_stack(supervisor, stack),
                        file=sys.stderr,
                        flush=True,
                    )
                except Exception as diagnostic_error:  # noqa: BLE001 - preserve the original timeout
                    print(
                        "Cancellation timeout evidence failed:",
                        type(diagnostic_error).__name__,
                        file=sys.stderr,
                        flush=True,
                    )
                raise
            self.assertEqual(supervisor.returncode, 42, stderr)
            self.assertIn("Native baseline received signal", stdout)
            remaining = BASELINE.NATIVE_INPUT.process_table().get(child)
            self.assertTrue(
                remaining is None or remaining["start_ticks"] != observed[child],
                "Cancellation retained the running trial or an unreaped zombie",
            )
        finally:
            if not observed:
                observed = {
                    row["pid"]: row["start_ticks"]
                    for row in BASELINE.NATIVE_INPUT.owned_processes(
                        supervisor.pid, BASELINE.NATIVE_INPUT.process_table()
                    )
                }
            BASELINE.NATIVE_INPUT.cleanup(supervisor, observed)
            supervisor.stdout.close()
            supervisor.stderr.close()


class MeasurementTests(unittest.TestCase):
    def test_concurrent_and_coarse_observations_remain_distinct(self):
        # Inert metric fixture: this does not execute or qualify native input.
        measurements = {
            "time_to_window_observed_ms": 100,
            "time_to_first_paint_report_observed_ms": 80,
            "time_to_expected_initial_paint_report_observed_ms": 120,
            "sampled_peak_tree_rss_bytes": 1000,
            "input_start_to_matching_app_event_observed_ms": 110,
            "input_start_to_matching_paint_report_observed_ms": 120,
            "native_paint_file_observation": {"command_start_to_paint_observed_ms": 20},
            "idle": {"median_tree_rss_bytes": 800, "maximum_tree_rss_bytes": 900},
            "os_close_requested_ms": 400,
            "application_exit_observed_ms": 450,
        }
        values = BASELINE.metrics({"measurements": measurements})
        self.assertEqual(
            values["input_start_to_matching_paint_report_observed_ms"], 120
        )
        self.assertEqual(values["input_command_to_paint_record_observed_ms"], 20)
        self.assertEqual(values["os_close_to_app_exit_observed_ms"], 50)
        del measurements["native_paint_file_observation"]
        with self.assertRaises(KeyError):
            BASELINE.metrics({"measurements": measurements})

    def test_invalid_samples_cannot_be_aggregated_as_timing_or_memory(self):
        for samples in [
            [],
            [True],
            [None],
            ["1"],
            [-1],
            [float("nan")],
            [float("inf")],
        ]:
            with (
                self.subTest(samples=samples),
                self.assertRaisesRegex(ValueError, "finite, nonnegative"),
            ):
                BASELINE.distribution(samples)


if __name__ == "__main__":
    unittest.main()
