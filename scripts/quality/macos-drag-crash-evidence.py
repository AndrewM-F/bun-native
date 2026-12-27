"""Retain bounded, PID-bound macOS crash metadata on hosted CI only."""

import argparse
import hashlib
import json
import math
import os
import re
import stat
import time
from datetime import datetime
from itertools import islice
from pathlib import Path

MAX_REPORT = 8 * 1024 * 1024
MAX_LOG = 4 * 1024 * 1024
MAX_CANDIDATES = 64


def host_pid(journal: Path):
    fd = os.open(journal, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_LOG:
            raise ValueError("invalid startup journal")
        raw = stream.read(MAX_LOG + 1)
    if len(raw) > MAX_LOG:
        raise ValueError("oversized startup journal")
    transport, native = set(), set()
    for line in raw.splitlines():
        record = json.loads(line)
        if not isinstance(record, dict):
            raise TypeError("invalid startup record")
        if record.get("source") == "transport" and type(record.get("host_pid")) is int:
            transport.add(record["host_pid"])
        if record.get("source") == "native" and type(record.get("pid")) is int:
            native.add(record["pid"])
    if len(transport) != 1 or (native and native != transport):
        raise ValueError("ambiguous or inconsistent host identity")
    return next(iter(transport))


def bounded_candidates(paths):
    entries = list(islice(paths, MAX_CANDIDATES + 1))
    return entries[:MAX_CANDIDATES], len(entries) > MAX_CANDIDATES


def parse_time(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        # DiagnosticReports uses a space before the numeric UTC offset.
        for pattern in ("%Y-%m-%d %H:%M:%S.%f %z", "%Y-%m-%d %H:%M:%S %z"):
            try:
                parsed = datetime.strptime(value, pattern)
                break
            except ValueError:
                continue
        else:
            return None
    return parsed.timestamp() if parsed.tzinfo else None


def bounded_string(value):
    return value[:256] if isinstance(value, str) else None


def safe_fields(record, strings, integers):
    return {
        **{
            key: bounded_string(record[key])
            for key in strings
            if isinstance(record.get(key), str)
        },
        **{key: record[key] for key in integers if type(record.get(key)) is int},
    }


def sanitized(body):
    exception = body.get("exception") if isinstance(body.get("exception"), dict) else {}
    termination = (
        body.get("termination") if isinstance(body.get("termination"), dict) else {}
    )
    index = body.get("faultingThread")
    threads = body.get("threads") if isinstance(body.get("threads"), list) else []
    thread = (
        threads[index]
        if isinstance(index, int)
        and 0 <= index < len(threads)
        and isinstance(threads[index], dict)
        else {}
    )
    frames = thread.get("frames") if isinstance(thread.get("frames"), list) else []
    images = body.get("usedImages") if isinstance(body.get("usedImages"), list) else []
    return {
        "exception": safe_fields(exception, ("type", "signal", "codes"), ()),
        "termination": safe_fields(termination, ("namespace",), ("code",)),
        "faultingThread": index if type(index) is int else None,
        "frames": [
            safe_fields(
                frame, ("symbol",), ("imageIndex", "imageOffset", "symbolLocation")
            )
            for frame in frames[:128]
            if isinstance(frame, dict)
        ],
        "images": [
            {
                **safe_fields(image, ("uuid", "arch"), ("base", "size")),
                **(
                    {"name": Path(image["name"]).name[:256]}
                    if isinstance(image.get("name"), str)
                    else {}
                ),
            }
            for image in images[:512]
            if isinstance(image, dict)
        ],
        "framesTruncated": len(frames) > 128,
        "imagesTruncated": len(images) > 512,
    }


def receipt_matches(
    body, receipt, expected_pid, fixture_pid, path_hash, binary_hash, reasons=None
):
    """Require a live exact-path receipt plus the report's PID/start and main UUID."""

    def reject(reason):
        if reasons is not None:
            key = "receipt_" + reason
            reasons[key] = reasons.get(key, 0) + 1
        return False

    if not isinstance(receipt, dict) or receipt.get("status") != "verified":
        return reject("missing")
    if (
        receipt.get("pid") != expected_pid
        or receipt.get("parent") != fixture_pid
        or receipt.get("exactPathVerified") is not True
    ):
        return reject("identity")
    if (
        receipt.get("canonicalPathSha256") != path_hash
        or receipt.get("binarySha256") != binary_hash
    ):
        return reject("hash")
    sec, usec, observed = (
        receipt.get("startSec"),
        receipt.get("startUsec"),
        receipt.get("capturedAt"),
    )
    if (
        type(sec) is not int
        or type(usec) is not int
        or not 0 <= usec < 1_000_000
        or sec < 0
        or type(observed) not in (int, float)
        or not math.isfinite(observed)
    ):
        return reject("invalid_time")
    # CrashReporter rounds wall time. A reused PID cannot have an overlapping
    # lifetime on the same boot. The sample was bracketed by live identity checks.
    ticks = receipt.get("machTicks")
    start = body.get("procStartAbsTime")
    end = body.get("procExitAbsTime")
    if not all(type(t) is int and t > 0 for t in (start, end, ticks)):
        return reject("missing_ticks")
    if not start < ticks < end:
        return reject("outside_lifetime")
    launched = parse_time(body.get("procLaunch"))
    capture = parse_time(body.get("captureTime"))
    if (
        launched is None
        or capture is None
        or abs(launched - (sec + usec / 1_000_000)) > 0.001
        or observed < sec + usec / 1_000_000
        or observed > capture
    ):
        return reject("time_mismatch")
    images = body.get("usedImages")
    if not isinstance(images, list) or not images or not isinstance(images[0], dict):
        return reject("main_image_missing")
    main = images[0]
    uuid, arch = receipt.get("machUuid"), receipt.get("architecture")
    matched = (
        isinstance(uuid, str)
        and re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", uuid)
        is not None
        and arch in ("arm64", "x86_64")
        and isinstance(main.get("uuid"), str)
        and main["uuid"].lower() == uuid.lower()
        and main.get("arch") == arch
    )

    return True if matched else reject("main_image_mismatch")


def read_candidate(
    path,
    expected_pid,
    expected_host,
    since,
    reasons=None,
    receipt=None,
    fixture_pid=None,
    binary_hash=None,
):
    def reject(reason):
        if reasons is not None:
            reasons[reason] = reasons.get(reason, 0) + 1

    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_REPORT:
                return reject("invalid_file_or_size")
            if info.st_mtime < since - 2:
                return reject("old_file")
            raw = stream.read(MAX_REPORT + 1)
        if len(raw) > MAX_REPORT:
            return reject("invalid_file_or_size")
        _, sep, payload = raw.partition(b"\n")
        if not sep:
            return reject("invalid_envelope")
        body = json.loads(payload)
        if not isinstance(body, dict):
            return reject("invalid_body")
        if body.get("pid") != expected_pid:
            return reject("pid_mismatch")
        process_path = body.get("procPath")
        if not isinstance(process_path, str):
            return reject("path_missing")
        if len(process_path) > 4096:
            return reject("path_oversized")
        report_path = Path(process_path)
        receipt_bound = False
        if report_path.resolve() != expected_host.resolve():
            path_hash = hashlib.sha256(
                str(expected_host.resolve()).encode()
            ).hexdigest()
            receipt_bound = (
                any(c in process_path for c in "*?")
                and isinstance(binary_hash, str)
                and receipt_matches(
                    body,
                    receipt,
                    expected_pid,
                    fixture_pid,
                    path_hash,
                    binary_hash,
                    reasons,
                )
            )
        if report_path.resolve() != expected_host.resolve() and not receipt_bound:
            # PID already matched. Retain only aggregate path-shape facts, never
            # the rejected report's path, components or other contents.
            if reasons is not None:
                facts = {
                    "path_absolute": report_path.is_absolute(),
                    "path_basename_matches": report_path.name == expected_host.name,
                    "path_has_redaction": any(c in process_path for c in "*?"),
                }
                actual_parts = report_path.resolve().parts
                expected_parts = expected_host.resolve().parts
                suffix = 0
                for actual, expected in zip(
                    reversed(actual_parts), reversed(expected_parts)
                ):
                    if actual != expected:
                        break
                    suffix += 1
                for name, enabled in facts.items():
                    if enabled:
                        reasons[name] = reasons.get(name, 0) + 1
                name = f"path_suffix_components_{min(suffix, 16)}"
                reasons[name] = reasons.get(name, 0) + 1
            return reject("path_mismatch")
        started = parse_time(body.get("procLaunch"))
        crash = parse_time(body.get("captureTime"))
        if started is None or crash is None:
            return reject("invalid_timestamp")
        if started < since - 2 or started > crash or crash > time.time() + 5:
            return reject("timestamp_mismatch")
        return {
            "pid": expected_pid,
            "procLaunch": body["procLaunch"],
            "captureTime": body["captureTime"],
            "reportSha256": hashlib.sha256(raw).hexdigest(),
            "identityMethod": "live-receipt-and-main-uuid"
            if receipt_bound
            else "report-exact-path",
            **sanitized(body),
        }
    except OSError:
        return reject("file_unavailable")
    except (ValueError, TypeError, json.JSONDecodeError):
        return reject("malformed_report")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--fixture-pid", type=int, required=True)
    parser.add_argument("--host", type=Path, required=True)
    parser.add_argument("--started-ms", type=int, required=True)
    args = parser.parse_args()
    if (
        os.environ.get("CI") != "true"
        or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
    ):
        raise RuntimeError("Crash capture is restricted to GitHub-hosted runners")
    if (
        args.fixture_pid <= 0
        or not args.host.is_absolute()
        or not args.evidence.is_absolute()
    ):
        raise ValueError("Expected owned fixture PID and absolute paths")
    result = {"status": "unavailable"}
    try:
        pid = host_pid(
            args.evidence / f"drag-appkit-{args.fixture_pid}-qualification.jsonl"
        )
        if pid <= 0:
            raise ValueError("invalid host PID")
        reports = Path.home() / "Library/Logs/DiagnosticReports"
        expected_host = args.host.resolve(strict=True)
        receipt_path = args.evidence / "owned-host-live-receipt.json"
        receipt = None
        binary_hash = None
        try:
            fd = os.open(receipt_path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > 8192:
                    raise ValueError("invalid receipt")
                raw_receipt = stream.read(8193)
            if len(raw_receipt) > 8192:
                raise ValueError("oversized receipt")
            receipt = json.loads(raw_receipt)
            digest = hashlib.sha256()
            with expected_host.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            binary_hash = digest.hexdigest()
        except FileNotFoundError:
            pass
        since = args.started_ms / 1000
        deadline = time.monotonic() + 15
        matches = []
        limited = False
        scan_complete = True
        reasons = {}
        maximum_candidates = 0
        scans = 0
        while time.monotonic() < deadline:
            candidates, limited = bounded_candidates(
                reports.glob(f"{expected_host.name}-*.ips")
            )
            maximum_candidates = max(maximum_candidates, len(candidates))
            scans += 1
            if limited:
                break
            matches = []
            for path in candidates:
                if time.monotonic() >= deadline:
                    scan_complete = False
                    break
                match = read_candidate(
                    path,
                    pid,
                    expected_host,
                    since,
                    reasons,
                    receipt,
                    args.fixture_pid,
                    binary_hash,
                )
                if match:
                    matches.append(match)
            if matches or not scan_complete:
                break
            time.sleep(0.25)
        if limited:
            result = {"status": "scan_limit", "pid": pid, "limit": MAX_CANDIDATES}
        elif not scan_complete:
            result = {"status": "scan_timeout", "pid": pid}
        elif len(matches) == 1:
            result = {"status": "captured", **matches[0]}
        else:
            result = {
                "status": "missing" if not matches else "ambiguous",
                "pid": pid,
                "matches": len(matches),
            }
        all_reports, all_limited = bounded_candidates(reports.glob("*.ips"))
        result["scan"] = {
            "directoryExists": reports.is_dir(),
            "allReportsCountBounded": len(all_reports),
            "allReportsTruncated": all_limited,
            "maximumCandidates": maximum_candidates,
            "scans": scans,
            "rejections": reasons,
        }
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as error:
        result = {"status": "unavailable", "errorType": type(error).__name__}
    (args.evidence / "owned-host-crash.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
