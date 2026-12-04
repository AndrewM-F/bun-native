"""Best-effort owned-host stack sample for a stalled macOS window open."""

import json
import re
import subprocess
import time
from pathlib import Path

from . import native_diagnostics_linux as diagnostics
from . import native_fault_macos as fault

SAMPLE_DELAY_SECONDS = 0.0  # Diagnostic control; #841 defaults to one second.


def pending_open(events):
    """Return the last open request only while its native call has not returned."""
    pending = None
    for event in events:
        if event.get("source") != "native":
            continue
        phase = event.get("phase")
        if phase == "open_window_enter":
            pending = (event.get("pid"), event.get("request_id"))
        elif phase == "open_window_returned" and pending == (
            event.get("pid"),
            event.get("request_id"),
        ):
            pending = None
    return pending


def watch(app, host, output, nonce, stop):
    """Sample only a still-pending open and the exact owned host; never alter the test result."""
    output = Path(output)
    event_log = output / "native.jsonl"
    observed, pending, since = {}, None, 0.0
    phase = "read_events"
    try:
        while not stop.wait(0.1) and app.poll() is None:
            phase = "read_events"
            current = pending_open(diagnostics.DRIVER.read_events(event_log, nonce, 0))
            if current != pending:
                pending, since = current, time.monotonic()
            if pending is None or time.monotonic() - since < SAMPLE_DELAY_SECONDS:
                continue
            phase = "find_owned_host"
            row = fault.host_row(app, host, observed)
            if row["pid"] != pending[0]:
                raise RuntimeError("Pending request did not belong to the owned host")
            # Check ownership and process start time again immediately before sampling.
            phase = "recheck_owned_host"
            latest = fault.host_row(app, host, observed)
            if any(latest[key] != row[key] for key in ("pid", "started", "executable")):
                raise RuntimeError("Owned host identity changed before sampling")
            phase = "sample"
            result = subprocess.run(
                ["/usr/bin/sample", str(row["pid"]), "1"],
                capture_output=True,
                timeout=8,
                check=False,
            )
            (output / "open-stall-sample.txt").write_bytes(result.stdout[:262144])
            if result.stderr:
                (output / "open-stall-sample.stderr.txt").write_bytes(
                    result.stderr[:4096]
                )
            graph = result.stdout.partition(b"Call graph:")[2].partition(
                b"Binary Images:"
            )[0]
            has_samples = bool(
                re.search(rb"(?m)^\s*[1-9][0-9]*\s+Thread(?:_|\s)", graph)
            )
            metadata = {
                "status": "sample_failed"
                if result.returncode
                else "sampled"
                if has_samples
                else "sample_empty",
                "pid": row["pid"],
                "requestId": pending[1],
                "exitCode": result.returncode,
                "stdoutBytes": len(result.stdout),
                "stderrBytes": len(result.stderr),
            }
            (output / "open-stall-sample.json").write_text(json.dumps(metadata) + "\n")
            return
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        # The sampler is diagnostic only; retain a bounded type, never suppress smoke failure.
        metadata = {
            "status": "unavailable",
            "phase": phase,
            "errorType": type(error).__name__,
        }
        if (
            phase == "sample"
            and isinstance(error, subprocess.TimeoutExpired)
            and error.output
        ):
            partial = error.output[:262144]
            (output / "open-stall-sample.txt").write_bytes(partial)
            metadata["partialBytes"] = len(partial)
        if (
            phase == "sample"
            and isinstance(error, subprocess.TimeoutExpired)
            and error.stderr
        ):
            (output / "open-stall-sample.stderr.txt").write_bytes(error.stderr[:4096])
            metadata["stderrBytes"] = len(error.stderr)
        (output / "open-stall-sample.json").write_text(json.dumps(metadata) + "\n")
