"""Best-effort owned-host stack sample for a stalled macOS window open."""

import json
import re
import subprocess
import time
from pathlib import Path

from . import native_diagnostics_linux as diagnostics
from . import native_fault_macos as fault


def pending_open(events):
    """Find a flushed, unanswered open, including before native dispatch."""
    pending, transport = None, False
    for event in events:
        source = event.get("source")
        phase = event.get("phase")
        request = event.get("request_id")
        if source == "transport":
            if phase in ("transport_failed", "transport_finished"):
                return None
            if phase == "stdin_flushed" and event.get("command") == "open":
                host_pid = event.get("host_pid")
                if (
                    type(host_pid) is int
                    and host_pid > 0
                    and type(request) is int
                    and request > 0
                ):
                    pending, transport = (host_pid, request), True
            elif phase == "response_received" and pending == (
                event.get("host_pid"),
                request,
            ):
                pending, transport = None, False
        elif source == "native":
            if phase == "open_window_enter" and pending is None:
                pending, transport = (event.get("pid"), request), False
            elif (
                phase == "open_window_returned"
                and not transport
                and pending == (event.get("pid"), request)
            ):
                pending = None
    return pending


def watch(app, host, output, nonce, stop):
    """Sample only a still-pending open and the exact owned host; never alter the test result."""
    output = Path(output)
    event_log = output / "native.jsonl"
    observed, pending, since = {}, None, 0.0
    sampled = set()
    stem = "open-stall-sample"
    phase = "read_events"
    try:
        while not stop.wait(0.1) and app.poll() is None:
            phase = "read_events"
            current = pending_open(diagnostics.DRIVER.read_events(event_log, nonce, 0))
            if current != pending:
                pending, since = current, time.monotonic()
            if pending is None or pending in sampled or time.monotonic() - since < 1.0:
                continue
            stem = (
                "open-stall-sample"
                if not sampled
                else f"open-stall-sample-{pending[1]}"
            )
            phase = "find_owned_host"
            row = fault.host_row(app, host, observed)
            if row["pid"] != pending[0]:
                raise RuntimeError("Pending request did not belong to the owned host")
            # Check ownership and process start time again immediately before sampling.
            phase = "recheck_owned_host"
            latest = fault.host_row(app, host, observed)
            if any(latest[key] != row[key] for key in ("pid", "started", "executable")):
                raise RuntimeError("Owned host identity changed before sampling")
            phase = "recheck_pending"
            if (
                pending_open(diagnostics.DRIVER.read_events(event_log, nonce, 0))
                != pending
            ):
                continue
            phase = "sample"
            result = subprocess.run(
                ["/usr/bin/sample", str(row["pid"]), "1"],
                capture_output=True,
                timeout=8,
                check=False,
            )
            (output / f"{stem}.txt").write_bytes(result.stdout[:262144])
            if result.stderr:
                (output / f"{stem}.stderr.txt").write_bytes(result.stderr[:4096])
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
            (output / f"{stem}.json").write_text(json.dumps(metadata) + "\n")
            sampled.add(pending)
            if len(sampled) >= 3:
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
            (output / f"{stem}.txt").write_bytes(partial)
            metadata["partialBytes"] = len(partial)
        if (
            phase == "sample"
            and isinstance(error, subprocess.TimeoutExpired)
            and error.stderr
        ):
            (output / f"{stem}.stderr.txt").write_bytes(error.stderr[:4096])
            metadata["stderrBytes"] = len(error.stderr)
        (output / f"{stem}.json").write_text(json.dumps(metadata) + "\n")
