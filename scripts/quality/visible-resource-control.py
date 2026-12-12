"""Hosted calibration of the owned process-tree resource sampler."""

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT_CODE = r"""
import subprocess, sys, time
from pathlib import Path
root = Path(sys.argv[1])
p = subprocess.Popen([sys.executable, '-c', sys.argv[2], str(root)])
(root / 'child-pid').write_text(str(p.pid))
while not (root / 'exit').exists(): time.sleep(.01)
p.wait(timeout=5)
"""
CHILD_CODE = r"""
import json, sys, time
from pathlib import Path
root = Path(sys.argv[1])
(root / 'child-ready').write_text('ready')
while not (root / 'busy-go').exists(): time.sleep(.01)
start = time.process_time_ns()
deadline = time.monotonic() + 1.0
while time.monotonic() < deadline: pass
(root / 'busy-done').write_text(json.dumps({'cpuNs': str(time.process_time_ns() - start)}))
while not (root / 'exit').exists(): time.sleep(.01)
"""


def wait_file(path, process, timeout=10):
    deadline = time.monotonic() + timeout
    while not path.exists():
        if process.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError(f"Timed out waiting for {path.name}")
        time.sleep(0.01)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--helper", type=Path, required=True)
    parser.add_argument("--bun", type=Path, required=True)
    parser.add_argument("--analyzer", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "darwin" or os.environ.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("Hosted macOS only")
    with tempfile.TemporaryDirectory(
        prefix="resource-calibration-", dir=os.environ["RUNNER_TEMP"]
    ) as temporary:
        root = Path(temporary).resolve()
        process = subprocess.Popen(
            [sys.executable, "-c", ROOT_CODE, str(root), CHILD_CODE],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        sampler = None
        try:
            wait_file(root / "child-pid", process)
            wait_file(root / "child-ready", process)
            child = int((root / "child-pid").read_text())

            def ident(pid):
                return json.loads(
                    subprocess.check_output(
                        [str(args.helper), "--identity", str(pid)], timeout=5
                    )
                )

            root_identity, child_identity = ident(process.pid), ident(child)
            if child_identity["parent"] != process.pid:
                raise RuntimeError("Calibration child is not owned")
            # A reused start identity or unexpected executable must fail closed
            # before the helper emits a ready marker or any process samples.
            for label, root_created, host_image in (
                ("wrong-start", "0:0", child_identity["image"]),
                ("wrong-image", root_identity["created"], str(args.helper.resolve())),
            ):
                paths = [
                    root / f"{label}-{name}"
                    for name in ("log", "ready", "trigger", "ack", "stop", "meta")
                ]
                attempt = subprocess.run(
                    [
                        str(args.helper),
                        str(process.pid),
                        root_created,
                        root_identity["image"],
                        str(child),
                        child_identity["created"],
                        host_image,
                        *(str(p) for p in paths),
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    timeout=5,
                    check=False,
                )
                if attempt.returncode == 0 or paths[1].exists():
                    raise RuntimeError(f"Sampler accepted {label} identity")

            log, ready, trigger, ack, stop, meta = [
                root / name
                for name in (
                    "samples.jsonl",
                    "ready",
                    "trigger",
                    "ack",
                    "stop",
                    "meta.json",
                )
            ]
            sampler = subprocess.Popen(
                [
                    str(args.helper),
                    str(process.pid),
                    root_identity["created"],
                    root_identity["image"],
                    str(child),
                    child_identity["created"],
                    child_identity["image"],
                    str(log),
                    str(ready),
                    str(trigger),
                    str(ack),
                    str(stop),
                    str(meta),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            wait_file(ready, sampler)
            time.sleep(1)
            trigger.write_text("trigger")
            wait_file(ack, sampler)
            (root / "busy-go").write_text("go")
            wait_file(root / "busy-done", process)
            time.sleep(0.25)
            stop.write_text("stop")
            if sampler.wait(timeout=5) != 0:
                raise RuntimeError("Sampler exited unsuccessfully")
            report_path = root / "analysis.json"

            def identity(item):
                return json.dumps({"pid": item["pid"], "created": item["created"]})

            subprocess.run(
                [
                    str(args.bun),
                    str(args.analyzer),
                    str(log),
                    identity(root_identity),
                    identity(child_identity),
                    str(report_path),
                ],
                check=True,
                timeout=10,
            )
            report = json.loads(report_path.read_text())
            details = json.loads(meta.read_text())
            shutil.copyfile(log, args.output.with_name("calibration-samples.jsonl"))
            shutil.copyfile(meta, args.output.with_name("calibration-sampler.json"))
            expected = int(json.loads((root / "busy-done").read_text())["cpuNs"])
            interaction = report["phases"]["interaction"]
            if (
                interaction["status"] != "observed"
                or report["phases"]["idle"]["status"] != "observed"
            ):
                raise RuntimeError("Calibration samples were incomplete")
            observed = int(interaction["observedCpuNs"])
            relative_error = abs(observed - expected) / expected if expected else 1
            result = {
                "expectedChildCpuNs": str(expected),
                "observedTreeCpuNs": str(observed),
                "relativeError": relative_error,
                "report": report,
                "sampler": details,
            }
            args.output.write_text(json.dumps(result, indent=2) + "\n")
            print(json.dumps(result, indent=2))
            if expected < 100_000_000 or relative_error > 0.35:
                raise RuntimeError("CPU unit calibration failed")
        finally:
            (root / "exit").write_text("exit")
            if sampler and sampler.poll() is None:
                sampler.kill()
                sampler.wait(timeout=5)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)


if __name__ == "__main__":
    main()
