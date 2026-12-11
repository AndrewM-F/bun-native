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
            "#include <signal.h>\nint main(void) { raise(SIGTRAP); return 0; }\n"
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
        child = subprocess.Popen(
            [str(host)],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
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
            if crash.read_candidate(p, child.pid, host, started_ms / 1000) is not None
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
            or not result.get("frames")
            or result.get("exception", {}).get("signal") != "SIGTRAP"
            or not all(negative.values())
        ):
            raise RuntimeError(
                "Synthetic crash capture was unavailable or failed an identity control"
            )


if __name__ == "__main__":
    main()
