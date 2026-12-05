"""Compare buffered startup tracing with untraced fresh native hosts on macOS."""

import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HOST = Path(sys.argv[1]).resolve(strict=True)
OUTPUT = Path(sys.argv[2]).resolve()
PHASES = (
    "policy_ready",
    "channels_ready",
    "platform_ready",
    "app_callback",
    "session_ready",
    "first_dispatch_enter",
    "first_dispatch_return",
)
RESULT = {
    "host": str(HOST),
    "platform": platform.platform(),
    "machine": platform.machine(),
    "trials": [],
}


def trial(traced, serial, directory):
    path = directory / f"trace-{serial}.jsonl"
    env = os.environ.copy()
    for key in (
        "BUN_NATIVE_HOST_STARTUP_TRACE",
        "BUN_NATIVE_EVIDENCE_LOG",
        "BUN_NATIVE_EVIDENCE_NONCE",
        "BUN_NATIVE_PLATFORM_PHASES",
    ):
        env.pop(key, None)
    if traced:
        env.update(
            BUN_NATIVE_HOST_STARTUP_TRACE="1",
            BUN_NATIVE_EVIDENCE_LOG=str(path),
            BUN_NATIVE_EVIDENCE_NONCE=f"trial-{serial}",
            BUN_NATIVE_PLATFORM_PHASES="1",
        )
    started = time.monotonic_ns()
    stderr_path = directory / f"stderr-{serial}.log"
    stderr = stderr_path.open("wb")
    process = subprocess.Popen(
        [str(HOST)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=stderr,
        env=env,
    )
    result = {
        "traced": traced,
        "serial": serial,
        "pid": process.pid,
        "status": "running",
    }
    RESULT["trials"].append(result)
    try:

        def interact():
            try:
                process.stdin.write(b'{"id":1,"type":"hello","protocol":12}\n')
                process.stdin.flush()
                ready = json.loads(process.stdout.readline())
                ack = json.loads(process.stdout.readline())
                result["hello_ms"] = (time.monotonic_ns() - started) / 1e6
                if (
                    ready.get("type") != "ready"
                    or ready.get("protocol") != 12
                    or ack != {"type": "ack", "id": 1}
                ):
                    raise ValueError(f"Invalid hello: {ready!r}, {ack!r}")
                process.stdin.write(b'{"id":2,"type":"shutdown"}\n')
                process.stdin.flush()
                shutdown = json.loads(process.stdout.readline())
                if shutdown != {"type": "ack", "id": 2}:
                    raise ValueError(f"Invalid shutdown: {shutdown!r}")
            except Exception as error:  # noqa: BLE001 - report worker failures to the owning thread
                result["error"] = repr(error)

        worker = threading.Thread(target=interact, daemon=True)
        worker.start()
        worker.join(25)
        if worker.is_alive():
            raise TimeoutError("Host hello or shutdown timed out")
        process.wait(timeout=10)
        if process.returncode != 0 or "error" in result:
            raise RuntimeError(
                f"Host failed: {process.returncode}, {result.get('error')}"
            )
        if traced:
            records = [json.loads(line) for line in path.read_text().splitlines()]
            records = [
                row for row in records if row.get("stage") == "host-startup-phases"
            ]
            if (
                len(records) != 1
                or records[0].get("pid") != process.pid
                or records[0].get("nonce") != f"trial-{serial}"
            ):
                raise ValueError("Missing or mismatched startup trace")
            phases = records[0]["phases_ns"]
            values = [int(phases[key]) for key in PHASES]
            if values != sorted(values):
                raise ValueError("Startup phases out of order")
            result["phases_ns"] = phases
            lines = stderr_path.read_text(errors="replace").splitlines()
            platform_records = [
                line.removeprefix("BUN_NATIVE_PLATFORM_PHASES_NS=")
                for line in lines
                if line.startswith("BUN_NATIVE_PLATFORM_PHASES_NS=")
            ]
            if len(platform_records) != 1:
                raise ValueError("Missing or duplicated platform phase trace")
            platform_phases = json.loads(platform_records[0])
            if len(platform_phases) != 6 or platform_phases != sorted(platform_phases):
                raise ValueError("Invalid platform phase trace")
            result["platform_phases_ns"] = platform_phases
        result["status"] = "passed"
        return result
    except Exception as error:
        result["status"] = "failed"
        result["error"] = repr(error)
        raise
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        stderr.close()
        result["stderr"] = stderr_path.read_bytes()[-4096:].decode(errors="replace")


try:
    with tempfile.TemporaryDirectory(prefix="startup-phase-") as scratch:
        directory = Path(scratch)
        for pair in range(int(os.environ.get("STARTUP_PAIRS", "29"))):
            for variant in (False, True) if pair % 2 == 0 else (True, False):
                row = trial(variant, f"{pair}-{int(variant)}", directory)
                row["pair"] = pair
                row["warmup"] = pair < 4
        RESULT["status"] = "passed"
        RESULT["median_hello_ms"] = {
            str(flag): statistics.median(
                row["hello_ms"]
                for row in RESULT["trials"]
                if row["traced"] == flag and not row["warmup"]
            )
            for flag in (False, True)
        }
finally:
    OUTPUT.write_text(json.dumps(RESULT, indent=2) + "\n")
