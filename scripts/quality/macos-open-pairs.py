"""Compare optional stack sampling with an unchanged macOS native smoke test."""

import argparse
import json
import os
import signal
import subprocess
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--pairs", type=int, default=20)
    args = parser.parse_args()
    if not 1 <= args.pairs <= 30:
        parser.error("pairs must be between 1 and 30")
    args.output.mkdir(parents=True, exist_ok=False)
    results = []
    for pair in range(1, args.pairs + 1):
        order = ("plain", "sample") if pair % 2 else ("sample", "plain")
        for variant in order:
            output = args.output / f"{pair:02d}-{variant}"
            environment = {
                **os.environ,
                "BUN_NATIVE_STARTUP_TRACE": "1",
                "BUN_NATIVE_STARTUP_LOG": "1",
                "BUN_NATIVE_MACOS_OPEN_SAMPLE": "1" if variant == "sample" else "0",
            }
            command = [
                "python3",
                "scripts/quality/native-platform-smoke.py",
                "--output",
                str(output),
                "--mode",
                "development",
                "--host-profile",
                "release",
                "--require-metal-device",
                "--",
                "bun",
                "tests/native/platform-smoke.ts",
            ]
            load = os.getloadavg()
            started = time.monotonic_ns()
            process = subprocess.Popen(
                command,
                env=environment,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            try:
                stdout, stderr = process.communicate(timeout=90)
                code, timed_out = process.returncode, False
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                stdout, stderr = process.communicate()
                code, timed_out = process.returncode, True
            duration = (time.monotonic_ns() - started) / 1_000_000
            (args.output / f"{pair:02d}-{variant}.stdout").write_bytes(stdout[:262144])
            (args.output / f"{pair:02d}-{variant}.stderr").write_bytes(stderr[:262144])
            report = output / "result.json"
            status = None
            native = output / "native.jsonl"
            entered = returned = None
            parse_error = None
            sample_status = "disabled" if variant == "plain" else "not_triggered"
            try:
                status = (
                    json.loads(report.read_text()).get("status")
                    if report.is_file()
                    else None
                )
                if native.is_file():
                    for line in native.read_text().splitlines():
                        event = json.loads(line)
                        if (
                            event.get("source") == "native"
                            and event.get("request_id") == 2
                        ):
                            if event.get("phase") == "open_window_enter":
                                entered = int(event["elapsed_ns"])
                            elif event.get("phase") == "open_window_returned":
                                returned = int(event["elapsed_ns"])
                sample = output / "open-stall-sample.json"
                if sample.is_file():
                    sample_status = json.loads(sample.read_text())["status"]
            except (OSError, ValueError, KeyError, TypeError) as error:
                parse_error = type(error).__name__
            result = {
                "pair": pair,
                "variant": variant,
                "exitCode": code,
                "timedOut": timed_out,
                "status": status,
                "wallMs": duration,
                "preLaunchLoad": load,
                "sampleStatus": sample_status,
                "parseError": parse_error,
                "openMs": (returned - entered) / 1_000_000
                if entered is not None and returned is not None
                else None,
            }
            results.append(result)
            (args.output / "results.json").write_text(
                json.dumps(results, indent=2) + "\n"
            )
    if any(
        item["exitCode"] != 0
        or item["timedOut"]
        or item["status"] != "passed"
        or item["parseError"]
        or item["openMs"] is None
        or item["openMs"] <= 0
        or (item["variant"] == "plain" and item["sampleStatus"] != "disabled")
        for item in results
    ):
        raise SystemExit(
            "One or more original native smoke tests failed; all results were retained"
        )


if __name__ == "__main__":
    main()
