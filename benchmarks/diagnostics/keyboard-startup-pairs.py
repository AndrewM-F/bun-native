"""Alternate source-matched release hosts and same-binary controls on macOS."""

import hashlib
import json
import random
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

base, candidate, output = (Path(value).resolve() for value in sys.argv[1:])
result = {
    "status": "running",
    "trials": [],
    "hashes": {
        str(path): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (base, candidate)
    },
}
if result["hashes"][str(base)] == result["hashes"][str(candidate)]:
    raise SystemExit("Baseline and candidate hosts are identical")


def trial(executable, row, scratch):
    started = time.monotonic_ns()
    with tempfile.TemporaryFile(dir=scratch) as stderr:
        process = subprocess.Popen(
            [str(executable)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
        )
        row["pid"] = process.pid

        def interact():
            try:

                def send(message):
                    process.stdin.write((json.dumps(message) + "\n").encode())
                    process.stdin.flush()

                def receive():
                    return json.loads(process.stdout.readline())

                send({"id": 1, "type": "hello", "protocol": 12})
                ready, ack = receive(), receive()
                row["hello_ms"] = (time.monotonic_ns() - started) / 1e6
                if (
                    ready.get("type") != "ready"
                    or ready.get("protocol") != 12
                    or ack != {"type": "ack", "id": 1}
                ):
                    raise ValueError("invalid hello response")
                send(
                    {
                        "id": 2,
                        "type": "open",
                        "window_id": 1,
                        "root_id": 1,
                        "title": "Startup measurement",
                        "width": 320,
                        "height": 240,
                    }
                )
                opened = receive()
                row["opened_ms"] = (time.monotonic_ns() - started) / 1e6
                if opened != {
                    "type": "opened",
                    "id": 2,
                    "window_id": 1,
                    "root_id": 1,
                    "tree_revision": 0,
                }:
                    raise ValueError(f"invalid open response: {opened!r}")
                send({"id": 3, "type": "close", "window_id": 1})
                closed, ack = receive(), receive()
                if (
                    closed.get("type") != "closed"
                    or closed.get("window_id") != 1
                    or ack != {"type": "ack", "id": 3}
                ):
                    raise ValueError("invalid close response")
                send({"id": 4, "type": "shutdown"})
                if receive() != {"type": "ack", "id": 4}:
                    raise ValueError("invalid shutdown response")
            except Exception as error:  # noqa: BLE001 - retain worker failures in the trial
                row["error"] = repr(error)

        worker = threading.Thread(target=interact, daemon=True)
        try:
            worker.start()
            worker.join(40)
            if worker.is_alive():
                raise TimeoutError("host interaction timed out")
            process.wait(timeout=10)
            if process.returncode != 0 or "error" in row:
                raise ValueError(
                    f"host failed: {process.returncode}, {row.get('error')}"
                )
            row["status"] = "passed"
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            stderr.seek(0)
            row["stderr"] = stderr.read()[-4096:].decode(errors="replace")


try:
    with tempfile.TemporaryDirectory(prefix="keyboard-startup-") as scratch:
        for stage, count in (("warmup", 2), ("aa", 15), ("paired", 25)):
            for pair in range(count):
                for label in (
                    ("base", "candidate") if pair % 2 == 0 else ("candidate", "base")
                ):
                    host = base if stage == "aa" or label == "base" else candidate
                    row = {
                        "stage": stage,
                        "pair": pair,
                        "label": label,
                        "host": str(host),
                        "status": "running",
                    }
                    result["trials"].append(row)
                    try:
                        trial(host, row, scratch)
                    except Exception as error:
                        row["status"] = "failed"
                        row["error"] = repr(error)
                        raise
    rng = random.Random(9)
    result["comparisons"] = []
    for stage, count in (("aa", 15), ("paired", 25)):
        for case in ("hello_ms", "opened_ms"):
            differences = []
            for pair in range(count):
                rows = {
                    row["label"]: row
                    for row in result["trials"]
                    if row["stage"] == stage and row["pair"] == pair
                }
                differences.append(rows["candidate"][case] - rows["base"][case])
            bootstrap = sorted(
                statistics.median(rng.choices(differences, k=count))
                for _ in range(5000)
            )
            result["comparisons"].append(
                {
                    "stage": stage,
                    "case": case,
                    "median_difference_ms": statistics.median(differences),
                    "bootstrap_95_percent_ms": [bootstrap[125], bootstrap[4874]],
                    "candidate_wins": sum(x < 0 for x in differences),
                }
            )
    result["status"] = "passed"
finally:
    output.write_text(json.dumps(result, indent=2) + "\n")
