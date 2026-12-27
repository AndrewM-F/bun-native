"""Bind an owned live drag host to its PID, start time and exact executable."""

import argparse
import ctypes
import hashlib
import importlib.util
import json
import os
import platform
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HELPER_PATH = ROOT / "scripts/quality/macos-drag-crash-evidence.py"
spec = importlib.util.spec_from_file_location("macos_drag_crash_evidence", HELPER_PATH)
crash = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crash)
UUID = re.compile(r"^UUID: ([0-9A-Fa-f-]{36}) \((arm64|x86_64)\) ")


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def identity(helper, pid, parent, host):
    raw = subprocess.check_output(
        [str(helper), str(pid), str(parent), str(host)], timeout=3
    )
    if len(raw) > 4096:
        raise ValueError("identity output too large")
    value = json.loads(raw)
    if (
        value.get("pid") != pid
        or value.get("parent") != parent
        or value.get("exactPathVerified") is not True
    ):
        raise ValueError("invalid live identity")
    return value


def receipt(helper, pid, parent, host):
    before = identity(helper, pid, parent, host)
    binary_hash = sha256_file(host)
    raw = subprocess.check_output(
        ["xcrun", "dwarfdump", "--uuid", str(host)], timeout=5
    )
    if len(raw) > 4096:
        raise ValueError("UUID output too large")
    arch = platform.machine()
    uuids = [
        match.group(1).lower()
        for line in raw.decode().splitlines()
        if (match := UUID.match(line)) and match.group(2) == arch
    ]
    if len(uuids) != 1:
        raise ValueError("ambiguous Mach-O UUID")
    # Bracket the Mach clock sample with two identical live PID/path checks.
    clock = ctypes.CDLL(None).mach_absolute_time
    clock.restype = ctypes.c_uint64
    ticks = clock()
    if (
        sha256_file(host) != binary_hash
        or identity(helper, pid, parent, host) != before
    ):
        raise ValueError("live identity changed")
    return {
        "status": "verified",
        **before,
        "binarySha256": binary_hash,
        "canonicalPathSha256": hashlib.sha256(str(host.resolve()).encode()).hexdigest(),
        "machUuid": uuids[0],
        "architecture": arch,
        "capturedAt": time.time(),
        "machTicks": ticks,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--fixture-pid", type=int, required=True)
    parser.add_argument("--host", type=Path, required=True)
    parser.add_argument("--identity-helper", type=Path, required=True)
    args = parser.parse_args()
    if (
        os.environ.get("CI") != "true"
        or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
    ):
        raise RuntimeError("Live receipt is restricted to GitHub-hosted runners")
    if args.fixture_pid <= 0 or not all(
        path.is_absolute() for path in (args.evidence, args.host, args.identity_helper)
    ):
        raise ValueError("Expected an owned fixture and absolute paths")
    runner_temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if not args.evidence.resolve(strict=True).is_relative_to(
        runner_temp
    ) or not args.identity_helper.resolve(strict=True).is_relative_to(runner_temp):
        raise ValueError("Evidence and identity helper must belong to runner scratch")
    output = args.evidence / "owned-host-live-receipt.json"
    result = {"status": "unavailable", "reason": "no-live-identity"}
    deadline = time.monotonic() + 10
    journal = args.evidence / f"drag-appkit-{args.fixture_pid}-qualification.jsonl"
    while time.monotonic() < deadline:
        try:
            pid = crash.host_pid(journal)
            result = receipt(
                args.identity_helper,
                pid,
                args.fixture_pid,
                args.host.resolve(strict=True),
            )
            break
        except (
            OSError,
            TypeError,
            ValueError,
            subprocess.SubprocessError,
            json.JSONDecodeError,
        ):
            time.sleep(0.05)
    with output.open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
