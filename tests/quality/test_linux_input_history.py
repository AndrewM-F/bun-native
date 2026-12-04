import hashlib
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "linux_input_history", ROOT / "benchmarks/comparison/linux-input-history-check.py"
)
HISTORY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HISTORY)
RUNTIME_SPEC = importlib.util.spec_from_file_location(
    "linux_input_runtime", ROOT / "benchmarks/comparison/linux-input-runtime.py"
)
RUNTIME = importlib.util.module_from_spec(RUNTIME_SPEC)
RUNTIME_SPEC.loader.exec_module(RUNTIME)


class LinuxInputHistoryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for index, commit in enumerate(HISTORY.COMMITS):
            directory = self.root / f"block-{index}"
            (directory / "core").mkdir(parents=True)
            artifact = directory / "core/application"
            artifact.write_bytes(b"compiled application")
            paint = {
                "renderer": {"nonce": str(index), "gpu": {"device": "software"}},
                "paint": {"nodes": [{"id": 1}]},
            }
            report = {
                "status": "passed",
                "source": {"commit": commit, "dirty": False},
                "toolchain": {"bunRevision": HISTORY.REVISIONS[commit]},
                "target": {"os": "linux", "cpuModels": ["test"]},
                "nativeHost": {"sha256": HISTORY.HOSTS[index]},
                "launches": [
                    {
                        "status": "passed",
                        "adapter": "core",
                        "mode": mode,
                        "trial": trial,
                        "warmup": trial == 0,
                    }
                    for mode in ("development", "aot")
                    for trial in range(4)
                ],
                "builds": {
                    "core": {
                        "aot": {
                            "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
                            "inspection": {"hasCompiledProgram": True},
                            "runtimeFeatures": {"jit": "unused"},
                        }
                    }
                },
                "calibrations": [
                    {"adapter": "core", "mode": mode, "initial": paint, "final": paint}
                    for mode in ("development", "aot")
                ],
                "inputLaunches": [
                    {
                        "mode": mode,
                        "adapter": "core",
                        "trial": trial,
                        "status": "passed",
                        "commandStartToPaintObservedMs": 2.0,
                    }
                    for mode in ("development", "aot")
                    for trial in range(1, 16)
                ],
            }
            (directory / "comparison.json").write_text(json.dumps(report))
            (self.root / f"block-{index}.exit").write_text("0\n")

    def mutate(self, index, change):
        path = self.root / f"block-{index}/comparison.json"
        report = json.loads(path.read_text())
        change(report)
        path.write_text(json.dumps(report))

    def test_accepts_only_complete_matched_blocks(self):
        result = HISTORY.check(self.root)
        self.assertEqual(len(result["blocks"]), 8)
        self.assertEqual(result["block_medians_ms"][0]["aot"], 2.0)

    def test_failed_input_and_wrong_paint_are_rejected(self):
        self.mutate(
            1, lambda report: report["inputLaunches"][0].update(status="failed")
        )
        with self.assertRaisesRegex(ValueError, "incomplete"):
            HISTORY.check(self.root)
        self.mutate(
            1, lambda report: report["inputLaunches"][0].update(status="passed")
        )
        self.mutate(
            1,
            lambda report: report["calibrations"][0]["initial"]["paint"].update(
                nodes=[]
            ),
        )
        with self.assertRaisesRegex(ValueError, "same tree"):
            HISTORY.check(self.root)

    def test_same_native_host_is_rejected(self):
        for index in (1, 3, 4, 6):
            self.mutate(
                index,
                lambda report: report["nativeHost"].update(sha256="base"),
            )
        with self.assertRaisesRegex(ValueError, "distinct native hosts"):
            HISTORY.check(self.root)

    def test_changed_host_for_same_source_is_rejected(self):
        self.mutate(2, lambda report: report["nativeHost"].update(sha256="different"))
        with self.assertRaisesRegex(ValueError, "changed its native host"):
            HISTORY.check(self.root)

    def test_changed_aot_and_failed_child_are_rejected(self):
        (self.root / "block-2/core/application").write_bytes(b"different")
        with self.assertRaisesRegex(ValueError, "JIT-unused AOT"):
            HISTORY.check(self.root)
        (self.root / "block-0.exit").write_text("1\n")
        with self.assertRaisesRegex(ValueError, "exited unsuccessfully"):
            HISTORY.check(self.root)

    def test_runtime_control_rejects_other_source_or_host_changes(self):
        host = self.root / "native-host"
        host.write_bytes(b"verified host")
        digest = hashlib.sha256(host.read_bytes()).hexdigest()
        for index in range(4):
            old = index in (0, 3)
            self.mutate(
                index,
                lambda report, old=old: report.update(
                    {
                        "source": {
                            "commit": RUNTIME.COMMIT,
                            "dirty": old,
                            "files": [
                                {
                                    "path": "toolchain.json",
                                    "sha256": RUNTIME.PATCHED
                                    if old
                                    else RUNTIME.CURRENT,
                                },
                                {"path": "source.ts", "sha256": "same"},
                            ],
                        },
                        "toolchain": {
                            "bunRevision": RUNTIME.OLD_REVISION
                            if old
                            else RUNTIME.CURRENT_REVISION
                        },
                        "nativeHost": {"sha256": digest},
                    }
                ),
            )
        self.assertEqual(len(RUNTIME.check(self.root, host)["blocks"]), 4)
        self.mutate(
            1, lambda report: report["source"]["files"][1].update(sha256="changed")
        )
        with self.assertRaisesRegex(ValueError, "changed source files"):
            RUNTIME.check(self.root, host)

    def test_runtime_config_patch_is_exact_and_keeps_compile_arguments(self):
        current = json.dumps(
            {
                "bun": {"revision": "new", "compileArguments": ["compile"]},
                "rust": "same",
            }
        ).encode()
        old = json.dumps(
            {"bun": {"revision": "old", "compileArguments": ["other"]}, "rust": "same"}
        ).encode()
        expected = (
            json.dumps(
                {
                    "bun": {"revision": "old", "compileArguments": ["compile"]},
                    "rust": "same",
                },
                indent=2,
            )
            + "\n"
        ).encode()
        with (
            patch.object(RUNTIME, "CURRENT", RUNTIME.sha(current)),
            patch.object(RUNTIME, "OLD", RUNTIME.sha(old)),
            patch.object(RUNTIME, "PATCHED", RUNTIME.sha(expected)),
        ):
            self.assertEqual(RUNTIME.patched_config(current, old), expected)
            with self.assertRaisesRegex(ValueError, "unexpected input"):
                RUNTIME.patched_config(current + b" ", old)

    def test_driver_attempts_all_blocks_after_failure(self):
        bindir = self.root / "bin"
        bindir.mkdir()
        bun = bindir / "bun"
        bun.write_text('#!/usr/bin/env bash\n[[ "$PWD" != */suspect ]]\n')
        bun.chmod(0o755)
        base = self.root / "base"
        suspect = self.root / "suspect"
        base.mkdir()
        suspect.mkdir()
        output = self.root / "observation"
        result = subprocess.run(
            [
                "bash",
                str(ROOT / "benchmarks/comparison/linux-input-history.sh"),
                str(base),
                str(suspect),
                str(self.root / "hosts"),
                str(output),
            ],
            env={**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}"},
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            (output / "order.txt").read_text(),
            "0 base base\n1 suspect suspect\n2 suspect base\n3 base suspect\n"
            "4 base suspect\n5 suspect base\n6 suspect suspect\n7 base base\n",
        )
        self.assertEqual(
            [(output / f"block-{i}.exit").read_text().strip() for i in range(8)],
            ["0", "1", "1", "0", "0", "1", "1", "0"],
        )

    def test_runtime_driver_keeps_all_blocks_and_selects_each_runtime(self):
        old, current = self.root / "old", self.root / "current"
        old.mkdir()
        current.mkdir()
        for name, status in (("old-bun", 1), ("current-bun", 0)):
            directory = self.root / name
            directory.mkdir()
            binary = directory / "bun"
            binary.write_text(
                f'#!/usr/bin/env bash\nprintf "{name} %s\\n" "$3"\nexit {status}\n'
            )
            binary.chmod(0o755)
        output = self.root / "runtime-observation"
        host = self.root / "native-host"
        result = subprocess.run(
            [
                "bash",
                str(ROOT / "benchmarks/comparison/linux-input-runtime.sh"),
                str(old),
                str(current),
                str(host),
                str(output),
            ],
            env={
                **os.environ,
                "BUN_NATIVE_HISTORY_BASE_BUN_DIR": str(self.root / "old-bun"),
                "BUN_NATIVE_HISTORY_SUSPECT_BUN_DIR": str(self.root / "current-bun"),
            },
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            (output / "order.txt").read_text(), "0 old\n1 current\n2 current\n3 old\n"
        )
        self.assertEqual(
            [
                (output / f"block-{index}.exit").read_text().strip()
                for index in range(4)
            ],
            ["1", "0", "0", "1"],
        )
        for index in range(4):
            name = "old-bun" if index in (0, 3) else "current-bun"
            self.assertEqual(
                (output / f"block-{index}.stdout").read_text(), f"{name} {host}\n"
            )

    def test_driver_pairs_each_source_with_its_runtime_and_requested_host(self):
        base, suspect = self.root / "base", self.root / "suspect"
        base.mkdir()
        suspect.mkdir()
        for name in ("old", "current"):
            directory = self.root / name
            directory.mkdir()
            executable = directory / "bun"
            executable.write_text(f'#!/usr/bin/env bash\nprintf "{name} %s\\n" "$3"\n')
            executable.chmod(0o755)
        output = self.root / "observed"
        subprocess.run(
            [
                "bash",
                str(ROOT / "benchmarks/comparison/linux-input-history.sh"),
                str(base),
                str(suspect),
                str(self.root / "hosts"),
                str(output),
            ],
            env={
                **os.environ,
                "BUN_NATIVE_HISTORY_BASE_BUN_DIR": str(self.root / "old"),
                "BUN_NATIVE_HISTORY_SUSPECT_BUN_DIR": str(self.root / "current"),
            },
            capture_output=True,
            check=True,
        )
        for index, commit in enumerate(HISTORY.COMMITS):
            runtime = "old" if commit == HISTORY.COMMITS[0] else "current"
            host = self.root / "hosts" / HISTORY.HOSTS[index]
            self.assertEqual(
                (output / f"block-{index}.stdout").read_text(), f"{runtime} {host}\n"
            )


if __name__ == "__main__":
    unittest.main()
