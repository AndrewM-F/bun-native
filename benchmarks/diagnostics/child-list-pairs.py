"""Compare exact-source release protocol binaries, including same-binary controls."""

import hashlib
import json
import random
import statistics
import subprocess
import sys
from pathlib import Path

base, candidate, output = (Path(value).resolve() for value in sys.argv[1:])
cases = (
    "mount1",
    "mount4",
    "mount32",
    "set1",
    "parallel32",
    "parallel1024",
    "move_leaf",
    "move_subtree",
    "delete_leaf",
    "delete_subtree",
)
result = {
    "status": "running",
    "trials": [],
    "hashes": {
        str(path): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (base, candidate)
    },
}
if result["hashes"][str(base)] == result["hashes"][str(candidate)]:
    raise SystemExit("Baseline and candidate binaries are identical")
try:
    for stage, count in (("warmup", 2), ("aa", 15), ("paired", 30)):
        for pair in range(count):
            for label in (
                ("base", "candidate") if pair % 2 == 0 else ("candidate", "base")
            ):
                executable = base if stage == "aa" or label == "base" else candidate
                row = {
                    "stage": stage,
                    "pair": pair,
                    "label": label,
                    "executable": str(executable),
                    "status": "running",
                }
                result["trials"].append(row)
                try:
                    run = subprocess.run(
                        [str(executable)],
                        capture_output=True,
                        text=True,
                        timeout=120,
                        check=False,
                    )
                    row["exit"] = run.returncode
                    row["stderr"] = run.stderr[-4096:]
                    if run.returncode:
                        raise ValueError("benchmark process failed")
                    row["samples"] = json.loads(run.stdout)
                    if set(row["samples"]) != set(cases) or any(
                        len(row["samples"][case]) != 25
                        or any(
                            type(x) is not int or x <= 0 for x in row["samples"][case]
                        )
                        for case in cases
                    ):
                        raise ValueError("invalid benchmark samples")
                    row["status"] = "passed"
                except Exception as error:
                    row["status"] = "failed"
                    row["error"] = repr(error)
                    raise
    rng = random.Random(42)
    result["comparisons"] = []
    for stage, count in (("aa", 15), ("paired", 30)):
        for case in cases:
            pairs = []
            for pair in range(count):
                rows = {
                    row["label"]: row
                    for row in result["trials"]
                    if row["stage"] == stage and row["pair"] == pair
                }
                pairs.append(
                    statistics.median(rows["candidate"]["samples"][case])
                    / statistics.median(rows["base"]["samples"][case])
                )
            bootstrap = sorted(
                statistics.median(rng.choices(pairs, k=len(pairs))) for _ in range(5000)
            )
            result["comparisons"].append(
                {
                    "stage": stage,
                    "case": case,
                    "median_ratio": statistics.median(pairs),
                    "bootstrap_95_percent": [bootstrap[125], bootstrap[4874]],
                    "candidate_wins": sum(x < 1 for x in pairs),
                }
            )
    result["status"] = "passed"
finally:
    output.write_text(json.dumps(result, indent=2) + "\n")
