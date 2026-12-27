"""Require correlated startup milestones after a successful native smoke."""

import json
import os
import sys
from collections import Counter
from pathlib import Path


def verify_requests(path, host, opens):
    """Three smoke windows each mount and update once. Writer and UI run concurrently."""
    windows = {window for window, _ in opens}
    phases = {}
    previous = -1
    with Path(path).open() as stream:
        for index, line in enumerate(stream, 1):
            row = json.loads(line)
            request, window = row["request_id"], row["window_id"]
            elapsed = row["elapsed_ns"]
            if (
                index >= 256
                or row["index"] != index
                or row["stage"] != "batch-diagnostic"
                or row["clock"] != "host_monotonic_relative"
                or (row["nonce"], row["pid"]) != host
                or type(request) is not int
                or request <= 0
                or type(window) is not int
                or window not in windows
                or not isinstance(elapsed, str)
                or not elapsed.isdecimal()
                or int(elapsed) < previous
            ):
                raise ValueError(f"Invalid batch trace record {index}")
            previous = int(elapsed)
            phases.setdefault((window, request), []).append(row["phase"])
    if len(opens) != 3 or len(windows) != 3 or len({r for _, r in phases}) != 9:
        raise ValueError("Expected three opens and six distinct batches")
    for identity in opens:
        if phases.pop(identity, None) != [
            "reader_received",
            "open_dispatch",
            "writer_enter",
            "writer_flushed",
        ]:
            raise ValueError(f"Incomplete or out-of-order open {identity}")
    if Counter(w for w, _ in phases) != {w: 2 for w in windows}:
        raise ValueError("Expected mount and update batches for three smoke windows")
    for identity, events in phases.items():
        # Sending the reply wakes the writer before the UI logs its return.
        if (
            events[:4]
            != ["reader_received", "batch_dispatch", "batch_prepared", "batch_applied"]
            or events.count("batch_reply_send_returned") != 1
            or [event for event in events[4:] if event != "batch_reply_send_returned"]
            != ["writer_enter", "writer_flushed"]
        ):
            raise ValueError(f"Incomplete or out-of-order batch {identity}: {events}")


def verify(path, batch_path=None):
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    native = [
        row
        for row in rows
        if row.get("stage") == "startup-diagnostic" and row.get("source") == "native"
    ]
    for index, enter in enumerate(native):
        if enter.get("phase") != "open_window_enter":
            continue
        identity = (
            enter.get("nonce"),
            enter.get("pid"),
            enter.get("request_id"),
            enter.get("window_id"),
        )
        if not all(identity):
            continue
        returned = any(
            row.get("phase") == "open_window_returned"
            and (
                row.get("nonce"),
                row.get("pid"),
                row.get("request_id"),
                row.get("window_id"),
            )
            == identity
            for row in native[index + 1 :]
        )
        logger = any(
            row.get("stage") == "startup-log"
            and row.get("phase") == "logger_installed"
            and (row.get("nonce"), row.get("pid")) == identity[:2]
            for row in rows
        )
        if returned and logger:
            if batch_path:
                opens = [
                    (row["window_id"], row["request_id"])
                    for row in native
                    if row.get("phase") == "open_window_returned"
                    and (row.get("nonce"), row.get("pid")) == identity[:2]
                ]
                verify_requests(batch_path, identity[:2], opens)
            return
    raise ValueError(
        "Matching host startup, window-open and logger evidence is required"
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Expected a native JSONL evidence path")
    verify(sys.argv[1], os.environ.get("BUN_NATIVE_BATCH_TRACE"))
