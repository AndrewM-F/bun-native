"""Exercise owned macOS crash-report capture with a synthetic SIGTRAP."""

import argparse
import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "scripts/quality/macos-drag-crash-evidence.py"
spec = importlib.util.spec_from_file_location("macos_drag_crash_evidence", HELPER)
crash = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crash)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--identity-helper", type=Path, required=True)
    args = parser.parse_args()
    if (
        sys.platform != "darwin"
        or os.environ.get("CI") != "true"
        or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
    ):
        raise RuntimeError(
            "Synthetic crash control requires a GitHub-hosted macOS runner"
        )
    with tempfile.TemporaryDirectory(prefix="owned-crash-control-") as temporary:
        directory = Path(temporary)
        source = directory / "crash.c"
        source.write_text(
            "#include <signal.h>\n#include <unistd.h>\n"
            "int main(int argc, char **argv) { if (argc != 2) return 2; "
            "for (int i = 0; i < 1000 && access(argv[1], F_OK); i++) usleep(10000); "
            "if (access(argv[1], F_OK)) return 3; raise(SIGTRAP); return 0; }\n"
        )
        host = directory / "bun-native-host"
        subprocess.run(
            [
                "xcrun",
                "clang",
                "-Wall",
                "-Wextra",
                "-Werror",
                str(source),
                "-o",
                str(host),
            ],
            check=True,
            timeout=30,
        )
        started_ms = int(time.time() * 1000)
        trigger = directory / "trigger"
        child = subprocess.Popen(
            [str(host), str(trigger)],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            watcher_spec = importlib.util.spec_from_file_location(
                "macos_drag_crash_watch",
                ROOT / "scripts/quality/macos-drag-crash-watch.py",
            )
            watcher = importlib.util.module_from_spec(watcher_spec)
            watcher_spec.loader.exec_module(watcher)
            receipt = watcher.receipt(
                args.identity_helper, child.pid, os.getpid(), host
            )
            (directory / "owned-host-live-receipt.json").write_text(json.dumps(receipt))
            trigger.touch()
            exit_code = child.wait(timeout=10)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
        if exit_code != -signal.SIGTRAP:
            raise RuntimeError(f"Synthetic child did not exit by SIGTRAP: {exit_code}")
        fixture_pid = os.getpid()
        journal = directory / f"drag-appkit-{fixture_pid}-qualification.jsonl"
        journal.write_text(
            json.dumps({"source": "transport", "host_pid": child.pid})
            + "\n"
            + json.dumps({"source": "native", "pid": child.pid})
            + "\n"
        )
        subprocess.run(
            [
                sys.executable,
                str(HELPER),
                "--evidence",
                str(directory),
                "--fixture-pid",
                str(fixture_pid),
                "--host",
                str(host),
                "--started-ms",
                str(started_ms),
            ],
            check=True,
            timeout=25,
        )
        result = json.loads((directory / "owned-host-crash.json").read_text())
        # Verify the real report cannot be accepted for a different PID, path or launch time.
        reports = Path.home() / "Library/Logs/DiagnosticReports"
        candidates = list(reports.glob(f"{host.name}-*.ips"))
        matched = [
            p
            for p in candidates
            if crash.read_candidate(
                p,
                child.pid,
                host,
                started_ms / 1000,
                receipt=receipt,
                fixture_pid=fixture_pid,
                binary_hash=receipt["binarySha256"],
            )
            is not None
        ]
        negative = {
            "wrongPidRejected": all(
                crash.read_candidate(p, child.pid + 1, host, started_ms / 1000) is None
                for p in candidates
            ),
            "wrongPathRejected": all(
                crash.read_candidate(
                    p, child.pid, directory / "other", started_ms / 1000
                )
                is None
                for p in candidates
            ),
            "staleLaunchRejected": all(
                crash.read_candidate(p, child.pid, host, time.time() + 60) is None
                for p in candidates
            ),
        }
        report = {"positive": result, "negative": negative}
        args.output.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
        if (
            len(matched) != 1
            or result.get("status") != "captured"
            or result.get("identityMethod") != "live-receipt-and-main-uuid"
            or not result.get("frames")
            or result.get("exception", {}).get("signal") != "SIGTRAP"
            or not all(negative.values())
        ):
            raise RuntimeError(
                "Synthetic crash capture was unavailable or failed an identity control"
            )


if __name__ == "__main__":
    main()
