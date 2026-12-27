"""Best-effort owned-host stack sample for stalled macOS open and batch requests."""

import json
import re
import subprocess
import time
from pathlib import Path

from . import native_diagnostics_linux as diagnostics
from . import native_fault_macos as fault


def pending_request(events):
    """Oldest unanswered smoke request, preferring transport over native scope."""
    pending = {}
    for event in events:
        source = event.get("source")
        phase = event.get("phase")
        request = event.get("request_id")
        if source == "transport" and phase in (
            "transport_failed",
            "transport_finished",
        ):
            return None
        pid = event.get("host_pid" if source == "transport" else "pid")
        if type(pid) is not int or pid <= 0 or type(request) is not int or request <= 0:
            continue
        key = pid, request
        if source == "transport":
            command = event.get("command")
            if phase == "stdin_flushed" and command in ("open", "batch"):
                pending[key] = (command, True)
            elif phase == "response_received":
                pending.pop(key, None)
        elif source == "native":
            if phase == "open_window_enter":
                pending.setdefault(key, ("open", False))
            elif phase == "open_window_returned" and pending.get(key) == (
                "open",
                False,
            ):
                del pending[key]
    for (pid, request), (command, _) in pending.items():
        return pid, request, command
    return None


def watch(app, host, output, nonce, stop):
    """Sample only a still-pending request and the exact owned host; never alter the test result."""
    output = Path(output)
    event_log = output / "native.jsonl"
    observed, pending, since = {}, None, 0.0
    sampled = set()
    stem = "open-stall-sample"
    coverage = {
        "polls": 0,
        "longestObservedMs": {"open": None, "batch": None},
        "completedDuringRecheck": 0,
        "sampleAttempts": 0,
    }
    phase = "read_events"
    try:
        while not stop.wait(0.1) and app.poll() is None:
            phase = "read_events"
            current = pending_request(
                diagnostics.DRIVER.read_events(event_log, nonce, 0)
            )
            coverage["polls"] += 1
            if current != pending:
                pending, since = current, time.monotonic()
            if pending is None or pending in sampled:
                continue
            age = time.monotonic() - since
            command = pending[2]
            longest = coverage["longestObservedMs"]
            longest[command] = max(longest[command] or 0, round(age * 1000, 3))
            if age < 1.0:
                continue
            stem = (
                f"{command}-stall-sample"
                if not sampled
                else f"{command}-stall-sample-{pending[1]}"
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
                pending_request(diagnostics.DRIVER.read_events(event_log, nonce, 0))
                != pending
            ):
                coverage["completedDuringRecheck"] += 1
                continue
            phase = "sample"
            coverage["sampleAttempts"] += 1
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
                "command": command,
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
    finally:
        # Polling can miss a slow request entirely. Never infer request latency
        # from these intervals, or treat missing samples as successful captures.
        try:
            (output / "request-sampler.json").write_text(json.dumps(coverage) + "\n")
        except OSError:
            pass
