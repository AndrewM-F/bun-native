"""Reproduce the pre-fix signal/wait lock gap with owned Linux processes."""

import argparse
import ast
import ctypes
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HISTORICAL_COMMIT = "fe9c52186c761b4d5bae1fc241c5f56fb7c032ab"
HISTORICAL_SHA256 = "b6e811cf0d0dbc3934e473bd5ad64530b42cd732bfa765825bcd1c2ed5b02016"
SOURCE = "scripts/quality/native_harness/native_baseline.py"


def identity(pid):
    try:
        stat = Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()
        return {
            "state": stat[0],
            "start_ticks": int(stat[19]),
            "wchan": Path(f"/proc/{pid}/wchan").read_text().strip(),
        }
    except (FileNotFoundError, ProcessLookupError):
        return None


def supervisor(source, directory):
    tree = ast.parse(source.read_text())
    function = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "run_trial"
    )
    namespace = {
        "os": os,
        "signal": signal,
        "subprocess": subprocess,
        "time": time,
        "REPOSITORY": ROOT,
    }
    exec(  # noqa: S102 - execute only the pinned or checked-out run_trial function
        compile(
            ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[])),
            str(source),
            "exec",
        ),
        namespace,
    )
    log = directory / "child.log"
    prepared, proceed = directory / "prepared", directory / "proceed"
    original_popen = subprocess.Popen

    class InterruptAfterAcquire:
        def __init__(self, lock):
            self.lock = lock
            self.injected = False

        def acquire(self, *args):
            acquired = self.lock.acquire(*args)
            if acquired and not self.injected:
                self.injected = True
                deadline = time.monotonic() + 5
                while (
                    not log.exists() or not log.read_text().strip()
                ) and time.monotonic() < deadline:
                    time.sleep(0.005)
                if not log.exists() or not log.read_text().strip():
                    raise RuntimeError("Child never became ready")
                prepared.write_text("locked")
                while not proceed.exists() and time.monotonic() < deadline:
                    time.sleep(0.005)
                if not proceed.exists():
                    raise RuntimeError("Controller did not release signal injection")
                os.kill(os.getpid(), signal.SIGTERM)
            return acquired

        def release(self):
            self.lock.release()

        def __enter__(self):
            self.acquire()
            return self

        def __exit__(self, *_args):
            self.release()

    def instrumented_popen(*args, **kwargs):
        process = original_popen(*args, **kwargs)
        process._waitpid_lock = InterruptAfterAcquire(process._waitpid_lock)
        # Python 3.14 can use pidfd/kqueue before the 3.12 busy-wait path.
        if hasattr(process, "_wait_pidfd"):
            process._wait_pidfd = lambda _timeout: False
        if hasattr(process, "_wait_kqueue"):
            process._wait_kqueue = lambda _timeout: False
        return process

    subprocess.Popen = instrumented_popen
    try:
        namespace["run_trial"](
            [
                sys.executable,
                "-c",
                "import os,time; print(os.getpid(),flush=True); time.sleep(30)",
            ],
            os.environ,
            log,
            20,
        )
    except InterruptedError:
        return 42
    return 2


def run_case(source, directory):
    directory.mkdir()
    process = subprocess.Popen(
        [sys.executable, __file__, "--supervisor", str(source), str(directory)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    child = None
    observed = {}
    result = {}
    try:
        deadline = time.monotonic() + 5
        while not (directory / "prepared").exists():
            if process.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError(
                    "Supervisor did not acquire the wait lock after child readiness"
                )
            time.sleep(0.005)
        child = int((directory / "child.log").read_text().strip())
        observed = {pid: identity(pid) for pid in (process.pid, child)}
        if any(value is None for value in observed.values()):
            raise RuntimeError("Could not bind both process identities")
        (directory / "proceed").write_text("signal")
        start = time.monotonic()
        try:
            stdout, stderr = process.communicate(timeout=5)
            result = {
                "timeout": False,
                "exit": process.returncode,
                "stdout": stdout.decode(),
                "stderr": stderr.decode(),
            }
        except subprocess.TimeoutExpired:
            result = {
                "timeout": True,
                "observed": {str(pid): identity(pid) for pid in observed},
            }
        result["elapsed_seconds"] = time.monotonic() - start
        result["initial"] = {str(pid): info for pid, info in observed.items()}
        return result
    finally:
        # Kill only identities created and observed by this case.
        for pid in (child, process.pid):
            if pid and pid in observed:
                now = identity(pid)
                if now and now["start_ticks"] == observed[pid]["start_ticks"]:
                    try:
                        os.killpg(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=5)
        if child:
            until = time.monotonic() + 5
            while time.monotonic() < until:
                try:
                    reaped, _ = os.waitpid(child, os.WNOHANG)
                except ChildProcessError:
                    break
                if reaped:
                    break
                time.sleep(0.01)
            else:
                raise RuntimeError("Owned trial was not reaped")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--current-only", action="store_true")
    parser.add_argument("--supervisor", nargs=2, metavar=("SOURCE", "DIRECTORY"))
    args = parser.parse_args()
    if args.supervisor:
        return supervisor(*(Path(value) for value in args.supervisor))
    if sys.platform != "linux":
        raise RuntimeError("This control requires Linux /proc and process groups")
    if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "Could not enable child subreaper")
    if not args.current_only and not args.output:
        parser.error("--output is required for the paired control")
    with tempfile.TemporaryDirectory(prefix="baseline-signal-lock-") as temporary:
        root = Path(temporary)
        cases = {}
        if not args.current_only:
            old = subprocess.check_output(
                ["git", "show", f"{HISTORICAL_COMMIT}:{SOURCE}"], cwd=ROOT
            )
            if hashlib.sha256(old).hexdigest() != HISTORICAL_SHA256:
                raise RuntimeError("Historical source digest mismatch")
            old_path = root / "historical.py"
            old_path.write_bytes(old)
            cases["historical"] = run_case(old_path, root / "historical")
        current = ROOT / SOURCE
        cases["current"] = run_case(current, root / "current")
        report = {
            "python": sys.version,
            "historical_commit": HISTORICAL_COMMIT,
            "historical_sha256": HISTORICAL_SHA256,
            "current_sha256": hashlib.sha256(current.read_bytes()).hexdigest(),
            "cases": cases,
        }
        if args.output:
            args.output.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
        if not args.current_only:
            old_result = cases["historical"]
            if not old_result["timeout"] or any(
                current is None
                or current["start_ticks"] != old_result["initial"][pid]["start_ticks"]
                for pid, current in old_result.get("observed", {}).items()
            ):
                raise RuntimeError(
                    "Historical timeout and owned process identities were not confirmed"
                )
        new_result = cases["current"]
        if new_result["timeout"] or new_result.get("exit") != 42:
            raise RuntimeError("Current supervisor did not exit after cancellation")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
